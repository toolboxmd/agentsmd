"""Dispatch Project Direction events without loading Git and cache code for idle tool calls."""
from __future__ import annotations

import json
import os
import re
import sys

SUPPORTED_EVENTS = (
    "SessionStart",
    "UserPromptSubmit",
    "SubagentStart",
    "PreToolUse",
)


def grok_hook() -> bool:
    """Grok sets this for its own hook process, and only Grok sets it.

    The CLAUDE_PLUGIN_ROOT and CLAUDE_PLUGIN_DATA aliases Grok also sets cannot
    identify a harness, so they are never consulted.
    """
    return bool(os.environ.get("GROK_HOOK_NAME"))


def tool_strings(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for item in value.values() for s in tool_strings(item)]
    if isinstance(value, list):
        return [s for item in value for s in tool_strings(item)]
    return []


_FAST_SHELL_KEYWORDS = re.compile(r"\b(?:gh|git|AGENTS\.md|(?:ba|z|da|k)?sh|eval)\b")
_LINE_CONT_RE = re.compile(r"(\\+)\r?\n")
_STRIP_QUOTE_ESC = str.maketrans("", "", "\\'\"")


def _collapse_line_cont(match: re.Match[str]) -> str:
    # Only an odd run of backslashes escapes the following newline.
    return "" if len(match.group(1)) % 2 == 1 else "\n"


def tool_gate(event_input: dict[str, object], cwd: str, harness: str) -> str | None:
    tool = str(event_input.get("tool_name", ""))
    args = event_input.get("tool_input")
    if not isinstance(args, dict):
        return None
    if tool.lower() in ("read", "read_file"):
        path = args.get("file_path") or args.get("filePath") or args.get("path")
        if not isinstance(path, str) or not path.endswith("AGENTS.md"):
            return None
    elif not tool.endswith(("delegate_task", "t3_thread_launch", "tool_call")):
        if not any(shell_candidate(text) for text in tool_strings(args.get("command"))):
            return None
    from agentsmd_tool_gate import inspect_tool
    return inspect_tool(event_input, cwd, harness)


def shell_candidate(text: str) -> bool:
    if _FAST_SHELL_KEYWORDS.search(text):
        return True
    if "\\" not in text and "'" not in text and '"' not in text:
        return False
    if _FAST_SHELL_KEYWORDS.search(text.translate(_STRIP_QUOTE_ESC)):
        return True
    if "\\\n" in text or "\\\r\n" in text:
        collapsed = _LINE_CONT_RE.sub(_collapse_line_cont, text).translate(_STRIP_QUOTE_ESC)
        return bool(_FAST_SHELL_KEYWORDS.search(collapsed))
    return False


def input_error_payload(detail: str) -> dict[str, object]:
    return {
        "systemMessage": (
            "AgentsMD Project Direction loader received malformed hook "
            f"input ({detail}). Project Direction was not loaded."
        )
    }


def report_input_error(detail: str) -> int:
    json.dump(input_error_payload(detail), sys.stdout, separators=(",", ":"))
    return 0


def handle_hook(
    event_input: object,
    harness: str = "codex",
    require_unambiguous: bool = False,
) -> tuple[int, dict[str, object] | None, str | None]:
    """Process one parsed hook event and return (exit_code, stdout_obj, stderr_text)."""
    if not isinstance(event_input, dict):
        return 0, input_error_payload("expected a JSON object"), None
    cwd_value = event_input.get("cwd")
    if not isinstance(cwd_value, str) or (not cwd_value.strip() and harness != "antigravity"):
        return 0, input_error_payload("cwd must be a non-empty string"), None
    event_value = event_input.get("hook_event_name")
    if event_value not in SUPPORTED_EVENTS:
        return (
            0,
            input_error_payload(
                "hook_event_name must be SessionStart, UserPromptSubmit, "
                "SubagentStart, or PreToolUse"
            ),
            None,
        )
    event = event_value
    session = event_input.get("session_id")
    if (event == "SessionStart" or (event == "PreToolUse" and harness == "grok")) and (
            isinstance(session, str) and session and cwd_value):
        from agentsmd_direction import remember_start
        remember_start(harness, session, cwd_value)
    if event == "PreToolUse":
        blocked = tool_gate(event_input, cwd_value, harness)
        if blocked is not None:
            return 2, None, blocked + "\n"
    # Only Grok reads hook output on a tool call, so PreToolUse stays inert on
    # every other harness. An explicit --harness or AGENTSMD_HOST selection stays
    # above the marker: a Codex or Claude run keeps its own delivery events
    # even inside a Grok process.
    grok = harness == "grok" and grok_hook()
    if event == "PreToolUse" and not grok:
        return 0, None, None
    from agentsmd_direction import deliver
    return deliver(event_input, harness, require_unambiguous, grok)


def run_hook(harness: str = "codex", require_unambiguous: bool = False) -> int:
    try:
        event_input = json.load(sys.stdin)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return report_input_error("invalid JSON")
    returncode, output, stderr = handle_hook(event_input, harness, require_unambiguous)
    if stderr:
        sys.stderr.write(stderr)
    if output is not None:
        json.dump(output, sys.stdout, ensure_ascii=False, separators=(",", ":"))
    return returncode


def _parse_cli(argv: list[str]) -> tuple[str, str | None]:
    # Fast path for the common hook invocations without importing argparse (~10 ms).
    if argv == ["hook"]:
        return "hook", None
    from agentsmd_instructions import HARNESSES
    if len(argv) == 3 and argv[0] == "hook" and argv[1] in ("--host", "--harness") and argv[2] in HARNESSES:
        return "hook", argv[2]
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("hook", "inspect"))
    parser.add_argument("--harness", "--host", choices=HARNESSES,
                        help="Agent harness; --host is a permanent alias that installed hooks pass.")
    args = parser.parse_args(argv)
    return args.command, args.harness


def main(argv: list[str]) -> int:
    command, cli_harness = _parse_cli(argv)
    selected_harness = cli_harness or os.environ.get("AGENTSMD_HOST")
    if selected_harness is not None:
        from agentsmd_instructions import HARNESSES
        if selected_harness not in HARNESSES:
            sys.stderr.write("error: AGENTSMD_HOST must be one of " + ", ".join(HARNESSES) + "\n")
            return 2
    # Explicit selection always wins. Otherwise Grok's own hook variable names
    # the harness, so its canonical source and preferences resolve under GROK_HOME
    # instead of the Codex default.
    resolved_harness = selected_harness or ("grok" if grok_hook() else None)
    if resolved_harness is None and os.environ.get("CLAUDE_PROJECT_DIR"):
        resolved_harness = "claude"
    harness = resolved_harness or "codex"
    # Only an unidentified harness needs the other configured sources to agree.
    require_unambiguous = resolved_harness is None
    if command == "inspect":
        from agentsmd_instructions import context_payload
        payload = context_payload(harness, require_unambiguous)
        healthy = payload["preferences"]["status"] in {"ready", "absent"}
        if harness == "codex":
            import agentsmd_codex_hooks as codex_hooks
            # Codex skips a hook silently once its recorded hashes go stale.
            payload["codex_hooks"] = codex_hooks.inspect()
            # Without a codex executable nothing runs the hooks; a plugin that lists
            # no hooks is a missing install, reported by its own status.
            healthy = healthy and payload["codex_hooks"]["status"] in {
                "trusted", "none-listed", "codex-absent"}
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0 if healthy else 2
    return run_hook(harness, require_unambiguous)

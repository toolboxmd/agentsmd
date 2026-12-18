"""Transport Muse hook input to the existing AgentsMD executables."""
from __future__ import annotations

import io
import json
import os
import re
from pathlib import Path
import sys


# Muse 1.4 rejects matcher in the native manifest. Match here before loading the CLI.
PRE_TOOL_MATCHER = re.compile("Bash|bash|shell|local_shell|exec_command|run_terminal_command|Read|read_file|.*delegate_task|.*t3_thread_launch|.*tool_call")


def _exec_in_process(target: Path, argv: list[str], raw: bytes) -> int:
    module = "agentsmd_dispatch" if target.name == "project-direction" else "agentsmd_routing"
    if not (target.parent / f"{module}.py").is_file():
        # Detached adapters may still point at an older, standalone executable.
        import subprocess
        command = [str(target)] if os.access(target, os.X_OK) else [sys.executable, str(target)]
        return subprocess.run([*command, *argv], input=raw, check=False).returncode

    saved_argv = sys.argv
    saved_stdin = sys.stdin
    bin_dir = str(target.parent)
    added_path = bin_dir not in sys.path
    if added_path:
        sys.path.insert(0, bin_dir)
    sys.argv = [str(target), *argv]
    sys.stdin = io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8", errors="surrogateescape")
    try:
        if module == "agentsmd_dispatch":
            from agentsmd_dispatch import main
            return main(argv)
        from agentsmd_routing import main
        return main()
    finally:
        sys.argv = saved_argv
        sys.stdin = saved_stdin
        if added_path and bin_dir in sys.path:
            sys.path.remove(bin_dir)


def run(event: str, executable: str = "project-direction") -> int:
    raw = sys.stdin.buffer.read()
    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        # Preserve the loader's malformed-input diagnostic and exit policy.
        pass
    else:
        if isinstance(payload, dict):
            payload.setdefault("hook_event_name", event)
            supplied = payload["hook_event_name"]
            if isinstance(supplied, str):
                key = supplied.replace("_", "").replace("-", "").lower()
                for canonical in ("SessionStart", "UserPromptSubmit", "SubagentStart", "PreToolUse"):
                    if key == canonical.lower():
                        payload["hook_event_name"] = canonical
                        break
            tool = payload.get("tool_name")
            if (payload.get("hook_event_name") == "PreToolUse" and isinstance(tool, str)
                    and tool and not PRE_TOOL_MATCHER.fullmatch(tool)):
                return 0
            tool_input = payload.get("tool_input")
            if isinstance(tool_input, str):
                try:
                    parsed = json.loads(tool_input)
                except ValueError:
                    pass
                else:
                    if isinstance(parsed, dict):
                        tool_input = payload["tool_input"] = parsed
            if isinstance(tool_input, dict):
                command = tool_input.get("command")
                if isinstance(command, list) and all(isinstance(word, str) for word in command):
                    import shlex
                    tool_input["command"] = shlex.join(command)
            if (isinstance(tool_input, dict)
                    and not isinstance(tool_input.get("command"), str)
                    and isinstance(tool_input.get("cmd"), str)):
                tool_input["command"] = tool_input["cmd"]
            # Keep unknown events visible to the loader's input diagnostic.
            raw = json.dumps(payload).encode("utf-8")
    root = Path(__file__).resolve().parents[2]
    target = root / "bin" / executable
    if not target.is_file():
        for variable in ("MUSE_PLUGIN_ROOT", "CLAUDE_PLUGIN_ROOT"):
            fallback = os.environ.get(variable)
            if fallback and (Path(fallback) / "bin" / executable).is_file():
                target = Path(fallback) / "bin" / executable
                break
    arguments = ["hook", "--host", "muse"] if executable == "project-direction" else []
    # Run in-process to avoid spawning a second Python interpreter while
    # preserving stdout, stderr, exit code 2, and sibling path resolution.
    return _exec_in_process(target, arguments, raw)

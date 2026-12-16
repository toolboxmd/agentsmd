"""Adapt Antigravity's plugin hook protocol to the shared direction loader."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import sys
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
EVENTS = {"SessionStart": "SessionStart", "PreInvocation": "UserPromptSubmit",
          "PreToolUse": "PreToolUse"}
_MODULES: dict[str, ModuleType] = {}


def _load_script(name: str, path: Path) -> ModuleType:
    key = str(path)
    if key in _MODULES:
        return _MODULES[key]
    bin_dir = str(path.parent)
    if bin_dir not in sys.path:
        sys.path.insert(0, bin_dir)
    loader = importlib.machinery.SourceFileLoader(name, key)
    spec = importlib.util.spec_from_loader(name, loader)
    if spec is None:
        raise RuntimeError(f"could not load {path}")
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    _MODULES[key] = module
    return module


def step(message: str) -> dict:
    return {"systemMessage": {"systemMessage": message}}


def response(event: str, payload: dict) -> dict:
    if payload.get("hookEventName") != event:
        raise ValueError(f"expected {event} hookEventName")
    cwd = payload.get("cwd")
    if not isinstance(cwd, str) or (cwd and not Path(cwd).is_absolute()):
        raise ValueError("expected an absolute cwd or an empty workspace")
    session = payload.get("conversationId")
    if not isinstance(session, str) or not session.strip():
        raise ValueError("expected conversationId")
    normalized: dict = {"hook_event_name": EVENTS[event], "cwd": cwd, "session_id": session}
    if event == "PreInvocation":
        normalized["initial_step_count"] = payload.get("initialNumSteps")
    if event == "PreToolUse":
        call = payload.get("toolCall")
        if not isinstance(call, dict) or not isinstance(call.get("name"), str):
            raise ValueError("expected toolCall.name")
        name = call["name"]
        args = call.get("args")
        if name == "run_command":
            if not isinstance(args, dict) or not isinstance(args.get("CommandLine"), str):
                raise ValueError("expected run_command CommandLine")
            normalized.update(tool_name="Bash", tool_input={"command": args["CommandLine"]})
        elif name == "read_file":
            if not isinstance(args, dict):
                raise ValueError("expected read_file args")
            mapped: dict = {}
            path = args.get("Path") or args.get("path") or args.get("file_path") or args.get("filePath")
            if isinstance(path, str):
                mapped["path"] = path
            for src, dst in (("StartLine", "start_line"), ("EndLine", "end_line"),
                             ("ByteOffset", "offset"), ("start_line", "start_line"),
                             ("end_line", "end_line"), ("offset", "offset"),
                             ("limit", "limit"), ("range", "range"), ("pages", "pages")):
                if args.get(src) is not None:
                    mapped[dst] = args[src]
            normalized.update(tool_name="read_file", tool_input=mapped)
        elif name.endswith(("delegate_task", "t3_thread_launch")):
            if not isinstance(args, dict):
                raise ValueError(f"expected {name} args")
            normalized.update(tool_name=name, tool_input=args)
        else:
            return {"decision": "allow"}

    profile = Path(os.environ.get("GEMINI_HOME") or Path.home() / ".gemini")
    prior_data = os.environ.get("AGENTSMD_PROJECT_DIRECTION_DATA")
    if prior_data is None:
        os.environ["AGENTSMD_PROJECT_DIRECTION_DATA"] = str(profile / "agentsmd")
    try:
        direction = _load_script("agentsmd_project_direction", ROOT / "bin/project-direction")
        returncode, output, stderr = direction.handle_hook(normalized, harness="antigravity")
    finally:
        if prior_data is None:
            os.environ.pop("AGENTSMD_PROJECT_DIRECTION_DATA", None)
    if event == "PreToolUse" and returncode == 2:
        return {"decision": "deny", "reason": (stderr or "").strip()}
    if returncode != 0:
        raise RuntimeError(f"project-direction exited with status {returncode}")
    if event == "PreToolUse":
        if output is not None:
            raise ValueError("unexpected tool gate response")
        return {"decision": "allow"}
    if output is None:
        return {}
    steps = []
    if context := output.get("hookSpecificOutput", {}).get("additionalContext"):
        steps.append(step(context))
        if output["hookSpecificOutput"]["hookEventName"] == "SessionStart":
            routing = _load_script("agentsmd_operations_routing", ROOT / "bin/operations-routing")
            steps.append(step(routing.context()))
    if warning := output.get("systemMessage"):
        steps.append(step(warning))
    return {"injectSteps": steps}


def main(event: str) -> None:
    try:
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict):
            raise ValueError("expected a hook object")
        output = response(event, payload)
    except (OSError, ValueError, RuntimeError) as error:
        # Antigravity ignores nonzero exits, including the shared gate's exit 2.
        message = f"AgentsMD could not process {event}: {error}"
        output = ({"decision": "deny", "reason": message} if event == "PreToolUse"
                  else {"injectSteps": [step(message)]})
    json.dump(output, sys.stdout, ensure_ascii=False, separators=(",", ":"))


if __name__ == "__main__":
    main(sys.argv[1])

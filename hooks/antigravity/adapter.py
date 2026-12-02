"""Adapt Antigravity's plugin hook protocol to the shared direction loader."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
EVENTS = {"SessionStart": "SessionStart", "PreInvocation": "UserPromptSubmit",
          "PreToolUse": "PreToolUse"}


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
    normalized = {"hook_event_name": EVENTS[event], "cwd": cwd, "session_id": session}
    if event == "PreInvocation":
        normalized["initial_step_count"] = payload.get("initialNumSteps")
    if event == "PreToolUse":
        call = payload.get("toolCall")
        if not isinstance(call, dict) or not isinstance(call.get("name"), str):
            raise ValueError("expected toolCall.name")
        if call["name"] != "run_command":
            return {"decision": "allow"}
        args = call.get("args")
        if not isinstance(args, dict) or not isinstance(args.get("CommandLine"), str):
            raise ValueError("expected run_command CommandLine")
        normalized.update(tool_name="Bash", tool_input={"command": args["CommandLine"]})

    env = os.environ.copy()
    profile = Path(env.get("GEMINI_HOME") or Path.home() / ".gemini")
    env.setdefault("AGENTSMD_PROJECT_DIRECTION_DATA", str(profile / "agentsmd"))
    result = subprocess.run(
        [sys.executable, str(ROOT / "bin/project-direction"), "hook", "--host", "antigravity"],
        input=json.dumps(normalized), capture_output=True, text=True, env=env,
    )
    if event == "PreToolUse" and result.returncode == 2:
        return {"decision": "deny", "reason": result.stderr.strip()}
    result.check_returncode()
    if event == "PreToolUse":
        if result.stdout:
            raise ValueError("unexpected tool gate response")
        return {"decision": "allow"}
    if not result.stdout:
        return {}
    output = json.loads(result.stdout)
    steps = []
    if context := output.get("hookSpecificOutput", {}).get("additionalContext"):
        steps.append(step(context))
        if output["hookSpecificOutput"]["hookEventName"] == "SessionStart":
            routing = subprocess.check_output([sys.executable, str(ROOT / "bin/operations-routing")],
                                              text=True)
            steps.append(step(json.loads(routing)["hookSpecificOutput"]["additionalContext"]))
    if warning := output.get("systemMessage"):
        steps.append(step(warning))
    return {"injectSteps": steps}


def main(event: str) -> None:
    try:
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict):
            raise ValueError("expected a hook object")
        output = response(event, payload)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        # Antigravity ignores nonzero exits, including the shared gate's exit 2.
        message = f"AgentsMD could not process {event}: {error}"
        output = ({"decision": "deny", "reason": message} if event == "PreToolUse"
                  else {"injectSteps": [step(message)]})
    json.dump(output, sys.stdout, ensure_ascii=False, separators=(",", ":"))


if __name__ == "__main__":
    main(sys.argv[1])

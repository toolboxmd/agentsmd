"""Read and record Codex trust for the AgentsMD plugin hooks.

Codex 0.172 stores two hashes per hook under `[hooks.state."<key>"]`:
`trusted_hash` for the hook definition and `trusted_content_hash` for the
plugin content. It silently skips a hook when either no longer matches, as after
every plugin update. `codex app-server` reports each hook's `currentHash` as
`<definition hash>/<content hash>` and its `trustStatus`.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any

PLUGIN_ID = "agentsmd@toolboxmd"
# `managed` hooks are trusted by an administrator's requirements.
RUNNABLE = {"trusted", "managed"}
TIMEOUT_SECONDS = 30
TRUST_COMMAND = "agentsmd-codex-hooks trust"


class CodexUnavailable(Exception):
    """The Codex app server could not be started or did not answer as expected."""


class CodexAbsent(CodexUnavailable):
    """No `codex` executable exists, so Codex is not in use here."""


def app_server(requests: list[tuple[str, dict[str, Any]]], codex: str = "codex") -> list[Any]:
    """Send JSON-RPC requests to one `codex app-server` and return their results."""
    executable = shutil.which(codex)
    if executable is None:
        raise CodexAbsent(f"no {codex} executable on PATH")
    home = Path.home()
    if not home.is_dir():
        raise CodexUnavailable(f"HOME directory does not exist: {home}")
    lines = [{"id": 0, "method": "initialize",
              "params": {"clientInfo": {"name": "agentsmd", "version": "1"}}},
             {"method": "initialized"}]
    lines += [{"id": index, "method": method, "params": params}
              for index, (method, params) in enumerate(requests, start=1)]
    try:
        process = subprocess.Popen([executable, "app-server"], stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   text=True, cwd=home)
    except OSError as error:
        raise CodexUnavailable(f"cannot run {codex} app-server: {error}") from error
    results: list[Any] = []
    # A server that never answers must not hang inspect; killing it ends readline.
    watchdog = threading.Timer(TIMEOUT_SECONDS, process.kill)
    watchdog.start()
    try:
        assert process.stdin is not None and process.stdout is not None
        # Answers must arrive in order: a write must finish before the next list.
        for message in lines:
            process.stdin.write(json.dumps(message) + "\n")
            process.stdin.flush()
            if "id" not in message:
                continue
            while True:
                line = process.stdout.readline()
                if not line:
                    raise CodexUnavailable(f"{codex} app-server exited before answering {message['method']}")
                reply = json.loads(line)
                if reply.get("id") == message["id"]:
                    break
            if "error" in reply:
                raise CodexUnavailable(f"{message['method']} failed: {reply['error']}")
            if message["id"]:
                results.append(reply.get("result"))
    except (OSError, ValueError, AttributeError) as error:
        raise CodexUnavailable(f"{codex} app-server: {error}") from error
    finally:
        watchdog.cancel()
        process.kill()
        process.wait(timeout=TIMEOUT_SECONDS)
    return results


def list_request() -> tuple[str, dict[str, Any]]:
    return ("hooks/list", {"cwds": [str(Path.home())]})


def _error_text(item: Any) -> str:
    return item if isinstance(item, str) else json.dumps(item, ensure_ascii=False, sort_keys=True)


def _mentions_agentsmd(text: str) -> bool:
    lower = text.lower()
    return PLUGIN_ID in lower or "agentsmd" in lower


def agentsmd_hooks(listing: Any) -> list[dict[str, Any]]:
    """Parse a hooks/list result; a changed shape must not read as no hooks."""
    try:
        entries = listing["data"]
        if not isinstance(entries, list):
            raise TypeError("data must be a list")
        hooks = [hook for entry in entries for hook in entry["hooks"]]
        ours = [hook for hook in hooks if hook.get("pluginId") == PLUGIN_ID]
        if all(
            isinstance(hook.get(field), str)
            for hook in ours for field in ("key", "trustStatus", "currentHash")
        ) and all(
            "enabled" not in hook or isinstance(hook["enabled"], bool)
            for hook in ours
        ):
            return ours
    except (TypeError, KeyError, AttributeError):
        pass
    raise CodexUnavailable("unexpected hooks/list reply from codex app-server")


def agentsmd_errors(listing: Any) -> list[str]:
    """Return deduplicated hooks/list entry errors mentioning AgentsMD."""
    found: list[str] = []
    seen: set[str] = set()
    try:
        entries = listing["data"]
        if not isinstance(entries, list):
            raise TypeError("data must be a list")
        for entry in entries:
            errors = entry.get("errors", [])
            if not isinstance(errors, list):
                raise TypeError("errors must be a list")
            for item in errors:
                text = _error_text(item)
                if _mentions_agentsmd(text) and text not in seen:
                    seen.add(text)
                    found.append(text)
    except (TypeError, KeyError, AttributeError) as error:
        raise CodexUnavailable("unexpected hooks/list reply from codex app-server") from error
    return found


def report(listing: dict[str, Any]) -> dict[str, Any]:
    hooks = agentsmd_hooks(listing)
    plugin_errors = agentsmd_errors(listing)
    # One hook can appear once per inspected cwd; report each key once.
    states: dict[str, dict[str, Any]] = {}
    for hook in hooks:
        key = hook["key"]
        enabled = hook.get("enabled", True)
        if key not in states:
            states[key] = {"trustStatus": hook["trustStatus"], "enabled": enabled}
        else:
            if hook["trustStatus"] not in RUNNABLE:
                states[key]["trustStatus"] = hook["trustStatus"]
            if not enabled:
                states[key]["enabled"] = False
    untrusted = sorted(key for key, info in states.items() if info["trustStatus"] not in RUNNABLE)
    disabled = sorted(key for key, info in states.items() if not info["enabled"])
    result: dict[str, Any] = {
        "healthy": not untrusted and not disabled and not plugin_errors,
        "hooks": [
            {"key": key, "trustStatus": info["trustStatus"], "enabled": info["enabled"]}
            for key, info in sorted(states.items())
        ],
    }
    if plugin_errors:
        result.update(
            status="load-error",
            errors=plugin_errors,
            action=(
                "Codex reported load errors for the AgentsMD plugin's hooks.json, "
                "so AgentsMD hooks may not run. Fix the reported hook errors, then rerun inspect."
            ),
        )
        if untrusted:
            result["untrusted"] = untrusted
        if disabled:
            result["disabled"] = disabled
    elif untrusted:
        action = (
            "Codex skips these AgentsMD hooks, so no Project Direction or rules reach "
            f"its sessions. Run `{TRUST_COMMAND}` from the AgentsMD clone's bin, "
            "then rerun inspect."
        )
        if disabled:
            result["disabled"] = disabled
            action += " Also re-enable the disabled AgentsMD hooks in Codex settings."
        result.update(status="untrusted", untrusted=untrusted, action=action)
    elif disabled:
        result.update(
            status="disabled",
            disabled=disabled,
            action=(
                "Codex lists these AgentsMD hooks as disabled, so no Project Direction "
                "or rules reach its sessions. Enable them in Codex hook settings, then rerun inspect."
            ),
        )
    elif not states:
        result["status"] = "none-listed"
    else:
        result["status"] = "trusted"
    return result


def inspect(codex: str = "codex") -> dict[str, Any]:
    try:
        [listing] = app_server([list_request()], codex)
        return report(listing)
    except CodexAbsent as error:
        return {"healthy": False, "status": "codex-absent", "detail": str(error)}
    except CodexUnavailable as error:
        return {"healthy": False, "status": "codex-unavailable", "detail": str(error), "action": (
            "Codex is installed but did not report its hooks, so they may be skipped "
            "and trust is unverified. Fix what `codex app-server` reports, then rerun inspect.")}


def trust_values(listing: dict[str, Any]) -> dict[str, dict[str, str]]:
    values: dict[str, dict[str, str]] = {}
    for hook in agentsmd_hooks(listing):
        if hook["trustStatus"] in RUNNABLE:
            continue
        definition, _, content = hook["currentHash"].partition("/")
        values[hook["key"]] = {"trusted_hash": definition}
        if content:
            values[hook["key"]]["trusted_content_hash"] = content
    return values


def trust(codex: str = "codex") -> dict[str, Any]:
    """Record both hashes of every AgentsMD hook Codex does not trust."""
    req = list_request()
    [listing] = app_server([req], codex)
    values = trust_values(listing)
    if not values:
        return {**report(listing), "trusted_now": []}
    # Codex writes its own config, preserving every other table and comment.
    _, after = app_server([("config/value/write", {
        "keyPath": "hooks.state", "mergeStrategy": "upsert", "value": values}), req], codex)
    return {**report(after), "trusted_now": sorted(values)}

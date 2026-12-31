"""Load repository Project Direction into a lifecycle hook context."""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path

from agentsmd_dispatch import grok_hook
from agentsmd_instructions import (
    HARNESSES,
    REREAD_ACTION,
    UNCHANGED_ACTION,
    context_payload,
    default_target,
    git_dir_paths,
    inspect_target,
    session_action,
)

REQUIRED_FILES = ("VISION.md", "MISSION.md", "OBJECTIVE.md")
MAX_FILE_BYTES = 8192
MAX_TOTAL_BYTES = 16384
BLOCK_START = "<<<AGENTSMD_PROJECT_DIRECTION_V1>>>"
BLOCK_END = "<<<END_AGENTSMD_PROJECT_DIRECTION_V1>>>"
# File contents follow the JSON header as plain sections, so they carry no JSON
# escaping. Every marker carries a nonce that no content contains, so no
# content can forge a section marker or the end of the block.
SECTION_MARKER = "<<<AGENTSMD_SECTION {nonce} {name}>>>"
NONCED_BLOCK_END = "<<<END_AGENTSMD_PROJECT_DIRECTION_V1 {nonce}>>>"
PREFERENCES_SECTION = "PREFERENCES.md"
# Claude Code and Grok cap hook context at 10,000 characters; past it Claude
# silently gets a file path and a 2,000-character preview. Codex caps a hook
# message at about 2,500 tokens, counted as UTF-8 bytes / 4. OpenCode documents
# no cap. Antigravity uses the same conservative, unverified context budget.
MAX_CONTEXT_BYTES = 10000
# Context budgets in characters (#175): the triad together, and preferences.
DIRECTION_CAP_CHARACTERS = 1500
PREFERENCES_CAP_CHARACTERS = 4000
OPT_OUT_FILES = ("AGENTS.md", "CLAUDE.md")
OPT_OUT_PATTERN = re.compile(
    r"^\s*(?:[-*+]\s+)?(?:\*\*Project Direction opt-out:\*\*|\*\*Project Direction opt-out\*\*:|Project Direction opt-out:)\s*(.+?)\s*$",
    re.IGNORECASE,
)
MAX_OPT_OUT_BYTES = 65536
CACHE_TTL_SECONDS = 14 * 86400
ANTIGRAVITY_UNCHANGED_ACTION = (
    "If Antigravity supplied only a pointer or a truncated rule, read "
    "the canonical global/AGENTS.md in full before acting."
)
# The conversation rules most often missed (#201), repeated every turn after the
# block, or alone when the block is unchanged. Grok discards per-prompt hook
# output, and delivering it on PreToolUse would repeat it on every tool call.
CONVERSATION_REMINDER = (
    "Reply rules: result first, at most three sentences unless asked or a risk "
    "needs more. Apply the Elon method in your reasoning before any design "
    "recommendation; don't paste the record into chat. Before writing "
    "unverified, probably, not checked, or I don't know about something you "
    "can check within reach and authority, check it first. Do every step you "
    "can yourself: log in, click, get codes from the vault, email or messages, "
    "and sign when you have the access and authority. Hand a step to the user "
    "only when they alone can do it or you lack permission."
)


def conversation_reminder(harness: str, event: str, event_input: dict) -> str | None:
    """Return the conversation reminder when this harness and event should carry it."""
    reminder_event = {"grok": None, "opencode": "SessionStart"}.get(harness, "UserPromptSubmit")
    if event != reminder_event:
        return None
    if harness == "antigravity":
        invocation = event_input.get("invocation_num")
        if type(invocation) is not int or invocation != 0:
            return None
    return CONVERSATION_REMINDER


def git_root(cwd: str) -> Path | None:
    candidate = Path(cwd).expanduser().resolve()
    if (not os.environ.get("GIT_DIR") and not os.environ.get("GIT_WORK_TREE")
            and ".git" not in candidate.parts):
        for directory in (candidate, *candidate.parents):
            if git_dir_paths(directory) is not None:
                return directory
        return None
    import subprocess
    try:
        result = subprocess.run(
            ["git", "-C", cwd, "rev-parse", "--show-toplevel"],
            text=True,
            capture_output=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        pass
    else:
        if result.stdout.strip():
            return Path(result.stdout.strip()).resolve()

    for directory in (candidate, *candidate.parents):
        try:
            if (directory / ".git").exists():
                return directory
        except OSError:
            continue
    return None


def run_git(root: Path, *arguments: str):
    import subprocess
    environment = os.environ.copy()
    environment["GIT_OPTIONAL_LOCKS"] = "0"
    environment["GIT_TERMINAL_PROMPT"] = "0"
    environment["LC_ALL"] = "C"
    try:
        return subprocess.run(
            ["git", "-C", str(root), *arguments],
            text=True,
            capture_output=True,
            check=False,
            env=environment,
        )
    except OSError:
        return None


def unknown_git_value(
    fields: dict[str, object], reason: str
) -> dict[str, object]:
    return {"state": "unknown", **fields, "reason": reason}


_HEAD_SHA_RE = re.compile(r"^[0-9a-fA-F]{40}(?:[0-9a-fA-F]{24})?$")


def _resolve_head_from_files(root: Path) -> tuple[str | None, str | None, bool]:
    """Resolve (head_sha, branch_name, detached) from .git files without spawning git.

    Returns (None, branch_name, False) when HEAD points to a packed or unborn ref,
    or (None, None, False) when .git cannot be resolved directly.
    """
    if os.environ.get("GIT_DIR") or os.environ.get("GIT_WORK_TREE"):
        return None, None, False
    paths = git_dir_paths(root)
    if paths is None:
        return None, None, False
    git_dir, common_dir = paths
    try:
        head_text = (git_dir / "HEAD").read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None, None, False
    if _HEAD_SHA_RE.match(head_text):
        return head_text.lower(), None, True
    if not head_text.startswith("ref:"):
        return None, None, False
    ref = head_text.split(":", 1)[1].strip()
    if not ref.startswith("refs/heads/") or ".." in ref.split("/"):
        return None, None, False
    branch_name = ref.removeprefix("refs/heads/")
    for base in (git_dir, common_dir):
        ref_path = base / ref
        try:
            if ref_path.is_file():
                sha = ref_path.read_text(encoding="utf-8", errors="replace").strip()
                if _HEAD_SHA_RE.match(sha):
                    return sha.lower(), branch_name, False
                return None, branch_name, False
        except OSError:
            continue
    return None, branch_name, False


def git_metadata_with_ref(root: Path) -> tuple[dict[str, object], str | None]:
    """Report branch, HEAD, configured upstream, known ahead/behind state, and full upstream ref."""
    head_value, file_branch, file_detached = _resolve_head_from_files(root)
    if head_value is None:
        head_result = run_git(root, "rev-parse", "--verify", "HEAD")
        head_value = (
            head_result.stdout.strip()
            if head_result is not None and head_result.returncode == 0
            else ""
        )
    head = (
        {"state": "known", "sha": head_value}
        if head_value
        else unknown_git_value({"sha": None}, "unborn_or_unresolved")
    )

    if file_branch:
        branch_name = file_branch
        branch: dict[str, object] = {"state": "branch", "name": branch_name}
    elif file_detached and head["state"] == "known":
        branch_name = ""
        branch = {"state": "detached", "name": None}
    else:
        branch_result = run_git(root, "symbolic-ref", "--quiet", "--short", "HEAD")
        branch_name = (
            branch_result.stdout.strip()
            if branch_result is not None and branch_result.returncode == 0
            else ""
        )
        if branch_name:
            branch = {"state": "branch", "name": branch_name}
        elif (
            branch_result is not None
            and branch_result.returncode == 1
            and head["state"] == "known"
        ):
            branch = {"state": "detached", "name": None}
        else:
            branch = unknown_git_value({"name": None}, "inspection_failed")

    upstream_full: str | None = None
    track = ""
    if branch["state"] == "detached":
        upstream: dict[str, object] = unknown_git_value(
            {"ref": None}, "detached_head"
        )
    elif branch["state"] != "branch":
        upstream = unknown_git_value({"ref": None}, "branch_unknown")
    elif head["state"] != "known":
        upstream = unknown_git_value({"ref": None}, "head_unknown")
    else:
        upstream_result = run_git(
            root,
            "for-each-ref",
            "--format=%(upstream:short)%00%(upstream)%00%(upstream:track)",
            f"refs/heads/{branch_name}",
        )
        if upstream_result is None or upstream_result.returncode != 0:
            upstream = unknown_git_value({"ref": None}, "inspection_failed")
        else:
            line = upstream_result.stdout.rstrip("\r\n")
            parts = line.split("\x00")
            upstream_ref = parts[0].strip() if parts else ""
            upstream_full = parts[1].strip() or None if len(parts) > 1 else None
            track = parts[2].strip() if len(parts) > 2 else ""
            if not upstream_ref:
                upstream = unknown_git_value({"ref": None}, "not_configured")
            elif track == "[gone]":
                upstream = unknown_git_value(
                    {"ref": upstream_ref}, "unresolved"
                )
            else:
                upstream = {"state": "known", "ref": upstream_ref}

    if upstream["state"] != "known":
        divergence: dict[str, object] = unknown_git_value(
            {"ahead": None, "behind": None}, "upstream_unknown"
        )
    elif track == "":
        divergence = {"state": "known", "ahead": 0, "behind": 0}
    else:
        divergence_result = run_git(
            root,
            "rev-list",
            "--left-right",
            "--count",
            f"HEAD...{upstream['ref']}",
        )
        counts = (
            divergence_result.stdout.split()
            if divergence_result is not None and divergence_result.returncode == 0
            else []
        )
        try:
            ahead, behind = (int(value) for value in counts)
        except (TypeError, ValueError):
            divergence = unknown_git_value(
                {"ahead": None, "behind": None}, "inspection_failed"
            )
        else:
            divergence = {"state": "known", "ahead": ahead, "behind": behind}

    if divergence["state"] != "known":
        direction_diff: dict[str, object] = unknown_git_value(
            {"files": None}, "divergence_unknown"
        )
    elif divergence["behind"] == 0:
        direction_diff = {
            "state": "not_applicable",
            "files": [],
            "reason": "upstream_not_ahead_of_head",
        }
    else:
        diff_result = run_git(
            root,
            "diff",
            "--name-only",
            "--no-renames",
            "--no-ext-diff",
            f"HEAD..{upstream['ref']}",
            "--",
            *REQUIRED_FILES,
        )
        if diff_result is None or diff_result.returncode != 0:
            direction_diff = unknown_git_value(
                {"files": None}, "inspection_failed"
            )
        else:
            changed = [
                name
                for name in REQUIRED_FILES
                if name in diff_result.stdout.splitlines()
            ]
            direction_diff = {"state": "known", "files": changed}

    return (
        {
            "branch": branch,
            "head": head,
            "upstream": upstream,
            "divergence": divergence,
            "project_direction_diff": direction_diff,
        },
        upstream_full,
    )


def uninitialized_payload(
    root: Path,
    errors: list[dict[str, object]],
) -> dict[str, object]:
    return {
        "status": "uninitialized",
        "repository_root": str(root),
        "required_skill": "operations",
        "required_procedure": "procedures/project-direction/index.md",
        "errors": errors,
        "action": (
            "Invoke operations and read procedures/project-direction/index.md in full to establish the complete triad "
            "before other project work, unless local instructions make Project "
            "Direction optional."
        ),
    }


def not_in_repository_payload(cwd: str) -> dict[str, object]:
    return {
        "status": "not_in_repository",
        "cwd": str(Path(cwd).expanduser().resolve()) if cwd else "",
        "action": (
            "No Project Direction was loaded. Move into a Git project "
            "repository before project work."
        ),
    }


def find_local_opt_out(root: Path) -> tuple[Path, int, str] | None:
    """Return (path, line_number, scope) for an explicit root Project Direction opt-out."""
    for name in OPT_OUT_FILES:
        path = root / name
        if not path.is_file():
            continue
        try:
            resolved = path.resolve()
            if root != resolved and root not in resolved.parents:
                continue
            with path.open("rb") as handle:
                raw = handle.read(MAX_OPT_OUT_BYTES)
        except OSError:
            continue
        text = raw.decode("utf-8", errors="replace")
        in_fence = False
        fence_char = ""
        for lineno, line in enumerate(text.splitlines(), start=1):
            stripped = line.lstrip()
            if stripped.startswith(("```", "~~~")):
                marker = stripped[0]
                if not in_fence:
                    in_fence, fence_char = True, marker
                elif marker == fence_char:
                    in_fence, fence_char = False, ""
                continue
            if in_fence:
                continue
            match = OPT_OUT_PATTERN.match(line)
            if match:
                return path, lineno, match.group(1).strip()
    return None


def opted_out_payload(
    root: Path,
    git: dict[str, object],
    source_path: Path,
    line: int,
    scope: str,
) -> dict[str, object]:
    return {
        "status": "opted_out",
        "repository_root": str(root),
        "git": git,
        "opt_out": {
            "path": str(source_path),
            "line": line,
            "scope": scope,
        },
        "action": (
            f"Project Direction is opted out by {source_path.name} line {line} ({scope}). "
            "Honor this opt-out for its stated scope; do not establish the triad."
        ),
    }


def git_blobs(root: Path, specs: list[str]) -> dict[str, bytes | None] | None:
    """Return committed files from local refs in one batched cat-file call.

    A committed symlink resolves to its target inside the tree; one that
    leaves the tree yields None.
    """
    unique_specs = list(dict.fromkeys(specs))
    if not unique_specs:
        return {}
    import subprocess
    environment = os.environ.copy()
    environment["GIT_OPTIONAL_LOCKS"] = "0"
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "cat-file", "--batch", "--follow-symlinks"],
            input="".join(f"{spec}\n" for spec in unique_specs).encode("utf-8"),
            capture_output=True,
            check=False,
            env=environment,
        )
    except OSError:
        return None
    if result.returncode != 0:
        return None
    data = result.stdout
    pos = 0
    out: dict[str, bytes | None] = {}
    for spec in unique_specs:
        nl = data.find(b"\n", pos)
        if nl < 0:
            return None
        header = data[pos:nl]
        pos = nl + 1
        fields = header.split()
        if len(fields) == 3 and fields[2].isdigit():
            size = int(fields[2])
            body = data[pos : pos + size]
            pos += size + 1
            out[spec] = body if fields[1] == b"blob" else None
        elif (
            len(fields) == 2
            and fields[0] in (b"dangling", b"loop", b"notdir", b"symlink")
            and fields[1].isdigit()
        ):
            size = int(fields[1])
            pos += size + 1
            out[spec] = None
        elif header == spec.encode() + b" missing":
            out[spec] = None
            continue
        else:
            return None
        if data[pos - 1:pos] != b"\n":
            return None
    return out


def working_file(root: Path, name: str) -> tuple[bytes | None, dict[str, object] | None]:
    path = root / name
    if not path.is_file():
        return None, {"name": name, "path": str(path), "reason": "missing"}
    resolved_path = path.resolve()
    if root != resolved_path and root not in resolved_path.parents:
        return None, {"name": name, "path": str(path), "reason": "outside_repository"}
    try:
        return path.read_bytes(), None
    except OSError:
        return None, {
            "name": name,
            "path": str(path),
            "reason": "unreadable",
            "detail": "read failed",
        }


def direction_payload_with_ref(root: Path) -> tuple[dict[str, object], str | None]:
    # The committed triad is the direction: upstream when known upstream is
    # ahead and changes a file, else HEAD. Checkout copies that differ from
    # HEAD are drafts, injected only when no committed version exists.
    git, upstream_full = git_metadata_with_ref(root)
    upstream_changed = (
        git["divergence"]["state"] == "known"
        and git["divergence"]["behind"] > 0
        and git["project_direction_diff"]["state"] == "known"
        and bool(git["project_direction_diff"]["files"])
    )
    upstream_files: list[str] = []
    if upstream_changed:
        # Merge-base diff: only files upstream changed, never local commits.
        changed = run_git(
            root,
            "diff",
            "--name-only",
            "--no-renames",
            "--no-ext-diff",
            f"HEAD...{git['upstream']['ref']}",
            "--",
            *REQUIRED_FILES,
        )
        if changed is not None and changed.returncode == 0:
            upstream_files = changed.stdout.splitlines()
    # Stale only when upstream itself changed a direction file.
    stale = bool(upstream_files)
    head_known = git["head"]["state"] == "known"
    specs: list[str] = []
    if head_known:
        specs.extend(f"HEAD:{name}" for name in REQUIRED_FILES)
    if upstream_files:
        specs.extend(f"{git['upstream']['ref']}:{name}" for name in upstream_files)
    blobs = git_blobs(root, specs)
    if blobs is None:
        return {
            "status": "inspection_failed",
            "repository_root": str(root),
            "action": "git cat-file failed. Retry Project Direction inspection before using checkout files.",
        }, upstream_full
    errors: list[dict[str, object]] = []
    drafts: list[dict[str, str]] = []
    loaded: dict[str, tuple[bytes, str]] = {}
    for name in REQUIRED_FILES:
        path = root / name
        head = blobs.get(f"HEAD:{name}") if head_known else None
        working, error = working_file(root, name)
        if head is None and working is not None:
            drafts.append({"name": name, "path": str(path), "state": "untracked"})
        elif head is not None and error is not None and error["reason"] == "missing":
            drafts.append({"name": name, "path": str(path), "state": "deleted"})
        elif head is not None and working != head:
            drafts.append({"name": name, "path": str(path), "state": "modified"})
        upstream = (
            blobs.get(f"{git['upstream']['ref']}:{name}")
            if name in upstream_files
            else None
        )
        if upstream is not None:
            loaded[name] = (upstream, "upstream")
        elif head is not None:
            loaded[name] = (head, "head")
        elif working is not None:
            loaded[name] = (working, "draft")
        else:
            errors.append(error)
    if errors:
        if all(item.get("reason") == "missing" for item in errors):
            opt_out = find_local_opt_out(root)
            if opt_out is not None:
                source_path, line, scope = opt_out
                return opted_out_payload(root, git, source_path, line, scope), upstream_full
        return uninitialized_payload(root, errors), upstream_full

    contents: dict[str, str] = {}
    total_bytes = 0
    for name, (raw, _) in loaded.items():
        path = root / name
        total_bytes += len(raw)
        if len(raw) > MAX_FILE_BYTES:
            errors.append(
                {
                    "name": name,
                    "path": str(path),
                    "reason": "oversized",
                    "bytes": len(raw),
                    "limit_bytes": MAX_FILE_BYTES,
                }
            )
            continue
        try:
            content = raw.decode("utf-8")
        except UnicodeDecodeError:
            errors.append(
                {
                    "name": name,
                    "path": str(path),
                    "reason": "unreadable",
                    "detail": "not valid UTF-8",
                }
            )
            continue
        if not content.strip():
            errors.append(
                {"name": name, "path": str(path), "reason": "blank"}
            )
        else:
            contents[name] = content
    if errors:
        return uninitialized_payload(root, errors), upstream_full
    if total_bytes > MAX_TOTAL_BYTES:
        return (
            uninitialized_payload(
                root,
                [
                    {
                        "reason": "combined_oversized",
                        "bytes": total_bytes,
                        "limit_bytes": MAX_TOTAL_BYTES,
                    }
                ],
            ),
            upstream_full,
        )

    files: list[dict[str, str]] = []
    for name in REQUIRED_FILES:
        content = contents[name]
        files.append(
            {
                "name": name,
                "source": loaded[name][1],
                "sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
                "content": content,
            }
        )
    payload: dict[str, object] = {
        "status": "potentially_stale" if stale else "ready",
        "repository_root": str(root),
        "git": git,
        "files": files,
    }
    if drafts:
        payload["drafts"] = {
            "files": drafts,
            "action": (
                "These checkout files differ from HEAD and are drafts, not "
                "Project Direction. A files[] entry with source \"draft\" has "
                "no committed version and is unconfirmed. Propose a draft "
                "through the Project Direction procedure or discard it."
            ),
        }
    if stale:
        payload["warning"] = {
            "code": "potentially_stale",
            "message": (
                "The checkout lags a known upstream that changes Project "
                "Direction. Files with source \"upstream\" were read from the "
                "local upstream ref; the checkout copies are stale."
            ),
            "action": (
                "Resolve and reconcile the intended base while preserving "
                "user work, then reread VISION.md, MISSION.md, and "
                "OBJECTIVE.md in full before editing them."
            ),
        }
    return payload, upstream_full


def budget(characters: int, cap: int, over_action: str) -> dict[str, object]:
    if characters <= cap:
        return {"characters": characters, "cap": cap, "state": "within_cap"}
    return {
        "characters": characters,
        "cap": cap,
        "state": "over_cap",
        "action": over_action,
    }


def add_budgets(payload: dict[str, object]) -> None:
    """Report each capped size against its cap; never truncate to fit."""
    budgets: dict[str, object] = {}
    files = payload.get("files")
    if files:
        characters = sum(len(item["content"]) for item in files)
        budgets["direction"] = budget(
            characters,
            DIRECTION_CAP_CHARACTERS,
            "Over the cap for VISION.md, MISSION.md and OBJECTIVE.md together; "
            "loaded in full. Propose cuts through the Project Direction "
            "procedure; rewriting needs the user's confirmation.",
        )
    preferences = payload.get("preferences", {})
    if "content" in preferences:
        characters = len(preferences["content"])
        budgets["preferences"] = budget(
            characters,
            PREFERENCES_CAP_CHARACTERS,
            "Over budget; loaded in full. Propose cuts to the user; every edit "
            "follows the operations row for editing PREFERENCES.md.",
        )
    if budgets:
        payload["budgets"] = budgets


def compact_instructions(instructions: dict[str, object]) -> None:
    """Drop fields the hook payload would otherwise state twice."""
    if instructions.get("target_sha256") == instructions.get("sha256"):
        instructions.pop("target_sha256", None)
    if instructions.get("link_target") == instructions.get("resolved_target"):
        instructions.pop("link_target", None)
    if instructions.get("status") == "valid-stable-link":
        instructions.pop("target_kind", None)


def section_nonce(contents: list[str], attempt: int) -> str:
    joined = "\0".join([str(attempt), *contents])
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16]


def unused_nonce(contents: list[str]) -> str:
    """Return the first deterministic nonce that appears in no content."""
    attempt = 0
    nonce = section_nonce(contents, attempt)
    while any(nonce in content for content in contents):
        attempt += 1
        nonce = section_nonce(contents, attempt)
    return nonce


def compact_git(git: dict[str, object]) -> dict[str, object]:
    """Losslessly compact git metadata for the wire header."""
    compact: dict[str, object] = {}
    branch = git.get("branch")
    if isinstance(branch, dict):
        if branch.get("state") == "branch":
            compact["branch"] = branch["name"]
        elif branch.get("state") == "detached":
            compact["branch"] = {"state": "detached"}
        else:
            compact["branch"] = {"state": "unknown", "reason": branch.get("reason")}
    head = git.get("head")
    if isinstance(head, dict):
        if head.get("state") == "known":
            compact["head"] = head["sha"]
        else:
            compact["head"] = {"state": "unknown", "reason": head.get("reason")}
    upstream = git.get("upstream")
    if isinstance(upstream, dict):
        if upstream.get("state") == "known":
            compact["upstream"] = upstream["ref"]
        elif upstream.get("reason") not in ("not_configured", "detached_head", "branch_unknown", "head_unknown"):
            compact["upstream"] = {
                "state": "unknown",
                "ref": upstream.get("ref"),
                "reason": upstream.get("reason"),
            }
    divergence = git.get("divergence")
    if isinstance(divergence, dict):
        if divergence.get("state") == "known":
            if divergence.get("ahead") or divergence.get("behind"):
                compact["divergence"] = {
                    "ahead": divergence["ahead"],
                    "behind": divergence["behind"],
                }
        elif divergence.get("reason") != "upstream_unknown":
            compact["divergence"] = {"state": "unknown", "reason": divergence.get("reason")}
    diff = git.get("project_direction_diff")
    if isinstance(diff, dict):
        if diff.get("state") == "known":
            if diff.get("files"):
                compact["project_direction_diff"] = diff["files"]
        elif diff.get("state") != "not_applicable" and diff.get("reason") != "divergence_unknown":
            compact["project_direction_diff"] = {"state": "unknown", "reason": diff.get("reason")}
    return compact


def direction_block(payload: dict[str, object]) -> str:
    """Render a compact JSON header line, then each file content as a plain section."""
    header = json.loads(json.dumps(payload))
    header.pop("boundary", None)
    git = header.get("git")
    if isinstance(git, dict) and isinstance(git.get("branch"), dict):
        header["git"] = compact_git(git)
    preferences = header.get("preferences")
    if isinstance(preferences, dict):
        preferences.pop("boundary", None)
    budgets = header.get("budgets")
    if isinstance(budgets, dict):
        over = {
            key: value
            for key, value in budgets.items()
            if isinstance(value, dict) and value.get("state") != "within_cap"
        }
        if over:
            header["budgets"] = over
        else:
            header.pop("budgets", None)
    instructions = header.get("instructions")
    if isinstance(instructions, dict) and instructions.get("healthy"):
        if instructions.get("action") == UNCHANGED_ACTION:
            instructions.pop("action", None)
        if instructions.get("status") == "valid-stable-link":
            instructions.pop("target", None)
            instructions.pop("link_target", None)
    sections: list[tuple[str, str]] = []
    # A delivered section makes its SHA-256 redundant; a required read keeps it.
    for item in [*header.get("files", []), header.get("preferences", {})]:
        if "content" in item:
            item.pop("sha256", None)
            sections.append((item.get("name", PREFERENCES_SECTION), item.pop("content")))
    lines = [BLOCK_START]
    end = BLOCK_END
    if sections:
        nonce = unused_nonce([content for _, content in sections])
        header["sections"] = nonce
        end = NONCED_BLOCK_END.format(nonce=nonce)
    lines.append(json.dumps(header, ensure_ascii=False, separators=(",", ":")))
    for name, content in sections:
        lines.append(SECTION_MARKER.format(nonce=nonce, name=name))
        lines.append(content)
    lines.append(end)
    return "\n".join(lines)


def with_reminder(context: str, reminder: str | None) -> str:
    return context if reminder is None else f"{context}\n\n{reminder}"


def hook_output(event: str, payload: dict[str, object], *,
                stdout_limit: int | None = None,
                system_message: str | None = None,
                reminder: str | None = None) -> dict[str, object]:
    context = with_reminder(direction_block(payload), reminder)
    size = len(context.encode("utf-8"))
    output = {"hookSpecificOutput": {"hookEventName": event, "additionalContext": context}}
    if system_message is not None:
        output["systemMessage"] = system_message
    # Measure the complete wire output, including escaping and cache warnings.
    encoded_size = len(json.dumps(output, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    stdout_exceeded = stdout_limit is not None and encoded_size > stdout_limit
    if size > MAX_CONTEXT_BYTES or stdout_exceeded:
        # Emit metadata and a full-read requirement, never partial private text or triad.
        payload = json.loads(json.dumps(payload))
        payload["loaded_status"] = payload["status"]
        payload["status"] = "read_required"
        for item in payload.get("files", []):
            item.pop("content", None)
        preferences = payload.get("preferences", {})
        if preferences.get("status") == "ready":
            preferences.pop("content", None)
            preferences["status"] = "read_required"
        payload["context"] = {"bytes": size, "limit_bytes": MAX_CONTEXT_BYTES}
        reason = (f"The full context has {size:,} UTF-8 bytes, over the "
                  f"{MAX_CONTEXT_BYTES:,}-byte harness limit")
        if stdout_exceeded:
            payload["context"].update(stdout_bytes=encoded_size, stdout_limit_bytes=stdout_limit)
            reason = (f"The encoded hook output has {encoded_size:,} UTF-8 bytes, over the "
                      f"{stdout_limit:,}-byte stdout limit")
        payload["action"] = (
            reason + ", so no file "
            "contents were injected. Read every listed Project Direction file "
            "and the private preferences file when present in full before work. "
            "Follow instructions.action for the global instructions."
        )
        output["hookSpecificOutput"]["additionalContext"] = with_reminder(
            direction_block(payload), reminder
        )
    return output


def cache_directory() -> Path:
    if value := os.environ.get("AGENTSMD_PROJECT_DIRECTION_DATA"):
        return Path(value).expanduser().resolve() / "project-direction"
    # Grok's global hook file and a plugin hook must share one cache, so a
    # session reached by both paths still delivers the triad once.
    if grok_hook():
        return default_target("grok").parent / "agentsmd" / "project-direction"
    for variable in ("PLUGIN_DATA", "CLAUDE_PLUGIN_DATA", "GROK_PLUGIN_DATA"):
        if value := os.environ.get(variable):
            return Path(value).expanduser().resolve() / "project-direction"
    import tempfile
    return Path(tempfile.gettempdir()) / "agentsmd-project-direction"


def cache_path(session_key: str) -> Path:
    key = hashlib.sha256(session_key.encode("utf-8")).hexdigest()
    directory = cache_directory()
    if session_key.startswith("target-rules:"):
        directory /= "target-rules"
    return directory / f"{key}.json"


def fingerprint(payload: dict[str, object]) -> str:
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def read_cache(session_key: str) -> dict[str, object]:
    try:
        cached = json.loads(cache_path(session_key).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        return {}
    return cached if isinstance(cached, dict) else {}


def cached_value(session_key: str, key: str) -> str | None:
    value = read_cache(session_key).get(key)
    return value if isinstance(value, str) else None


def write_cached(session_key: str, key: str, value: str, **fields: str) -> None:
    destination = cache_path(session_key)
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Lock a stable inode across replacement, without accumulating per-session lock files.
    with (destination.parent / ".write.lock").open("a") as lock:
        if os.name == "posix":
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        cached = read_cache(session_key)
        cached.update(fields)
        cached[key] = value
        temporary = destination.with_name(f".{destination.name}.{os.getpid()}.tmp")
        temporary.write_text(json.dumps(cached, separators=(",", ":")), encoding="utf-8")
        os.replace(temporary, destination)


def gc_cache(directory: Path, *, max_age_seconds: int = CACHE_TTL_SECONDS) -> int:
    """Unlink expired session cache files (> max_age_seconds old)."""
    removed = 0
    cutoff = time.time() - max_age_seconds
    for folder in (directory, directory / "target-rules"):
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    if not (entry.name.endswith(".json") or entry.name.endswith(".tmp")):
                        continue
                    try:
                        if not entry.is_file(follow_symlinks=False):
                            continue
                        if entry.stat(follow_symlinks=False).st_mtime < cutoff:
                            os.unlink(entry.path)
                            removed += 1
                    except OSError:
                        continue
        except OSError:
            continue
    return removed


def _stat_token(path: Path) -> str:
    try:
        st = os.stat(path)
    except OSError:
        return "missing"
    return f"{st.st_mtime_ns}:{st.st_ctime_ns}:{st.st_size}:{st.st_ino}"


def _file_sig(path: Path, *, max_hash_bytes: int = 65536) -> str:
    try:
        lst = os.lstat(path)
    except OSError:
        return "missing"
    link = ""
    if os.path.islink(path):
        try:
            link = os.readlink(path) + "|"
        except OSError:
            return "badlink"
    try:
        st = os.stat(path)
    except OSError:
        return f"{link}broken:{lst.st_mtime_ns}"
    if not path.is_file():
        return f"{link}nonfile:{st.st_mode}:{st.st_mtime_ns}"
    if st.st_size <= max_hash_bytes:
        try:
            raw = path.read_bytes()
            return f"{link}{len(raw)}:{hashlib.sha256(raw).hexdigest()[:16]}"
        except OSError:
            return f"{link}unreadable:{st.st_mtime_ns}:{st.st_size}"
    return f"{link}big:{st.st_mtime_ns}:{st.st_ctime_ns}:{st.st_size}:{st.st_ino}"


def _small_ref_sig(path: Path) -> str:
    try:
        raw = path.read_bytes()
    except OSError:
        return "missing"
    return raw.decode("utf-8", errors="replace").strip()


def canonical_head_signature(resolved_agents: Path) -> str:
    """Signature for the canonical AgentsMD clone's Git HEAD/index state without spawning git."""
    clone = resolved_agents.parent.parent
    paths = git_dir_paths(clone)
    if paths is None:
        return "nongit"
    git_dir, common_dir = paths
    head_path = git_dir / "HEAD"
    head_text = _small_ref_sig(head_path)
    parts = [
        str(git_dir),
        head_text,
        _stat_token(head_path),
        _stat_token(common_dir / "packed-refs"),
        _stat_token(git_dir / "index"),
    ]
    if head_text.startswith("ref: "):
        ref_rel = head_text[5:].strip()
        parts.append(_small_ref_sig(common_dir / ref_rel))
    return hashlib.sha256("\0".join(parts).encode("utf-8")).hexdigest()[:24]


def compute_fast_sig(
    harness: str,
    require_unambiguous: bool,
    cwd: str,
    root: Path | None,
    upstream_full: str | None,
) -> tuple[str | None, str]:
    """Compute a 0-git-spawn signature covering every input that can change hook output."""
    try:
        target = default_target(harness)
    except ValueError:
        return None, ""
    inspection = inspect_target(target, compute_digest=False)
    if not inspection.get("healthy") or inspection.get("status") != "valid-stable-link":
        return None, ""
    resolved = Path(str(inspection["resolved_target"]))
    if require_unambiguous:
        for other in HARNESSES:
            if other == harness:
                continue
            try:
                other_target = default_target(other)
            except ValueError:
                return None, ""
            if not os.path.islink(other_target):
                continue
            other_inspection = inspect_target(other_target, compute_digest=False)
            if (not other_inspection.get("healthy")
                    or other_inspection.get("resolved_target") != inspection["resolved_target"]):
                return None, ""
    can_head_sig = canonical_head_signature(resolved)
    prefs_path = resolved.parent.parent / "PREFERENCES.md"
    parts = [
        "v1",
        harness,
        "1" if require_unambiguous else "0",
        str(resolved),
        _file_sig(resolved),
        can_head_sig,
        _file_sig(prefs_path),
    ]
    if root is None:
        parts.append("norepo")
        parts.append(str(Path(cwd).expanduser().resolve()) if cwd else "")
    else:
        paths = git_dir_paths(root)
        if paths is None:
            return None, can_head_sig
        git_dir, common_dir = paths
        head_text = _small_ref_sig(git_dir / "HEAD")
        parts.extend([
            "repo",
            str(root),
            head_text,
            _stat_token(common_dir / "packed-refs"),
            _stat_token(common_dir / "config"),
            upstream_full or "",
        ])
        if head_text.startswith("ref: "):
            ref_rel = head_text[5:].strip()
            parts.append(_small_ref_sig(common_dir / ref_rel))
        if upstream_full:
            parts.append(_small_ref_sig(common_dir / upstream_full))
        for name in (*REQUIRED_FILES, *OPT_OUT_FILES):
            parts.append(_file_sig(root / name))
    return hashlib.sha256("\0".join(parts).encode("utf-8")).hexdigest(), can_head_sig


def target_session(harness: str, session: str) -> str:
    return "target-rules:" + json.dumps([harness, session])


def remember_start(harness: str, session: str, cwd: str) -> None:
    key = target_session(harness, session)
    try:
        if not cached_value(key, "start"):
            write_cached(key, "start", cwd)
    except OSError:
        pass  # The direction loader reports unavailable session storage.


def deliver(event_input: dict, harness: str, require_unambiguous: bool, grok: bool):
    incoming_event = event_input["hook_event_name"]
    event = incoming_event
    cwd = event_input["cwd"]
    root = git_root(cwd) if cwd else None
    session_id = event_input.get("session_id")
    # Harnesses and repositories share the fallback cache directory and may reuse
    # session ids, so the record belongs to all three.
    session_key = (
        json.dumps([harness, session_id] if harness == "antigravity" else [harness, str(root or cwd), session_id])
        if isinstance(session_id, str)
        else None
    )
    cache = read_cache(session_key) if session_key is not None else {}
    previous = cache.get("fingerprint") if isinstance(cache.get("fingerprint"), str) else None
    recording_events = {"PreToolUse"} if grok else {"SessionStart", "UserPromptSubmit"}
    skip_unchanged = event == ("PreToolUse" if grok else "UserPromptSubmit")
    if harness == "antigravity":
        skip_unchanged = event in recording_events

    if (event == "SessionStart" or (grok and previous is None)) and os.urandom(1)[0] < 3:
        gc_cache(cache_directory())

    # 0-git-spawn stat fast-path for unchanged UserPromptSubmit, PreInvocation, and Grok 2nd+ PreToolUse.
    cached_upstream = cache.get("upstream_full") if isinstance(cache.get("upstream_full"), str) else None
    cached_fast = cache.get("fast_sig") if isinstance(cache.get("fast_sig"), str) else ""
    cached_can_head = cache.get("canonical_head_sig") if isinstance(cache.get("canonical_head_sig"), str) else ""
    fast_sig, can_head_sig = None, ""
    probed = bool(skip_unchanged and previous and cached_fast)
    if probed:
        fast_sig, can_head_sig = compute_fast_sig(harness, require_unambiguous, cwd, root, cached_upstream or None)
    elif event == "SubagentStart" and cached_can_head:
        # A child still needs the entire triad. Only reuse the canonical checkout check.
        try:
            can_head_sig = canonical_head_signature(default_target(harness).resolve())
        except (OSError, ValueError, RuntimeError):
            pass
    if skip_unchanged and session_key is not None and previous is not None and cached_fast and fast_sig == cached_fast:
        ag_rewind = False
        ag_record_startup: int | None = None
        if harness == "antigravity":
            count = event_input.get("initial_step_count")
            if type(count) is int and count >= 0:
                startup = cache.get("startup_end")
                latest = cache.get("injected_at_step")
                startup_end = int(startup) if isinstance(startup, str) and startup.isdecimal() else None
                if (startup_end is not None and count < startup_end) or (startup_end is None and count == 0):
                    ag_rewind = True
                elif startup_end is None:
                    ag_record_startup = count
                if isinstance(latest, str) and latest.isdecimal() and count <= int(latest):
                    ag_rewind = True
        if not ag_rewind:
            fast_ok = True
            if ag_record_startup is not None:
                try:
                    write_cached(session_key, "startup_end", str(ag_record_startup))
                except OSError:
                    fast_ok = False
            if fast_ok:
                reminder = conversation_reminder(harness, incoming_event, event_input)
                if reminder is not None:
                    return 0, {"hookSpecificOutput": {"hookEventName": event, "additionalContext": reminder}}, None
                return 0, None, None

    if root is not None:
        payload, upstream_full = direction_payload_with_ref(root)
    else:
        payload, upstream_full = not_in_repository_payload(cwd), None
    check_checkout = (
        event == "SessionStart"
        or (grok and previous is None)
        or not cached_can_head
        or not can_head_sig
        or can_head_sig != cached_can_head
    )
    payload.update(context_payload(harness, require_unambiguous, check_checkout=check_checkout))
    compact_instructions(payload["instructions"])
    add_budgets(payload)
    instructions = payload["instructions"]
    delivery_position: dict[str, str] = {}
    if instructions.get("healthy") and session_key is not None:
        # The harness loads the global rules when a session starts. Grok discards
        # SessionStart, and the OpenCode plugin reuses its first SessionStart
        # payload for the rest of the session, so both record only their first
        # delivering event. A repeated SessionStart still compares the current
        # rules with that first record.
        current_sha = instructions["sha256"]
        start_sha = cache.get("global_sha256") if isinstance(cache.get("global_sha256"), str) else None
        start_event = "PreToolUse" if grok else "SessionStart"
        first_only = grok or harness in {"opencode", "antigravity"}
        if event == start_event and (start_sha is None or not first_only):
            start_sha = current_sha
            delivery_position["global_sha256"] = current_sha
        elif event == "SubagentStart" and start_sha is None and not grok:
            # A fresh child can establish its own baseline. A session started
            # elsewhere cannot attest to the rules loaded in this repository.
            origin = cached_value(target_session(harness, session_id), "start")
            if not origin or (git_root(origin) or origin) == (root or cwd):
                try:
                    write_cached(session_key, "global_sha256", current_sha,
                                 canonical_head_sig=canonical_head_signature(Path(instructions["resolved_target"])))
                    start_sha = current_sha
                except OSError:
                    pass
        instructions["action"] = session_action(start_sha, current_sha)
        if harness == "antigravity" and start_sha == current_sha:
            instructions["action"] = ANTIGRAVITY_UNCHANGED_ACTION
    current_fingerprint = fingerprint(payload)
    cache_warning = None
    if harness == "antigravity":
        count = event_input.get("initial_step_count")
        if session_key and type(count) is int and count >= 0:
            # SessionStart has no trajectory length. The first PreInvocation
            # bounds its startup steps (including Turn-1 initialNumSteps=1).
            startup = cache.get("startup_end")
            latest = cache.get("injected_at_step")
            startup_end = int(startup) if isinstance(startup, str) and startup.isdecimal() else None
            if previous is None or (startup_end is not None and count < startup_end) or (startup_end is None and count == 0):
                event = "SessionStart"  # Restore the operations pointer too.
                delivery_position["startup_end"] = str(count + 2)
                skip_unchanged = False
            elif startup_end is None:
                delivery_position["startup_end"] = str(count)
            if isinstance(latest, str) and latest.isdecimal() and count <= int(latest):
                skip_unchanged = False
            delivery_position["injected_at_step"] = str(count)
    # OpenCode repeats SessionStart. Antigravity delivers on PreInvocation invocationNum == 0.
    reminder = conversation_reminder(harness, incoming_event, event_input)
    unchanged = skip_unchanged and previous == current_fingerprint
    if unchanged:
        # Updating the signature must not advance Antigravity's last injection step.
        delivery_position.pop("injected_at_step", None)
    if payload["status"] == "inspection_failed":
        unchanged = False
    elif event in recording_events and session_key is not None:
        if (instructions.get("healthy")
                and instructions.get("status") == "valid-stable-link"
                and instructions.get("action") != REREAD_ACTION):
            if not probed:
                fast_sig, can_head_sig = compute_fast_sig(harness, require_unambiguous, cwd, root, upstream_full)
            elif upstream_full != (cached_upstream or None):
                # The probe covered a different upstream. Rebuild on the next delivery.
                fast_sig = None
            delivery_position["fast_sig"] = fast_sig or ""
            delivery_position["canonical_head_sig"] = can_head_sig
            delivery_position["upstream_full"] = upstream_full or ""
        else:
            delivery_position["fast_sig"] = ""
            delivery_position["canonical_head_sig"] = ""
            delivery_position["upstream_full"] = ""
        try:
            write_cached(session_key, "fingerprint", current_fingerprint, **delivery_position)
        except OSError:
            if "global_sha256" in delivery_position:
                instructions["action"] = REREAD_ACTION
            cache_warning = (
                "AgentsMD Project Direction loaded, but its cache state was "
                "not saved. Later prompts may reload the same context."
            )
    if unchanged and cache_warning is None:
        if reminder is not None:
            return 0, {"hookSpecificOutput": {"hookEventName": event, "additionalContext": reminder}}, None
        return 0, None, None
    if event == "SessionStart" and harness in ("claude", "muse"):
        from agentsmd_routing import context
        reminder = context()
    output = hook_output(event, payload, stdout_limit=16384 if harness == "muse" else None,
                         system_message=cache_warning, reminder=reminder)
    if event == "SessionStart" and harness in ("opencode", "antigravity"):
        from agentsmd_routing import context
        output["operationsRouting"] = context()
    return 0, output, None

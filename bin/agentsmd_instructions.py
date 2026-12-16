"""Shared native instruction paths, source identity and private setup."""
from __future__ import annotations
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
from typing import Any, Iterator

def absolute(path: str | Path) -> Path:
    # Keep ".." until filesystem resolution has followed intermediate symlinks.
    return Path(path).expanduser().absolute()


HARNESSES = ("codex", "grok", "opencode", "claude", "muse", "antigravity")


def default_target(harness: str = "codex") -> Path:
    if harness == "codex":
        return absolute(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "AGENTS.md"
    if harness == "grok":
        return absolute(os.environ.get("GROK_HOME") or Path.home() / ".grok") / "AGENTS.md"
    if harness == "claude":
        return absolute(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "CLAUDE.md"
    if harness == "opencode":
        custom = os.environ.get("OPENCODE_CONFIG_DIR")
        xdg = os.environ.get("XDG_CONFIG_HOME")
        if xdg and not Path(xdg).is_absolute():
            raise ValueError("XDG_CONFIG_HOME must be absolute")
        return (absolute(custom) if custom else
                (Path(xdg) if xdg else Path.home() / ".config") / "opencode") / "AGENTS.md"
    if harness == "antigravity":
        return absolute(os.environ.get("GEMINI_HOME") or Path.home() / ".gemini") / "AGENTS.md"
    if harness == "muse":
        xdg = os.environ.get("XDG_CONFIG_HOME")
        if xdg and not Path(xdg).is_absolute():
            raise ValueError("XDG_CONFIG_HOME must be absolute")
        return (Path(xdg) if xdg else Path.home() / ".config") / "muse/AGENTS.md"
    raise ValueError("unsupported harness")


def is_cache_path(path: Path) -> bool:
    parts = path.parts
    # Antigravity replaces installed plugin contents on update.
    for profile in (Path.home() / ".gemini", default_target("antigravity").parent):
        cache = profile / "config/plugins"
        if path.is_relative_to(cache) or path.is_relative_to(cache.resolve()):
            return True
    return any(
        parts[index : index + 2] == ("plugins", "cache")
        for index in range(len(parts) - 1)
    )


def target_location(target: Path) -> Path:
    return target.parent.resolve(strict=False) / target.name


def target_is_in_cache(target: Path) -> bool:
    return is_cache_path(target) or is_cache_path(target_location(target))


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inspect_target(target: Path, source: Path | None = None, *,
                   compute_digest: bool = True) -> dict[str, Any]:
    report: dict[str, Any] = {
        "target": str(target),
        "healthy": False,
        "status": "missing",
    }
    if target_is_in_cache(target):
        report["status"] = "cache-bound-target"
        return report
    if not os.path.lexists(target):
        return report
    if not target.is_symlink():
        report["status"] = "non-symlink"
        report["target_kind"] = "directory" if target.is_dir() else "file"
        return report

    link_target = os.readlink(target)
    linked = Path(link_target)
    linked_path = target.parent / linked
    resolved = linked_path.resolve(strict=False)
    report.update(
        {
            "link_target": link_target,
            "resolved_target": str(resolved),
            "target_kind": "symlink",
        }
    )
    if is_cache_path(linked_path) or is_cache_path(resolved):
        report["status"] = "cache-bound-link"
        return report
    if not resolved.is_file():
        report["status"] = "broken-link"
        return report
    if resolved.name != "AGENTS.md":
        report["status"] = "invalid-link-target"
        return report

    if resolved.parent.name != "global":
        report["status"] = "stale-source-layout"
        return report

    if compute_digest:
        target_digest = digest(resolved)
        report.update(
            {
                "healthy": True,
                "sha256": target_digest,
                "status": "valid-stable-link",
                "target_sha256": target_digest,
            }
        )
    else:
        report.update({"healthy": True, "status": "valid-stable-link"})
    if source is not None:
        report["source"] = str(source)
        if compute_digest:
            report["source_sha256"] = digest(source)
        if resolved != source.resolve():
            report.update(status="divergent-link", healthy=False)
    return report


def git_dir_paths(root: Path) -> tuple[Path, Path] | None:
    """Resolve (git_dir, common_dir) from .git without spawning git."""
    dot_git = root / ".git"
    try:
        if dot_git.is_dir():
            git_dir = dot_git.resolve()
        elif dot_git.is_file():
            line = dot_git.read_text(encoding="utf-8", errors="replace").splitlines()
            if not line or not line[0].startswith("gitdir:"):
                return None
            raw = line[0].split(":", 1)[1].strip()
            git_dir = (root / raw).resolve() if not Path(raw).is_absolute() else Path(raw).resolve()
        else:
            return None
        if not (git_dir / "HEAD").is_file():
            return None
        common_file = git_dir / "commondir"
        if common_file.is_file():
            common_raw = common_file.read_text(encoding="utf-8", errors="replace").strip()
            common_dir = (git_dir / common_raw).resolve() if not Path(common_raw).is_absolute() else Path(common_raw).resolve()
        else:
            common_dir = git_dir
        return git_dir, common_dir
    except OSError:
        return None


@contextmanager
def _checkout_lock(root: Path) -> Iterator[None]:
    """Serialize mutating canonical-checkout restores across concurrent hooks."""
    paths = git_dir_paths(root)
    lock_dir = paths[0] if paths is not None else (root / ".git")
    if os.name == "nt" or not lock_dir.is_dir():
        yield
        return
    try:
        import fcntl
        fd = os.open(lock_dir, os.O_RDONLY)
    except (ImportError, OSError):
        yield
        return
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
        except OSError:
            pass
        yield
    finally:
        os.close(fd)


def _git(root: Path, *arguments: str):
    import subprocess
    try:
        return subprocess.run(["git", "-C", str(root), *arguments],
                              capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None


def guard_checkout(report: dict[str, Any]) -> dict[str, Any]:
    """Restore a clean merged branch, otherwise flag an off-release source clone.

    A thread can check out another commit in the live clone; the link still
    resolves, so only the clone's Git state shows the damage.
    """
    if not report.get("healthy"):
        return report
    root = Path(str(report["resolved_target"])).parent.parent
    if not (root / ".git").exists():
        return report
    import shlex
    quoted = shlex.quote(str(root))
    git = f"git -C {quoted}"
    branch = _git(root, "symbolic-ref", "-q", "HEAD")
    deleted = _git(root, "ls-files", "--deleted")
    if (branch is None or branch.returncode > 1 or
            deleted is None or deleted.returncode != 0):
        # A Git clone whose state cannot be read is not proven safe.
        report.update(
            healthy=False, status="source-checkout-unverified",
            action=(
                f"Git could not read the canonical AgentsMD clone {root}. Run "
                f"`{git} status` and fix what it reports, then rerun inspect. "
                + REREAD_ACTION))
        return report
    # --short may produce heads/<name> when a tag shares the branch name;
    # stripping the known namespace preserves a usable git switch argument.
    branch_name = branch.stdout.strip().removeprefix("refs/heads/")
    if branch_name != "main":
        tag = _git(root, "tag", "--points-at", "HEAD")
        if tag is None or tag.returncode != 0 or not tag.stdout.strip():
            previous_branch = branch_name
            # Detached release installs and unreadable tag state stay untouched.
            if previous_branch and tag is not None and tag.returncode == 0:
                with _checkout_lock(root):
                    # Another concurrent hook may have restored main while we waited.
                    recheck = _git(root, "symbolic-ref", "-q", "HEAD")
                    if (recheck is not None and recheck.returncode == 0
                            and recheck.stdout.strip() == "refs/heads/main"):
                        refreshed = inspect_target(
                            Path(report["target"]),
                            Path(report["source"]) if "source" in report else None)
                        missing = _git(root, "ls-files", "--deleted")
                        if (refreshed.get("healthy") and missing is not None
                                and missing.returncode == 0 and not missing.stdout):
                            report.update(refreshed)
                            return report
                    clean = _git(root, "status", "--porcelain", "--untracked-files=all",
                                 "--ignore-submodules=none")
                    main = _git(root, "rev-parse", "--verify", "refs/heads/main")
                    upstream = _git(root, "rev-parse", "--verify", "refs/remotes/origin/main")
                    if (clean is not None and clean.returncode == 0 and not clean.stdout and
                            main is not None and main.returncode == 0 and
                            upstream is not None and upstream.returncode == 0):
                        contained = _git(root, "merge-base", "--is-ancestor", "HEAD", upstream.stdout.strip())
                        forward = _git(root, "merge-base", "--is-ancestor", main.stdout.strip(), upstream.stdout.strip())
                        if (contained is not None and contained.returncode == 0 and
                                forward is not None and forward.returncode == 0):
                            restored = False
                            try:
                                switched = _git(root, "switch", "main")
                                if switched is not None and switched.returncode == 0:
                                    merged = _git(root, "merge", "--ff-only", "refs/remotes/origin/main")
                                    if merged is not None and merged.returncode == 0:
                                        # Switching can change the contract bytes and hashes.
                                        refreshed = inspect_target(
                                            Path(report["target"]),
                                            Path(report["source"]) if "source" in report else None)
                                        current = _git(root, "symbolic-ref", "-q", "HEAD")
                                        head = _git(root, "rev-parse", "HEAD")
                                        missing = _git(root, "ls-files", "--deleted")
                                        if (refreshed.get("healthy") and current is not None and
                                                current.returncode == 0 and current.stdout.strip() == "refs/heads/main" and
                                                head is not None and head.returncode == 0 and
                                                head.stdout.strip() == upstream.stdout.strip() and
                                                missing is not None and missing.returncode == 0 and not missing.stdout):
                                            report.update(refreshed, status="source-checkout-restored",
                                                          restored_from=previous_branch,
                                                          restored_from_sha256=report["sha256"])
                                            restored = True
                                            return report
                            except (OSError, ValueError, RuntimeError):
                                # A failed re-inspection must also undo the switch.
                                pass
                            finally:
                                if not restored:
                                    # A timeout may follow a successful Git mutation. Switch
                                    # back before restoring main's ref. The original tree was
                                    # clean, so discard only changes from our failed merge.
                                    # Compare-and-swap protects refs; never delete a branch.
                                    returned = _git(root, "switch", "--discard-changes", previous_branch)
                                    if returned is not None and returned.returncode == 0:
                                        _git(root, "update-ref", "refs/heads/main",
                                             main.stdout.strip(), upstream.stdout.strip())
            head = _git(root, "rev-parse", "--short", "HEAD")
            report.update(
                healthy=False, status="source-checkout-off-release",
                checkout_head=(branch_name or
                               (head.stdout.strip() if head else "unknown")),
                action=(
                    f"The canonical AgentsMD clone {root} is not on main or a release "
                    "tag, so every harness reads another revision. Do not work in it. "
                    f"Restore it with `{git} switch main` (a clone that tracks main) or "
                    f"`{git} checkout \"$({git} describe --tags --abbrev=0 origin/main)\"` "
                    "(a release-tag install), then rerun inspect. " + REREAD_ACTION))
            return report
    if deleted.stdout.strip():
        report.update(
            healthy=False, status="source-checkout-files-missing",
            missing_files=deleted.stdout.strip("\n").split("\n")[:20],
            action=(
                f"Tracked files are missing from the canonical AgentsMD clone {root}. "
                f"Restore them with `{git} ls-files -z --deleted | xargs -0 {git} "
                "restore --`, then rerun inspect. " + REREAD_ACTION))
    return report


def validate_source(source: Path) -> tuple[Path | None, dict[str, Any] | None]:
    if is_cache_path(source):
        return None, {
            "error": "cache-bound-source",
            "source": str(source),
        }
    try:
        resolved = source.resolve(strict=True)
    except FileNotFoundError:
        return None, {"error": "missing-source", "source": str(source)}
    if is_cache_path(resolved):
        return None, {
            "error": "cache-bound-source",
            "source": str(source),
            "resolved_source": str(resolved),
        }
    if not resolved.is_file():
        return None, {"error": "invalid-source", "source": str(source)}
    if resolved.name != "AGENTS.md":
        return None, {
            "error": "invalid-source-name",
            "source": str(source),
            "resolved_source": str(resolved),
        }
    if resolved.parent.name != "global":
        return None, {
            "error": "invalid-source-layout",
            "source": str(source),
            "resolved_source": str(resolved),
        }
    return resolved, None


def initialize_preferences(source: Path) -> dict[str, Any]:
    source = source.resolve()
    destination = source.parent.parent / "PREFERENCES.md"
    if os.path.lexists(destination):
        return {"path": str(destination), "action": "preserved"}
    example = source.parent.parent / "PREFERENCES.example.md"
    if not example.is_file():
        return {"path": str(destination), "action": "absent", "reason": "example-missing"}
    raw = example.read_bytes()
    try:
        descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return {"path": str(destination), "action": "preserved"}
    with os.fdopen(descriptor, "wb") as output:
        output.write(raw)
    return {"path": str(destination), "action": "created"}


UNCHANGED_ACTION = (
    "The canonical global/AGENTS.md is unchanged since this session started "
    "(same SHA-256). Nothing is needed."
)
CHANGED_ACTION = (
    "The global rules changed since this session started. Read the current "
    "canonical global/AGENTS.md in full before acting."
)
REREAD_ACTION = (
    "The global rules in context are unverified. Read the current canonical "
    "global/AGENTS.md in full before acting and report this status."
)


def session_action(start_sha256: str | None, current_sha256: str) -> str:
    """Compare the file with its SHA-256 recorded when the session started."""
    if start_sha256 is None:
        return REREAD_ACTION
    return UNCHANGED_ACTION if start_sha256 == current_sha256 else CHANGED_ACTION


def context_payload(harness: str = "codex", require_unambiguous: bool = False, *,
                    check_checkout: bool = True) -> dict[str, Any]:
    """Resolve only the selected native global link, never cwd or plugin cache."""
    boundary = (
        "Preferences supply personal defaults. Explicit task instructions, required "
        "project constraints, proof and authority boundaries take precedence. "
        "Machine roles do not authorize deployment. Do not publish private contents."
    )
    try:
        target = default_target(harness)
        inspection = inspect_target(target)
        if not inspection["healthy"]:
            inspection["action"] = REREAD_ACTION
            return {"instructions": inspection, "preferences": {
                "status": "source-unavailable", "boundary": boundary,
                "action": "Inspect the native global link; suspend previously loaded preferences until resolved. Do not substitute project-local preferences or the example."}}
        if require_unambiguous:
            # Legacy hooks select Codex only when other configured harnesses cannot
            # imply a different source. Never infer harness identity from inherited env.
            for other in HARNESSES:
                if other == harness:
                    continue
                other_target = default_target(other)
                # A regular file never claimed to be an AgentsMD link.
                if not os.path.islink(other_target):
                    continue
                other_inspection = inspect_target(other_target, compute_digest=False)
                if (not other_inspection["healthy"] or
                        other_inspection["resolved_target"] != inspection["resolved_target"]):
                    return {"instructions": {
                        "status": "source-ambiguous", "healthy": False,
                        "action": "Set AGENTSMD_HOST or pass --harness for this process; configured native sources differ or cannot be verified. " + REREAD_ACTION},
                        "preferences": {"status": "source-unavailable", "boundary": boundary,
                                        "action": "Suspend previously loaded preferences until the harness source is selected."}}
        if check_checkout:
            guard_checkout(inspection)
        if not inspection["healthy"]:
            return {"instructions": inspection, "preferences": {
                "status": "source-unavailable", "boundary": boundary,
                "action": "Restore the canonical clone first; suspend previously loaded preferences until resolved."}}
        source = Path(inspection["resolved_target"])
        # Without a session record nothing proves which revision is in context;
        # the hook replaces this with session_action.
        inspection["action"] = REREAD_ACTION
        path = source.parent.parent / "PREFERENCES.md"
        preferences: dict[str, Any] = {"path": str(path), "boundary": boundary}
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            if os.path.lexists(path):
                preferences.update(status="unreadable", detail="broken preference link")
            else:
                preferences.update(status="absent", action="Shared defaults apply; discard previously loaded preferences.")
        except OSError:
            preferences.update(status="unreadable", detail="read failed")
        else:
            preferences["sha256"] = hashlib.sha256(raw).hexdigest()
            # A diagnostic with a full-read fallback is safer than harness truncation.
            if len(raw) > 8192:
                preferences.update(status="oversized", bytes=len(raw), limit_bytes=8192,
                                   action="Read the private file explicitly and in full; no contents were injected.")
            else:
                try:
                    preferences.update(status="ready", content=raw.decode("utf-8"))
                except UnicodeDecodeError:
                    preferences.update(status="unreadable", detail="not valid UTF-8")
        return {"instructions": inspection, "preferences": preferences}
    except (OSError, ValueError, RuntimeError) as error:
        return {"instructions": {"status": "unreadable", "detail": str(error), "action": REREAD_ACTION},
                "preferences": {"status": "source-unavailable", "boundary": boundary}}

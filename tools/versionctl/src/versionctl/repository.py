from __future__ import annotations

import hashlib
import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .errors import ExitCode, VersionCtlError
from .policy import POLICY_FILE, Policy
from .semver import SemVer


@dataclass(frozen=True)
class VersionTag:
    name: str
    version: SemVer
    commit: str


# Lightweight tags store the commit in %(objectname). Annotated tags store the
# tag object there and the fully peeled target in %(*objectname).
_VERSION_TAG_FORMAT = (
    "%(refname:strip=2)%00%(objecttype)%00%(objectname)%00%(*objecttype)%00%(*objectname)"
)
_PRE_COMMIT_TREE_MARK = "versionctl-pre-commit-tree"
_TAG_FINGERPRINT_FORMAT = "%(refname)%00%(objectname)%00%(*objectname)"


class GitRepository:
    def __init__(self, root: Path) -> None:
        self.root = root

    @classmethod
    def discover(cls, start: Path | None = None) -> "GitRepository":
        cwd = (start or Path.cwd()).resolve()
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=cwd,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        if result.returncode != 0:
            raise VersionCtlError(
                ExitCode.NOT_GIT_REPOSITORY,
                "current directory is not inside a Git repository",
                details={"cwd": str(cwd), "stderr": result.stderr.strip()},
            )
        return cls(Path(result.stdout.strip()).resolve())

    def run(
        self,
        args: Iterable[str],
        *,
        check: bool = True,
    ) -> subprocess.CompletedProcess[str]:
        command = ["git", *args]
        result = subprocess.run(
            command,
            cwd=self.root,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        if check and result.returncode != 0:
            raise VersionCtlError(
                ExitCode.GIT_ERROR,
                f"Git command failed: {' '.join(command)}",
                details={
                    "returnCode": result.returncode,
                    "stdout": result.stdout.strip(),
                    "stderr": result.stderr.strip(),
                },
            )
        return result

    @property
    def head(self) -> str:
        return self.run(["rev-parse", "HEAD"]).stdout.strip()

    def head_or_none(self) -> str | None:
        result = self.run(["rev-parse", "--verify", "HEAD"], check=False)
        return result.stdout.strip() if result.returncode == 0 else None

    def merge_head(self) -> str | None:
        result = self.run(["rev-parse", "-q", "--verify", "MERGE_HEAD"], check=False)
        return result.stdout.strip() if result.returncode == 0 else None

    def staged_paths_against(self, ref: str) -> list[str]:
        return self._zpaths(["diff", "--cached", "--name-only", "-z", ref])

    @property
    def branch(self) -> str | None:
        value = self.run(["branch", "--show-current"]).stdout.strip()
        return value or None

    def status(self) -> dict[str, list[str] | bool]:
        staged = self._zpaths(["diff", "--cached", "--name-only", "-z", "--diff-filter=ACDMRTUXB"])
        unstaged = self._zpaths(["diff", "--name-only", "-z", "--diff-filter=ACDMRTUXB"])
        untracked = self._zpaths(["ls-files", "--others", "--exclude-standard", "-z"])
        changed = sorted(set(staged) | set(unstaged) | set(untracked))
        return {
            "dirty": bool(changed),
            "changed": changed,
            "staged": staged,
            "unstaged": unstaged,
            "untracked": untracked,
        }

    def _zpaths(self, args: list[str]) -> list[str]:
        output = self.run(args).stdout
        return sorted(path for path in output.split("\0") if path)

    def cached_divergence(self) -> tuple[int | None, int | None, str | None]:
        upstream = self.run(["rev-parse", "--abbrev-ref", "@{upstream}"], check=False)
        if upstream.returncode != 0:
            return None, None, None
        name = upstream.stdout.strip()
        counts = self.run(["rev-list", "--left-right", "--count", f"HEAD...{name}"]).stdout.split()
        if len(counts) != 2:
            return None, None, name
        ahead, behind = (int(value) for value in counts)
        return ahead, behind, name

    def ref_exists(self, ref: str) -> bool:
        return self.run(["cat-file", "-e", f"{ref}^{{commit}}"], check=False).returncode == 0

    def file_at(self, ref: str, path: str) -> str | None:
        result = self.run(["show", f"{ref}:{path}"], check=False)
        if result.returncode != 0:
            return None
        return result.stdout

    def index_file(self, path: str) -> str | None:
        result = self.run(["show", f":{path}"], check=False)
        if result.returncode != 0:
            return None
        return result.stdout

    def diff_paths(self, base: str, target: str = "HEAD") -> list[str]:
        if not self.ref_exists(base):
            raise VersionCtlError(
                ExitCode.INVALID_ARGUMENT,
                f"base ref does not resolve to a commit: {base}",
                details={"base": base},
            )
        return self._zpaths(["diff", "--name-only", "-z", f"{base}...{target}"])

    def list_version_tags(self, policy: Policy) -> list[VersionTag]:
        prefix, suffix = policy.tag_parts()
        listed = self.run(
            ["for-each-ref", f"--format={_VERSION_TAG_FORMAT}", "refs/tags"]
        )
        tags: list[VersionTag] = []
        for line in listed.stdout.splitlines():
            if not line:
                continue
            fields = line.split("\0")
            if len(fields) != 5:
                continue
            name, object_type, object_name, peeled_type, peeled_name = fields
            if not name.startswith(prefix) or (suffix and not name.endswith(suffix)):
                continue
            end = len(name) - len(suffix) if suffix else len(name)
            raw_version = name[len(prefix) : end]
            try:
                version = SemVer.parse(raw_version, label=f"tag {name}")
            except VersionCtlError:
                continue
            commit = _peeled_commit(object_type, object_name, peeled_type, peeled_name)
            if commit is not None:
                tags.append(VersionTag(name=name, version=version, commit=commit))
        return sorted(tags, key=lambda item: item.version)

    def staged_tree(self) -> str:
        return self.run(["write-tree"]).stdout.strip()

    def pre_commit_scope(self) -> str:
        """Facts doctor(staged=True) reads that can change while the index stays put."""
        head = self.run(["rev-parse", "--verify", "HEAD"], check=False)
        head_sha = head.stdout.strip() if head.returncode == 0 else ""
        tags = self.run(
            ["for-each-ref", f"--format={_TAG_FINGERPRINT_FORMAT}", "refs/tags"]
        ).stdout
        policy_path = self.root / POLICY_FILE
        try:
            policy_bytes = policy_path.read_bytes()
        except OSError:
            policy_bytes = b""
        return json.dumps(
            [
                head_sha,
                self.merge_head() or "",
                self.staged_tree(),
                hashlib.sha256(tags.encode()).hexdigest(),
                hashlib.sha256(policy_bytes).hexdigest(),
            ],
            separators=(",", ":"),
        )

    def record_verified_staged_tree(self) -> None:
        self._pre_commit_tree_mark().write_text(self.pre_commit_scope() + "\n", encoding="utf-8")

    def clear_verified_staged_tree(self) -> None:
        self._pre_commit_tree_mark().unlink(missing_ok=True)

    def take_verified_staged_tree(self) -> str | None:
        mark = self._pre_commit_tree_mark()
        try:
            recorded = mark.read_text(encoding="utf-8").strip()
        except OSError:
            return None
        mark.unlink(missing_ok=True)
        return recorded or None

    def _pre_commit_tree_mark(self) -> Path:
        return self.git_dir() / _PRE_COMMIT_TREE_MARK

    def tag_target(self, tag: str) -> str | None:
        result = self.run(["rev-parse", f"{tag}^{{commit}}"], check=False)
        if result.returncode != 0:
            return None
        return result.stdout.strip()

    def tag_object_type(self, tag: str) -> str | None:
        result = self.run(["cat-file", "-t", f"refs/tags/{tag}"], check=False)
        if result.returncode != 0:
            return None
        return result.stdout.strip()

    def changed_since(self, ref: str) -> list[str]:
        return self.diff_paths(ref)

    def git_dir(self) -> Path:
        raw = self.run(["rev-parse", "--git-dir"]).stdout.strip()
        path = Path(raw)
        return path.resolve() if path.is_absolute() else (self.root / path).resolve()

    def hooks_dir(self) -> Path:
        configured = self.run(["config", "--path", "--get", "core.hooksPath"], check=False)
        if configured.returncode == 0 and configured.stdout.strip():
            path = Path(configured.stdout.strip()).expanduser()
            return path.resolve() if path.is_absolute() else (self.root / path).resolve()
        return self.git_dir() / "hooks"

    def environment_identity(self) -> dict[str, str | None]:
        return {
            "githubSha": os.environ.get("GITHUB_SHA"),
            "githubRef": os.environ.get("GITHUB_REF"),
        }


def _peeled_commit(
    object_type: str,
    object_name: str,
    peeled_type: str,
    peeled_name: str,
) -> str | None:
    if peeled_name:
        return peeled_name if peeled_type == "commit" else None
    if object_type == "commit" and object_name:
        return object_name
    return None

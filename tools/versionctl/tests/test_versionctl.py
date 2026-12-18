from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = PACKAGE_ROOT / "src"
FIXTURE_MATRIX = Path(__file__).parent / "fixtures" / "case-matrix.json"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from versionctl.errors import ExitCode, VersionCtlError  # noqa: E402
from versionctl.policy import Policy  # noqa: E402
from versionctl.repository import GitRepository  # noqa: E402
from versionctl.service import VersionService  # noqa: E402


class FixtureRepository:
    def __init__(self, *, mirrors: list[dict[str, str]] | None = None) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)
        self.mirrors = mirrors or [
            {"path": "pyproject.toml", "pointer": "/project/version"}
        ]
        self.git("init", "-b", "main")
        self.git("config", "user.name", "Versionctl Tests")
        self.git("config", "user.email", "versionctl@example.invalid")

    def close(self) -> None:
        self._temporary.cleanup()

    def git(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args],
            cwd=self.root,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=check,
        )

    def write(self, relative: str, text: str) -> None:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def read(self, relative: str) -> str:
        return (self.root / relative).read_text(encoding="utf-8")

    def policy(self) -> None:
        self.write(
            ".version-policy.json",
            json.dumps(
                {
                    "schema": 1,
                    "bumpPolicy": "every-deliverable",
                    "versionSource": "VERSION",
                    "tagPattern": "v{version}",
                    "tagPolicy": "every-version",
                    "githubReleasePolicy": "on-version-commit",
                    "distributionPolicy": "released-tags-only",
                    "publishPolicy": "manual",
                    "releaseBranch": "main",
                    "wipPrefixes": ["wip:"],
                    "mirrors": self.mirrors,
                },
                indent=2,
            )
            + "\n",
        )

    def seed(self, version: str = "0.1.0", *, tag: bool = True) -> str:
        self.policy()
        self.write("README.md", "# Fixture\n")
        self.write("VERSION", f"{version}\n")
        self.write(
            "CHANGELOG.md",
            f"# Changelog\n\n## [{version}] - 2026-08-21\n\n### Added\n\n- Initial fixture\n",
        )
        for mirror in self.mirrors:
            if mirror["path"].endswith(".toml"):
                tokens = mirror["pointer"].strip("/").split("/")
                section = ".".join(tokens[:-1])
                key = tokens[-1]
                self.write(
                    mirror["path"],
                    (f"[{section}]\n" if section else "") + f'{key} = "{version}" # keep\n',
                )
            else:
                self._write_json_mirror(mirror, version)
        self.git("add", ".")
        self.git("commit", "-m", f"chore: adopt {version}")
        sha = self.git("rev-parse", "HEAD").stdout.strip()
        if tag:
            self.git("tag", "-a", f"v{version}", "-m", f"Release v{version}")
        return sha

    def _write_json_mirror(self, mirror: dict[str, str], version: str) -> None:
        tokens = mirror["pointer"][1:].split("/")
        path = self.root / mirror["path"]
        document: dict[str, object] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        current = document
        for token in tokens[:-1]:
            current = current.setdefault(token, {})  # type: ignore[assignment]
        current[tokens[-1]] = version
        self.write(mirror["path"], json.dumps(document, indent=2) + "\n")

    def run(self, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        runtime = os.environ.copy()
        runtime["PYTHONPATH"] = str(SOURCE_ROOT)
        if env:
            runtime.update(env)
        return subprocess.run(
            [sys.executable, "-m", "versionctl", *args],
            cwd=self.root,
            env=runtime,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )


class VersionCtlIntegrationTests(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self.repos: list[FixtureRepository] = []

    def tearDown(self) -> None:
        for repo in self.repos:
            repo.close()

    def repo(self, **kwargs: object) -> FixtureRepository:
        repo = FixtureRepository(**kwargs)
        self.repos.append(repo)
        return repo

    def test_docs_only_doctor_is_read_only_and_prepare_is_transactional(self) -> None:
        repo = self.repo()
        repo.seed()
        repo.write("README.md", "# Fixture\n\nCorrected wording.\n")
        before = self._hash_tree(repo.root)

        doctor = repo.run("doctor", "--json")
        self.assertEqual(doctor.returncode, 16, doctor.stderr or doctor.stdout)
        self.assertEqual(json.loads(doctor.stdout)["issues"][0]["code"], "BUMP_REQUIRED")
        self.assertEqual(before, self._hash_tree(repo.root))

        dry_run = repo.run(
            "prepare",
            "patch",
            "--reason",
            "Correct fixture wording",
            "--dry-run",
            "--json",
        )
        self.assertEqual(dry_run.returncode, 0, dry_run.stderr)
        self.assertEqual(before, self._hash_tree(repo.root))

        prepared = repo.run(
            "prepare",
            "patch",
            "--reason",
            "Correct fixture wording",
            "--json",
        )
        self.assertEqual(prepared.returncode, 0, prepared.stderr)
        self.assertEqual(repo.read("VERSION"), "0.1.1\n")
        self.assertIn('version = "0.1.1" # keep', repo.read("pyproject.toml"))
        self.assertIn("## [0.1.1]", repo.read("CHANGELOG.md"))

        repo.git("add", ".")
        repo.git("commit", "-m", "docs: correct fixture wording")
        checked = repo.run("release-check", "--json")
        self.assertEqual(checked.returncode, 0, checked.stderr)
        self.assertFalse(json.loads(checked.stdout)["tagExists"])

    def test_node_python_plugin_and_nested_mirrors_move_together(self) -> None:
        mirrors = [
            {"path": "package.json", "pointer": "/version"},
            {"path": "pyproject.toml", "pointer": "/project/version"},
            {"path": "plugins/example/plugin.json", "pointer": "/version"},
            {"path": "packages/nested/package.json", "pointer": "/version"},
        ]
        repo = self.repo(mirrors=mirrors)
        repo.seed()
        repo.write("feature.md", "New capability.\n")
        result = repo.run("prepare", "minor", "--reason", "Add nested capability", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(repo.read("VERSION"), "0.2.0\n")
        self.assertEqual(json.loads(repo.read("package.json"))["version"], "0.2.0")
        self.assertIn('version = "0.2.0" # keep', repo.read("pyproject.toml"))
        self.assertEqual(json.loads(repo.read("plugins/example/plugin.json"))["version"], "0.2.0")
        self.assertEqual(json.loads(repo.read("packages/nested/package.json"))["version"], "0.2.0")

    def test_npm_lockfile_declares_both_version_fields(self) -> None:
        mirrors = [
            {"path": "package.json", "pointer": "/version"},
            {"path": "package-lock.json", "pointer": "/version"},
            {"path": "package-lock.json", "pointer": "/packages//version"},
        ]
        repo = self.repo(mirrors=mirrors)
        repo.seed()
        lockfile = json.loads(repo.read("package-lock.json"))
        self.assertEqual(lockfile, {"version": "0.1.0", "packages": {"": {"version": "0.1.0"}}})

        doctor = repo.run("doctor", "--json")
        self.assertEqual(doctor.returncode, 0, doctor.stderr or doctor.stdout)

        repo.write("feature.md", "Fix.\n")
        result = repo.run("prepare", "patch", "--reason", "Fix lockfile drift", "--json")
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
        self.assertEqual(json.loads(repo.read("package.json"))["version"], "0.1.1")
        self.assertEqual(
            json.loads(repo.read("package-lock.json")),
            {"version": "0.1.1", "packages": {"": {"version": "0.1.1"}}},
        )
        repo.git("add", ".")
        repo.git("commit", "-m", "fix: lockfile drift")
        self.assertEqual(repo.run("release-check", "--json").returncode, 0)

        # doctor and release-check each catch a stale nested lockfile field.
        lockfile = json.loads(repo.read("package-lock.json"))
        lockfile["packages"][""]["version"] = "0.1.0"
        repo.write("package-lock.json", json.dumps(lockfile, indent=2) + "\n")
        repo.git("commit", "-am", "chore: stale lockfile")
        stale = [
            item
            for item in json.loads(repo.run("doctor", "--json").stdout)["mirrors"]
            if not item["consistent"]
        ]
        self.assertEqual([(m["path"], m["pointer"]) for m in stale], [("package-lock.json", "/packages//version")])
        self.assertEqual(repo.run("release-check", "--json").returncode, 15)

    def test_duplicate_mirror_pointer_is_rejected(self) -> None:
        mirrors = [
            {"path": "package.json", "pointer": "/version"},
            {"path": "package.json", "pointer": "/version"},
        ]
        repo = self.repo(mirrors=mirrors)
        repo.seed()
        doctor = repo.run("doctor", "--json")
        self.assertNotEqual(doctor.returncode, 0)
        self.assertIn("INVALID_POLICY", doctor.stdout + doctor.stderr)

    def test_adoption_and_wip_hook_contract(self) -> None:
        repo = self.repo()
        repo.policy()
        repo.write("README.md", "# Unadopted fixture\n")
        repo.write("pyproject.toml", '[project]\nversion = "0.0.0"\n')
        repo.write("CHANGELOG.md", "# Changelog\n")

        adopted = repo.run(
            "adopt",
            "0.1.0",
            "--reason",
            "Adopt repository versioning",
            "--json",
        )
        self.assertEqual(adopted.returncode, 0, adopted.stderr)
        repo.git("add", ".")
        staged = repo.run("doctor", "--staged", "--json")
        self.assertEqual(staged.returncode, 0, staged.stderr or staged.stdout)
        repo.git("commit", "-m", "chore: adopt versioning")
        repo.git("tag", "-a", "v0.1.0", "-m", "Release v0.1.0")

        repo.git("config", "core.hooksPath", ".githooks")
        hooks = repo.run("install-hooks", "--json")
        self.assertEqual(hooks.returncode, 0, hooks.stderr)
        self.assertTrue((repo.root / ".githooks/pre-commit").stat().st_mode & 0o111)
        self.assertTrue((repo.root / ".githooks/commit-msg").stat().st_mode & 0o111)
        repeated = repo.run("install-hooks", "--json")
        self.assertEqual(repeated.returncode, 0, repeated.stderr)
        self.assertEqual(json.loads(repeated.stdout)["installed"], [])

        repo.write("README.md", "# WIP fixture\n")
        repo.git("add", "README.md")
        blocked = repo.run("hook-check", "pre-commit", "--json")
        self.assertEqual(blocked.returncode, 16, blocked.stderr or blocked.stdout)
        deferred = repo.run(
            "hook-check",
            "pre-commit",
            "--json",
            env={"VERSIONCTL_WIP": "1"},
        )
        self.assertEqual(deferred.returncode, 0, deferred.stderr)
        message = repo.root / "message.txt"
        message.write_text("wip: checkpoint\n", encoding="utf-8")
        allowed = repo.run(
            "hook-check",
            "commit-msg",
            "--message-file",
            str(message),
            "--json",
            env={"VERSIONCTL_WIP": "1"},
        )
        self.assertEqual(allowed.returncode, 0, allowed.stderr)
        unmarked = repo.run(
            "hook-check",
            "commit-msg",
            "--message-file",
            str(message),
            "--json",
        )
        self.assertEqual(unmarked.returncode, 21, unmarked.stderr or unmarked.stdout)

    def test_pre_commit_judges_merge_against_merged_in_base(self) -> None:
        with self.subTest("bumped-branch-merges-bumped-base"):
            repo = self.repo()
            repo.seed()
            self._bumped_commit(repo, "feature", "feature.md", "minor")
            self._bumped_commit(repo, "main", "fix.md", "patch")
            repo.git("checkout", "feature")
            repo.git("merge", "--no-commit", "--no-ff", "main", check=False)
            repo.git("checkout", "--ours", "VERSION", "CHANGELOG.md", "pyproject.toml")
            repo.git("add", ".")
            self.assertEqual(repo.read("VERSION"), "0.2.0\n")
            merged = repo.run("hook-check", "pre-commit", "--json")
            self.assertEqual(merged.returncode, 0, merged.stderr or merged.stdout)

        with self.subTest("unbumped-branch-merges-bumped-base"):
            repo = self.repo()
            repo.seed()
            repo.git("checkout", "-b", "feature")
            repo.write("feature.md", "Unbumped capability.\n")
            repo.git("add", "feature.md")
            repo.git("commit", "-m", "feat: unbumped capability")
            self._bumped_commit(repo, "main", "fix.md", "patch")
            repo.git("checkout", "feature")
            repo.git("merge", "--no-commit", "--no-ff", "main")
            blocked = repo.run("hook-check", "pre-commit", "--json")
            self.assertEqual(blocked.returncode, 16, blocked.stderr or blocked.stdout)
            self.assertEqual(
                json.loads(blocked.stdout)["issues"][0]["details"]["contentChanges"],
                ["feature.md"],
            )

        with self.subTest("merge-adds-unbumped-content"):
            repo = self.repo()
            repo.seed()
            repo.git("branch", "feature")
            self._bumped_commit(repo, "main", "fix.md", "patch")
            repo.git("checkout", "feature")
            repo.git("merge", "--no-commit", "--no-ff", "main")
            repo.write("extra.md", "Added during the merge.\n")
            repo.git("add", "extra.md")
            blocked = repo.run("hook-check", "pre-commit", "--json")
            self.assertEqual(blocked.returncode, 16, blocked.stderr or blocked.stdout)

    def _bumped_commit(self, repo: FixtureRepository, branch: str, path: str, impact: str) -> None:
        exists = repo.git("rev-parse", "--verify", branch, check=False).returncode == 0
        repo.git("checkout", *([] if exists else ["-b"]), branch)
        repo.write(path, f"{path} content.\n")
        prepared = repo.run("prepare", impact, "--reason", f"Add {path}", "--json")
        self.assertEqual(prepared.returncode, 0, prepared.stderr)
        repo.git("add", ".")
        repo.git("commit", "-m", f"feat: add {path}")

    def test_dirty_stale_reused_and_distribution_failures(self) -> None:
        with self.subTest("dirty-tree"):
            repo = self.repo()
            repo.seed()
            repo.write("README.md", "dirty\n")
            result = repo.run("release-check", "--json")
            self.assertEqual(result.returncode, 20, result.stderr or result.stdout)

        with self.subTest("stale-mirror"):
            repo = self.repo()
            repo.seed()
            repo.write("pyproject.toml", '[project]\nversion = "0.1.1"\n')
            result = repo.run("doctor", "--json")
            self.assertEqual(result.returncode, 15, result.stderr or result.stdout)

        with self.subTest("reused-tag"):
            repo = self.repo()
            repo.seed()
            repo.write("README.md", "new content\n")
            repo.git("add", "README.md")
            repo.git("commit", "-m", "docs: unversioned content")
            result = repo.run("release-check", "--json")
            self.assertEqual(result.returncode, 19, result.stderr or result.stdout)

        with self.subTest("post-release-channel-drift"):
            repo = self.repo()
            previous = repo.seed(tag=False)
            repo.write("README.md", "candidate\n")
            prepared = repo.run("prepare", "patch", "--reason", "Prepare candidate")
            self.assertEqual(prepared.returncode, 0, prepared.stderr)
            repo.git("add", ".")
            repo.git("commit", "-m", "docs: prepare candidate")
            result = repo.run("release-check", "--sha", previous, "--json")
            self.assertEqual(result.returncode, 18, result.stderr or result.stdout)

    def test_ci_rejects_skips_and_accepts_exact_annotated_tag_offline(self) -> None:
        with self.subTest("skipped-version"):
            repo = self.repo()
            base = repo.seed(tag=False)
            repo.write("README.md", "changed\n")
            repo.write("VERSION", "0.1.2\n")
            repo.write("pyproject.toml", '[project]\nversion = "0.1.2" # keep\n')
            repo.write(
                "CHANGELOG.md",
                repo.read("CHANGELOG.md")
                + "\n## [0.1.2] - 2026-08-21\n\n### Changed\n\n- Skipped\n",
            )
            repo.git("add", ".")
            repo.git("commit", "-m", "docs: invalid skip")
            result = repo.run("doctor", "--ci", "--base", base, "--json")
            self.assertEqual(result.returncode, 16, result.stderr or result.stdout)

        with self.subTest("bot-created-tag-and-no-enrichment"):
            repo = self.repo()
            repo.seed()
            env = {
                "GITHUB_TOKEN": "deliberately-invalid-and-unused",
                "HTTPS_PROXY": "http://127.0.0.1:1",
                "HTTP_PROXY": "http://127.0.0.1:1",
            }
            result = repo.run("release-check", "--tag", "v0.1.0", "--json", env=env)
            self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
            report = json.loads(result.stdout)
            self.assertTrue(report["tagExists"])
            self.assertEqual(report["tagSha"], report["sha"])

    def test_fixture_matrix_names_every_required_plan_case(self) -> None:
        matrix = json.loads(FIXTURE_MATRIX.read_text(encoding="utf-8"))
        identifiers = {case["id"] for case in matrix["cases"]}
        self.assertEqual(
            identifiers,
            {
                "docs-only",
                "node",
                "python",
                "plugin",
                "dirty-tree",
                "stale-mirror",
                "reused-tag",
                "skipped-version",
                "post-release-channel-drift",
                "bot-created-tag",
                "remote-enrichment-failure",
                "monorepo-adjacent",
            },
        )

    def test_list_version_tags_peels_every_tag_in_one_git_call(self) -> None:
        repo = self.repo()
        head = repo.seed()
        blob = repo.git("hash-object", "-w", "README.md").stdout.strip()
        repo.git("tag", "v0.2.0", head)
        repo.git("tag", "-a", "v0.10.0", head, "-m", "annotated")
        repo.git("tag", "-a", "v0.3.0", "v0.10.0", "-m", "nested annotated")
        repo.git("tag", "v9.9.9", blob)
        repo.git("tag", "-a", "v8.8.8", blob, "-m", "annotated blob")
        repo.git("tag", "vnope", head)
        repo.git("tag", "release-1.2.3", head)

        git_repo, calls = self._spy_repository(repo)
        found = git_repo.list_version_tags(Policy.load(repo.root))
        expected = {
            "v0.1.0": repo.git("rev-parse", "--verify", "v0.1.0^{commit}").stdout.strip(),
            "v0.2.0": repo.git("rev-parse", "--verify", "v0.2.0^{commit}").stdout.strip(),
            "v0.3.0": repo.git("rev-parse", "--verify", "v0.3.0^{commit}").stdout.strip(),
            "v0.10.0": repo.git("rev-parse", "--verify", "v0.10.0^{commit}").stdout.strip(),
        }
        self.assertEqual(
            [(tag.name, tag.commit) for tag in found],
            [(name, expected[name]) for name in ("v0.1.0", "v0.2.0", "v0.3.0", "v0.10.0")],
        )
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], "for-each-ref")
        self.assertEqual(calls[0][2], "refs/tags")
        self.assertIn("%(objectname)", calls[0][1])
        self.assertIn("%(*objectname)", calls[0][1])
        self.assertNotIn("rev-parse", [call[0] for call in calls])

    def test_release_check_lists_version_tags_once(self) -> None:
        with self.subTest("success-uses-one-list-for-both-passes"):
            repo = self.repo()
            head = repo.seed()
            repo.git("tag", "-a", "v0.0.0", head, "-m", "prior")
            for index in range(4):
                repo.git("tag", f"notes-{index}", head)
            service, calls = self._spy_service(repo)
            outcome = service.release_check()
            self.assertEqual(outcome.exit_code, ExitCode.OK)
            self.assertEqual(_for_each_ref_count(calls), 1)

        with self.subTest("newer-tags-still-one-list"):
            repo = self.repo()
            head = repo.seed()
            for index in range(12):
                name = f"v0.2.{index}"
                if index % 2:
                    repo.git("tag", "-a", name, head, "-m", name)
                else:
                    repo.git("tag", name, head)
            service, calls = self._spy_service(repo)
            with self.assertRaises(VersionCtlError) as caught:
                service.release_check()
            self.assertEqual(caught.exception.code, ExitCode.VERSION_CONFLICT)
            self.assertEqual(_for_each_ref_count(calls), 1)
            peeled = [call for call in calls if call[0] == "rev-parse" and call[-1].endswith("^{commit}")]
            self.assertEqual(peeled, [("rev-parse", "v0.1.0^{commit}")])

    def test_commit_msg_reuses_pre_commit_for_the_same_staged_tree(self) -> None:
        repo = self.repo()
        repo.seed()
        message = repo.root / "message.txt"
        message.write_text("docs: keep the staged tree\n", encoding="utf-8")
        service, calls = self._spy_service(repo)
        doctor_calls: list[dict[str, object]] = []
        real_doctor = service.doctor

        def doctor(**kwargs: object):
            doctor_calls.append(kwargs)
            return real_doctor(**kwargs)

        service.doctor = doctor  # type: ignore[method-assign]

        standalone = service.hook_check("commit-msg", message_file=message)
        standalone_calls = list(calls)
        self.assertEqual(standalone.exit_code, ExitCode.OK)
        self.assertEqual(len(doctor_calls), 1)
        self.assertIsNone(standalone.report.get("reusedPreCommit"))
        self.assertGreater(_for_each_ref_count(standalone_calls), 0)

        calls.clear()
        prepared = service.hook_check("pre-commit")
        self.assertEqual(prepared.exit_code, ExitCode.OK)
        marked = len(calls)
        reused = service.hook_check("commit-msg", message_file=message)
        commit_msg_calls = calls[marked:]
        self.assertEqual(len(doctor_calls), 2)
        self.assertTrue(reused.report.get("reusedPreCommit"))
        self.assertLess(len(commit_msg_calls), len(standalone_calls))
        self.assertFalse(
            any(call[0] == "for-each-ref" and "%(objecttype)" in call[1] for call in commit_msg_calls)
        )
        self.assertIn("write-tree", [call[0] for call in commit_msg_calls])

        again = service.hook_check("commit-msg", message_file=message)
        self.assertEqual(len(doctor_calls), 3)
        self.assertIsNone(again.report.get("reusedPreCommit"))
        self.assertEqual(again.report["command"], "doctor")

        service.hook_check("pre-commit")
        self.assertEqual(len(doctor_calls), 4)
        repo.write("note.md", "changed after pre-commit\n")
        repo.git("add", "note.md")
        changed = service.hook_check("commit-msg", message_file=message)
        self.assertEqual(len(doctor_calls), 5)
        self.assertNotEqual(changed.exit_code, ExitCode.OK)
        self.assertIsNone(changed.report.get("reusedPreCommit"))

        failed = service.hook_check("pre-commit")
        self.assertNotEqual(failed.exit_code, ExitCode.OK)
        self.assertEqual(len(doctor_calls), 6)
        blocked = service.hook_check("commit-msg", message_file=message)
        self.assertEqual(len(doctor_calls), 7)
        self.assertIsNone(blocked.report.get("reusedPreCommit"))
        self.assertNotEqual(blocked.exit_code, ExitCode.OK)

    def test_wip_and_ref_changes_cannot_reuse_a_stale_pre_commit_doctor(self) -> None:
        with self.subTest("wip-commit-then-standalone-sees-tag-conflict"):
            repo = self.repo()
            repo.seed()
            normal = repo.root / "message.txt"
            normal.write_text("docs: keep the staged tree\n", encoding="utf-8")
            wip = repo.root / "wip.txt"
            wip.write_text("wip: checkpoint\n", encoding="utf-8")
            service, doctors = self._counting_doctor(repo)

            self.assertEqual(service.hook_check("pre-commit").exit_code, ExitCode.OK)
            self.assertEqual(len(doctors), 1)
            previous = os.environ.get("VERSIONCTL_WIP")
            os.environ["VERSIONCTL_WIP"] = "1"
            try:
                self.assertEqual(service.hook_check("pre-commit").exit_code, ExitCode.OK)
                allowed = service.hook_check("commit-msg", message_file=wip)
            finally:
                if previous is None:
                    os.environ.pop("VERSIONCTL_WIP", None)
                else:
                    os.environ["VERSIONCTL_WIP"] = previous
            self.assertEqual(allowed.exit_code, ExitCode.OK)
            self.assertEqual(len(doctors), 1)

            cleared = service.hook_check("commit-msg", message_file=normal)
            self.assertIsNone(cleared.report.get("reusedPreCommit"))
            self.assertEqual(cleared.exit_code, ExitCode.OK)
            self.assertEqual(len(doctors), 2)

            repo.git("commit", "--allow-empty", "-m", "wip: checkpoint")
            conflict = service.hook_check("commit-msg", message_file=normal)
            self.assertIsNone(conflict.report.get("reusedPreCommit"))
            self.assertEqual(conflict.exit_code, ExitCode.TAG_CONFLICT)
            self.assertEqual(conflict.report["issues"][0]["code"], "TAG_CONFLICT")
            self.assertEqual(len(doctors), 3)

        with self.subTest("head-change-outside-the-hooks"):
            repo = self.repo()
            repo.seed()
            message = repo.root / "message.txt"
            message.write_text("docs: keep the staged tree\n", encoding="utf-8")
            service, doctors = self._counting_doctor(repo)
            self.assertEqual(service.hook_check("pre-commit").exit_code, ExitCode.OK)
            repo.git("commit", "--allow-empty", "-m", "docs: move HEAD without the hook")
            conflict = service.hook_check("commit-msg", message_file=message)
            self.assertEqual(len(doctors), 2)
            self.assertIsNone(conflict.report.get("reusedPreCommit"))
            self.assertEqual(conflict.exit_code, ExitCode.TAG_CONFLICT)

        with self.subTest("tag-ref-change"):
            repo = self.repo()
            repo.seed()
            message = repo.root / "message.txt"
            message.write_text("docs: keep the staged tree\n", encoding="utf-8")
            service, doctors = self._counting_doctor(repo)
            self.assertEqual(service.hook_check("pre-commit").exit_code, ExitCode.OK)
            repo.git("tag", "notes-1", "HEAD")
            checked = service.hook_check("commit-msg", message_file=message)
            self.assertEqual(len(doctors), 2)
            self.assertIsNone(checked.report.get("reusedPreCommit"))
            self.assertEqual(checked.report["command"], "doctor")

    def test_merge_quit_cannot_reuse_pre_commit_doctor(self) -> None:
        repo = self.repo()
        repo.seed()
        self._bumped_commit(repo, "feature", "feature.md", "minor")
        self._bumped_commit(repo, "main", "fix.md", "patch")
        repo.git("checkout", "feature")
        repo.git("merge", "--no-commit", "--no-ff", "main", check=False)
        repo.git("checkout", "--ours", "VERSION", "CHANGELOG.md", "pyproject.toml")
        repo.git("add", ".")
        message = repo.root / "message.txt"
        message.write_text("feat: merge the base\n", encoding="utf-8")
        service, doctors = self._counting_doctor(repo)

        prepared = service.hook_check("pre-commit")
        self.assertEqual(prepared.exit_code, ExitCode.OK, prepared.report)
        self.assertEqual(len(doctors), 1)

        repo.git("merge", "--quit")
        result = service.hook_check("commit-msg", message_file=message)
        self.assertIsNone(result.report.get("reusedPreCommit"))
        self.assertEqual(result.exit_code, ExitCode.BUMP_REQUIRED)
        self.assertEqual(result.report["issues"][0]["code"], "BUMP_REQUIRED")
        self.assertEqual(len(doctors), 2)

    def _counting_doctor(self, repo: FixtureRepository) -> tuple[VersionService, list[dict[str, object]]]:
        service, _calls = self._spy_service(repo)
        doctor_calls: list[dict[str, object]] = []
        real_doctor = service.doctor

        def doctor(**kwargs: object):
            doctor_calls.append(kwargs)
            return real_doctor(**kwargs)

        service.doctor = doctor  # type: ignore[method-assign]
        return service, doctor_calls

    def _spy_repository(self, repo: FixtureRepository) -> tuple[GitRepository, list[tuple[str, ...]]]:
        git_repo = GitRepository(repo.root)
        calls: list[tuple[str, ...]] = []
        real = git_repo.run

        def run(args: object, check: bool = True) -> subprocess.CompletedProcess[str]:
            recorded = tuple(args)  # type: ignore[arg-type]
            calls.append(recorded)
            return real(recorded, check=check)

        git_repo.run = run  # type: ignore[method-assign]
        return git_repo, calls

    def _spy_service(self, repo: FixtureRepository) -> tuple[VersionService, list[tuple[str, ...]]]:
        git_repo, calls = self._spy_repository(repo)
        return VersionService(git_repo, Policy.load(repo.root)), calls

    @staticmethod
    def _hash_tree(root: Path) -> dict[str, str]:
        hashes: dict[str, str] = {}
        for path in sorted(root.rglob("*")):
            if not path.is_file() or ".git" in path.parts:
                continue
            hashes[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
        return hashes


def _for_each_ref_count(calls: list[tuple[str, ...]]) -> int:
    return sum(1 for call in calls if call and call[0] == "for-each-ref")


if __name__ == "__main__":
    unittest.main()

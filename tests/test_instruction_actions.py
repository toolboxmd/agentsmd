"""The loader's instructions.action for every reportable state on every host."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bin"))
import agentsmd_instructions as instructions  # noqa: E402

UNCHANGED = ("The canonical global/AGENTS.md is unchanged since this session started "
             "(same SHA-256). Nothing is needed.")
CHANGED = ("The global rules changed since this session started. Read the current "
           "canonical global/AGENTS.md in full before acting.")
REREAD = ("The global rules in context are unverified. Read the current canonical "
          "global/AGENTS.md in full before acting and report this status.")
HOST_VARIABLES = ("AGENTSMD_HOST", "GEMINI_HOME", "CODEX_HOME", "GROK_HOME", "CLAUDE_CONFIG_DIR",
                  "OPENCODE_CONFIG_DIR", "XDG_CONFIG_HOME", "PLUGIN_DATA",
                  "CLAUDE_PLUGIN_DATA", "GROK_PLUGIN_DATA", "GROK_HOOK_NAME")


class InstructionActionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.source = self.root / "stable/global/AGENTS.md"
        self.source.parent.mkdir(parents=True)
        self.source.write_text("# Shared contract\n")
        self.other = self.root / "other/global/AGENTS.md"
        self.other.parent.mkdir(parents=True)
        self.other.write_text("# Different contract\n")
        home = self.root / "home"
        home.mkdir()
        patcher = mock.patch.dict(os.environ, {"HOME": str(home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        # Every host target resolves under the temporary HOME.
        for name in HOST_VARIABLES:
            os.environ.pop(name, None)

    def link(self, host, source):
        target = instructions.default_target(host)
        target.parent.mkdir(parents=True, exist_ok=True)
        if os.path.lexists(target):
            target.unlink()
        target.symlink_to(source)
        return target

    def action(self, host, require_unambiguous=False):
        payload = instructions.context_payload(host, require_unambiguous)
        return payload["instructions"]

    def test_unselected_host_regular_file_does_not_claim_an_agentsmd_link(self):
        self.link("codex", self.source)
        muse = instructions.default_target("muse")
        muse.parent.mkdir(parents=True)
        for kind in ("absent", "regular", "divergent", "broken"):
            with self.subTest(kind=kind):
                if os.path.lexists(muse):
                    muse.unlink()
                if kind == "regular":
                    muse.write_text("# User-owned Muse rules\n")
                elif kind in ("divergent", "broken"):
                    muse.symlink_to(self.other if kind == "divergent" else self.root / "gone/global/AGENTS.md")
                report = self.action("codex", require_unambiguous=True)
                self.assertEqual(report["status"], "source-ambiguous" if kind in ("divergent", "broken") else "valid-stable-link")
                if os.path.lexists(muse):
                    muse.unlink()

    def test_every_state_on_every_host(self):
        for host in instructions.HARNESSES:
            with self.subTest(host=host, state="missing"):
                report = self.action(host)
                self.assertEqual(report["status"], "missing")
                self.assertEqual(report["action"], REREAD)

            target = self.link(host, self.source)
            with self.subTest(host=host, state="healthy-without-session"):
                report = self.action(host)
                self.assertTrue(report["healthy"])
                self.assertEqual(report["action"], REREAD)

            with self.subTest(host=host, state="ambiguous"):
                others = [self.link(other, self.other)
                          for other in instructions.HARNESSES if other != host]
                report = self.action(host, require_unambiguous=True)
                self.assertEqual(report["status"], "source-ambiguous")
                self.assertTrue(report["action"].endswith(REREAD))
                for other in others:
                    other.unlink()

            with self.subTest(host=host, state="non-symlink"):
                target.unlink()
                target.write_text("# Copied contract\n")
                report = self.action(host)
                self.assertEqual(report["status"], "non-symlink")
                self.assertEqual(report["action"], REREAD)
                target.unlink()

            with self.subTest(host=host, state="broken-link"):
                target.symlink_to(self.root / "gone/global/AGENTS.md")
                report = self.action(host)
                self.assertEqual(report["status"], "broken-link")
                self.assertEqual(report["action"], REREAD)
                target.unlink()

            with self.subTest(host=host, state="unreadable"):
                target.symlink_to(self.source)
                with mock.patch.object(instructions, "digest",
                                       side_effect=PermissionError("denied")):
                    report = self.action(host)
                self.assertEqual(report["status"], "unreadable")
                self.assertEqual(report["action"], REREAD)
                target.unlink()

    def hook(self, host, event, session="session", cache=None, cwd=None):
        env = dict(os.environ, AGENTSMD_PROJECT_DIRECTION_DATA=str(cache or self.root / "cache"))
        if host == "grok":
            env["GROK_HOOK_NAME"] = "agentsmd"
        event_input = {"cwd": str(cwd or self.root), "hook_event_name": event}
        if session is not None:
            event_input["session_id"] = session
        if event == "PreToolUse":
            event_input.update(tool_name="Bash", tool_input={"command": "ls"})
        result = subprocess.run([str(ROOT / "bin/project-direction"), "hook", "--host", host],
                                input=json.dumps(event_input), env=env, cwd=self.root,
                                text=True, capture_output=True, check=True)
        if not result.stdout:
            return None
        context = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
        return json.loads(context.splitlines()[1])["instructions"].get("action")

    def test_session_start_sha_decides_the_action_on_every_host(self):
        for host in instructions.HARNESSES:
            self.link(host, self.source)
            # Grok discards SessionStart; its first PreToolUse records the start.
            # OpenCode's plugin repeats SessionStart; only the first records.
            start, later = {"grok": ("PreToolUse", "PreToolUse"),
                            "opencode": ("SessionStart", "SessionStart")}.get(
                                host, ("SessionStart", "SubagentStart"))
            session = f"{host}-session"
            with self.subTest(host=host, state="unchanged"):
                action = self.hook(host, start, session)
                if host == "antigravity":
                    self.assertIn("read the canonical global/AGENTS.md in full", action)
                else:
                    # Redundant unchanged boilerplate is omitted on the wire (#327).
                    self.assertIsNone(action)
                if host != "grok":
                    self.assertEqual(self.hook(host, later, session), action)
                if host in ("claude", "codex", "muse"):
                    # A real SessionStart (resume, clear, compact) reloads and re-records.
                    self.source.write_text(f"# Reloaded for {host}\n")
                    self.assertIsNone(self.hook(host, "SessionStart", session))
            with self.subTest(host=host, state="changed-since-start"):
                self.source.write_text(f"# Changed for {host}\n")
                self.assertEqual(self.hook(host, later, session), CHANGED)
            with self.subTest(host=host, state="no-session-id"):
                self.assertEqual(self.hook(host, start, None), REREAD)
            with self.subTest(host=host, state="no-start-record"):
                if host in ("claude", "codex", "muse"):
                    self.assertEqual(self.hook(host, "UserPromptSubmit", f"{host}-late"), REREAD)
            with self.subTest(host=host, state="cache-unwritable"):
                blocker = self.root / "not-a-directory"
                blocker.write_text("")
                self.assertEqual(self.hook(host, start, f"{host}-blocked", cache=blocker), REREAD)
            instructions.default_target(host).unlink()

    def test_hosts_and_repositories_sharing_a_session_id_keep_their_own_start(self):
        pairs = (
            (("codex", "SessionStart", "SubagentStart"), ("claude", "SessionStart", "SubagentStart")),
            (("grok", "PreToolUse", "PreToolUse"), ("opencode", "SessionStart", "SessionStart")),
        )
        for first, second in pairs:
            self.source.write_text("# Shared contract\n")
            self.other.write_text("# Different contract\n")
            self.link(first[0], self.source)
            self.link(second[0], self.other)
            with self.subTest(hosts=(first[0], second[0])):
                # One cache directory, one session id, different start hashes.
                for host, start, _ in (first, second):
                    self.assertIsNone(self.hook(host, start, "shared"))
                for host, _, later in (first, second):
                    # Grok's repeated PreToolUse with an unchanged payload stays silent;
                    # unchanged wire headers omit redundant instructions.action.
                    self.assertIsNone(self.hook(host, later, "shared"))
                self.source.write_text(f"# Changed for {first[0]}\n")
                self.assertEqual(self.hook(first[0], first[2], "shared"), CHANGED)
                self.other.write_text(f"# Changed for {second[0]}\n")
                self.assertEqual(self.hook(second[0], second[2], "shared"), CHANGED)
            for host in (first[0], second[0]):
                instructions.default_target(host).unlink()
        with self.subTest(state="other-repository"):
            self.link("claude", self.source)
            elsewhere = self.root / "elsewhere"
            elsewhere.mkdir()
            self.assertIsNone(self.hook("claude", "SessionStart", "repo"))
            self.assertEqual(self.hook("claude", "SubagentStart", "repo", cwd=elsewhere), REREAD)


if __name__ == "__main__":
    unittest.main()

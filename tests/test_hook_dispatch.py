"""Hook startup costs, cache integrity and error recovery."""
import os
import runpy
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tests.direction_block import parse_block

BIN = Path(__file__).resolve().parents[1] / "bin"
sys.path.insert(0, str(BIN))
import agentsmd_direction as direction
from agentsmd_dispatch import handle_hook


class HookDispatchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        source = self.root / "canonical/global/AGENTS.md"
        source.parent.mkdir(parents=True)
        source.write_text("shared")
        (self.root / "AGENTS.md").symlink_to(source)
        self.enterContext(patch.dict(os.environ, CODEX_HOME=str(self.root),
                                     AGENTSMD_PROJECT_DIRECTION_DATA=str(self.root)))
        self.event = {"cwd": str(self.root), "session_id": "test"}

    def deliver(self, event):
        code, output, error = handle_hook(dict(self.event, hook_event_name=event))
        self.assertEqual((code, error), (0, None))
        return parse_block(output["hookSpecificOutput"]["additionalContext"])

    def test_legacy_script_exports(self):
        with patch.object(sys, "path", [p for p in sys.path if p != str(BIN)]):
            script = runpy.run_path(str(BIN / "project-direction"))
            self.assertNotIn(str(BIN), sys.path)
        for name in ("handle_hook", "direction_block", "gc_cache", "TargetRules", "shell_segments"):
            self.assertTrue(callable(script[name]))

    def test_idle_tool_skips_parser_and_cache(self):
        event = dict(self.event, hook_event_name="PreToolUse", tool_name="Bash",
                     tool_input={"command": "ls"})
        with patch.dict(sys.modules, agentsmd_tool_gate=None), patch.object(
                direction, "read_cache", side_effect=AssertionError):
            self.assertEqual(handle_hook(event), (0, None, None))
        with patch.object(direction, "read_cache", side_effect=AssertionError):
            event["tool_input"]["command"] = "git status"
            self.assertEqual(handle_hook(event), (0, None, None))

    def test_one_signature_and_one_direction_write_then_child_reuses_checkout(self):
        with patch.object(direction, "compute_fast_sig", wraps=direction.compute_fast_sig) as sig, \
                patch.object(direction, "write_cached", wraps=direction.write_cached) as write, \
                patch.object(direction, "context_payload", wraps=direction.context_payload) as context:
            self.deliver("SessionStart")
            writes = [c for c in write.call_args_list if not c.args[0].startswith("target-rules:")]
            self.assertEqual(len(writes), 1)
            self.assertIn("global_sha256", writes[0].kwargs)
            self.assertNotIn("action", self.deliver("SubagentStart")["instructions"])
            self.assertFalse(context.call_args.kwargs["check_checkout"])
            self.assertEqual(sig.call_count, 1)
            self.event["session_id"] = "fresh-child"
            self.assertNotIn("action", self.deliver("SubagentStart")["instructions"])
            self.assertTrue(context.call_args.kwargs["check_checkout"])
            self.deliver("SubagentStart")
            self.assertFalse(context.call_args.kwargs["check_checkout"])
            self.assertEqual(sig.call_count, 1)

    def test_batch_failure_never_promotes_checkout_to_draft_or_caches_it(self):
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        subprocess.run(["git", "-C", str(self.root), "-c", "user.name=test",
                        "-c", "user.email=t@example.org", "commit", "-q", "--allow-empty", "-m", "init"],
                       check=True)
        for name in direction.REQUIRED_FILES:
            (self.root / name).write_text("draft")
        real = subprocess.run

        def fail_batch(cmd, **kwargs):
            if "cat-file" in cmd:
                return subprocess.CompletedProcess(cmd, 1, b"", b"error")
            return real(cmd, **kwargs)

        with patch("subprocess.run", fail_batch):
            self.assertEqual(self.deliver("SessionStart")["status"], "inspection_failed")
        self.assertFalse(list(direction.cache_directory().glob("*.json")))
        self.assertEqual(self.deliver("UserPromptSubmit")["files"][0]["source"], "draft")

    @unittest.skipUnless(os.name == "posix", "POSIX flock")
    def test_cache_merge_holds_exclusive_lock_until_replace(self):
        import fcntl
        real = direction.read_cache
        replace = os.replace
        checks = []

        def locked(function):
            def check(*args):
                with (direction.cache_directory() / ".write.lock").open("a") as other:
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
                checks.append(function)
                return function(*args)
            return check

        direction.write_cached("s", "first", "a")
        with patch.object(direction, "read_cache", locked(real)), patch("os.replace", locked(replace)):
            direction.write_cached("s", "second", "b")
        self.assertEqual(checks, [real, replace])
        self.assertEqual(real("s"), {"first": "a", "second": "b"})

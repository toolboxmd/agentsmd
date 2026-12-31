"""Exercise global and plugin hooks using separate user and chat profiles."""
import json
import os
from pathlib import Path
import shutil
import shlex
import subprocess
import tempfile
import unittest

from tests.direction_block import BLOCK_START, REMINDER, parse_block

ROOT = Path(__file__).resolve().parents[1]


class AntigravityTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.project = self.base / "workspace"
        self.profile = self.base / "private profile"
        self.env = dict(os.environ, HOME=str(self.base), GEMINI_HOME=str(self.profile),
                        AGENTSMD_PROJECT_DIRECTION_DATA=str(self.base / "cache"))
        subprocess.run(["git", "init", "-q", str(self.project)], check=True)
        for name in ("VISION", "MISSION", "OBJECTIVE"):
            (self.project / f"{name}.md").write_text(f"{name} in workspace\n")
        self.source = self.base / "stable/global/AGENTS.md"
        self.source.parent.mkdir(parents=True)
        self.source.write_text("# Shared rules")
        self.manage("install")
        self.hooks = json.loads((ROOT / "hooks.json").read_text())["agentsmd"]

    def manage(self, action, *, source=None, env=None, check=True):
        result = subprocess.run([str(ROOT / "bin/agentsmd-global-instructions"), action,
                                 "--host", "antigravity", "--source", str(source or self.source)],
                                capture_output=True, text=True, env=env or self.env, check=check)
        return json.loads(result.stdout)

    def call(self, event, raw=None, **fields):
        handlers = self.hooks[event]
        if event == "PreToolUse":
            self.assertEqual(len(handlers), 1)
            self.assertEqual(
                handlers[0]["matcher"],
                "run_command|read_file|.*delegate_task|.*t3_thread_launch|.*tool_call",
            )
            handlers = handlers[0]["hooks"]
        self.assertEqual(len(handlers), 1)
        payload = {"hookEventName": event, "cwd": str(self.project),
                   "workspacePaths": [str(self.project)], "conversationId": "session", **fields}
        output = subprocess.run(shlex.split(handlers[0]["command"]), cwd=ROOT, env=self.env,
                                input=json.dumps(payload) if raw is None else raw,
                                text=True, capture_output=True, check=True)
        return json.loads(output.stdout)

    def context(self, result):
        return parse_block(result["injectSteps"][0]["systemMessage"]["systemMessage"])

    def global_setup(self, action, *, root=ROOT, check=True):
        return subprocess.run([str(root / "bin/agentsmd-antigravity"), action],
                              env=dict(self.env, GEMINI_HOME=""), cwd=self.project,
                              capture_output=True, text=True, check=check)

    def test_global_hooks_work_from_an_inherited_profile_without_plugins(self):
        release = self.base / "release with ' and spaces"
        for path in ("bin", "hooks", "skills"):
            shutil.copytree(ROOT / path, release / path)
        shutil.copy2(ROOT / "hooks.json", release)
        config = self.base / ".gemini/config"
        config.mkdir(parents=True)
        path = config / "hooks.json"
        personal = {"formatter": {"PostToolUse": [{"matcher": "write_file", "hooks": [
            {"type": "command", "command": "my-formatter"}]}]}}
        original = json.dumps(personal, indent=4) + "\n"
        path.write_text(original)
        path.chmod(0o600)
        self.global_setup("install", root=release)
        installed = path.read_bytes()
        self.global_setup("install", root=release)
        self.assertEqual(path.read_bytes(), installed)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(installed)["formatter"], personal["formatter"])
        self.assertEqual(json.loads(self.global_setup("inspect", root=release).stdout)["hooks"],
                         "owned")
        chat = self.profile / "config"
        chat.mkdir()
        (chat / "skills").symlink_to(config / "skills", target_is_directory=True)
        self.assertEqual((chat / "skills/operations/SKILL.md").resolve(),
                         release / "skills/operations/SKILL.md")
        for mode in ("linked", "copied"):
            with self.subTest(mode=mode):
                inherited = chat / "hooks.json"
                if mode == "linked":
                    inherited.symlink_to(path)
                else:
                    shutil.copy2(path, inherited)
                group = json.loads(inherited.read_text())["agentsmd"]
                for event in ("SessionStart", "PreInvocation", "PreToolUse"):
                    handlers = group[event]
                    payload = {"hookEventName": event, "cwd": str(self.project),
                               "conversationId": mode, "initialNumSteps": 4}
                    if event == "PreToolUse":
                        self.assertEqual(
                            handlers[0]["matcher"],
                            "run_command|read_file|.*delegate_task|.*t3_thread_launch|.*tool_call",
                        )
                        handlers = handlers[0]["hooks"]
                        payload["toolCall"] = {"name": "run_command", "args": {
                            "CommandLine": "gh issue create"}}
                    out = json.loads(subprocess.check_output(
                        handlers[0]["command"], shell=True, cwd=self.project, env=self.env,
                        input=json.dumps(payload), text=True))
                    if event == "SessionStart":
                        self.assertEqual(self.context(out)["repository_root"], str(self.project))
                        self.assertIn(str(release / "skills/operations/SKILL.md"),
                                      out["injectSteps"][1]["systemMessage"]["systemMessage"])
                    elif event == "PreInvocation":
                        self.assertEqual(out, {})
                    else:
                        self.assertEqual(out["decision"], "deny")
                inherited.unlink()
        self.global_setup("uninstall", root=release)
        self.global_setup("uninstall", root=release)
        self.assertEqual(path.read_text(), original)
        self.assertFalse(os.path.lexists(config / "skills/operations"))

    def test_upgrade_owned_group_and_preflight_foreign_skill(self):
        self.global_setup("install")
        config = self.base / ".gemini/config"
        path = config / "hooks.json"
        current = path.read_text()
        self.assertTrue(current.endswith("  }\n}\n"))
        old = current.replace("run_command|read_file", "run_command")
        path.write_text(old)
        report = json.loads(self.global_setup("inspect", check=False).stdout)
        self.assertEqual(report["hooks"], "owned-outdated")
        self.global_setup("install")
        self.assertEqual(path.read_text(), current)
        link = config / "skills/operations"
        link.unlink()
        link.mkdir()
        self.assertEqual(self.global_setup("uninstall", check=False).returncode, 2)
        self.assertEqual(path.read_text(), current)

    def test_global_manager_preserves_foreign_and_ambiguous_entries(self):
        config = self.base / ".gemini/config"
        config.mkdir(parents=True)
        path = config / "hooks.json"
        for data in ('{"agentsmd":{"Stop":[]}}', '{"a":1,"a":2}', '{', '[]'):
            path.write_text(data)
            self.assertNotEqual(self.global_setup("install", check=False).returncode, 0)
            self.assertEqual(path.read_text(), data)
            self.assertFalse(os.path.lexists(config / "skills/operations"))
        path.unlink()
        other = self.base / "other.json"
        other.write_text("{}")
        path.symlink_to(other)
        self.assertNotEqual(self.global_setup("install", check=False).returncode, 0)
        self.assertTrue(path.is_symlink())
        self.assertEqual(other.read_text(), "{}")
        path.unlink()
        self.global_setup("install")
        doc = json.loads(path.read_text())
        doc["agentsmd"]["PreInvocation"].append({"command": "personal"})
        path.write_text(json.dumps(doc))
        self.assertNotEqual(self.global_setup("uninstall", check=False).returncode, 0)
        self.assertEqual(json.loads(path.read_text()), doc)
        link = config / "skills/operations"
        self.assertTrue(link.is_symlink())
        link.unlink()
        path.unlink()
        link.mkdir()
        self.assertNotEqual(self.global_setup("install", check=False).returncode, 0)
        self.assertFalse(path.exists())
        self.assertTrue(link.is_dir())

    def test_native_package_and_installation(self):
        manifest = json.loads((ROOT / ".antigravity-plugin/plugin.json").read_text())
        self.assertNotIn("skills", manifest)  # The host already scans the bundled skills/.
        self.assertEqual([p.parent.name for p in (ROOT / "skills").glob("*/SKILL.md")],
                         ["operations"])
        self.assertEqual(set(self.hooks), {"PreInvocation", "SessionStart", "PreToolUse"})
        self.assertEqual(self.manage("inspect")["status"], "valid-stable-link")
        self.assertEqual(self.manage("install")["action"], "unchanged")
        default = dict(self.env, GEMINI_HOME="")
        self.assertEqual(self.manage("install", env=default)["target"],
                         str(self.base / ".gemini/AGENTS.md"))
        target = self.profile / "AGENTS.md"
        self.assertEqual(self.manage("uninstall")["action"], "uninstalled")
        self.assertFalse(target.is_symlink())
        target.write_text("personal rules")
        self.assertEqual(self.manage("install", check=False)["error"], "replacement-required")
        self.assertEqual(self.manage("uninstall", check=False)["error"], "not-owned-link")
        self.assertEqual(target.read_text(), "personal rules")
        # Normalizing ".." before following an intermediate link would
        # mistake this foreign target for the direct link made by install.
        target.unlink()
        foreign = self.base / "other/global/AGENTS.md"
        foreign.parent.mkdir(parents=True)
        foreign.write_text("foreign")
        (foreign.parent / "subdir").mkdir()
        alias = self.source.parent / "alias"
        alias.symlink_to(foreign.parent / "subdir")
        target.symlink_to(alias / "../AGENTS.md")
        self.assertEqual(target.resolve(), foreign)
        self.assertEqual(self.manage("inspect", check=False)["status"], "divergent-link")
        self.assertEqual(self.manage("install", check=False)["error"], "replacement-required")
        self.assertEqual(self.manage("uninstall", check=False)["error"], "not-owned-link")
        self.assertTrue(target.is_symlink())
        cached = self.profile / "config/plugins/agentsmd/global/AGENTS.md"
        cached.parent.mkdir(parents=True)
        cached.write_text("plugin")
        self.assertEqual(self.manage("install", source=cached, check=False)["error"],
                         "cache-bound-source")

    def test_source_identity_follows_filesystem_resolution(self):
        target = self.profile / "AGENTS.md"
        other = self.base / "other/global"
        (other / "subdir").mkdir(parents=True)
        (other / "AGENTS.md").write_text("different clone")
        alias = self.source.parent / "alias"
        alias.symlink_to(other / "subdir")
        foreign_source = alias / "../AGENTS.md"
        self.assertEqual(foreign_source.resolve(), other / "AGENTS.md")
        self.assertEqual(self.manage("inspect", source=foreign_source, check=False)["status"],
                         "divergent-link")
        self.assertEqual(self.manage("uninstall", source=foreign_source, check=False)["error"],
                         "not-owned-link")
        self.assertEqual(target.resolve(), self.source)

    def test_plugin_cache_under_symlinked_profile_is_never_a_stable_source(self):
        physical = self.base / "physical"
        self.profile.rename(physical)
        self.profile.symlink_to(physical, target_is_directory=True)
        suffix = Path("config/plugins/agentsmd/global/AGENTS.md")
        (physical / suffix).parent.mkdir(parents=True)
        (physical / suffix).write_text("plugin")
        for spelling in (physical, self.profile):
            for action in ("install", "inspect", "uninstall"):
                with self.subTest(path=spelling, action=action):
                    self.assertEqual(self.manage(action, source=spelling / suffix, check=False)
                                     ["error"], "cache-bound-source")
        self.assertEqual((self.profile / "AGENTS.md").resolve(), self.source)

    def test_persistent_history_reloads_only_changes(self):
        start = self.call("SessionStart")
        block = self.context(start)
        self.assertEqual({f["content"] for f in block["files"]},
                         {f"{name} in workspace\n" for name in ("VISION", "MISSION", "OBJECTIVE")})
        self.assertEqual(block["instructions"]["resolved_target"], str(self.source))
        self.assertIn("operations", start["injectSteps"][1]["systemMessage"]["systemMessage"])
        self.assertEqual(self.call("SessionStart"), {})
        self.assertEqual(self.call("PreInvocation", lastUserInput="new turn"), {})
        private = self.source.parent.parent / "PREFERENCES.md"
        private.write_text("updated defaults")
        self.assertEqual(self.context(self.call("PreInvocation"))["preferences"]["content"],
                         "updated defaults")
        self.assertEqual(self.call("PreInvocation"), {})
        self.assertIn("injectSteps", self.call("SessionStart", conversationId="another"))
        away = self.context(self.call("PreInvocation", cwd="", workspacePaths=[]))
        self.assertEqual((away["status"], away["cwd"]), ("not_in_repository", ""))
        self.assertEqual(self.context(self.call("PreInvocation"))["repository_root"], str(self.project))

    def test_rewind_that_drops_startup_restores_both_steps_once(self):
        start = self.call("SessionStart")
        for count, restore in [(3, False), (6, False), (3, False), (1, True),
                               (3, False), (0, True), (2, False)]:
            with self.subTest(count=count):
                response = self.call("PreInvocation", initialNumSteps=count)
                self.assertEqual(response, start if restore else {})

    def test_rewind_that_drops_the_latest_injection_restores_it_once(self):
        self.call("SessionStart")
        self.assertEqual(self.call("PreInvocation", initialNumSteps=5), {})
        private = self.source.parent.parent / "PREFERENCES.md"
        private.write_text("updated outside workspace")
        for count, deliver in [(10, True), (15, False), (12, False), (8, True),
                               (9, False), (8, True)]:
            with self.subTest(count=count):
                response = self.call("PreInvocation", initialNumSteps=count)
                if deliver:
                    self.assertEqual(self.context(response)["preferences"]["content"],
                                     "updated outside workspace")
                else:
                    self.assertEqual(response, {})

    def test_oversize_block_requires_full_reads(self):
        for name in ("VISION", "MISSION", "OBJECTIVE"):
            (self.project / f"{name}.md").write_text("long " * 780)
        block = self.context(self.call("SessionStart"))
        self.assertEqual(block["status"], "read_required")
        self.assertTrue(all("sha256" in f and "content" not in f for f in block["files"]))
        self.assertEqual(self.call("PreInvocation"), {})

    def test_turn1_pre_invocation_at_step_one_does_not_double_inject(self):
        start = self.call("SessionStart")
        self.assertEqual(len(start["injectSteps"]), 2)
        # Real Antigravity Turn-1 PreInvocation sends initialNumSteps=1 after SessionStart.
        self.assertEqual(self.call("PreInvocation", initialNumSteps=1), {})
        self.assertEqual(self.call("PreInvocation", initialNumSteps=4), {})
        # A genuine rewind back to step 0 still restores both startup steps.
        self.assertEqual(self.call("PreInvocation", initialNumSteps=0), start)
        self.assertEqual(self.call("PreInvocation", initialNumSteps=2), {})

    def test_conversation_reminder_runs_once_per_user_message_not_per_model_step(self):
        expected_reminder = {"injectSteps": [{"systemMessage": {"systemMessage": REMINDER}}]}
        # SessionStart delivers Project Direction + operations pointer, without the reminder.
        start = self.call("SessionStart")
        self.assertEqual(len(start["injectSteps"]), 2)
        start_msg = start["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertNotIn(REMINDER, start_msg)

        # First user message: invocationNum=0 gets only the reminder (no full Project Direction).
        turn1_step0 = self.call("PreInvocation", invocationNum=0, initialNumSteps=1,
                                lastUserInput="first question")
        self.assertEqual(turn1_step0, expected_reminder)
        self.assertNotIn(BLOCK_START, turn1_step0["injectSteps"][0]["systemMessage"]["systemMessage"])
        # Later model steps in the same user turn emit nothing.
        self.assertEqual(self.call("PreInvocation", invocationNum=1, initialNumSteps=5,
                                   lastUserInput="first question"), {})
        self.assertEqual(self.call("PreInvocation", invocationNum=2, initialNumSteps=8,
                                   lastUserInput="first question"), {})

        # Follow-up user message: invocationNum=0 gets only the reminder again.
        turn2_step0 = self.call("PreInvocation", invocationNum=0, initialNumSteps=10,
                                lastUserInput="follow-up")
        self.assertEqual(turn2_step0, expected_reminder)
        self.assertEqual(self.call("PreInvocation", invocationNum=1, initialNumSteps=13,
                                   lastUserInput="follow-up"), {})

        # Identical follow-up user message still gets the reminder at invocationNum=0.
        turn3_step0 = self.call("PreInvocation", invocationNum=0, initialNumSteps=15,
                                lastUserInput="follow-up")
        self.assertEqual(turn3_step0, expected_reminder)
        self.assertEqual(self.call("PreInvocation", invocationNum=1, initialNumSteps=18,
                                   lastUserInput="follow-up"), {})

        # Non-int invocationNum values (including bool False == 0) never trigger the reminder.
        for bad in (False, "0", None):
            with self.subTest(invocationNum=bad):
                self.assertEqual(self.call("PreInvocation", invocationNum=bad, initialNumSteps=20), {})

        # When context changes on a new user message, the updated block carries the reminder once.
        private = self.source.parent.parent / "PREFERENCES.md"
        private.write_text("updated defaults")
        changed = self.call("PreInvocation", invocationNum=0, initialNumSteps=22,
                            lastUserInput="after prefs edit")
        self.assertEqual(len(changed["injectSteps"]), 1)
        changed_msg = changed["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertEqual(parse_block(changed_msg)["preferences"]["content"], "updated defaults")
        self.assertTrue(changed_msg.endswith("\n\n" + REMINDER))
        self.assertEqual(changed_msg.count(REMINDER), 1)
        self.assertEqual(self.call("PreInvocation", invocationNum=1, initialNumSteps=25,
                                   lastUserInput="after prefs edit"), {})

        # Rewind to step 0 on a new user message restores startup steps with the reminder once.
        rewound = self.call("PreInvocation", invocationNum=0, initialNumSteps=0,
                            lastUserInput="rewound turn")
        self.assertEqual(len(rewound["injectSteps"]), 2)
        rewound_msg = rewound["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertTrue(rewound_msg.endswith("\n\n" + REMINDER))
        self.assertEqual(rewound_msg.count(REMINDER), 1)
        self.assertIn("operations", rewound["injectSteps"][1]["systemMessage"]["systemMessage"])

    def test_pretooluse_covers_read_file_and_delegate_task_target_rules(self):
        other = self.base / "other-repo"
        other.mkdir()
        subprocess.run(["git", "init", "-q", str(other)], check=True)
        (other / "AGENTS.md").write_text("# Target repo rules\n")
        self.call("SessionStart")
        delegate = {
            "id": "tool-1",
            "name": "mcp_t3-code_delegate_task",
            "args": {"workspaceStrategy": {"type": "existing_worktree", "worktreePath": str(other)}},
        }
        denied = self.call("PreToolUse", toolCall=delegate)
        self.assertEqual(denied["decision"], "deny")
        self.assertIn(str(other / "AGENTS.md"), denied["reason"])
        # Partial read_file (with StartLine/EndLine) must not satisfy full-read TargetRules.
        partial = self.call("PreToolUse", toolCall={
            "id": "tool-2", "name": "read_file",
            "args": {"Path": str(other / "AGENTS.md"), "StartLine": 1, "EndLine": 1},
        })
        self.assertEqual(partial, {"decision": "allow"})
        self.assertEqual(self.call("PreToolUse", toolCall=delegate)["decision"], "deny")
        # Full read_file records target rules read and unblocks delegation.
        full_read = self.call("PreToolUse", toolCall={
            "id": "tool-3", "name": "read_file",
            "args": {"Path": str(other / "AGENTS.md")},
        })
        self.assertEqual(full_read, {"decision": "allow"})
        self.assertEqual(self.call("PreToolUse", toolCall=delegate), {"decision": "allow"})

    def test_native_deny_and_allow_preserve_the_host_permission_decision(self):
        record = "\n".join(f"{key}: supplied" for key in
                           ("Requirements and who asked", "Deleted", "Bottleneck", "Checked myself"))
        (self.project / "body").write_text(record)

        def gate(command, **fields):
            return self.call("PreToolUse", toolCall={"id": "tool", "name": "run_command",
                             "args": {"CommandLine": command}}, **fields)

        for command in ("gh issue create", "gh pr create", "gh api repos/me/repo/issues -f title=x",
                        "gh api repos/me/repo/pulls -X POST"):
            with self.subTest(command=command):
                result = gate(command)
                self.assertEqual(result["decision"], "deny")
                self.assertIn("Requirements and who asked", result["reason"])
        self.assertEqual(gate("gh issue create --body-file body"), {"decision": "allow"})
        self.assertEqual(gate("gh issue create --body-file body", cwd="")["decision"], "deny")
        self.assertEqual(gate("git status", cwd=""), {"decision": "allow"})
        self.assertEqual(self.call("PreToolUse", raw="{")["decision"], "deny")
        self.assertEqual(self.call("PreToolUse", toolCall={"name": "run_command", "args": {}})
                         ["decision"], "deny")

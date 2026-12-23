#!/usr/bin/env python3
"""Node seam proof that the OpenCode plugin transports the loader payload
on both OpenCode plugin APIs."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.direction_block import REMINDER

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "opencode/agentsmd-project-direction.js"
LOADER = ROOT / "bin/project-direction"
ROUTING = ROOT / "bin/operations-routing"
NODE = shutil.which("node")
LOG_PREFIX = "agentsmd-project-direction:"
# OpenCode 1.x calls `server`; OpenCode 2.x calls `setup`.
APIS = ("v1", "v2")
DRIVER = """
import { pathToFileURL } from "node:url";

const [modulePath, directory, calls, api] = process.argv.slice(2);
const module = await import(pathToFileURL(modulePath).href);
const plugin = module.default;
let system = [];
let synthetic = [];
let hooksRegistered = [];
if (api === "v2") {
  // OpenCode 2.x: setup registers prompt/tool hooks; SessionStart context is
  // stored once via session.synthetic rather than injected into input.system.
  const registered = {};
  const activeMessages = [];
  const hook = (domain) => async (name, callback) => {
    const key = `${domain}.${name}`;
    hooksRegistered.push(key);
    registered[key] = callback;
    return { dispose: async () => {} };
  };
  const events = {
    [Symbol.asyncIterator]: () => ({
      next: () => new Promise(() => {}),
      return: async () => ({ done: true }),
    }),
  };
  const cleanup = await plugin.setup({
    location: { directory, project: { directory } },
    session: {
      hook: hook("session"),
      context: async () => activeMessages.slice(),
      synthetic: async (input) => {
        const stored = {
          id: input.id || `msg_syn_${synthetic.length + 1}`,
          type: "synthetic",
          sessionID: input.sessionID,
          text: input.text,
          metadata: input.metadata,
          delivery: input.delivery,
          resume: input.resume,
        };
        synthetic.push(stored);
        activeMessages.push(stored);
        return stored;
      },
    },
    tool: { hook: hook("tool") },
    event: { subscribe: () => events },
  });
  const request = {
    sessionID: "ses_fixture",
    system: [{ type: "text", text: "host" }],
    messages: [],
  };
  for (let call = 0; call < Number(calls); call += 1) {
    if (registered["session.prompt"]) {
      await registered["session.prompt"]({
        sessionID: "ses_fixture",
        messageID: `msg_user_${call + 1}`,
        prompt: { text: `turn ${call + 1}` },
        delivery: "steer",
      });
    }
    request.messages = activeMessages.map((m) => ({
      id: m.id,
      role: "user",
      content: [{ type: "text", text: m.text }],
      ...(m.metadata ? { metadata: m.metadata } : {}),
    }));
    if (registered["session.context"]) {
      await registered["session.context"](request);
    }
  }
  const added = request.system.slice(1);
  if (added.some((part) => part.type !== "text" || Object.keys(part).length !== 2)) {
    throw new Error("unexpected system part shape: " + JSON.stringify(added));
  }
  system = added.map((part) => part.text);
  if (typeof cleanup === "function") {
    await cleanup();
  }
} else {
  // OpenCode 1.x: server returns hooks; the transform edits system strings.
  const hooks = await plugin.server({ directory, worktree: directory });
  const output = { system: [] };
  for (let call = 0; call < Number(calls); call += 1) {
    await hooks["experimental.chat.system.transform"](
      { sessionID: "ses_fixture", model: { id: "fixture" } },
      output,
    );
  }
  system = output.system;
}
process.stdout.write(JSON.stringify({
  system,
  synthetic,
  hooksRegistered,
  id: plugin.id,
  supported: plugin.supportedOpenCodeVersions,
  exports: Object.fromEntries(
    Object.entries(module).map(([name, value]) => [name, typeof value]),
  ),
  members: Object.fromEntries(
    Object.entries(plugin).map(([name, value]) => [name, typeof value]),
  ),
}));
"""


@unittest.skipIf(NODE is None, "node is not on PATH; the OpenCode plugin seam needs it")
class OpenCodePluginTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name).resolve()
        self.driver = self.base / "driver.mjs"
        self.driver.write_text(DRIVER, encoding="utf-8")
        self.outside = self.base / "outside"
        self.outside.mkdir()
        self.repository = self.base / "repository"
        self.repository.mkdir()
        for name, content in (
            ("VISION.md", "# Vision\n\nMake agent work purposeful.\n"),
            ("MISSION.md", "# Mission\n\nTurn direction into delivery.\n"),
            ("OBJECTIVE.md", "# Objective\n\nShip Project Direction now.\n"),
        ):
            (self.repository / name).write_text(content, encoding="utf-8")
        self.git("init", "--quiet", ".")
        self.git("config", "user.name", "AgentsMD Tests")
        self.git("config", "user.email", "agentsmd-tests@example.invalid")
        self.git("add", "VISION.md", "MISSION.md", "OBJECTIVE.md")
        self.git("commit", "--quiet", "-m", "Add Project Direction")
        config = self.base / "opencode"
        config.mkdir()
        source = self.base / "release/global/AGENTS.md"
        source.parent.mkdir(parents=True)
        source.write_text("# Agents\n\nCanonical contract fixture.\n", encoding="utf-8")
        (config / "AGENTS.md").symlink_to(source)
        self.environment = {
            **os.environ,
            "HOME": str(self.base / "home"),
            "XDG_CONFIG_HOME": str(self.base / "xdg"),
            "OPENCODE_CONFIG_DIR": str(config),
            "AGENTSMD_PROJECT_DIRECTION_DATA": str(self.base / "plugin-data"),
        }
        (self.base / "home").mkdir()

    def git(self, *arguments: str) -> str:
        result = subprocess.run(
            ["git", "-C", str(self.repository), *arguments],
            check=True,
            capture_output=True,
            text=True,
        )
        return result.stdout.strip()

    def transform(self, directory: Path, module: Path = PLUGIN, calls: int = 1, api: str = "v1"):
        result = subprocess.run(
            # Bun runs OpenCode plugins; the flag only silences Node module notices.
            [NODE, "--no-warnings", str(self.driver), str(module), str(directory), str(calls), api],
            capture_output=True,
            text=True,
            env=self.environment,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout), result.stderr

    def loaded_context(self, directory: Path, session_id: str = "ses_fixture") -> str:
        result = subprocess.run(
            [str(LOADER), "hook", "--host", "opencode"],
            input=json.dumps(
                {
                    "hook_event_name": "SessionStart",
                    "cwd": str(directory),
                    "session_id": session_id,
                }
            ),
            capture_output=True,
            text=True,
            env=self.environment,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]

    def routing_context(self) -> str:
        result = subprocess.run([str(ROUTING)], capture_output=True, text=True, check=True)
        return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]

    def test_triad_repository_payload_reaches_the_system_prompt(self) -> None:
        for api in APIS:
            with self.subTest(api=api):
                self.check_triad_payload(api)

    def check_triad_payload(self, api: str) -> None:
        report, stderr = self.transform(self.repository, api=api)
        self.assertNotIn(LOG_PREFIX, stderr)
        expected_direction = self.loaded_context(self.repository)
        expected_routing = self.routing_context()
        if api == "v2":
            self.assertEqual(report["system"], [])
            self.assertEqual(len(report["synthetic"]), 1)
            stored = report["synthetic"][0]
            self.assertIs(stored["resume"], False)
            self.assertEqual(stored["delivery"], "steer")
            self.assertEqual(stored["metadata"], {"agentsmd": {"kind": "session-start"}})
            self.assertEqual(stored["text"], f"{expected_direction}\n\n{expected_routing}")
            direction_text = stored["text"]
        else:
            self.assertEqual(len(report["system"]), 2)
            self.assertEqual(report["system"][0], expected_direction)
            self.assertEqual(report["system"][1], expected_routing)
            self.assertIn("operations/SKILL.md", report["system"][1])
            direction_text = report["system"][0]
        payload = json.loads(direction_text.splitlines()[1])
        self.assertEqual(payload["status"], "ready")
        self.assertEqual(payload["repository_root"], str(self.repository))
        self.assertIn("Make agent work purposeful.", direction_text)
        # The conversation reminder (#201) closes the loader context once.
        self.assertIn("\n\n" + REMINDER, direction_text)
        self.assertEqual(direction_text.count(REMINDER), 1)

    def test_directory_outside_a_repository_carries_the_loader_verdict(self) -> None:
        for api in APIS:
            with self.subTest(api=api):
                self.check_outside(api)

    def check_outside(self, api: str) -> None:
        report, stderr = self.transform(self.outside, api=api)
        self.assertNotIn(LOG_PREFIX, stderr)
        expected_direction = self.loaded_context(self.outside)
        expected_routing = self.routing_context()
        if api == "v2":
            self.assertEqual(report["system"], [])
            self.assertEqual(len(report["synthetic"]), 1)
            self.assertEqual(
                report["synthetic"][0]["text"],
                f"{expected_direction}\n\n{expected_routing}",
            )
            direction_text = report["synthetic"][0]["text"]
        else:
            self.assertEqual(len(report["system"]), 2)
            self.assertEqual(report["system"][0], expected_direction)
            self.assertEqual(report["system"][1], expected_routing)
            direction_text = report["system"][0]
        payload = json.loads(direction_text.splitlines()[1])
        self.assertEqual(payload["status"], "not_in_repository")
        self.assertNotIn("files", payload)
        self.assertNotIn("Make agent work purposeful.", direction_text)

    def test_default_export_serves_both_plugin_apis(self) -> None:
        # OpenCode 2.x requires a default object with `id` and `setup`, and
        # rejects a function default; OpenCode 1.x loads `{id, server}` from the
        # default export alone. Any other export would be a second 1.x plugin.
        report, stderr = self.transform(self.repository, calls=0)
        self.assertNotIn(LOG_PREFIX, stderr)
        self.assertEqual(report["system"], [])
        self.assertEqual(report["exports"], {"default": "object"})
        self.assertEqual(report["id"], "agentsmd-project-direction")
        self.assertEqual(report["members"]["server"], "function")
        self.assertEqual(report["members"]["setup"], "function")
        self.assertNotIn("tui", report["members"])
        self.assertIn("1.18.32", report["supported"])
        self.assertIn("2.3.2", report["supported"])

    def test_installed_link_resolves_the_canonical_loader(self) -> None:
        plugins = self.base / "opencode/plugins"
        plugins.mkdir()
        link = plugins / PLUGIN.name
        link.symlink_to(PLUGIN)
        for api in APIS:
            with self.subTest(api=api):
                report, stderr = self.transform(self.repository, module=link, api=api)
                self.assertNotIn(LOG_PREFIX, stderr)
                if api == "v2":
                    self.assertEqual(report["system"], [])
                    self.assertEqual(
                        [m["text"] for m in report["synthetic"]],
                        [f"{self.loaded_context(self.repository)}\n\n{self.routing_context()}"],
                    )
                else:
                    self.assertEqual(
                        report["system"],
                        [self.loaded_context(self.repository), self.routing_context()],
                    )

    def test_setup_without_session_and_tool_hooks_registers_nothing(self) -> None:
        # OpenCode 1.x also calls `setup`, with a context lacking session and
        # tool hooks; `server` covers 1.x, so setup must be a silent no-op.
        driver = self.base / "reduced.mjs"
        driver.write_text(
            "import { pathToFileURL } from 'node:url';\n"
            "const plugin = (await import(pathToFileURL(process.argv[2]).href)).default;\n"
            "const result = await plugin.setup({ options: {}, agent: {}, skill: {} });\n"
            "process.stdout.write(String(result));\n",
            encoding="utf-8",
        )
        result = subprocess.run(
            [NODE, "--no-warnings", str(driver), str(PLUGIN)],
            capture_output=True, text=True, env=self.environment, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "undefined")
        self.assertEqual(result.stderr, "")

    def test_unreachable_loader_leaves_the_system_prompt_unchanged(self) -> None:
        detached = self.base / "detached/agentsmd-project-direction.js"
        detached.parent.mkdir()
        shutil.copyfile(PLUGIN, detached)
        for api in APIS:
            with self.subTest(api=api):
                report, stderr = self.transform(self.repository, module=detached, api=api)
                self.assertEqual(report["system"], [])
                self.assertEqual(report["synthetic"], [])
                self.assertIn(LOG_PREFIX, stderr)

    def test_failing_loader_leaves_the_system_prompt_unchanged_and_logs_once(self) -> None:
        clone = self.base / "clone"
        (clone / "bin").mkdir(parents=True)
        (clone / "opencode").mkdir()
        loader = clone / "bin/project-direction"
        # Drain spawnSync's JSON input before exiting so the status is observable.
        loader.write_text("#!/bin/sh\ncat >/dev/null || exit 1\nexit 3\n", encoding="utf-8")
        loader.chmod(0o755)
        module = clone / "opencode/agentsmd-project-direction.js"
        shutil.copyfile(PLUGIN, module)
        for api in APIS:
            with self.subTest(api=api):
                report, stderr = self.transform(self.repository, module=module, calls=2, api=api)
                self.assertEqual(report["system"], [])
                self.assertEqual(report["synthetic"], [])
                # One line for Project Direction and one for the missing routing command.
                lines = stderr.splitlines()
                self.assertEqual(len(lines), 2, stderr)
                self.assertIn("status 3", lines[0])
                self.assertIn("operations pointer was not loaded", lines[1])

    def test_routing_recovers_after_transient_failure(self):
        module = self.base / "clone/opencode" / PLUGIN.name
        module.parent.mkdir(parents=True)
        shutil.copyfile(PLUGIN, module)
        routing = self.base / "clone/bin/operations-routing"
        routing.parent.mkdir()
        routing.write_text("""#!/bin/sh
if ! test -f "$0.ready"; then
    touch "$0.ready"
    exit 1
fi
echo '{"hookSpecificOutput":{"additionalContext":"recovered"}}'
""")
        routing.chmod(0o755)
        for api in APIS:
            with self.subTest(api=api):
                ready = self.base / "clone/bin/operations-routing.ready"
                if ready.exists():
                    ready.unlink()
                report, stderr = self.transform(self.repository, module=module, calls=2, api=api)
                if api == "v2":
                    self.assertEqual(report["system"], [])
                    self.assertEqual([m["text"] for m in report["synthetic"]], ["recovered"])
                else:
                    self.assertEqual(report["system"], ["recovered"])
                self.assertEqual(stderr.count("operations pointer"), 1)

    def test_one_session_keeps_the_same_system_bytes_across_a_commit(self) -> None:
        # OpenCode 1.x keeps system prompt bytes stable within a process;
        # a fresh loader call after the commit is the independent oracle.
        before = self.git("rev-parse", "HEAD")
        process, ask = self.session_plugin_v1()
        try:
            first = ask("ses_before")
            note = self.repository / "note-v1.txt"
            note.write_text("mid-session\n", encoding="utf-8")
            self.git("add", note.name)
            self.git("commit", "--quiet", "-m", "Mid-session commit v1")
            after = self.git("rev-parse", "HEAD")
            second = ask("ses_before")
            other = ask("ses_after")
        finally:
            if process.stdin is not None:
                process.stdin.close()
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)
            if process.stdout is not None:
                process.stdout.close()
            if process.stderr is not None:
                process.stderr.close()
        self.assertNotEqual(before, after)
        self.assertEqual(second, first)
        self.assertEqual(json.loads(first[0].splitlines()[1])["git"]["head"], before)
        fresh = [
            self.loaded_context(self.repository, "ses_after"),
            self.routing_context(),
        ]
        self.assertEqual(other, fresh)
        self.assertEqual(json.loads(other[0].splitlines()[1])["git"]["head"], after)
        self.assertNotEqual(other[0], first[0])

    def session_plugin_v1(self):
        driver = self.base / "stable-v1.mjs"
        driver.write_text(
            "import { writeSync } from 'node:fs';\n"
            "import { pathToFileURL } from 'node:url';\n"
            "import { createInterface } from 'node:readline';\n"
            "const [modulePath, directory] = process.argv.slice(2);\n"
            "const plugin = (await import(pathToFileURL(modulePath).href)).default;\n"
            "const hooks = await plugin.server({ directory, worktree: directory });\n"
            "const invoke = async (sessionID) => {\n"
            "  const output = { system: [] };\n"
            "  await hooks['experimental.chat.system.transform'](\n"
            "    { sessionID, model: { id: 'fixture' } }, output);\n"
            "  return output.system;\n"
            "};\n"
            "const lines = createInterface({ input: process.stdin });\n"
            "for await (const line of lines) {\n"
            "  const sessionID = line.trim();\n"
            "  if (!sessionID) continue;\n"
            "  writeSync(1, JSON.stringify(await invoke(sessionID)) + '\\n');\n"
            "}\n",
            encoding="utf-8",
        )
        process = subprocess.Popen(
            [NODE, "--no-warnings", str(driver), str(PLUGIN), str(self.repository)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=self.environment,
        )

        def ask(session_id: str) -> list[str]:
            assert process.stdin is not None and process.stdout is not None
            process.stdin.write(session_id + "\n")
            process.stdin.flush()
            line = process.stdout.readline()
            self.assertTrue(line, process.stderr.read() if process.poll() is not None else "plugin returned no system text")
            return json.loads(line)

        return process, ask

    def run_v2_server(self, store_path: Path, actions: list[dict]) -> dict:
        """Run one OpenCode 2.x process against a persistent JSON session store."""
        driver = self.base / "opencode2-server.mjs"
        driver.write_text(
            "import { existsSync, readFileSync, writeFileSync } from 'node:fs';\n"
            "import { pathToFileURL } from 'node:url';\n"
            "const [modulePath, directory, storePath, actionsJson] = process.argv.slice(2);\n"
            "const actions = JSON.parse(actionsJson);\n"
            "const store = existsSync(storePath)\n"
            "  ? JSON.parse(readFileSync(storePath, 'utf8'))\n"
            "  : { sessions: {}, syntheticCalls: 0 };\n"
            "const getSession = (id) => {\n"
            "  if (!store.sessions[id]) store.sessions[id] = { active: [], inbox: [] };\n"
            "  return store.sessions[id];\n"
            "};\n"
            "const registered = {};\n"
            "const hook = (domain) => async (name, callback) => {\n"
            "  registered[`${domain}.${name}`] = callback;\n"
            "  return { dispose: async () => {} };\n"
            "};\n"
            "let emitEvent = null;\n"
            "const events = {\n"
            "  [Symbol.asyncIterator]: () => ({\n"
            "    next: () => new Promise((resolve) => { emitEvent = (value) => resolve({ value, done: false }); }),\n"
            "    return: async () => ({ done: true }),\n"
            "  }),\n"
            "};\n"
            "const plugin = (await import(pathToFileURL(modulePath).href)).default;\n"
            "const cleanup = await plugin.setup({\n"
            "  location: { directory, project: { directory } },\n"
            "  session: {\n"
            "    hook: hook('session'),\n"
            "    context: async ({ sessionID }) => getSession(sessionID).active.slice(),\n"
            "    synthetic: async (input) => {\n"
            "      store.syntheticCalls += 1;\n"
            "      const ses = getSession(input.sessionID);\n"
            "      const item = {\n"
            "        id: input.id || `msg_syn_${store.syntheticCalls}`,\n"
            "        type: 'synthetic',\n"
            "        sessionID: input.sessionID,\n"
            "        text: input.text,\n"
            "        metadata: input.metadata,\n"
            "        delivery: input.delivery,\n"
            "        resume: input.resume,\n"
            "      };\n"
            "      ses.inbox.push(item);\n"
            "      return item;\n"
            "    },\n"
            "  },\n"
            "  tool: { hook: hook('tool') },\n"
            "  event: { subscribe: () => events },\n"
            "});\n"
            "const requests = [];\n"
            "for (const action of actions) {\n"
            "  const ses = getSession(action.sessionID);\n"
            "  if (action.kind === 'prompt') {\n"
            "    if (registered['session.prompt']) {\n"
            "      await registered['session.prompt']({\n"
            "        sessionID: action.sessionID,\n"
            "        messageID: action.messageID,\n"
            "        prompt: { text: action.text },\n"
            "        delivery: action.delivery || 'steer',\n"
            "      });\n"
            "    }\n"
            "    if (action.promote !== false) {\n"
            "      while (ses.inbox.length > 0) ses.active.push(ses.inbox.shift());\n"
            "      ses.active.push({ id: action.messageID, type: 'user', text: action.text });\n"
            "      const request = {\n"
            "        sessionID: action.sessionID,\n"
            "        system: [{ type: 'text', text: 'host' }],\n"
            "        messages: ses.active.map((m) => ({\n"
            "          id: m.id,\n"
            "          role: 'user',\n"
            "          content: [{ type: 'text', text: m.text }],\n"
            "          ...(m.metadata ? { metadata: m.metadata } : {}),\n"
            "        })),\n"
            "      };\n"
            "      if (registered['session.context']) {\n"
            "        await registered['session.context'](request);\n"
            "      }\n"
            "      requests.push(request);\n"
            "    }\n"
            "  } else if (action.kind === 'compact') {\n"
            "    ses.active = [{ id: 'msg_compact', type: 'compaction', text: 'summary' }];\n"
            "    ses.inbox = [];\n"
            "    if (emitEvent) {\n"
            "      emitEvent({ type: 'session.compaction.ended', data: { sessionID: action.sessionID } });\n"
            "      await new Promise((resolve) => setTimeout(resolve, 10));\n"
            "    }\n"
            "  } else if (action.kind === 'model_call') {\n"
            "    if (action.appendMessage) ses.active.push(action.appendMessage);\n"
            "    const request = {\n"
            "      sessionID: action.sessionID,\n"
            "      system: [{ type: 'text', text: 'host' }],\n"
            "      messages: ses.active.map((m) => ({\n"
            "        id: m.id,\n"
            "        role: m.role || 'user',\n"
            "        content: [{ type: 'text', text: m.text }],\n"
            "        ...(m.metadata ? { metadata: m.metadata } : {}),\n"
            "      })),\n"
            "    };\n"
            "    if (registered['session.context']) {\n"
            "      await registered['session.context'](request);\n"
            "    }\n"
            "    requests.push(request);\n"
            "  }\n"
            "}\n"
            "if (typeof cleanup === 'function') await cleanup();\n"
            "writeFileSync(storePath, JSON.stringify(store));\n"
            "process.stdout.write(JSON.stringify({ requests, store }));\n",
            encoding="utf-8",
        )
        result = subprocess.run(
            [NODE, "--no-warnings", str(driver), str(PLUGIN), str(self.repository), str(store_path), json.dumps(actions)],
            capture_output=True,
            text=True,
            env=self.environment,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(LOG_PREFIX, result.stderr)
        return json.loads(result.stdout)

    def test_v2_commit_and_server_restart_leave_prefix_bytes_unchanged_without_duplicate(self) -> None:
        store = self.base / "opencode2-store.json"
        before = self.git("rev-parse", "HEAD")

        # Process 1: start session and run two turns.
        run1 = self.run_v2_server(
            store,
            [
                {"kind": "prompt", "sessionID": "ses_a", "messageID": "msg_u1", "text": "hello"},
                {"kind": "prompt", "sessionID": "ses_a", "messageID": "msg_u2", "text": "follow up"},
            ],
        )
        req1, req2 = run1["requests"]
        self.assertEqual(req1["system"], [{"type": "text", "text": "host"}])
        self.assertEqual(req2["system"], [{"type": "text", "text": "host"}])
        self.assertEqual(run1["store"]["syntheticCalls"], 1)
        self.assertEqual(len(req1["messages"]), 2)
        self.assertEqual(req1["messages"][1]["id"], "msg_u1")
        self.assertEqual(
            json.loads(req1["messages"][0]["content"][0]["text"].splitlines()[1])["git"]["head"],
            before,
        )
        # Prefix before the newest user message on turn 2 equals all of turn 1's request.
        prefix_before_restart = json.dumps({"system": req2["system"], "messages": req2["messages"]}, sort_keys=True)

        # Commit to the repository, then start a brand-new OpenCode 2.x process.
        note = self.repository / "mid-session.txt"
        note.write_text("changed\n", encoding="utf-8")
        self.git("add", note.name)
        self.git("commit", "--quiet", "-m", "Mid-session commit v2")
        after = self.git("rev-parse", "HEAD")
        self.assertNotEqual(before, after)

        run2 = self.run_v2_server(
            store,
            [
                {"kind": "prompt", "sessionID": "ses_a", "messageID": "msg_u3", "text": "after restart"},
                {"kind": "prompt", "sessionID": "ses_b", "messageID": "msg_b1", "text": "new session"},
            ],
        )
        req3, req_new = run2["requests"]
        # No duplicate synthetic message was stored on resume; only ses_b added one.
        self.assertEqual(run2["store"]["syntheticCalls"], 2)
        self.assertEqual(req3["system"], [{"type": "text", "text": "host"}])
        self.assertEqual(req3["messages"][-1]["id"], "msg_u3")
        # Every byte before the newest user message is unchanged across commit + restart.
        prefix_after_restart = json.dumps({"system": req3["system"], "messages": req3["messages"][:-1]}, sort_keys=True)
        self.assertEqual(prefix_after_restart, prefix_before_restart)
        # A fresh session started after the commit gets the new HEAD.
        self.assertEqual(len(req_new["messages"]), 2)
        self.assertEqual(
            json.loads(req_new["messages"][0]["content"][0]["text"].splitlines()[1])["git"]["head"],
            after,
        )

    def test_v2_compaction_delivers_fresh_context_on_next_prompt(self) -> None:
        store = self.base / "opencode2-compact.json"
        before = self.git("rev-parse", "HEAD")

        # Turn 1, then commit, then compact in the same process, then turn 2 and turn 3.
        run1 = self.run_v2_server(
            store,
            [{"kind": "prompt", "sessionID": "ses_c", "messageID": "msg_c1", "text": "first"}],
        )
        self.assertEqual(run1["store"]["syntheticCalls"], 1)

        note = self.repository / "after-compact.txt"
        note.write_text("compacted\n", encoding="utf-8")
        self.git("add", note.name)
        self.git("commit", "--quiet", "-m", "Commit before compaction")
        after = self.git("rev-parse", "HEAD")
        self.assertNotEqual(before, after)

        run2 = self.run_v2_server(
            store,
            [
                {"kind": "compact", "sessionID": "ses_c"},
                {"kind": "prompt", "sessionID": "ses_c", "messageID": "msg_c2", "text": "after compact"},
                {"kind": "prompt", "sessionID": "ses_c", "messageID": "msg_c3", "text": "turn after"},
            ],
        )
        self.assertEqual(run2["store"]["syntheticCalls"], 2)
        req_after, req_later = run2["requests"]
        # Post-compaction synthetic message lands before msg_c2 with the new HEAD.
        self.assertEqual(req_after["messages"][-1]["id"], "msg_c2")
        syn_msg = req_after["messages"][-2]
        self.assertEqual(syn_msg["metadata"], {"agentsmd": {"kind": "session-start"}})
        self.assertEqual(
            json.loads(syn_msg["content"][0]["text"].splitlines()[1])["git"]["head"],
            after,
        )
        # No duplicate on the turn after post-compaction delivery.
        self.assertEqual(len(req_later["messages"]), len(req_after["messages"]) + 1)

    def test_v2_auto_compaction_mid_turn_reaches_immediate_model_call(self) -> None:
        store = self.base / "opencode2-autocompact.json"
        before = self.git("rev-parse", "HEAD")

        # Turn 1 stores initial synthetic message, then mid-turn auto-compaction
        # continues straight into model calls without firing session.hook("prompt").
        run1 = self.run_v2_server(
            store,
            [
                {"kind": "prompt", "sessionID": "ses_ac", "messageID": "msg_ac1", "text": "start"},
            ],
        )
        self.assertEqual(run1["store"]["syntheticCalls"], 1)

        note = self.repository / "auto-compact.txt"
        note.write_text("mid-turn\n", encoding="utf-8")
        self.git("add", note.name)
        self.git("commit", "--quiet", "-m", "Commit before auto-compaction")
        after = self.git("rev-parse", "HEAD")
        self.assertNotEqual(before, after)

        run2 = self.run_v2_server(
            store,
            [
                {"kind": "compact", "sessionID": "ses_ac"},
                {"kind": "model_call", "sessionID": "ses_ac"},
                {
                    "kind": "model_call",
                    "sessionID": "ses_ac",
                    "appendMessage": {"id": "msg_asst", "role": "assistant", "text": "tool result"},
                },
                {"kind": "prompt", "sessionID": "ses_ac", "messageID": "msg_ac2", "text": "next user turn"},
            ],
        )
        req_step1, req_step2, req_next_prompt = run2["requests"]
        # Immediate post-auto-compaction model call receives Project Direction + routing
        # without mutating system or calling session.synthetic during the model call.
        self.assertEqual(req_step1["system"], [{"type": "text", "text": "host"}])
        step1_texts = [p["text"] for m in req_step1["messages"] for p in m["content"]]
        pd_step1 = [t for t in step1_texts if "AGENTSMD_PROJECT_DIRECTION_V1" in t]
        self.assertEqual(len(pd_step1), 1)
        self.assertIn("operations/SKILL.md", pd_step1[0])
        self.assertEqual(json.loads(pd_step1[0].splitlines()[1])["git"]["head"], after)
        # Second model call in the same post-compaction turn keeps the exact same bytes.
        self.assertEqual(req_step2["messages"][0], req_step1["messages"][0])
        # Next user prompt stores the synthetic message once and stops ephemeral fallback.
        self.assertEqual(run2["store"]["syntheticCalls"], 2)
        next_texts = [p["text"] for m in req_next_prompt["messages"] for p in m["content"]]
        pd_next = [t for t in next_texts if "AGENTSMD_PROJECT_DIRECTION_V1" in t]
        self.assertEqual(len(pd_next), 1)

    def test_v2_queued_prompts_before_promotion_store_once(self) -> None:
        store = self.base / "opencode2-queued.json"
        run = self.run_v2_server(
            store,
            [
                {"kind": "prompt", "sessionID": "ses_q", "messageID": "msg_q1", "text": "first", "delivery": "queue", "promote": False},
                {"kind": "prompt", "sessionID": "ses_q", "messageID": "msg_q2", "text": "second", "delivery": "queue", "promote": True},
            ],
        )
        self.assertEqual(run["store"]["syntheticCalls"], 1)
        stored = run["store"]["sessions"]["ses_q"]["active"][0]
        self.assertEqual(stored["delivery"], "queue")
        self.assertIs(stored["resume"], False)


if __name__ == "__main__":
    unittest.main()

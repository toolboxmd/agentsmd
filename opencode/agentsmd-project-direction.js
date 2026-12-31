/**
 * Deliver AgentsMD Project Direction to OpenCode.
 *
 * The plugin transports the canonical loader's payload without adding policy.
 * It runs `bin/project-direction hook --host opencode` beside this file with a
 * synthetic SessionStart input, plus the operations pointer from the same
 * response (falling back to `bin/operations-routing` for older or unavailable
 * loaders).
 *
 * OpenCode 2.x (`setup`): stores the payload once per session (and once after
 * compaction) as a synthetic message via `session.synthetic` from the `prompt`
 * hook, so it lands before the user's message and never mutates `input.system`
 * or earlier prompt tokens across commits or server restarts.
 *
 * OpenCode 1.x (`server`): appends the payload to `output.system` and reuses
 * the first successful payload for a session id byte for byte in this process.
 *
 * Any failure leaves the prompt unchanged and logs one line, and a later call
 * may still deliver the first success.
 *
 * One default export serves both plugin APIs. OpenCode 1.x loads `{id, server}`
 * and calls `server`; OpenCode 2.x loads `{id, setup}`, calls `setup` and
 * ignores `server`.
 */

import { spawnSync } from "node:child_process";
import { realpathSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

// The OpenCode versions this plugin was proved on. The 1.x hooks are
// experimental and the bounded run adapter pins 1.18.32. The plugin context
// exposes no harness version, so the list is documentation, not a runtime gate.
const SUPPORTED_OPENCODE_VERSIONS = Object.freeze(["1.18.32", "1.19.6", "2.3.2"]);
const PLUGIN_ID = "agentsmd-project-direction";

const LOG_PREFIX = "agentsmd-project-direction:";
const LOADER = ["bin", "project-direction"];
const ROUTING = ["bin", "operations-routing"];
const SPAWN_OPTIONS = {
  encoding: "utf8",
  maxBuffer: 1048576,
  timeout: 10000,
  killSignal: "SIGKILL",
};

let reported = false;
// SessionStart includes live Git facts such as git.head.sha. Rebuilding it on
// every model call rewrites the system prompt and drops the local prefix cache.
// Nothing in OpenCode reads a refreshed HEAD from this text; agents inspect Git
// themselves. Keep the first successful delivery per session id.
const deliveredContext = new Map();

function report(detail) {
  if (reported) {
    return;
  }
  reported = true;
  process.stderr.write(
    `${LOG_PREFIX} Project Direction was not loaded (${detail}). Read VISION.md, MISSION.md and OBJECTIVE.md explicitly and in full.\n`,
  );
}

function loaderPath(command = LOADER) {
  // realpath resolves the owned installed link back to its canonical clone,
  // so the plugin always runs the loader of the same AgentsMD revision.
  const self = realpathSync(fileURLToPath(import.meta.url));
  return join(dirname(dirname(self)), ...command);
}

let routing = null;
let routingReported = false;

function loadRouting() {
  if (routing) {
    return routing;
  }
  try {
    const result = spawnSync(loaderPath(ROUTING), [], SPAWN_OPTIONS);
    if (result.error || result.status !== 0) {
      throw result.error || new Error(`routing exited with status ${result.status}`);
    }
    const context = JSON.parse(result.stdout).hookSpecificOutput.additionalContext;
    if (typeof context === "string" && context) {
      routing = context;
    }
  } catch (error) {
    if (routingReported) return null;
    routingReported = true;
    process.stderr.write(
      `${LOG_PREFIX} the operations pointer was not loaded (${error && error.message}).\n`,
    );
  }
  return routing;
}

function sessionKey(given, directory) {
  return typeof given === "string" && given.trim()
    ? given
    : `agentsmd-opencode:${directory}`;
}

function loadContext(directory, sessionID) {
  if (deliveredContext.has(sessionID)) {
    return deliveredContext.get(sessionID);
  }
  const context = readSessionStart(directory, sessionID);
  if (typeof context === "string") {
    deliveredContext.set(sessionID, context);
  }
  return context;
}

function readSessionStart(directory, sessionID) {
  let result;
  try {
    result = spawnSync(loaderPath(), ["hook", "--host", "opencode"], {
      input: JSON.stringify({
        hook_event_name: "SessionStart",
        cwd: directory,
        session_id: sessionID,
      }),
      ...SPAWN_OPTIONS,
    });
  } catch (error) {
    report(`loader unavailable: ${error && error.message}`);
    return null;
  }
  if (result.error) {
    report(`loader unavailable: ${result.error.message}`);
    return null;
  }
  if (result.status !== 0) {
    report(`loader exited with status ${result.status}`);
    return null;
  }
  let output;
  try {
    output = JSON.parse(result.stdout);
  } catch (error) {
    report("loader output was not valid JSON");
    return null;
  }
  if (typeof output?.operationsRouting === "string" && output.operationsRouting) {
    routing = output.operationsRouting;
  }
  const specific = output && output.hookSpecificOutput;
  const context = specific && specific.additionalContext;
  if (typeof context !== "string" || !context) {
    report("loader emitted no additional context");
    return null;
  }
  return context;
}

// Match the loader's _FAST_SHELL_KEYWORDS after stripping shell quoting.
const SHELL_TOOLS = new Set([
  "Bash",
  "bash",
  "shell",
  "local_shell",
  "exec_command",
  "run_terminal_command",
]);
const MAY_GATE = /\b(?:gh|git|AGENTS\.md|(?:ba|z|da|k)?sh|eval|tool_call)\b/;
const LINE_CONT_RE = /(\\+)\r?\n/g;

function toolStrings(value, out = []) {
  if (typeof value === "string") {
    out.push(value);
  } else if (Array.isArray(value)) {
    for (const item of value) toolStrings(item, out);
  } else if (value && typeof value === "object") {
    for (const item of Object.values(value)) toolStrings(item, out);
  }
  return out;
}

function shellCandidate(text) {
  if (MAY_GATE.test(text)) {
    return true;
  }
  if (!text.includes("\\") && !text.includes("'") && !text.includes('"')) {
    return false;
  }
  if (MAY_GATE.test(text.replace(/[\\'"]/g, ""))) {
    return true;
  }
  if (text.includes("\\\n") || text.includes("\\\r\n")) {
    const collapsed = text
      .replace(LINE_CONT_RE, (_, slashes) => (slashes.length % 2 === 1 ? "" : "\n"))
      .replace(/[\\'"]/g, "");
    return MAY_GATE.test(collapsed);
  }
  return false;
}

function elonGate(directory, sessionID, tool, args) {
  const toolName = typeof tool === "string" ? tool : "";
  const isDelegate = /(delegate_task|t3_thread_launch|tool_call)$/.test(toolName);
  if (!isDelegate) {
    const lowerTool = toolName.toLowerCase();
    if (lowerTool === "read" || lowerTool === "read_file") {
      const path = args && (args.file_path || args.filePath || args.path);
      if (typeof path !== "string" || !path.endsWith("AGENTS.md")) {
        return null;
      }
    } else if (SHELL_TOOLS.has(toolName)) {
      const command = args && args.command;
      const strings = toolStrings(command !== undefined ? command : (args ?? {}));
      if (!strings.some(shellCandidate)) {
        return null;
      }
    } else {
      return null;
    }
  }
  let result;
  try {
    result = spawnSync(loaderPath(), ["hook", "--host", "opencode"], {
      input: JSON.stringify({
        hook_event_name: "PreToolUse",
        cwd: directory,
        session_id: sessionID,
        tool_name: tool,
        tool_input: args ?? {},
      }),
      ...SPAWN_OPTIONS,
    });
  } catch (error) {
    return `AgentsMD could not run its Elon check (${error && error.message}); fix the AgentsMD install before creating Issues or PRs.`;
  }
  if (result.error || result.status === null) {
    return `AgentsMD could not run its Elon check (${result.error ? result.error.message : "loader was killed"}); fix the AgentsMD install before creating Issues or PRs.`;
  }
  if (result.status !== 0) {
    return result.stderr.trim() || `AgentsMD blocked this call (loader status ${result.status}).`;
  }
  return null;
}

function sessionEntries(directory, sessionID, useCache = true) {
  const entries = [];
  const loaded = useCache
    ? loadContext(directory, sessionID)
    : readSessionStart(directory, sessionID);
  if (loaded) {
    entries.push(loaded);
  }
  const table = loadRouting();
  if (table) {
    entries.push(table);
  }
  return entries;
}

function isOwnedSessionStart(message) {
  return Boolean(
    message &&
    (message.type === "synthetic" || message.role === "user") &&
    message.metadata &&
    message.metadata.agentsmd &&
    message.metadata.agentsmd.kind === "session-start",
  );
}

function pushText(message, text) {
  if (typeof message.content === "string") {
    message.content = [{ type: "text", text: message.content }];
  } else if (!Array.isArray(message.content)) {
    message.content = [];
  }
  message.content.push({ type: "text", text });
}

// OpenCode 1.x: hooks returned from `server`.
async function server(context) {
  const directory =
    (context && (context.directory || context.worktree)) || process.cwd();
  return {
    "experimental.chat.system.transform": async (input, output) => {
      if (!output || !Array.isArray(output.system)) {
        return;
      }
      output.system.push(
        ...sessionEntries(directory, sessionKey(input && input.sessionID, directory), true),
      );
    },
    "tool.execute.before": async (input, output) => {
      const blocked = elonGate(
        directory,
        sessionKey(input && input.sessionID, directory),
        input && input.tool,
        output && output.args,
      );
      if (blocked) {
        throw new Error(blocked);
      }
    },
  };
}

// OpenCode 2.x: hooks registered from `setup`. SessionStart context is saved
// once per compaction epoch as a stored synthetic message from the `prompt`
// hook (saving during a model call would wake the session for another call),
// leaving `input.system` and earlier prompt tokens unchanged across commits
// and server restarts. A throw in `execute.before` fails the tool call before
// it runs. OpenCode 1.x also calls `setup`, with a context that has no session
// or tool hooks; `server` already covers 1.x, so setup does nothing.
async function setup(context) {
  const session = context && context.session;
  const tool = context && context.tool;
  if (
    !session || typeof session.hook !== "function" ||
    !tool || typeof tool.hook !== "function"
  ) {
    return;
  }
  const location = context.location;
  const directory = (location && location.directory) || process.cwd();
  const admittedInEpoch = new Set();
  const ephemeralContext = new Map();
  const inFlight = new Map();

  let events = null;
  if (context.event && typeof context.event.subscribe === "function") {
    events = context.event.subscribe({ types: ["session.compaction.ended"] })[Symbol.asyncIterator]();
    void (async () => {
      for (let next = await events.next(); !next.done; next = await events.next()) {
        const id = next.value && next.value.data && next.value.data.sessionID;
        if (id) {
          admittedInEpoch.delete(id);
          ephemeralContext.delete(id);
        }
      }
    })().catch(() => undefined);
  }

  async function hasActiveSessionStart(sessionID) {
    if (typeof session.context !== "function") {
      return false;
    }
    const messages = await session.context({ sessionID });
    return Array.isArray(messages) && messages.some(isOwnedSessionStart);
  }

  await session.hook("prompt", async (input) => {
    const rawSessionID = input && typeof input.sessionID === "string"
      ? input.sessionID.trim()
      : "";
    if (!rawSessionID || typeof session.synthetic !== "function") {
      return;
    }
    const previous = inFlight.get(rawSessionID) || Promise.resolve();
    const current = previous.catch(() => undefined).then(async () => {
      try {
        if (await hasActiveSessionStart(rawSessionID)) {
          ephemeralContext.delete(rawSessionID);
          if (events) {
            admittedInEpoch.add(rawSessionID);
          }
          return;
        }
        if (admittedInEpoch.has(rawSessionID)) {
          return;
        }
        let text = ephemeralContext.get(rawSessionID);
        if (!text) {
          const entries = sessionEntries(directory, rawSessionID, false);
          if (entries.length === 0) {
            return;
          }
          text = entries.join("\n\n");
        }
        const delivery = input && input.delivery === "queue" ? "queue" : "steer";
        await session.synthetic({
          sessionID: rawSessionID,
          text,
          metadata: { agentsmd: { kind: "session-start" } },
          delivery,
          resume: false,
        });
        ephemeralContext.delete(rawSessionID);
        if (events) {
          admittedInEpoch.add(rawSessionID);
        }
      } catch (error) {
        report(`synthetic delivery failed: ${error && error.message}`);
      }
    });
    inFlight.set(rawSessionID, current);
    try {
      await current;
    } finally {
      if (inFlight.get(rawSessionID) === current) {
        inFlight.delete(rawSessionID);
      }
    }
  });

  // Fallback for mid-turn auto-compaction: OpenCode 2.x continues straight into
  // the next model call without firing `session.hook("prompt")`, and saving a
  // synthetic message during a model call would wake the session for an extra
  // call. When the stored SessionStart message is present (every normal turn
  // and resume), this hook is a no-op and never touches `input.system`.
  await session.hook("context", (input) => {
    if (!input || !Array.isArray(input.messages)) {
      return;
    }
    if (input.messages.some(isOwnedSessionStart)) {
      return;
    }
    const rawSessionID = typeof input.sessionID === "string" ? input.sessionID.trim() : "";
    if (!rawSessionID) {
      return;
    }
    let text = ephemeralContext.get(rawSessionID);
    if (!text) {
      const entries = sessionEntries(directory, rawSessionID, false);
      if (entries.length === 0) {
        return;
      }
      text = entries.join("\n\n");
      ephemeralContext.set(rawSessionID, text);
    }
    const lastUser = [...input.messages].reverse().find((m) => m && m.role === "user");
    if (lastUser) {
      pushText(lastUser, text);
    } else {
      input.messages.push({ role: "user", content: [{ type: "text", text }] });
    }
  });

  await tool.hook("execute.before", (input) => {
    const blocked = elonGate(
      directory,
      sessionKey(input && input.sessionID, directory),
      input && input.tool,
      input && input.input,
    );
    if (blocked) {
      throw new Error(blocked);
    }
  });

  if (events) {
    return async () => {
      await (events.return && events.return());
    };
  }
}

export default {
  id: PLUGIN_ID,
  server,
  setup,
  supportedOpenCodeVersions: SUPPORTED_OPENCODE_VERSIONS,
};

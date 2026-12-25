"""Point a new session at the operations Skill (Claude Code, OpenCode, Muse).

Emits one SessionStart hook object whose additional context tells the model to
read `skills/operations/SKILL.md` beside this file and the procedure it links,
both in full, before the first edit,
commit, Issue or PR. Issue #174 measured this short pointer against injecting
the whole routing table: it reached the target procedure as often or more on
Claude Code and OpenCode at a fraction of the context. Codex and Grok load the
Skill themselves and do not run this command.
Muse did not discover operations at all before install in planner sessions and
post-install self-loading is unproven, so it gets the Claude/OpenCode pointer
until measured otherwise.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "skills/operations/SKILL.md"


def context() -> str:
    if not SKILL.is_file():
        return (
            f"AgentsMD could not find the operations Skill at {SKILL}. "
            "Invoke the operations Skill before the first edit."
        )
    return (
        "AgentsMD: at the start of every task, and again before each new kind of action "
        "(researching, an experiment, reproducing a defect, the first file edit, a commit, a GitHub "
        f"Issue or a pull request), use the `operations` Skill (or read {SKILL}) and read the "
        "procedure its routing table links for that action, both in full, as its own step. Do this "
        "for small tasks too. Do not re-read `SKILL.md` or a procedure already in this session's "
        "context unless it changed or context compacted; skip `SKILL.md` when a delegated brief "
        "already inlines its complete review or task contract.\n"
    )


def main() -> int:
    json.dump(
        {
            "hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": context(),
            }
        },
        sys.stdout,
    )
    return 0

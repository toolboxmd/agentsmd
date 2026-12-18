
# Project Direction context

Project Direction is the mandatory root triad: `VISION.md` owns the grand and visionary aspirational
long-range destination; `MISSION.md` the present purpose, problem, and strategy,
grounded in what the project does now;
`OBJECTIVE.md` one milestone-level outcome with recognizable completion. The Objective
is narrower than the Mission and broader than an individual request, task, Issue, commit, or PR.

## Load and retain

Honor explicit local opt-outs only for their stated scope. Declare a local
opt-out as a line in root `AGENTS.md` or `CLAUDE.md` (outside fenced code
blocks) with the exact prefix `Project Direction opt-out: <scope>`. When the
triad is absent and that line is present, the loader reports `status: "opted_out"`
with its source path, line number, and scope instead of `uninitialized`; do not
establish the triad for that scope. Otherwise keep all
three complete current files in context at task/subagent start and after context
loss, before discussion, research, planning, specification, Issue creation,
implementation, review, or delivery. Until loaded, the task is not initialized.
Reuse unchanged full contents; memory or a compaction summary is insufficient.
Reread all three in full immediately when any changes or their full contents leave context.

Accept runtime injection only when it supplies the repository root, exact paths,
and all three complete current files (complete delivered sections omit `sha256`;
any `read_required` entry carries `sha256` and requires a full explicit read).
Otherwise locating and fully reading them is the first task action. Where a
harness delivers injection only with the first tool result, such as Grok Build,
the first response has none, so read the triad explicitly and in full until it
arrives.
The committed triad on the intended base is the Project Direction. Uncommitted,
modified, or deleted triad files in a checkout are user-owned drafts: you MUST
NOT discard, overwrite, or stage them without explicit user instruction. Propose
confirmed changes through [project-direction](../index.md) (user confirmation,
then a PR) in a separate workspace when the checkout has local drafts. When
reading explicitly, read the committed version in full (`git show HEAD:OBJECTIVE.md`).
The loader injects `HEAD` versions and lists drafts in `drafts`; a file with no
committed version is injected with `source` `draft` and is unconfirmed, which
still lets a new project initialize.

## Currentness

Before treating loaded direction as confirmed-current, resolve intended base,
`HEAD`, configured upstream, and locally known ahead/behind state. Use sufficient local
remote-tracking evidence; fetch only when current remote state matters and known
information is insufficient. Do not routinely pull. Loaders/hooks inspect local
Git only, without network access or checkout mutation.

If known upstream is ahead or diverged and changes any direction file relative
to `HEAD`, the status is `potentially_stale` and the loader injects those files
from the local upstream ref (`source` `upstream`); the checkout copies are stale.
Reconcile the intended base while preserving user work and reread all three in full before
editing direction. Unknown Git metadata qualifies currentness; it never suppresses
the committed triad.

## Repair and alignment

Invoke [project-direction](../index.md) immediately for absent, unreadable, blank, or oversized
files. Until the user confirms and all three are written and read, only the
procedure's necessary repository/tracker inspection may proceed.

Also invoke it for unresolved placeholders, material contradictions, stale meaning,
Vision reduced to current work, Mission lacking grounded present strategy, an
Objective restating one task/Issue/commit/PR, an achieved/invalidated/abandoned/
reprioritized Objective, or a user request to define, review, or update direction.
Distinguish repository/tracker facts from inference and user choices. Semantic
writes require explicit confirmation: the user's explicit decision of the meaning,
or confirmation of the exact contents, as the procedure's step 5 defines.

Before judging alignment or acting on drift, apply the core `global/AGENTS.md` Project
Direction section. It owns contribution, detour, and strategic confirmation rules.

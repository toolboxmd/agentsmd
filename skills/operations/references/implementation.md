# Implementation

Before tracked mutation, apply the core's orientation, authority, user-work,
and single-writer rules. Record intended base, branch, exclusive workspace,
ownership, and exact starting `HEAD`. Reuse that workspace for continuation
when ownership and availability remain established. A sequential writer needs no
extra worktree. Cleanliness alone proves neither ownership nor availability. Preserve/report ambiguous, dirty, or active state
and select another workspace unless exact ownership and availability are
established. Treat unknown ownership or independence as unsafe. Unsafe overlap
or a moving base stops only the affected writer.

When a planner starts or resumes work in a repository, list its worktrees.
For any worktree whose PR is merged or closed, apply the retirement and
active-writer safety checks in [finalization](finalization.md): you MUST NOT
stop processes or remove a checkout belonging to an active or unknown writer.
Remove, with its branches, only an eligible clean worktree whose writer is
confirmed idle with no queued or pending work and that holds no commits missing
from its remote branch or the base. A commit is not missing when its changes are
already in the base under another SHA, as after a rebase or squash merge; check
this before keeping a worktree. Report any other worktree whose PR is merged or closed to the user,
with its changed files and the change's nature in one line, stating what remains
unmerged and how that was checked, and keep it until the user decides.

Keep the canonical checkout as stable coordination/integration view. Task
worktrees and equivalent checkouts are temporary through Delivery Finalization.
Keep required persistent state, including databases/configuration, outside them;
secrets and databases never belong in Git. Read-only work may share state only
without mutating or interfering. Concurrent mutating Issues need separate
workspaces and disjoint ownership of branch, workspace, and file set. When
lockfiles have not changed, reuse installed dependencies instead of re-running
`pnpm install` or `uv sync` (use `uv run --no-sync` or the existing
`.venv/bin/python`).

## Git and versioning

Resolve the intended base instead of assuming `main`. Fetch when current base
or PR state matters; do not routinely pull, merge, rebase, stash, reset, or
discard. Understand divergence and deliberately include or omit unpublished
commits. Create or reuse one task branch for the Issue or authorized direct task.
Keep commits useful and reviewable.

Every completed tracked deliverable has one SemVer transition before commit:
major for incompatible behavior, minor for compatible capability, patch otherwise.
Read-only work and explicit WIP checkpoints are exempt. Components defer to
[final delivery](delivery.md). Use [version-control](../procedures/version-control/index.md) for canonical version,
mirrors, changelog, commits, tags, and release. Missing policy requires separately
authorized adoption.

Before proof/review, read [verification](verification.md) in full. For delegation,
dependencies, component PRs, or interrupted recovery, read
[orchestration](orchestration.md) in full. Apply the core's execution choice without
creating an Issue or worker for ceremony.

## Engineering method

Search duplicate work by cause, signature, affected version, and concrete existing
artifacts. Similar wording is not sufficient. Use diagnosis when that distinction
or fix ownership is unclear. Do not author a competing patch in another owner's
active scope when the useful next step is evaluating their exact candidate.

For unfamiliar material work, state an observable done condition and what would
falsify it. Capture the relevant baseline before it disappears. Resolve the
riskiest uncertainty first, then sequence units that produce useful evidence.
Keep tightly coupled work under one owner. For each uncertain unit, make the
smallest authorized experiment, inspect the actual artifact, and keep or revise
the result. Inconclusive observations do not pass.

Build only proof support that distinguishes success from failure. Batch related
edits before running tests: run narrow targeted tests during iteration, run the
full test suite or typecheck once before commit or PR, and never re-run an
identical check when its inputs and environment have not changed. If a result
passes suspiciously easily, check that the observer exercised the intended
behavior and artifact. Correct defective gates in a reviewable change; never
weaken acceptance to fit the implementation. Unit checks lead to whole-outcome
verification under the existing proof contract.

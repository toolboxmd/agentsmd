# PR stacks and multi-PR integration

## One final approval PR

For multiple PRs, create an exclusive integration branch from the intended base;
target components there, stack dependencies, and retarget in merge order. Small
tasks use one ordinary PR; local microfix exceptions remain.

Verify protections/CI permit unreleased internal pushes/merges without release,
publication, deployment, or protected impact. Otherwise use [repository setup](repository-setup.md),
never bypass checks. Agents may merge components into integration only after
exact-head/current-base checks and independent [review](verification.md), shown
on GitHub by `review/independent` `success` on the current head, or a recorded
exemption, as defined in [delivery](delivery.md).

The final PR targets the intended base with cumulative diff, component map,
outcome acceptance, combined proof, and independent exact-candidate review.
Component checks alone are insufficient. Apply existing merge approval under
the core's Authority and continuation contract;
[delivery](delivery.md) owns the single version transition. Component Issues stay
open with integration evidence; only the final PR carries closing linkage.
Internal integration is not delivery. After authorized delivery, [finalize](finalization.md).
Other Human Gates remain.

## Dependencies and stack order

Different files alone never prove independence. These dependency rules apply to
Issues in the user's repositories. Keep a dependent Issue natively
blocked until its predecessor publishes a complete review-ready PR at an exact
SHA. Record PR, exact head, proof, and dependency state before clearing only that
blocker. Use native stacking from that SHA when available; otherwise preserve
equivalent exact-base, review, rebase, revalidation, retarget, and merge-order
invariants on an ordinary dependent branch. Independent work may continue.

Fix the earliest layer owning failed acceptance. Checkpoint descendants and cascade
rebase/revalidation after lower-layer changes without losing later work. Merge in
dependency order and
verify automatic rebase/retarget before calling upper layers current. Preserve
exact stack state across interruption and handoff. Report review-ready,
blocker-cleared, stacked, rebased, revalidated, retargeted, and merged separately.

A dependency transfers context as well as order. Relay the exact upstream
artifact, relevant decisions, proof, and remaining limitations to its consumer.
Assign one writer to topology changes, including rebases, retargets, and merge
order. Refresh affected observations after topology changes under the proof
policy; prior branch names alone do not establish current identity.

---
license: MIT
metadata:
  owner: toolboxmd
  origin: cursor/plugins
  origin-skill: pstack/skills/interrogate
  source-revision: b42effe0aa50f59c693d7e2924714e015e00bf7c
---

# Code review

Establish intended behavior, exact base/head, acceptance, scope, and relevant
project rules. Read the diff in full and the surrounding consumers needed to judge
it. Treat the author's explanation and test report as claims to check. Preserve
`operations`' required independent exact-candidate review; this procedure supplies
the method and does not waive that gate or grant merge authority.

Inspect by failure mechanism: behavior (acceptance, defaults, errors,
boundaries), state and lifetime (ownership, cleanup, retries, concurrency),
boundaries (trust, authorization, parsing, compatibility), design, proof, and
delivery scope. Trace paths far enough to prove reachability; an alarming line
without a reaching input or event is a `note`, not a defect, while unchanged
code reachable through a changed caller still counts. In a round 2 or later
review, inspect the commit delta since the previously reviewed SHA and verify
each prior `blocking` finding and its directly affected callers without
re-auditing untouched code unless the fix changed a shared contract; after two
consecutive blocking rounds on the same PR, stop patching in place and return
to the planner.

For high-risk, cross-boundary, or boundary-contract changes, or when
adjudicating disputed findings, read
[review and adjudication](references/review-method.md) in full. For a risky
boundary, API change, or safety claim, also read
[impact analysis](references/impact-analysis.md) in full. For structural
simplification or comments, read
[structure and constraints](references/structure-and-constraints.md) in full.

Use narrow independent lenses when complexity or a real unresolved disagreement
justifies them. All reviewers receive the same relevant intent, candidate, rules,
and proof limits. Follow installed model routing and explicit user choices.
Different opinions do not require different models, and agreement is not proof.

Return findings with location, triggering conditions, reachable path, effect,
and evidence. Label each finding `blocking` (it breaks an acceptance criterion,
loses data, or opens a security hole on a reachable path with a named reaching
input or event that the system's real users, deployment, and data sources can
produce) or `note` (everything else); only `blocking` findings fail the
round. Also report cleared concerns, unproven assumptions, and whether the diff
has grown far past what the Issue needs. A clean review means no `blocking`
finding remains in the inspected scope; it does not prove the absence of every
defect. For implementation work, adjudicate findings and revalidate changes
under `operations`. For review-only work, report findings without modifying the
target.

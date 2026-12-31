# Changelog

All completed repository versions are recorded here. Release entries follow
SemVer and identify one user-consumable repository state.

## [17.16.1] - 2026-12-31

### Changed

- Add shared-host compute caps, stop procedure re-read storms, tighten PreToolUse fast filters, and consolidate cold SessionStart git spawns

## [17.16.0] - 2026-12-31

### Added

- Add act-yourself guidance to the conversation reminder and deliver it once per user message on Antigravity (#354)

## [17.15.3] - 2026-12-30

### Changed

- Require checkpointing and resuming multi-step, long, or costly work in global/AGENTS.md (#355)

## [17.15.2] - 2026-12-30

### Changed

- Remove the Specify exact-key gate; the Specify Cue entry covers spec and parent Issues (#357)

## [17.15.1] - 2026-12-30

### Changed

- Fix the red Muse encoded-output test so it exercises the Muse stdout limit (#340, #347)

## [17.15.0] - 2026-12-24

### Added

- Gate review on local checks, cap review loops at 2 rounds, bound coordinator threads, and prefer bare for closed-question judges (#350)

## [17.14.9] - 2026-12-24

### Changed

- Switch the 8 edit-only ContextMD rules from path to write-path (#348)

## [17.14.8] - 2026-12-23

### Changed

- Deliver OpenCode 2.x SessionStart context once as a stored synthetic message instead of injecting into the system prompt (#345)

## [17.14.7] - 2026-12-21

### Changed

- Verify blocking advice against live numbers and retain usable evaluation data after excluding inspected families.

## [17.14.6] - 2026-12-20

### Changed

- Align follow-up work and PR stacks with project merge authority

## [17.14.5] - 2026-12-18

### Changed

- Resolve instruction contradictions, prune bloat, split orchestration.md, and expand ContextMD on-demand rules (#337)

## [17.14.4] - 2026-12-18

### Changed

- Reduce hook startup work, refresh session caches and check cross-project tool targets.

## [17.14.3] - 2026-12-18

### Changed

- Replace O(N) versionctl tag rev-parse loop and duplicate commit-hook doctor (#332)

## [17.14.2] - 2026-12-18

### Changed

- Fix Antigravity upgrade ownership, Claude-only hook resolution, OpenCode fail-open, and checkout guard safety (#333)

## [17.14.1] - 2026-12-18

### Changed

- Keep cached target AGENTS.md reads valid across unrelated HEAD commits and mention Read/read_file in block hint (#330)

## [17.14.0] - 2026-12-16

### Added

- Optimize hook latency, eliminate Antigravity Turn-1 double injection, compact wire header, support local opt-outs (#275), fix Codex inspect (#291), and add core size cap (#327)

## [17.13.2] - 2026-12-16

### Changed

- Define unfinished in the final reply as only blocked, user-owned or out-of-scope steps, and require doing every other step of the requested outcome first (#323)

## [17.13.1] - 2026-12-16

### Changed

- Require the target repository’s AGENTS.md before gh api writes while allowing reads.

## [17.13.0] - 2026-12-16

### Added

- Require a full AGENTS.md read request before acting in another checkout (#320)

## [17.12.0] - 2026-12-16

### Added

- Let a project's AGENTS.md merge rule replace the default human approval for final PR merges (#298)

## [17.11.10] - 2026-12-16

### Changed

- name unevidenced stops on judged-dead premises as failed rounds

## [17.11.9] - 2026-12-15

### Changed

- Keep the OpenCode SessionStart system text byte-identical for a session, including after a commit (#317).

## [17.11.8] - 2026-12-13

### Changed

- Require a trigger from the system's real use before adding defenses or blocking a review (#315)

## [17.11.7] - 2026-12-11

### Changed

- Require blocking-vs-note bar in reviewer briefs and stop same-area patching after three blocking rounds (#313)

## [17.11.6] - 2026-12-11

### Changed

- Update the conversation reminder to tell agents to check facts within reach and authority before writing unverified, probably, not checked, or I don't know (#201).

## [17.11.5] - 2026-12-10

### Changed

- Honor relayed standing authorization for routine delegated work

## [17.11.4] - 2026-12-10

### Changed

- Isolate shared preferences tests from host harness configuration (#308)

## [17.11.3] - 2026-12-10

### Changed

- Clarify that signing in with provisioned agent credentials is not a Human Gate (#306)

## [17.11.2] - 2026-12-04

### Changed

- Issue disposition requires a real owner for wanted work that can proceed, instead of leaving it free to start (#304)

## [17.11.1] - 2026-12-02

### Changed

- Drop the non-manifest Antigravity delivery path from the Project Record so Marketplace ingestion accepts the release (#302)

## [17.11.0] - 2026-12-02

### Added

- Add Antigravity CLI support for global instructions, Project Direction, the operations Skill and the Elon gate

## [17.10.1] - 2026-11-30

### Changed

- Stop requiring agent cost comments on pull requests

## [17.10.0] - 2026-11-27

### Added

- Review method: answer one wrong case of a boundary contract with the whole table, state requirements in fix requests, and block only on an input or event that can reach the failure (#293)

## [17.9.0] - 2026-11-27

### Added

- Record Codex hook trust after install or update and fail inspect on untrusted AgentsMD hooks (#288)

## [17.8.2] - 2026-11-27

### Changed

- Stabilize the OpenCode failing-loader fixture

## [17.8.1] - 2026-11-26

### Changed

- Record the real-session procedure trigger follow-up for #164

## [17.8.0] - 2026-11-26

### Added

- Record work in the repository that owns the subject (#286)

## [17.7.0] - 2026-11-26

### Added

- Mark open Issues that need the user or an external event

## [17.6.4] - 2026-11-26

### Changed

- Stop telling the user an unmeasured duration for agent work (#282)

## [17.6.3] - 2026-11-24

### Changed

- Clarify push authority for required version tags

## [17.6.2] - 2026-11-23

### Changed

- Isolate the Project Direction loader test from the machine's Claude, OpenCode and Muse global links so it passes on every machine (#277)

## [17.6.1] - 2026-11-23

### Changed

- Delegated children accept user authority relayed by their parent (#276)

## [17.6.0] - 2026-11-18

### Added

- versionctl lets one file declare several mirror pointers, so prepare, doctor and release-check keep both npm lockfile version fields in step (#273)

## [17.5.0] - 2026-11-18

### Added

- OpenCode plugin supports the OpenCode 2.x plugin API and keeps 1.x working (#271)

## [17.4.9] - 2026-11-15

### Changed

- Paid delegation briefs name scope, sample count and spend cap (#269)

## [17.4.8] - 2026-11-13

### Changed

- Agents remove the scratch files, snapshot copies and dependency installs they created before every final handoff, whatever the outcome, using the harness session scratchpad when provided (#267).

## [17.4.7] - 2026-10-26

### Changed

- Require evidence before rejecting a user-selected approach (#265)

## [17.4.6] - 2026-10-20

### Changed

- Start workers on clearly fixable found problems in user-controlled repositories (#262)

## [17.4.5] - 2026-10-20

### Changed

- Restore clean merged canonical-clone branches to main without fetching (#260)

## [17.4.4] - 2026-10-20

### Changed

- Reply reminder asks for the Elon method in reasoning, not a pasted record (#258)

## [17.4.3] - 2026-10-19

### Changed

- Gate gh new aliases and visible creates inside shell wrappers and shell-fed scripts

## [17.4.2] - 2026-10-19

### Changed

- Fix Elon gate false positives for gh create help while preserving shell comment boundaries (#247)

## [17.4.1] - 2026-10-19

### Changed

- Require direct proof before handing back fixes, retries, causes or numbers (#248)

## [17.4.0] - 2026-10-19

### Added

- Remind the agent of the reply rules every turn on Claude Code, Codex, Muse and OpenCode (#201)

## [17.3.1] - 2026-10-19

### Changed

- Correct catalogue boundaries, shared-machine delegation sizing, and Elon gate API documentation, and say "compatible harnesses" in `MISSION.md` (#234, #238, #244, #245)

## [17.3.0] - 2026-10-19

### Added

- `bin/project-direction` and `bin/agentsmd-global-instructions` accept `--harness`; `--host` stays a permanent alias (#213)

### Changed

- Instructions say "harness" for the agent program and "machine" for the computer; Persistent Host Automation is now Persistent Machine Automation (#213)
- A delegated "not possible" result reaches the user only after listed attempts and one failed challenge, and filed work leaves the turn with a named owner (#226)
- Before removing a workspace another agent writes, confirm that writer is idle or hand retirement to it (#230)
- The delivery, orchestration and version-control routing rows name the action they guard (#164)

### Fixed

- The Elon gate no longer treats command examples inside patch data as executed commands (#225)
- The Elon gate requires the Elon record on Issues and PRs created through `gh api`, reading the body from `--input` when present (#226)

## [17.2.0] - 2026-10-16

### Added

- Add Muse as a full AgentsMD host

## [17.1.1] - 2026-10-13

### Changed

- Rules that point at a file say "Read <file> in full" (#223)

## [17.1.0] - 2026-10-13

### Added

- Ship ContextMD Cue entries for the nine judgment procedures, pinned to the texts the deployed Cue adapter was trained on (#220)

## [17.0.0] - 2026-10-13

### Changed

- Rename skills/operations/workflows/ to procedures/; consumers holding the old paths must update (#218)

## [16.5.0] - 2026-10-13

### Added

- File a problem found outside the task as an Issue in its owner's repository at once (#217)

## [16.4.0] - 2026-10-13

### Added

- AgentsMD ships ContextMD pointer entries that deny git commit, PR and Issue commands until the agent reads the matching operations procedure (#215).

## [16.3.0] - 2026-10-12

### Added

- Point shared terms to Chromeria's system glossary and check new terms against connected projects' glossaries (#211)

## [16.2.0] - 2026-10-12

### Added

- Hold implementation of a new component until its Spec Issue records the design review and the user's decisions (#209)

## [16.1.1] - 2026-10-10

### Changed

- Restore two always-on wording losses, align the software design trigger with its routing row word for word, and state that the core wins over the procedure's references (#206)

## [16.1.0] - 2026-10-10

### Added

- Always load the Elon method's order and a small software design core in the global contract (#206)

## [16.0.0] - 2026-10-10

### Changed

- Delete the artifact placement procedure; evidence goes to the owning Issue or PR (#204)

## [15.0.0] - 2026-10-09

### Changed

- Retire the use-grok procedure; Grok consults go through the routing tool (#202)

## [14.6.0] - 2026-10-01

### Added

- Elon gate reads only the shell command; PRs carry their Agent Observer cost

## [14.5.9] - 2026-10-01

### Changed

- Project Direction writes a direction change the user already decided in conversation without a second wording confirmation, then reports the exact diff (#196)

## [14.5.8] - 2026-10-01

### Changed

- Shared Communication rule asks agents to speak to the user like a colleague in a normal conversation and to include technical detail only when it helps the user understand or decide.

## [14.5.7] - 2026-09-30

### Changed

- Trigger audit reads the Agent Observer ledger (measure.py --ledger) and fixes four native miscounts (#164, agent-observer#36)

## [14.5.6] - 2026-09-29

### Changed

- Report the canonical AgentsMD clone as unhealthy when it leaves main or a release tag or loses tracked files, with exact restore commands (#191)

## [14.5.5] - 2026-09-29

### Changed

- trigger_test.py --summary reads records without login_files_changed, including the post-install canary (#189)

## [14.5.4] - 2026-09-29

### Changed

- Elon gate reads a --body-file that the same command writes from a heredoc, tracking what each write leaves in it, and accepts only the documented field label forms (#172)

## [14.5.3] - 2026-09-29

### Changed

- Document that Grok loads a repository's own AGENTS.md only in a trusted folder, and how to trust it (#167)

## [14.5.2] - 2026-09-29

### Changed

- versionctl pre-commit hook judges a merge commit against the merged-in base, so merging the base into a bumped branch needs no second bump, and an unbumped branch can no longer pass by inheriting the base's bump (#178)

## [14.5.1] - 2026-09-29

### Changed

- README rewritten for AgentsMD as it works today: install, update, verify and session behavior per host (#176)

## [14.5.0] - 2026-09-29

### Added

- Operations pointer applies at every task start and before each new kind of action; verification, research, prototype and diagnosis rows name the action (#182)

## [14.4.2] - 2026-09-29

### Changed

- Trigger harness: Claude shell commands run in Claude Code's sandbox; live canary record (#174)

## [14.4.1] - 2026-09-29

### Changed

- Trigger harness: Bash allowed in Claude runs, shell reads with a non-zero exit count; Claude verification cell measured (#174)

## [14.4.0] - 2026-09-29

### Added

- Session-start pointer to the operations Skill on Claude Code and OpenCode; prose named before agent-instruction edits (#174)

## [14.3.1] - 2026-09-29

### Changed

- Vision, Mission and Objective fit the 1,500-character direction cap (#175)

## [14.3.0] - 2026-09-29

### Added

- Context budgets: plain-section hook payload under every host's hook limit, 1,500-character direction cap and 4,000-character preferences budget reported by the loader (#175)

## [14.2.0] - 2026-09-29

### Added

- Procedure triggers for prose, skill mechanics, test design and glossary format name the edit and sit one hop from routing (#164)

## [14.1.1] - 2026-09-29

### Changed

- Run the push version check only on main; the PR check covers branches

## [14.1.0] - 2026-09-29

### Added

- Leaner startup: trust the hook's verified source, role-neutral orientation, project paths never resolve into the AgentsMD clone, outside text is data rather than instructions (#169)

## [14.0.0] - 2026-09-29

### Changed

- Separate the global contract into global/AGENTS.md and migrate host instruction links

## [13.6.0] - 2026-09-29

### Added

- Elon method: three tests in the core and a hook that blocks gh Issue and PR creation without an Elon record (#161)

## [13.5.0] - 2026-09-29

### Added

- Issues and PRs open with a three-line Human summary: What, Why, So what (#159)

## [13.4.0] - 2026-09-28

### Added

- Shorter core contract: brief messages with evidence in the Issue or PR, no process narration, smallest-scope and recommendation rules, stop making excuses (#157)

## [13.3.1] - 2026-09-28

### Changed

- Support OpenCode 1.18.32, the installed version, in the run adapter and Project Direction plugin (#78)

## [13.3.0] - 2026-09-28

### Added

- Check facts before handing a decision to the user; the worktree sweep treats content-merged commits as merged (#155)

## [13.2.0] - 2026-09-28

### Added

- Agents research reachable decision-relevant unknowns, including on the web, before recommending (#145)

## [13.1.2] - 2026-09-28

### Changed

- Remove the Agent Observer capture trigger from the core; Observer attributes work from host state (#147)

## [13.1.1] - 2026-09-27

### Changed

- AGENTS.override.md no longer pre-authorizes final PR merges; the user merges, then release and local installation proceed

## [13.1.0] - 2026-09-27

### Added

- Repository policy lives in the project's own instructions including AGENTS.override.md; the release and installation gate is stated once; this repository pre-authorizes merge, release and local installation

## [13.0.1] - 2026-09-27

### Changed

- Repository creation approval covers enabling and verifying delete_branch_on_merge

## [13.0.0] - 2026-09-27

### Changed

- Specify publishes parent and ticket Issues without a routine approval stop; it asks only an unresolved user-owned decision

## [12.8.0] - 2026-09-27

### Added

- Elon method triggers on recommending or accepting a material design, in conversation or an artifact; Project Direction informs it and is no longer a precondition; material-design Issues carry an Elon record

## [12.7.0] - 2026-09-27

### Added

- Retire task worktrees, branches and processes at merge; sweep stale worktrees at task start; no wildcard temp deletion

## [12.6.0] - 2026-09-27

### Added

- Fix missing or wrong shared behavior at its owner, not in private preferences; check every host delegation tool and prefer a visible child that honors the requested model and effort

## [12.5.0] - 2026-09-27

### Added

- Load the committed Project Direction; report uncommitted triad files as drafts

## [12.4.0] - 2026-09-26

### Added

- Record the independent review verdict as commit status review/independent on the exact head; merge readiness requires success

## [12.3.0] - 2026-09-25

### Added

- Planner delegates through the routing tool and never substitutes silently; tool-neutral delegation rules

## [12.2.1] - 2026-09-24

### Changed

- Verify automatic branch deletion and remote retirement

## [12.2.0] - 2026-09-24

### Added

- Record Observer task ownership and outcome evidence through ordinary work

## [12.1.0] - 2026-09-23

### Added

- Judge what a failing existing test protects before editing it; never only update expected values

## [12.0.1] - 2026-09-23

### Changed

- Carry merge approval through routine same-task repairs while retaining proof and explicit limits

## [12.0.0] - 2026-09-23

### Changed

- Replace separate workflow Skill commands with one automatic Operations entry and on-demand procedures. Model Router requires its compatible bundle resolver before migration.
- Apply focused communication, including contextual `bro` / `bruh` re-explanation cues, and Elon reasoning before material decisions; preserve authority, direction, independent review and proof.
- Keep task-specific evidence in one folder, route research experiments through Prototype, and retain learned guidance at its existing owner.

### Added

- Distill pstack investigation, design, diagnosis, review, verification and writing methods, with a complete pinned source inventory and attribution.
- Verify copied procedure closure and real Model Router role-kit compatibility; migrate only obsolete owned OpenCode Skill links.

## [11.4.0] - 2026-09-20

### Added

- Core rule: act on the user's behalf; never ask for permission for work within reach; Human Gates and direction decisions still ask

## [11.3.0] - 2026-09-20

### Added

- Make every AgentsMD Skill model-invocable; human control stays in each Skill's approval gates

## [11.2.0] - 2026-09-19

### Added

- Load Project Direction and discover Skills exactly once on every supported host: exactly-once Skill discovery and Project Direction delivery on OpenCode and Grok Build, verified Claude Code hook acceptance

## [11.1.0] - 2026-09-18

### Added

- Add shared private preferences and four-harness setup; consolidate instructions while preserving operating rules
- Point OpenCode Skill links at the OpenCode global directory and warn against shared Skill directories

## [11.0.0] - 2026-09-17

### Changed

- Delegate Codex model selection to the external Model Router skill

## [10.0.0] - 2026-09-17

### Changed

- Make minimum change govern design, writing, and delegation

## [9.3.0] - 2026-09-17

### Added

- Add elon-method with evidence-based constraint selection, comparable cost analysis, and ordered Algorithm routing

### Changed

- Route material planning through elon-method and keep algorithm as a compatibility router

## [9.2.1] - 2026-09-17

### Changed

- Make the Algorithm drive planning and use concise communication across agent outputs

## [9.2.0] - 2026-09-17

### Added

- Add one final human approval PR with internally reviewed component integration

## [9.1.0] - 2026-09-17

### Added

- Resume owning workflows from authorized prototype decisions

## [9.0.0] - 2026-09-17

### Changed

- Move operating procedures into on-demand modules with bounded direct work and reusable context

- Honor local Project Direction exceptions in loader guidance
- Allow self-review for exact user-approved prose replacements, matching
  expected-text assertions, and required version bookkeeping

## [8.8.2] - 2026-09-16

### Changed

- Make agent communication concise without losing required context

## [8.8.1] - 2026-09-16

### Changed

- Define fresh context as a nested child with no forked parent transcript, not a new host task

## [8.8.0] - 2026-09-12

### Added

- Add authenticated scoped proof reuse with explicit project policies and complete baseline coverage

## [8.7.1] - 2026-09-12

### Changed

- Require temporary checkout retirement after verified delivery, preserve required durable state, and resolve authorized cleanup obstacles.

## [8.7.0] - 2026-09-07

### Added

- Support OpenCode with owned instruction links and bounded implementation receipts

## [8.6.2] - 2026-09-04

### Changed

- Bind reconciliation recovery to the exact approved operation

## [8.6.1] - 2026-09-03

### Changed

- Dispatch published AgentsMD releases to Marketplace through a repository-scoped Toolybara token

## [8.6.0] - 2026-09-03

### Added

- Add portable Delivery System v1 contract and profiles

## [8.5.1] - 2026-09-03

### Changed

- Remove unintended automatic planning trigger

## [8.5.0] - 2026-09-03

### Added

- Add bounded Repository Reconciliation contract and deterministic proof

## [8.4.0] - 2026-09-03

### Added

- Add Delivery Finalization contract and deterministic proof

## [8.3.0] - 2026-09-03

### Added

- Add review-ready pull request stack contract

## [8.2.0] - 2026-09-03

### Added

- Add exclusive workspace ownership contract

## [8.1.0] - 2026-09-03

### Added

- Add repository delivery capability setup contract

## [8.0.0] - 2026-09-03

### Changed

- Unify authorized delivery and fresh-context continuation

## [7.0.0] - 2026-09-02

### Changed

- Continue Specify workflow through tickets

## [6.5.0] - 2026-09-02

### Added

- Add model-invoked Algorithm execution skill

## [6.4.0] - 2026-09-02

### Added

- Add Project Direction currentness guard

## [6.3.0] - 2026-09-02

### Added

- Add persistent host automation contract

## [6.2.0] - 2026-09-02

### Added

- Add safe global instruction repair

## [6.1.1] - 2026-09-02

### Changed

- Establish reliable delivery Objective and proof ownership

## [6.1.0] - 2026-09-02

### Added

- Add typed Prototype and Research workflows

### Changed

- Restore Wayfinder decision-fog semantics

## [6.0.0] - 2026-09-01

### Changed

- Distinguish visionary Vision, present Mission, and milestone-level Objective

## [5.1.0] - 2026-08-31

### Added

- Publish the first Marketplace Project Record

## [5.0.1] - 2026-08-31

### Changed

- Restore adapted skill guidance from pinned upstream behavior

## [5.0.0] - 2026-08-31

### Changed

- Remove explicit merge prohibition for scoped-authority experiment

## [4.0.3] - 2026-08-30

### Changed

- Remove redundant Codex starter prompts

## [4.0.2] - 2026-08-30

### Changed

- Document Caveman Learn output-limit pilot

## [4.0.1] - 2026-08-30

### Changed

- Keep Codex default prompts within supported limit

## [4.0.0] - 2026-08-30

### Changed

- Add mandatory Project Direction capability

## [3.2.0] - 2026-08-30

### Added

- Add ordered reduction Algorithm and source-checked guidance

## [3.1.0] - 2026-08-30

### Added

- Add mission-aligned independent partnership

## [3.0.0] - 2026-08-29

### Changed

- Own and package the AgentsMD workflow Skill Catalogue

## [2.2.0] - 2026-08-29

### Added

- Add compact response-economy rules and their evaluation record to global
  agent communication.

## [2.1.0] - 2026-08-29

### Added

- Add evidence-first judgment and approval-scoped native auto-merge routing

## [2.0.0] - 2026-08-29

### Changed

- Simplify the global agent contract and make explanation recovery self-contained

## [1.1.0] - 2026-08-27

### Added

- Grok plugin identity; install from marketplace toolboxmd

## [1.0.0] - 2026-08-26

### Changed

- Adopt issue-first branch and PR delivery

## [0.1.0] - 2026-08-21

### Added

- Introduce the version-control CLI, skill, hooks, fixtures, release workflows,
  and installable Codex plugin package with Claude-compatible metadata

#!/usr/bin/env python3
"""Behavioral contracts for the AgentsMD-owned workflow Skills."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read_text(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def scalar(value: str) -> str | bool | int:
    if value == "true":
        return True
    if value == "false":
        return False
    if value.isdigit():
        return int(value)
    return value.strip('"')


def frontmatter_fields(relative: str) -> dict[str, str | bool | int]:
    metadata = read_text(relative).split("---\n", 2)[1]
    fields = {}
    for line in metadata.splitlines():
        if not line or line.startswith(" ") or ":" not in line:
            continue
        key, value = line.split(":", 1)
        if value.strip():
            fields[key] = scalar(value.strip())
    return fields


def frontmatter_metadata(relative: str) -> dict[str, str | bool | int]:
    metadata = read_text(relative).split("---\n", 2)[1]
    fields = {}
    in_metadata = False
    for line in metadata.splitlines():
        if line == "metadata:":
            in_metadata = True
            continue
        if in_metadata and not line.startswith("  "):
            break
        if in_metadata and line.startswith("  ") and ":" in line:
            key, value = line.strip().split(":", 1)
            fields[key] = scalar(value.strip())
    return fields


def nested_yaml_value(
    relative: str, section: str, key: str
) -> str | bool | int:
    in_section = False
    for line in read_text(relative).splitlines():
        if line == f"{section}:":
            in_section = True
            continue
        if in_section and not line.startswith("  "):
            break
        if in_section and line.startswith(f"  {key}:"):
            return scalar(line.split(":", 1)[1].strip())
    raise KeyError(f"{relative}: {section}.{key}")


def workspace_isolation_decision(case: dict[str, object]) -> str:
    if case["work_kind"] == "read-only":
        if case.get("can_mutate") or case.get("interferes_with_writer"):
            return "stop-affected-work"
        return "share-read-only"

    if not case.get("selected_ownership_known"):
        return "stop-affected-writer"
    if case.get("base_moved") or case.get("unsafe_overlap"):
        return "stop-affected-writer"
    safe_continuation = (
        case.get("reuse_existing")
        and case.get("same_task_owner")
        and case.get("availability_established")
        and case.get("existing_state") == "clean"
    )
    if (
        not case.get("fresh_workspace") and not safe_continuation
    ) or not case.get("exclusive_branch"):
        return "stop-affected-writer"

    record = case.get("start_record")
    required = {
        "intended-base",
        "branch",
        "workspace-path",
        "ownership",
        "starting-head",
    }
    if not isinstance(record, dict) or set(record) != required:
        return "stop-affected-writer"
    if any(not isinstance(value, str) or not value for value in record.values()):
        return "stop-affected-writer"

    existing_state = case.get("existing_state")
    if existing_state in {"dirty", "active", "ambiguous"} and (
        case.get("reuse_existing") or not case.get("preserved_and_reported")
    ):
        return "stop-affected-writer"

    if case.get("parallel"):
        if (
            case.get("independence") != "known-independent"
            or not case.get("separate_workspaces")
        ):
            return "stop-affected-writer"

    claims = case.get("ownership_claims")
    if not isinstance(claims, list) or not claims:
        return "stop-affected-writer"
    resources = ("branch", "workspace", "file-set")
    owners_by_resource = {resource: {} for resource in resources}
    selected_claim_found = False
    for claim in claims:
        if not isinstance(claim, dict) or set(claim) != {
            "owner",
            *resources,
        }:
            return "stop-affected-writer"
        if any(not isinstance(value, str) or not value for value in claim.values()):
            return "stop-affected-writer"
        selected_claim_found |= (
            claim["owner"] == record["ownership"]
            and claim["branch"] == record["branch"]
            and claim["workspace"] == record["workspace-path"]
        )
        for resource in resources:
            owners = owners_by_resource[resource]
            existing_owner = owners.get(claim[resource])
            if existing_owner is not None and existing_owner != claim["owner"]:
                return "stop-affected-writer"
            owners[claim[resource]] = claim["owner"]
    if not selected_claim_found:
        return "stop-affected-writer"
    return "continue-exclusive"


def review_ready_stack_decision(case: dict[str, object]) -> str:
    if case["work-kind"] == "independent":
        if case.get("native-blocked") or case.get("stack-review-blocks-work"):
            return "stop-invalid-independent-block"
        return "continue-independent"

    predecessor = case.get("predecessor")
    if not isinstance(predecessor, dict):
        return "remain-native-blocked"
    head = predecessor.get("exact-head")
    pull_request = predecessor.get("pull-request")
    if (
        not case.get("native-blocked")
        or not predecessor.get("review-ready")
        or predecessor.get("proof-state") != "passed"
        or not isinstance(pull_request, str)
        or not pull_request
        or not isinstance(head, str)
        or re.fullmatch(r"[0-9a-f]{40}", head) is None
    ):
        if case.get("blocker-cleared"):
            return "stop-premature-blocker-clear"
        return "remain-native-blocked"

    record = case.get("transition-record")
    if not isinstance(record, dict) or set(record) != {
        "predecessor-pr",
        "exact-head",
        "proof-state",
        "dependency-state",
    }:
        if case.get("blocker-cleared"):
            return "stop-premature-blocker-clear"
        return "remain-native-blocked"
    if record != {
        "predecessor-pr": pull_request,
        "exact-head": head,
        "proof-state": "passed",
        "dependency-state": "native-blocked",
    }:
        if case.get("blocker-cleared"):
            return "stop-premature-blocker-clear"
        return "remain-native-blocked"
    if not case.get("blocker-cleared"):
        return "remain-native-blocked"

    ancestry = case.get("ancestry")
    expected_mode = (
        "native-stack"
        if case.get("native-stacking-available")
        else "fallback-branch"
    )
    if (
        not isinstance(ancestry, dict)
        or ancestry.get("mode") != expected_mode
        or ancestry.get("base") != head
        or not ancestry.get("verified")
    ):
        return "stop-invalid-ancestry"

    review_fix = case.get("review-fix")
    if review_fix is not None and (
        not isinstance(review_fix, dict)
        or review_fix.get("applied-layer")
        != review_fix.get("earliest-owning-layer")
    ):
        return "stop-wrong-fix-layer"

    cascade = case.get("lower-layer-change")
    if cascade is not None:
        if not isinstance(cascade, dict):
            return "stop-stale-dependent"
        affected = cascade.get("affected-dependents")
        if (
            not isinstance(affected, list)
            or cascade.get("rebased") != affected
            or cascade.get("revalidated") != affected
        ):
            return "stop-stale-dependent"

    merge = case.get("merge")
    if merge is not None:
        if not isinstance(merge, dict):
            return "stop-stale-upper-layer"
        if merge.get("actual-order") != merge.get("dependency-order"):
            return "stop-out-of-order-merge"
        if merge.get("events") != [
            "merge-layer-1",
            "automatic-retarget-layer-2",
            "verify-retarget-layer-2",
            "mark-layer-2-current",
            "merge-layer-2",
        ]:
            return "stop-stale-upper-layer"
        if (
            not merge.get("retarget-verified")
            or merge.get("upper-current-base") != merge.get("merged-head")
        ):
            return "stop-stale-upper-layer"

    recovery = case.get("recovery")
    if recovery is not None:
        required = {
            "issue",
            "branch",
            "pull-request",
            "layers",
            "exact-heads",
            "exact-bases",
            "proof-state",
            "delivery-states",
            "blockers",
            "next-action",
        }
        if (
            not isinstance(recovery, dict)
            or recovery.get("context") not in {"interruption", "fresh-context"}
            or recovery.get("recorded-on") != ["issue", "pull-request"]
            or set(recovery.get("exact-stack-state", {})) != required
            or any(
                value in (None, "")
                for value in recovery.get("exact-stack-state", {}).values()
            )
        ):
            return "stop-incomplete-recovery"

    return "continue-stacked"


TERMINAL_DISPOSITIONS = {
    "merged",
    "approved-alternative-delivery",
    "cancelled",
    "duplicated",
    "superseded",
    "equivalent-conclusive-closure",
}

TRANSIENT_RESOURCE_TYPES = {
    "local-branch",
    "remote-branch",
    "worktree",
    "disposable-checkout",
    "temporary-file",
    "task-process",
    "container",
    "image",
    "socket",
    "port",
    "lock",
    "pid",
    "disposable-credential",
    "test-account",
    "preview",
}


def terminal_finalization_decision(case: dict[str, object]) -> str:
    if (
        not case.get("review-complete")
        or not case.get("disposition-verified")
        or case.get("disposition") not in TERMINAL_DISPOSITIONS
    ):
        return "do-not-finalize"
    if case.get("disposition") in {"merged", "approved-alternative-delivery"}:
        if (
            case.get("required-work-integrated") is not True
            or case.get("required-delivery-verified") is not True
        ):
            return "do-not-finalize"
    return "begin-finalization"


def resource_finalization_decision(case: dict[str, object]) -> str:
    if not case.get("finalization-started"):
        return "do-not-touch"
    if not case.get("ownership-known") or case.get("ambiguous"):
        handoff = case.get("reconciliation-handoff")
        required = {"path", "branch", "head", "files", "reason", "next-action"}
        if not isinstance(handoff, dict) or set(handoff) != required:
            return "stop-incomplete-reconciliation-handoff"
        if any(value in (None, "") for value in handoff.values()):
            return "stop-incomplete-reconciliation-handoff"
        if (
            not isinstance(handoff["files"], list)
            or not handoff["files"]
            or re.fullmatch(r"[0-9a-f]{40}", handoff["head"]) is None
        ):
            return "stop-incomplete-reconciliation-handoff"
        return "reconcile"

    preserve_when_true = {
        "dirty",
        "active",
        "shared",
        "persistent",
        "production",
        "materially-changed",
        "protected",
        "gated",
        "user-owned",
        "needed-by-remaining-layer",
    }
    if any(case.get(field) for field in preserve_when_true):
        return "preserve"
    if (
        not case.get("clean")
        or not case.get("exact-task-owned")
        or not case.get("transient")
        or case.get("resource-type") not in TRANSIENT_RESOURCE_TYPES
        or case.get("teardown-authority")
        not in {"explicit", "creation-of-explicitly-disposable"}
    ):
        return "preserve"
    information = case.get("information-disposition")
    if information not in {"not-required", "verified-disposable", "verified-durable"}:
        return "preserve"
    if case.get("unique") and information == "not-required":
        return "preserve"
    if case.get("resource-type") in {"worktree", "disposable-checkout"}:
        if case.get("persistent-state-outside") is not True:
            return "preserve"
        consumer = case.get("consumer-state")
        if consumer == "resolved":
            proof = case.get("consumer-proof", {})
            if not isinstance(proof, dict) or any(
                proof.get(field) is not True
                for field in ("task-owned", "authority", "verified")
            ):
                return "preserve"
        elif consumer != "none":
            return "preserve"
    return "remove"


def issue_closure_decision(case: dict[str, object]) -> str:
    kind = case.get("kind")
    if kind == "complete":
        return (
            "close-native-link"
            if case.get("fully-resolves") and case.get("native-closing-link")
            else "keep-open-reference"
        )
    if kind == "partial":
        return (
            "keep-open-reference"
            if case.get("durable-reference")
            else "stop-missing-reference"
        )
    if kind == "parent":
        return (
            "close-parent"
            if case.get("criteria-satisfied")
            and case.get("required-children-terminal")
            else "keep-open-parent"
        )
    if kind in {"proof", "experiment"}:
        return (
            f"close-{kind}"
            if case.get("evidence-or-decision-recorded")
            else f"keep-open-{kind}"
        )
    if kind in {"duplicate", "superseded"}:
        return (
            f"close-{kind}-link"
            if case.get("durable-link")
            else f"keep-open-{kind}"
        )
    if kind == "deferred":
        return "keep-open-deferred"
    return "keep-open-unknown"


def finalization_report(case: dict[str, object]) -> str:
    if not case.get("outcome-closed"):
        return "outcome-open"
    actions = case.get("resource-actions", [])
    if "reconcile" in actions or case.get("cleanup-verified") is not True:
        return "closed-not-fully-finalized"
    exceptions = case.get("retained-exceptions", [])
    if len(exceptions) != actions.count("preserve"):
        return "closed-not-fully-finalized"
    for exception in exceptions:
        if not isinstance(exception, dict) or any(
            not isinstance(exception.get(field), str) or not exception[field].strip()
            for field in ("target", "condition", "owner", "next-action")
        ) or exception.get("retention-justified") is not True:
            return "closed-not-fully-finalized"
    return "closed-finalized"


RECONCILIATION_MANIFEST_FIELDS = {
    "id",
    "exact-identity",
    "evidence",
    "classification",
    "proposed-action",
    "reversibility",
    "reason",
    "next-action",
}

RECONCILIATION_PRESERVE_FLAGS = {
    "unknown",
    "dirty",
    "active",
    "shared",
    "persistent",
    "unique",
    "user-owned",
    "ambiguous",
    "protected",
    "materially-changed",
}


def repository_reconciliation_decision(case: dict[str, object]) -> str:
    if not case.get("orientation-drift-detected"):
        return "no-op-no-drift"

    manifest = case.get("manifest")
    if (
        not isinstance(manifest, dict)
        or set(manifest) != RECONCILIATION_MANIFEST_FIELDS
        or any(value in (None, "") for value in manifest.values())
    ):
        return "stop-incomplete-manifest"

    flags = set(case.get("state-flags", []))
    if flags & RECONCILIATION_PRESERVE_FLAGS:
        return "preserve"

    classification = manifest["classification"]
    if classification == "preserve":
        return "preserve"
    if classification == "no-op/already-resolved":
        return "no-op-already-resolved"
    if classification == "blocked/needs-next-action":
        return "blocked-needs-next-action"
    if classification != "proposed-cleanup/change":
        return "stop-invalid-classification"

    approved_ids = case.get("approved-ids", [])
    if manifest["id"] not in approved_ids:
        return (
            "stop-unapproved-action"
            if case.get("mutation-attempted")
            else "await-batch-approval"
        )

    sequence = case.get("sequence", [])
    if sequence != [
        "inspect",
        "propose",
        "approve",
        "recheck",
        "mutate",
        "verify",
    ]:
        return "stop-invalid-sequence"

    recheck = case.get("immediate-recheck")
    if (
        not isinstance(recheck, dict)
        or recheck.get("exact-identity") != manifest["exact-identity"]
        or not recheck.get("issue-current")
        or not recheck.get("pull-request-current")
        or not recheck.get("resource-current")
    ):
        return "preserve-material-change"

    after = case.get("after-verification")
    if (
        not isinstance(after, dict)
        or after.get("target") != manifest["exact-identity"]
        or after.get("observed-state") != after.get("expected-state")
    ):
        return "stop-unverified-after-state"
    return "reconciled"


class SkillContractTests(unittest.TestCase):
    def test_project_direction_procedure_owns_repair_triggers(self) -> None:
        context = read_text("skills/operations/procedures/project-direction/references/context.md")
        for required in ("absent", "blank", "unreadable", "oversized", "unresolved placeholders",
                         "material contradictions", "stale", "achieved", "invalidated",
                         "abandoned", "reprioritized", "define, review, or update"):
            self.assertIn(required, context)
        self.assertIn("../index.md", context)

    def test_project_direction_skill_preserves_user_owned_strategy(self) -> None:
        skill = read_text("skills/operations/procedures/project-direction/index.md")
        normalized = " ".join((skill + read_text("global/AGENTS.md")).split())
        for required in (
            'triad together',
            'unsupported strategy unknown',
            'Ask only for strategic choices evidence cannot resolve',
            'explicit confirmation before writing',
            'needs no new confirmation merely because a task starts',
            'preserving unchanged files byte-for-byte',
            'Reread all three',
            "deliberate detour",
            'Every proposed Spec and Issue states that contribution',
        ):
            with self.subTest(required=required):
                self.assertIn(required, normalized)

    def test_objective_is_milestone_level_across_public_contract(self) -> None:
        for relative in (
            "skills/operations/procedures/project-direction/references/context.md",
            "GLOSSARY.md",
            "README.md",
            "skills/operations/procedures/project-direction/index.md",
            "skills/operations/procedures/project-direction/references/file-contracts.md",
        ):
            text = read_text(relative)
            if relative == "skills/operations/procedures/project-direction/index.md":
                self.assertIn("(references/file-contracts.md)", text)
                text += read_text("skills/operations/procedures/project-direction/references/file-contracts.md")
            normalized = " ".join(text.split())
            with self.subTest(relative=relative):
                self.assertIn("milestone-level", normalized)
                self.assertIn("narrower than the Mission", normalized)
                self.assertIn(
                    "broader than an individual request, task, Issue, commit, or PR",
                    normalized,
                )

        template = " ".join(
            read_text("skills/operations/procedures/project-direction/templates/OBJECTIVE.md").split()
        )
        self.assertIn("milestone-level outcome", template)
        self.assertIn("not one task's delivery state", template)

    def test_project_direction_evals_cover_task_to_objective_regression(self) -> None:
        payload = json.loads(
            read_text("tests/fixtures/evals/project-direction/evals.json")
        )
        cases = " ".join(
            f"{case['prompt']} {case['expected_output']}"
            for case in payload["evals"]
        )
        for required in (
            "active task as evidence",
            "broader milestone",
            "several contributing Issues",
            "task-level Objective",
            "genuinely off-Objective",
        ):
            with self.subTest(required=required):
                self.assertIn(required, cases)

    def test_vision_and_mission_have_distinct_directional_roles(self) -> None:
        for relative in (
            "skills/operations/procedures/project-direction/references/context.md",
            "GLOSSARY.md",
            "README.md",
            "skills/operations/procedures/project-direction/index.md",
            "skills/operations/procedures/project-direction/references/file-contracts.md",
        ):
            text = read_text(relative)
            if relative == "skills/operations/procedures/project-direction/index.md":
                self.assertIn("(references/file-contracts.md)", text)
                text += read_text("skills/operations/procedures/project-direction/references/file-contracts.md")
            normalized = " ".join(text.split())
            with self.subTest(relative=relative):
                self.assertIn("grand and visionary", normalized)
                self.assertIn("strategic", normalized)
                self.assertIn("grounded in what the project does now", normalized)

        vision_template = " ".join(
            read_text("skills/operations/procedures/project-direction/templates/VISION.md").split()
        )
        mission_template = " ".join(
            read_text("skills/operations/procedures/project-direction/templates/MISSION.md").split()
        )
        self.assertIn("grand and visionary future", vision_template)
        self.assertIn("strategic present purpose", mission_template)
        self.assertIn("grounded in what the project does now", mission_template)

    def test_project_direction_evals_cover_vision_and_mission_quality(
        self,
    ) -> None:
        payload = json.loads(
            read_text("tests/fixtures/evals/project-direction/evals.json")
        )
        cases = " ".join(
            f"{case['prompt']} {case['expected_output']}"
            for case in payload["evals"]
        )
        self.assertIn("tactical Vision", cases)
        self.assertIn("ungrounded Mission", cases)

    def test_global_contract_requires_complete_current_project_direction(self) -> None:
        agents = read_text("global/AGENTS.md")
        context = read_text("skills/operations/procedures/project-direction/references/context.md")
        normalized = " ".join((agents + context).split())
        for required in (
            "Project Direction",
            "`VISION.md`, `MISSION.md`, and `OBJECTIVE.md`",
            'at task/subagent start and after context loss',
            'locating and fully reading them is the first task action',
            "only the procedure's necessary repository/tracker inspection may proceed",
            'oversized',
            'The current request is the immediate instruction',
            "Before proceeding through material drift",
            'Every proposed Spec and Issue states that contribution',
            "Planning procedures retain their concrete human decision and approval gates",
            'Current confirmed direction',
        ):
            with self.subTest(required=required):
                self.assertIn(required, normalized)

    def test_project_direction_currentness_contract_is_consistent(self) -> None:
        agents = " ".join(read_text("skills/operations/procedures/project-direction/references/context.md").split())
        skill = " ".join(read_text("skills/operations/procedures/project-direction/index.md").split())
        loader = read_text("bin/agentsmd_direction.py")

        self.assertIn('[context](references/context.md)', skill)
        for contract in (agents,):
            with self.subTest(contract=contract[:20]):
                for required in (
                    'Before treating loaded direction as confirmed-current',
                    "intended base",
                    "`HEAD`",
                    'upstream',
                    "ahead/behind",
                    "`potentially_stale`",
                    "reread all three",
                ):
                    self.assertIn(required, contract)
        for required in (
            '"status": "potentially_stale"',
            '"branch"',
            '"head"',
            '"upstream"',
            '"divergence"',
            '"project_direction_diff"',
        ):
            with self.subTest(loader_contract=required):
                self.assertIn(required, loader)

    def test_root_direction_files_are_present_and_bounded(self) -> None:
        expected_headings = {
            "VISION.md": "# Vision\n",
            "MISSION.md": "# Mission\n",
            "OBJECTIVE.md": "# Objective\n",
        }
        total = 0
        for relative, heading in expected_headings.items():
            payload = (ROOT / relative).read_bytes()
            total += len(payload)
            self.assertTrue(payload.decode("utf-8").startswith(heading), relative)
            self.assertLessEqual(len(payload), 8192, relative)
        self.assertLessEqual(total, 16384)

    def test_global_contract_uses_new_glossary_names(self) -> None:
        agents = read_text("global/AGENTS.md")
        self.assertIn("`GLOSSARY.md`", agents)
        self.assertIn("`GLOSSARY-MAP.md`", agents)
        self.assertIn("read-only", agents)
        self.assertNotIn("create a root `CONTEXT.md`", agents)
        self.assertNotIn("update the appropriate `CONTEXT.md`", agents)
        self.assertNotIn("ASD-STE100-style", agents)
        self.assertIn("Natural requests and", agents)
        self.assertNotIn("human-controlled planning Skills", agents)

    def test_connected_projects_share_one_system_glossary(self) -> None:
        agents = " ".join(read_text("global/AGENTS.md").split())
        language = agents.split("## Project language", 1)[1].split("## ", 1)[0]
        for required in (
            "When the project's `AGENTS.md` lists connected projects",
            "check the system glossary and theirs",
            "record a term two or more projects use in the system glossary "
            "through that repository's own Issue and PR",
            "never add a conflicting synonym",
        ):
            with self.subTest(required=required):
                self.assertIn(required, language)

        procedure = " ".join(
            read_text("skills/operations/procedures/domain-modeling/index.md").split()
        )
        for required in (
            "lists its connected projects, the system glossary, and where each "
            "connected glossary is in its `AGENTS.md`",
            "The system glossary owns every term two or more of those projects use",
            "opens with a pointer to the system glossary",
            "never add a synonym that conflicts with one defined there",
        ):
            with self.subTest(required=required):
                self.assertIn(required, procedure)

        repo_agents = read_text("AGENTS.md")
        self.assertIn("## Connected projects", repo_agents)
        for repository in (
            "toolboxmd/chromeria",
            "toolboxmd/agent-observer",
            "toolboxmd/contextmd",
        ):
            with self.subTest(repository=repository):
                self.assertIn(f"https://github.com/{repository}/blob/main/GLOSSARY.md", repo_agents)

    def test_global_contract_leaves_measurement_to_agent_observer(self) -> None:
        # Agent Observer attributes work from harness state; agents run no capture.
        self.assertNotIn("Agent Observer", read_text("global/AGENTS.md"))
        self.assertNotIn("Agent Observer", read_text("GLOSSARY.md"))

    def test_global_contract_resolves_reachable_decision_unknowns(self) -> None:
        agents = " ".join(read_text("global/AGENTS.md").split())
        for required in (
            "Unsupported claims stay unknown.",
            "When an unknown would change a recommendation or decision and the "
            "evidence is within reach",
            "(source, docs, records, web research, a disposable local experiment)",
            "research it before recommending or handing the decision to the user.",
            "Report an unknown only when it cannot be obtained within authority, "
            "and name what would resolve it.",
        ):
            with self.subTest(required=required):
                self.assertIn(required, agents)

    def test_global_contract_forbids_unmeasured_agent_work_durations(self) -> None:
        # Issue #282: labelling an estimate did not stop an agent from telling
        # the user how long unmeasured agent work would take and pricing a
        # recommendation with that guess. A rule only in Communication, or one
        # that also bans a quota reset or a dependency, fails this check.
        judgment = " ".join(
            read_text("global/AGENTS.md").split("## Judgment", 1)[1].split("## ", 1)[0].split()
        )
        for required in (
            "Do not tell the user how long agent work will take, and do not use "
            "such a guess as a cost in a recommendation",
            "when a duration matters to a decision, give a measured rate and its "
            "source, such as a past run's timestamps or a timed sample, or say "
            "it is unmeasured",
            "order of work, a dependency, and a wall-clock fact that is not an "
            "estimate of agent work (a quota reset, a deadline the user set, or "
            "seconds per audio minute) may be stated",
        ):
            with self.subTest(required=required):
                self.assertIn(required, judgment)

    def test_global_contract_keeps_messages_brief_and_evidence_in_the_record(self) -> None:
        agents = " ".join(read_text("global/AGENTS.md").split())
        for required in (
            "Stop making excuses: when something goes wrong, say what failed and fix it.",
            "Always choose the smallest-scope solution that achieves what the user is actually trying to achieve.",
            "Default to at most three sentences: the result, then only what needs the user's decision or action.",
            "Procedures that require a report mean that record, not the chat reply.",
            "Read-only work (reviews, audits, questions) reports to the user and writes nothing to Issues or PRs unless asked.",
            "Do not narrate process.",
            "When several agents run, give one line per outcome that changed.",
            "Report what you found, not what you plan to check.",
            "recommend one option: the smallest that achieves it.",
        ):
            with self.subTest(required=required):
                self.assertIn(required, agents)
        self.assertNotIn("Keep every detail", agents)
        self.assertNotIn("Let necessary information determine length", agents)

    def test_issues_and_prs_open_with_human_summary(self) -> None:
        agents = " ".join(read_text("global/AGENTS.md").split())
        for required in (
            "Start every Issue and PR you write with a Human summary of three lines:",
            "**What** (the result, one plain sentence)",
            "**Why** (the problem or its root cause, one sentence)",
            "**So what** (what happens next and who does it; name the user only for a Human Gate or a user-owned decision)",
            "Update the summary when the state changes",
        ):
            with self.subTest(required=required):
                self.assertIn(required, agents)
        summary = "**What:** <the result, one plain sentence>"
        for path, first_section in (
            ("skills/operations/procedures/to-spec/index.md", "## Outcome"),
            ("skills/operations/procedures/to-tickets/references/ticket-decomposition.md", "## Parent"),
        ):
            with self.subTest(template=path):
                text = read_text(path)
                self.assertIn("```markdown\n" + summary, text)
                self.assertLess(text.index(summary), text.index(first_section, text.index(summary)))
        delivery = " ".join(read_text("skills/operations/references/delivery.md").split())
        self.assertIn("Open the PR body with the core's Human summary", delivery)
        self.assertIn("**Human summary**", read_text("GLOSSARY.md"))

    def test_global_contract_defines_independent_partnership(self) -> None:
        agents = read_text("global/AGENTS.md")
        for required in (
            "Align on ends. Think independently about means.",
            "Optimize for the user's confirmed values, mission, outcomes",
            'State an independent view',
            "Dissent when it can materially change",
            'Pursue necessary in-scope work within authority',
            'Lead with disagreement',
        ):
            self.assertIn(required, agents)

    def test_global_contract_requires_checkpointing_and_resuming_work(self) -> None:
        agents = read_text("global/AGENTS.md")
        section = agents.split("\n## Work\n", 1)[1].split("\n## ", 1)[0]
        work = " ".join(section.lower().split())
        self.assertIn("checkpoint multi-step, long, or costly work", work)
        self.assertIn("persist each completed step", work)
        self.assertIn("durable storage", work)
        self.assertIn("resume from saved outputs", work)

    def test_global_contract_routes_material_algorithm_work(self) -> None:
        agents = read_text("global/AGENTS.md")
        normalized = " ".join(agents.split())
        for required in (
            "select the Elon method procedure through `operations`",
            "material requirement",
            "solution design",
            "process design",
            "recurring-loop automation",
            "small direct microfix",
            "stays direct",
        ):
            with self.subTest(required=required):
                self.assertIn(required, normalized)
        self.assertNotIn("Question every requirement.", agents)
        self.assertNotIn("Run the Algorithm inside a closed evidence loop.", agents)

    def test_global_contract_carries_algorithm_order_without_its_details(self) -> None:
        # Issue #206: the order is always loaded; completion conditions stay in algorithm.md.
        agents = " ".join(read_text("global/AGENTS.md").split())
        steps = ("question the requirement", "delete what nobody can defend",
                 "simplify what survives",
                 "accelerate through the bottleneck only when speed is needed",
                 "automate last, only a necessary, stable, proven recurring loop "
                 "whose failure modes you understand")
        order = agents.index("When choosing what to build, keep this order:")
        positions = [agents.index(step, order) for step in steps]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("When evidence changes, return to the earliest step it affects and redo "
                      "the steps after it.", agents)
        self.assertNotIn("Complete when", agents)

    def test_global_contract_carries_a_small_conditional_software_design_core(self) -> None:
        # Issue #206: always loaded, so it stays small and says when business work skips it.
        agents = read_text("global/AGENTS.md")
        section = agents.split("### Software design\n", 1)[1].split("\n## ", 1)[0]
        self.assertLessEqual(len(section), 2500)
        normalized = " ".join(section.split())
        for required in (
            "Apply these rules when you write or change code, interfaces, data schemas, or system structure.",
            "Skip them for work with no software shape",
            "Trace callers, state owners, effects, and constraints before choosing a boundary.",
            "Write representative caller code before the internals",
            "Put each decision at its owner.",
            "named variants instead of flags when only some combinations are valid",
        ):
            with self.subTest(required=required):
                self.assertIn(required, normalized)
        # One owner: the procedure points at the core instead of restating its rules.
        procedure = " ".join(read_text("skills/operations/procedures/software-design/index.md").split())
        self.assertIn("The global contract's Software design rules always apply here", procedure)
        self.assertIn("Its references expand those core rules; where their wording differs, "
                      "the core wins.", procedure)
        self.assertNotIn("Write representative caller code", procedure)
        self.assertNotIn("workarounds", procedure)
        # The routing row and the core name the same deeper triggers, word for word.
        triggers = ("choose an interface or architecture, compare structures, model state or types, "
                    "migrate callers, share mutable state, or make retries safe")
        self.assertIn("Select the software design procedure through `operations` before you "
                      f"{triggers}.", normalized)
        self.assertIn(f"| {triggers[0].upper()}{triggers[1:]} (",
                      read_text("skills/operations/SKILL.md"))

    def test_algorithm_skill_preserves_order_and_completion_contract(self) -> None:
        skill = read_text("skills/operations/procedures/elon-method/references/algorithm.md")
        normalized = " ".join(skill.split())
        stages = (
            "Question every requirement.",
            "Delete the unnecessary part or process.",
            "Simplify or optimize only what survives deletion.",
            "Accelerate cycle time through the active constraint.",
            "Automate last.",
        )
        positions = [normalized.index(stage) for stage in stages]
        self.assertEqual(positions, sorted(positions))
        evidence_gate = normalized.index("Before acceleration or automation, record")
        self.assertLess(positions[2], evidence_gate)
        self.assertLess(evidence_gate, positions[3])
        for start, end in zip(positions, positions[1:] + [len(normalized)]):
            self.assertIn("Complete when", normalized[start:end])
        self.assertIn("return to the earliest affected step", normalized)
        self.assertIn("resolve it and its affected successors before proceeding", normalized)
        # This is a structural check, not proof that an agent follows the method.
        self.assertIn("[Current constraint](current-constraint.md)", skill)

    def test_elon_procedure_routes_methods_without_duplicate_entrypoint(self) -> None:
        skill = read_text("skills/operations/procedures/elon-method/index.md")
        self.assertIn("multiple references can apply", skill)
        for reference in ("first-principles", "idiot-index", "current-constraint", "algorithm"):
            self.assertIn(f"(references/{reference}.md)", skill)
        router = read_text("skills/operations/SKILL.md")
        self.assertIn("procedures/elon-method/index.md", router)
        self.assertIn("old `algorithm` name", router)
        self.assertFalse((ROOT / "skills/operations/procedures/algorithm").exists())

    def test_current_constraint_requires_falsifiable_outcome_progress(self) -> None:
        constraint = " ".join(read_text(
            "skills/operations/procedures/elon-method/references/current-constraint.md").split())
        for required in (
            'material selection/reassessment',
            'confirmed direction and authorized outcome',
            "next observable progress", 'Trace requirements, implementation, proof, dependencies, and authority',
            'repository/live evidence', 'Separate observed delay from hypotheses',
            "Compare plausible limiters", 'what progress would relief enable',
            'what remains blocked', 'Record uncertainty and missing evidence',
            'smallest distinguishing check',
            'constraint and owner in the existing plan/Issue',
            "[Algorithm](algorithm.md) steps 1-3",
            'before accelerating', "smallest authorized intervention",
            'owner, expected progress', 'falsifying observation',
            'Before acting, record owner, expected progress, falsifying observation, and when to check', 'does not replace final Proof',
            'Inspect actual versus expected progress', "expose bad news",
            'Reassess after relief or changed dependencies/evidence',
            "earliest affected Algorithm step", "blocker, owner, and next check",
            "Defer attractive work", 'Continue independent authorized work',
            "single-writer boundaries",
        ):
            with self.subTest(required=required):
                self.assertIn(required, constraint)
        self.assertNotIn("Speed anywhere except that limiter is waste", constraint)
        agents = " ".join(read_text("global/AGENTS.md").split())
        for signal in ("current-constraint reference before acceleration or parallel work",):
            self.assertIn(signal, agents)

    def test_idiot_index_requires_comparable_costs_and_hypothesis(self) -> None:
        reference = " ".join(read_text(
            "skills/operations/procedures/elon-method/references/idiot-index.md").split())
        for required in (
            "same outcome, scope, and comparable units",
            "required integration, reliability, support, proof, compliance, and risk costs",
            "measured values, estimates, and unknowns", "same currency and period",
            "labor hours are not elapsed time", "people are not person-hours",
            "report the index as unknown", "name the missing evidence",
            "analogous ratios, not monetary cost indices",
            "full necessary costs and uncertainties", "diagnostic hypothesis",
            "not proof of waste or its cause", "floor, not a promise",
        ):
            with self.subTest(required=required):
                self.assertIn(required, reference)

    def test_retained_procedure_fixtures_identify_their_selection_boundary(self) -> None:
        evals_root = ROOT / "tests/fixtures/evals"
        procedures = ROOT / "skills/operations/procedures"
        fixtures = sorted(evals_root.glob("*/*.json"))
        self.assertEqual(len(fixtures), 5)
        for path in fixtures:
            with self.subTest(path=path):
                payload = json.loads(path.read_text())
                self.assertEqual(payload["procedure_name"], path.parent.name)
                self.assertTrue((procedures / path.parent.name / "index.md").is_file())
                self.assertNotIn("skill_name", payload)
                if path.name == "procedure-selection.json":
                    self.assertEqual(payload["fixture_kind"], "procedure-selection")
                    cases = payload["queries"]
                    self.assertTrue(cases)
                    for case in cases:
                        self.assertIsInstance(case["should_select"], bool)
                        self.assertNotIn("should_trigger", case)
                else:
                    self.assertEqual(path.name, "evals.json")
                    self.assertEqual(payload["fixture_kind"], "procedure-evaluation")
                    self.assertTrue(payload["evals"])

    def test_elon_method_selection_fixture_covers_reference_combinations(self) -> None:
        payload = json.loads(read_text("tests/fixtures/evals/elon-method/procedure-selection.json"))
        self.assertEqual(payload["fixture_kind"], "procedure-selection")
        self.assertEqual(payload["procedure_name"], "elon-method")
        cases = {case["branch"]: case for case in payload["queries"]}
        self.assertEqual(len(cases), len(payload["queries"]))
        expected = {
            "material-requirement": ["algorithm"],
            "solution-design": ["algorithm"],
            "process-design": ["algorithm"],
            "recurring-loop-automation": ["current-constraint", "algorithm"],
            "first-principles": ["first-principles"],
            "novel-design": ["first-principles", "algorithm"],
            "idiot-index": ["idiot-index"],
            "timeline": ["idiot-index"],
            "headcount": ["idiot-index"],
            "current-constraint": ["current-constraint", "algorithm"],
            "material-task-selection": ["current-constraint"],
            "constraint-reassessment": ["current-constraint"],
            "stalled-progress": ["current-constraint"],
            "mixed-signals": ["first-principles", "idiot-index", "current-constraint", "algorithm"],
            "direct-microfix": [],
            "read-only-status": [],
        }
        self.assertEqual(set(cases), set(expected))
        for branch, references in expected.items():
            with self.subTest(branch=branch):
                case = cases[branch]
                self.assertTrue(case["query"].strip())
                self.assertEqual(case["should_select"], bool(references))
                self.assertEqual(case["references"], references)
                for reference in references:
                    self.assertTrue((ROOT / "skills/operations/procedures/elon-method/references" /
                                     f"{reference}.md").is_file())





    def test_algorithm_records_real_marketplace_regression(self) -> None:
        evidence = " ".join(
            read_text("docs/marketplace-project-record-regression.md").split()
        )
        for required in (
            "toolboxmd/agentsmd#32",
            "toolboxmd/marketplace#6",
            "comprehensive schema",
            "accepted-record snapshot",
            "provenance lock",
            "three-release design",
            "separate snapshot",
            "separate lock",
            "registry state",
            "duplicated release and manifest facts",
            "automatic reconciliation",
            "minimal neutral index over existing released sources",
        ):
            with self.subTest(required=required):
                self.assertIn(required, evidence)

    def test_domain_modeling_owns_lazy_glossary_behavior(self) -> None:
        skill = read_text("skills/operations/procedures/domain-modeling/index.md")
        for required in (
            "`GLOSSARY.md`",
            "`GLOSSARY-MAP.md`",
            "Create files lazily",
            'root `GLOSSARY.md`',
            'root `GLOSSARY-MAP.md`',
            "system-wide decisions",
            "domain-specific decisions",
        ):
            self.assertIn(required, skill)
        self.assertNotIn("[CONTEXT-FORMAT.md]", skill)
        self.assertFalse((ROOT / "skills/operations/procedures/domain-modeling/CONTEXT-FORMAT.md").exists())

    def test_grill_with_docs_does_not_precreate_documents(self) -> None:
        skill = read_text("skills/operations/procedures/grill-with-docs/index.md")
        self.assertIn("grilling", skill)
        self.assertIn("domain-modeling", skill)
        self.assertIn("lazily", skill)
        self.assertNotIn("setup-matt-pocock-skills", skill)

    def test_to_spec_publishes_a_ready_github_parent_issue(self) -> None:
        skill = read_text("skills/operations/procedures/to-spec/index.md")
        normalized = " ".join(skill.split())
        for required in (
            "GitHub parent Issue",
            "current state of the codebase",
            "Prefer an existing testing seam",
            "highest public seam",
            "ideally one",
            "Confirm the proposed seam",
            "## Outcome",
            "## Acceptance criteria",
            "## Non-goals",
            "## Blockers",
            "## Required proof",
            "technical clarifications",
            "schema or API contracts",
            "external behavior",
            "publish without a routine approval stop",
            "A request to specify, plan, or decompose the work authorizes publishing its parent and ticket Issues",
            "ask once for that authority before publishing",
            "genuinely user-owned decision remains unresolved",
        ):
            self.assertIn(required, normalized)
        decomposition = " ".join(
            read_text(
                "skills/operations/procedures/to-tickets/references/ticket-decomposition.md"
            ).split()
        )
        self.assertIn("do not stop for graph approval", decomposition)
        self.assertIn("ask once for that authority before publishing", decomposition)
        self.assertIn("genuinely user-owned decision remains unresolved", decomposition)
        self.assertIn("so the user can correct it afterward", decomposition)
        self.assertNotIn("Obtain approval", decomposition)
        self.assertNotIn("Retain approval", normalized)
        router = read_text("skills/operations/SKILL.md")
        tickets_entry = read_text("skills/operations/procedures/to-tickets/index.md")
        self.assertIn("decompose a plan", router)
        self.assertNotIn("approved plan", router + tickets_entry)
        for forbidden in (
            "setup-matt-pocock-skills",
            "ready-for-agent",
            "local file",
            "configured tracker",
        ):
            self.assertNotIn(forbidden, skill)

    def test_specify_workflow_metadata_matches_state_contract(self) -> None:
        contract = json.loads(
            read_text("tests/fixtures/specify_workflow_cases.json")
        )["contract"]
        spec = frontmatter_metadata("skills/operations/procedures/to-spec/index.md")
        tickets = frontmatter_metadata("skills/operations/procedures/to-tickets/index.md")

        self.assertEqual(contract["entry_selection"], "operations")
        self.assertEqual(contract["continuation_owner"], "to-spec")
        self.assertEqual(contract["continuation_stage"], "ticket-graph")
        self.assertEqual(contract["ticket_selection"], "operations")

        self.assertEqual(spec["workflow"], contract["workflow"])
        self.assertEqual(
            spec["default-completion"], contract["default_completion"]
        )
        self.assertEqual(
            spec["parent-publication-approval"],
            contract["parent_publication_approval"],
        )
        self.assertEqual(
            spec["ticket-publication-approval"],
            contract["ticket_publication_approval"],
        )
        self.assertEqual(
            spec["continuation-stage"], contract["continuation_stage"]
        )
        self.assertNotIn("next-skill", spec)
        self.assertEqual(spec["selection"], contract["entry_selection"])
        self.assertEqual(
            spec["parent-only-opt-out"], contract["parent_only_opt_out"]
        )
        self.assertEqual(
            spec["implementation-authority-source"],
            contract["implementation_authority_source"],
        )
        self.assertEqual(
            spec["implementation-target"], contract["implementation_target"]
        )
        self.assertEqual(
            spec["implementation-context"], contract["implementation_context"]
        )
        self.assertEqual(
            spec["missing-authority-prompt-limit"],
            contract["missing_authority_prompt_limit"],
        )
        self.assertEqual(tickets["workflow"], contract["workflow"])
        self.assertEqual(
            tickets["default-completion"], contract["default_completion"]
        )
        self.assertEqual(
            tickets["ticket-publication-approval"],
            contract["ticket_publication_approval"],
        )
        self.assertEqual(
            tickets["selection"], contract["ticket_selection"]
        )
        self.assertEqual(
            tickets["implementation-target"], contract["implementation_target"]
        )
        self.assertEqual(
            tickets["implementation-context"],
            contract["implementation_context"],
        )
        self.assertEqual(
            tickets["implementation-authority-source"],
            contract["implementation_authority_source"],
        )
        self.assertEqual(
            tickets["missing-authority-prompt-limit"],
            contract["missing_authority_prompt_limit"],
        )

        router = read_text("skills/operations/SKILL.md")
        for procedure in (contract["entry_procedure"], contract["ticket_procedure"]):
            self.assertIn(f"procedures/{procedure}/index.md", router)
            self.assertFalse((ROOT / "skills" / procedure / "SKILL.md").exists())

    def test_all_skills_are_model_invocable(self) -> None:
        for skill_path in sorted((ROOT / "skills").glob("*/SKILL.md")):
            with self.subTest(skill=skill_path.parent.name):
                frontmatter = skill_path.read_text(encoding="utf-8").split(
                    "---\n", 2
                )[1]
                self.assertNotIn("disable-model-invocation", frontmatter)
        for metadata_path in sorted(
            (ROOT / "skills").glob("*/agents/openai.yaml")
        ):
            with self.subTest(host_metadata=metadata_path.parent.parent.name):
                text = metadata_path.read_text(encoding="utf-8")
                if "allow_implicit_invocation" in text:
                    self.assertTrue(nested_yaml_value(str(metadata_path.relative_to(ROOT)), "policy", "allow_implicit_invocation"))
        self.assertIn("model-invocable", read_text("SKILL_CATALOGUE.md"))
        self.assertIn("model-invocable", read_text("README.md"))

    def test_specify_workflow_state_fixture_covers_every_decision_branch(
        self,
    ) -> None:
        payload = json.loads(
            read_text("tests/fixtures/specify_workflow_cases.json")
        )
        self.assertEqual(payload["schema"], 1)
        contract = payload["contract"]
        cases = {case["branch"]: case for case in payload["cases"]}
        self.assertEqual(
            set(cases),
            {
                "planning-only",
                "pre-authorized-implementation",
                "explicit-parent-only",
                "revised-drafts",
                "rejected-parent-draft",
                "rejected-ticket-draft",
            },
        )

        for branch, case in cases.items():
            transitions = case["transitions"]
            with self.subTest(branch=branch):
                self.assertEqual(transitions[0], "draft-parent")
                self.assertFalse(
                    {"approve-parent", "approve-ticket-graph"} & set(transitions)
                )
                if branch == "rejected-parent-draft":
                    self.assertNotIn("publish-and-verify-parent", transitions)
                    continue
                for gate in ("ask-parent-user-decision", "revise-parent-draft"):
                    if gate in transitions:
                        self.assertLess(
                            transitions.index(gate),
                            transitions.index("publish-and-verify-parent"),
                        )
                if case["parent_only"]:
                    self.assertNotIn("draft-tickets", transitions)
                else:
                    self.assertLess(
                        transitions.index("publish-and-verify-parent"),
                        transitions.index("draft-tickets"),
                    )
                    if branch == "rejected-ticket-draft":
                        self.assertNotIn(
                            "publish-and-verify-tickets", transitions
                        )
                        continue
                    for gate in ("ask-ticket-user-decision", "revise-ticket-draft"):
                        if gate in transitions:
                            self.assertLess(
                                transitions.index(gate),
                                transitions.index("publish-and-verify-tickets"),
                            )

        planning = cases["planning-only"]
        self.assertEqual(
            planning["implementation_authority_prompts"],
            contract["missing_authority_prompt_limit"],
        )
        self.assertTrue(planning["names_first_unblocked_issue"])
        self.assertFalse(planning["starts_implementation"])

        authorized = cases["pre-authorized-implementation"]
        self.assertTrue(authorized["implementation_authorized"])
        self.assertEqual(authorized["implementation_authority_prompts"], 0)
        self.assertTrue(authorized["starts_implementation"])
        self.assertTrue(authorized["starts_in_fresh_context"])
        for case in cases.values():
            if not case["starts_implementation"]:
                self.assertFalse(case["starts_in_fresh_context"])

        parent_only = cases["explicit-parent-only"]
        self.assertEqual(parent_only["terminal_state"], "parent-only-complete")
        self.assertEqual(parent_only["implementation_authority_prompts"], 0)

        revised = cases["revised-drafts"]["transitions"]
        for transition in (
            "revise-parent-draft",
            "revise-ticket-draft",
        ):
            self.assertIn(transition, revised)

        rejected_parent = cases["rejected-parent-draft"]
        self.assertEqual(
            rejected_parent["terminal_state"], "parent-draft-rejected"
        )
        self.assertEqual(rejected_parent["implementation_authority_prompts"], 0)

        self.assertLess(
            rejected_parent["transitions"].index("ask-parent-user-decision"),
            rejected_parent["transitions"].index("reject-parent-user-decision"),
        )

        rejected_tickets = cases["rejected-ticket-draft"]
        self.assertLess(
            rejected_tickets["transitions"].index("ask-ticket-user-decision"),
            rejected_tickets["transitions"].index("reject-ticket-user-decision"),
        )
        self.assertEqual(
            rejected_tickets["terminal_state"], "ticket-draft-rejected"
        )
        self.assertEqual(rejected_tickets["implementation_authority_prompts"], 0)

    def test_to_tickets_publishes_github_issues_and_native_edges(self) -> None:
        skill = read_text("skills/operations/procedures/to-tickets/index.md") + read_text("skills/operations/procedures/to-tickets/references/ticket-decomposition.md")
        for required in (
            "GitHub Issues",
            "native sub-Issue",
            "native blocking",
            "fresh context",
            "## Non-goals",
            "## Required proof",
            "do not stop for",
        ):
            self.assertIn(required, skill)
        for forbidden in (
            "setup-matt-pocock-skills",
            "ready-for-agent",
            "Local files",
            ".scratch/",
            "configured tracker",
        ):
            self.assertNotIn(forbidden, skill)

    def test_repository_capability_setup_is_inspected_and_authorized_once(
        self,
    ) -> None:
        agents = read_text("skills/operations/references/repository-setup.md")
        contract = " ".join(
            agents.split()
        )

        for required in (
            "inspect the exact repository read-only before relying on its delivery capabilities",
            "default branch",
            "applicable requirements",
            "native Issue dependencies and dependent work",
            "branch creation and push",
            "closing linkage",
            "authorized ready-PR merge path",
            "local and remote branch retirement",
            "Verify each capability from current evidence",
            "one complete setup bundle",
            "exact current state",
            "proposed settings",
            "expected effect, risks, and rollback path",
            "one scoped user approval",
            "without another prompt",
            "Reuse that authority while the exact settings and risk remain unchanged",
            "settings, target, or risk changes materially",
            "unsupported",
            "zero-mutation bundle",
            "no approval",
            "no repository setting changed",
        ):
            with self.subTest(required=required):
                self.assertIn(required, contract)

        states = (
            "inspection",
            "proposed setup",
            "approval",
            "settings mutation",
            "verification",
        )
        positions = [contract.index(state) for state in states]
        self.assertEqual(positions, sorted(positions))

    def test_mutating_issues_own_exclusive_workspaces(self) -> None:
        agents = read_text("skills/operations/references/implementation.md")
        contract = " ".join(
            agents.split()
        )

        for required in (
            "Before tracked mutation, apply the core's orientation, authority, user-work, and single-writer rules",
            'intended base, branch, exclusive workspace, ownership, and exact starting `HEAD`',
            'canonical checkout as stable coordination/integration view',
            'Read-only work may share state only without mutating or interfering',
            'separate workspaces and disjoint ownership',
            'disjoint ownership of branch, workspace, and file set',
            'Preserve/report ambiguous, dirty, or active state',
            'unless exact ownership and availability are established',
            'when ownership and availability remain established',
            'Treat unknown ownership or independence as unsafe',
            'Unsafe overlap or a moving base stops only the affected writer',
            'stops only the affected writer',
            '[orchestration](orchestration.md)',
        ):
            with self.subTest(required=required):
                self.assertIn(required, contract)

    def test_review_ready_pull_request_stacks_preserve_dependency_truth(
        self,
    ) -> None:
        agents = read_text("skills/operations/references/pr-stacks.md")
        glossary = " ".join(read_text("GLOSSARY.md").split())
        contract = " ".join(
            agents.split()
        )

        for required in (
            'Keep a dependent Issue natively blocked until its predecessor publishes a complete review-ready PR at an exact SHA',
            'Record PR, exact head, proof, and dependency state before clearing only that blocker',
            'native stacking from that SHA',
            'equivalent exact-base, review, rebase, revalidation, retarget, and merge-order invariants on an ordinary dependent branch',
            'Independent work may continue',
            'earliest layer owning failed acceptance',
            'cascade rebase/revalidation after lower-layer changes',
            'verify automatic rebase/retarget before calling upper layers current',
            'exact stack state across interruption and handoff',
            'review-ready, blocker-cleared, stacked, rebased, revalidated, retargeted, and merged separately',
        ):
            with self.subTest(required=required):
                self.assertIn(required, contract)

        self.assertIn("**Review-ready pull request stack**:", glossary)
        self.assertIn(
            "A dependency-ordered set of pull request layers whose exact heads, "
            "bases, proof, review, revalidation, retarget, and merge states are "
            "recorded independently",
            glossary,
        )

    def test_review_ready_stack_cases_cover_every_delivery_branch(self) -> None:
        payload = json.loads(
            read_text("tests/fixtures/review_ready_stack_cases.json")
        )
        cases = {
            case["id"]: {**payload["case-defaults"], **case}
            for case in payload["cases"]
        }

        self.assertEqual(payload["schema"], 1)
        self.assertEqual(
            set(cases),
            {
                "incomplete-predecessor",
                "native-transition",
                "native-stack",
                "fallback-ancestry",
                "independent",
                "lower-layer-fix-cascade",
                "dependency-order-merge-retarget",
                "interruption-recovery",
                "fresh-context-recovery",
            },
        )
        self.assertEqual(
            payload["contract"]["separate-reporting-states"],
            [
                "issue",
                "branch",
                "pull-request",
                "stacked",
                "review",
                "review-ready",
                "blocker-cleared",
                "rebased",
                "revalidated",
                "retargeted",
                "merged",
                "behavioral-live-verification",
            ],
        )

        for case in cases.values():
            with self.subTest(case=case["id"]):
                self.assertEqual(
                    review_ready_stack_decision(case),
                    case["expected-decision"],
                )

        native = cases["native-stack"]
        fallback = cases["fallback-ancestry"]
        self.assertEqual(native["ancestry"]["mode"], "native-stack")
        self.assertEqual(fallback["ancestry"]["mode"], "fallback-branch")
        self.assertEqual(
            native["ancestry"]["base"], native["predecessor"]["exact-head"]
        )
        self.assertEqual(
            fallback["ancestry"]["base"],
            fallback["predecessor"]["exact-head"],
        )

        mismatched_record = dict(cases["native-transition"])
        mismatched_record["transition-record"] = dict(
            mismatched_record["transition-record"],
            **{"exact-head": "f" * 40},
        )
        self.assertEqual(
            review_ready_stack_decision(mismatched_record),
            "stop-premature-blocker-clear",
        )

        premature_clear = dict(cases["incomplete-predecessor"])
        premature_clear["blocker-cleared"] = True
        self.assertEqual(
            review_ready_stack_decision(premature_clear),
            "stop-premature-blocker-clear",
        )

        missing_predecessor_pr = dict(cases["native-transition"])
        missing_predecessor_pr["predecessor"] = dict(
            missing_predecessor_pr["predecessor"], **{"pull-request": ""}
        )
        missing_predecessor_pr["transition-record"] = dict(
            missing_predecessor_pr["transition-record"],
            **{"predecessor-pr": ""},
        )
        self.assertEqual(
            review_ready_stack_decision(missing_predecessor_pr),
            "stop-premature-blocker-clear",
        )

        missing_native_before_state = dict(cases["native-transition"])
        missing_native_before_state["native-blocked"] = False
        self.assertEqual(
            review_ready_stack_decision(missing_native_before_state),
            "stop-premature-blocker-clear",
        )

        unverified_ancestry = dict(cases["fallback-ancestry"])
        unverified_ancestry["ancestry"] = dict(
            unverified_ancestry["ancestry"], verified=False
        )
        self.assertEqual(
            review_ready_stack_decision(unverified_ancestry),
            "stop-invalid-ancestry",
        )

        fallback_despite_native_support = dict(cases["fallback-ancestry"])
        fallback_despite_native_support["native-stacking-available"] = True
        self.assertEqual(
            review_ready_stack_decision(fallback_despite_native_support),
            "stop-invalid-ancestry",
        )

        wrong_fix_layer = dict(cases["lower-layer-fix-cascade"])
        wrong_fix_layer["review-fix"] = dict(
            wrong_fix_layer["review-fix"], **{"applied-layer": "layer-2"}
        )
        self.assertEqual(
            review_ready_stack_decision(wrong_fix_layer),
            "stop-wrong-fix-layer",
        )

        missing_revalidation = dict(cases["lower-layer-fix-cascade"])
        missing_revalidation["lower-layer-change"] = dict(
            missing_revalidation["lower-layer-change"], revalidated=[]
        )
        self.assertEqual(
            review_ready_stack_decision(missing_revalidation),
            "stop-stale-dependent",
        )

        wrong_merge_order = dict(cases["dependency-order-merge-retarget"])
        wrong_merge_order["merge"] = dict(
            wrong_merge_order["merge"],
            **{"actual-order": ["layer-2", "layer-1"]},
        )
        self.assertEqual(
            review_ready_stack_decision(wrong_merge_order),
            "stop-out-of-order-merge",
        )

        unverified_retarget = dict(cases["dependency-order-merge-retarget"])
        unverified_retarget["merge"] = dict(
            unverified_retarget["merge"], **{"retarget-verified": False}
        )
        self.assertEqual(
            review_ready_stack_decision(unverified_retarget),
            "stop-stale-upper-layer",
        )

        self.assertEqual(
            cases["dependency-order-merge-retarget"]["merge"]["events"],
            [
                "merge-layer-1",
                "automatic-retarget-layer-2",
                "verify-retarget-layer-2",
                "mark-layer-2-current",
                "merge-layer-2",
            ],
        )

        premature_upper_merge = dict(
            cases["dependency-order-merge-retarget"]
        )
        premature_upper_merge["merge"] = dict(
            premature_upper_merge["merge"],
            events=[
                "merge-layer-1",
                "merge-layer-2",
                "automatic-retarget-layer-2",
                "verify-retarget-layer-2",
                "mark-layer-2-current",
            ],
        )
        self.assertEqual(
            review_ready_stack_decision(premature_upper_merge),
            "stop-stale-upper-layer",
        )

        for case_id in ("interruption-recovery", "fresh-context-recovery"):
            with self.subTest(durable_recovery=case_id):
                self.assertEqual(
                    cases[case_id]["recovery"]["recorded-on"],
                    ["issue", "pull-request"],
                )

        incomplete_recovery = dict(cases["fresh-context-recovery"])
        incomplete_recovery["recovery"] = {
            **incomplete_recovery["recovery"],
            "exact-stack-state": {
                key: value
                for key, value in incomplete_recovery["recovery"][
                    "exact-stack-state"
                ].items()
                if key != "next-action"
            },
        }
        self.assertEqual(
            review_ready_stack_decision(incomplete_recovery),
            "stop-incomplete-recovery",
        )

    def test_delivery_finalization_contract_is_concise_and_host_neutral(
        self,
    ) -> None:
        agents = " ".join(read_text("skills/operations/references/finalization.md").split())
        glossary = " ".join(read_text("GLOSSARY.md").split())

        for required in (
            'Begin only after review and a verified terminal disposition',
            'open/review-ready PRs are not terminal',
            'Remove only clean, exact, task-owned transient resources no stack layer still needs',
            'Authority to create explicitly disposable resources includes teardown',
            'Age/cleanliness alone never establishes eligibility',
            'Preserve Issues, PRs, commits, tags, releases, proof',
            "persistent, shared, production, materially changed, protected, gated, "
            "dirty, active, user-owned, or ambiguous resources",
            'until authorized',
            'requires code/docs in the intended base',
            "including deployment when required",
            "Check every temporary checkout for removal",
            'verify consumers before removal',
            "unpublished work is not assumed remotely recoverable",
            'uniqueness alone does not establish importance',
            'Verified disposable packages, builds, fixtures, and superseded experiments need no archive or indefinite retention',
            'known owner, and next action',
            'Continue eligible independent cleanup',
            "Verify each removal's after-state",
            '[Reconciliation](reconciliation.md) with exact path, branch, HEAD, files, reason, and next action',
            "closed but not fully finalized",
            'native closing linkage only for full Issue resolution, references for partial work',
            'Close parents after acceptance and required children are terminal',
            'Close proof/experiment Issues after recording evidence/decision',
            'duplicates/supersessions need a durable link',
            'Keep deferred work open; never delete Issues',
            "outcome, review, merge, closure, cleanup, finalization, and behavioral "
            "Live Verification separately",
        ):
            with self.subTest(required=required):
                self.assertIn(required, agents)

        self.assertIn("**Delivery Finalization**:", glossary)
        self.assertIn(
            "The post-review lifecycle step for a verified terminal outcome",
            glossary,
        )

        implementation = " ".join(read_text("skills/operations/references/implementation.md").split())
        self.assertIn('checkouts are temporary through Delivery Finalization', implementation)
        self.assertIn("secrets and databases never belong in Git", implementation)

    def test_repository_reconciliation_contract_is_bounded_and_approval_gated(
        self,
    ) -> None:
        agents = " ".join(read_text("skills/operations/references/reconciliation.md").split())
        glossary = " ".join(read_text("GLOSSARY.md").split())

        for required in (
            "Repository Reconciliation is a bounded repair path triggered when "
            "orientation detects drift",
            "Refresh exact repository, tracker, settings, workspace, process, "
            "temporary-resource, dependency, and ownership evidence",
            "exact identity, evidence, classification, proposed action, "
            "reversibility, reason, and next action",
            "one scoped batch approval before mutating legacy resources",
            "Verify every exact after-state",
            "Preserve unknown, dirty, active, shared, persistent, unique, "
            "user-owned, ambiguous, protected, and materially changed state",
            "inspected, proposed, approved, cleaned, closed, preserved, "
            "reconciled, released, and Live Verified states separately",
        ):
            with self.subTest(required=required):
                self.assertIn(required, agents)

        self.assertIn("**Repository Reconciliation**:", glossary)
        self.assertIn(
            "A bounded repair path triggered when repository orientation "
            "detects drift",
            glossary,
        )

    def test_repository_reconciliation_cases_fail_closed_and_preserve_state(
        self,
    ) -> None:
        payload = json.loads(
            read_text("tests/fixtures/repository_reconciliation_cases.json")
        )
        cases = {}
        for item in payload["cases"]:
            case = {**payload["case-defaults"], **item}
            case["manifest"] = {
                **payload["manifest-defaults"],
                **item.get("manifest", {}),
            }
            cases[case["id"]] = case

        self.assertEqual(payload["schema"], 1)
        self.assertFalse(payload["contract"]["real-resource-actions"])
        self.assertEqual(
            payload["contract"]["evidence-scope"],
            [
                "repository",
                "tracker",
                "settings",
                "workspace",
                "process",
                "temporary-resource",
                "dependency",
                "ownership",
            ],
        )
        self.assertEqual(
            payload["contract"]["separate-reporting-states"],
            [
                "inspected",
                "proposed",
                "approved",
                "cleaned",
                "closed",
                "preserved",
                "reconciled",
                "released",
                "live-verified",
            ],
        )
        self.assertEqual(
            set(payload["contract"]["manifest-fields"]),
            RECONCILIATION_MANIFEST_FIELDS,
        )
        self.assertEqual(
            set(payload["contract"]["preserve-flags"]),
            RECONCILIATION_PRESERVE_FLAGS,
        )
        self.assertEqual(
            set(cases),
            {
                "no-drift",
                "await-approval",
                "approved-exact-action",
                "unapproved-action",
                "changed-issue-before-mutation",
                "changed-pull-request-before-mutation",
                "changed-resource-before-mutation",
                "unverified-after-state",
                "already-resolved",
                "blocked-next-action",
                "unknown",
                "dirty",
                "active",
                "shared",
                "persistent",
                "unique",
                "user-owned",
                "ambiguous",
                "protected",
                "materially-changed",
            },
        )
        for case in cases.values():
            with self.subTest(case=case["id"]):
                self.assertEqual(
                    repository_reconciliation_decision(case),
                    case["expected-decision"],
                )

        approved = cases["approved-exact-action"]
        self.assertEqual(
            approved["sequence"],
            [
                "inspect",
                "propose",
                "approve",
                "recheck",
                "mutate",
                "verify",
            ],
        )
        missing_field = dict(approved)
        missing_field["manifest"] = {
            key: value
            for key, value in approved["manifest"].items()
            if key != "next-action"
        }
        self.assertEqual(
            repository_reconciliation_decision(missing_field),
            "stop-incomplete-manifest",
        )

    def test_delivery_finalization_cases_cover_every_required_branch(self) -> None:
        payload = json.loads(
            read_text("tests/fixtures/delivery_finalization_cases.json")
        )
        terminal_cases = {case["id"]: case for case in payload["terminal-cases"]}
        resource_cases = {
            case["id"]: {**payload["resource-defaults"], **case}
            for case in payload["resource-cases"]
        }
        issue_cases = {case["id"]: case for case in payload["issue-cases"]}
        durable_cases = {
            case["id"]: case for case in payload["durable-truth-cases"]
        }
        reports = {case["id"]: case for case in payload["report-cases"]}

        self.assertEqual(payload["schema"], 1)
        self.assertEqual(
            payload["contract"]["separate-reporting-states"],
            [
                "outcome",
                "review",
                "merge",
                "closure",
                "cleanup",
                "finalization",
                "behavioral-live-verification",
            ],
        )
        self.assertEqual(
            set(terminal_cases),
            {
                "merged",
                "approved-alternative-delivery",
                "cancelled",
                "duplicated",
                "superseded",
                "equivalent-conclusive-closure",
                "open",
                "review-ready",
                "local-only-required-work",
                "required-deployment-pending",
                "required-deployment-verified",
            },
        )
        self.assertFalse(payload["contract"]["real-resource-actions"])
        for case in terminal_cases.values():
            with self.subTest(terminal=case["id"]):
                self.assertEqual(
                    terminal_finalization_decision(case),
                    case["expected-decision"],
                )
        incomplete_review = dict(
            terminal_cases["merged"], **{"review-complete": False}
        )
        self.assertEqual(
            terminal_finalization_decision(incomplete_review),
            "do-not-finalize",
        )
        unverified_disposition = dict(
            terminal_cases["cancelled"], **{"disposition-verified": False}
        )
        self.assertEqual(
            terminal_finalization_decision(unverified_disposition),
            "do-not-finalize",
        )

        clean_cases = {
            case["resource-type"]
            for case in resource_cases.values()
            if case["id"].startswith("clean-")
        }
        self.assertEqual(clean_cases, TRANSIENT_RESOURCE_TYPES)
        premature_cleanup = dict(
            resource_cases["clean-worktree"],
            **{"finalization-started": False},
        )
        self.assertEqual(
            resource_finalization_decision(premature_cleanup),
            "do-not-touch",
        )
        required_preservation_cases = {
            "dirty",
            "active",
            "unique",
            "shared",
            "persistent",
            "user-owned",
            "ambiguous",
            "protected",
            "materially-changed",
            "still-needed-stack",
        }
        self.assertTrue(required_preservation_cases <= set(resource_cases))
        for case in resource_cases.values():
            with self.subTest(resource=case["id"]):
                decision = resource_finalization_decision(case)
                self.assertEqual(decision, case["expected-decision"])
                if decision == "remove":
                    self.assertEqual(case["before-state"], "present")
                    self.assertEqual(case["after-state"], "absent")
                elif decision in {"preserve", "reconcile"}:
                    self.assertEqual(case["before-state"], case["after-state"])

        ambiguous = resource_cases["ambiguous"]
        self.assertEqual(
            set(ambiguous["reconciliation-handoff"]),
            {"path", "branch", "head", "files", "reason", "next-action"},
        )
        incomplete_handoff = dict(ambiguous)
        incomplete_handoff["reconciliation-handoff"] = {
            key: value
            for key, value in ambiguous["reconciliation-handoff"].items()
            if key != "next-action"
        }
        self.assertEqual(
            resource_finalization_decision(incomplete_handoff),
            "stop-incomplete-reconciliation-handoff",
        )

        self.assertEqual(
            set(issue_cases),
            {
                "complete",
                "partial",
                "parent",
                "proof",
                "experiment",
                "duplicate",
                "superseded",
                "deferred",
            },
        )
        for case in issue_cases.values():
            with self.subTest(issue=case["id"]):
                decision = issue_closure_decision(case)
                self.assertEqual(decision, case["expected-decision"])
                self.assertNotIn("delete", decision)

        missing_partial_reference = dict(
            issue_cases["partial"], **{"durable-reference": False}
        )
        self.assertEqual(
            issue_closure_decision(missing_partial_reference),
            "stop-missing-reference",
        )
        parent_not_ready = dict(
            issue_cases["parent"], **{"required-children-terminal": False}
        )
        self.assertEqual(
            issue_closure_decision(parent_not_ready), "keep-open-parent"
        )
        proof_not_recorded = dict(
            issue_cases["proof"], **{"evidence-or-decision-recorded": False}
        )
        self.assertEqual(
            issue_closure_decision(proof_not_recorded), "keep-open-proof"
        )

        self.assertEqual(
            set(durable_cases),
            {"issue", "pull-request", "commit", "tag", "release", "proof"},
        )
        for case in durable_cases.values():
            with self.subTest(durable_truth=case["id"]):
                self.assertEqual(case["decision"], "preserve")
                self.assertEqual(case["before-state"], case["after-state"])

        for case in reports.values():
            with self.subTest(report=case["id"]):
                self.assertEqual(
                    finalization_report(case), case["expected-report"]
                )

    def test_retirement_transitions_preserve_protection_and_require_proof(self) -> None:
        payload = json.loads(read_text("tests/fixtures/delivery_finalization_cases.json"))
        cases = {
            case["id"]: {**payload["resource-defaults"], **case}
            for case in payload["resource-cases"]
        }
        for before, after in (
            ("required-evidence-local", "required-evidence-durable"),
            ("persistent-state-in-checkout", "persistent-state-stable"),
            ("dependency-unresolved", "dependency-resolved"),
            ("process-unresolved", "process-resolved"),
        ):
            with self.subTest(before=before, after=after):
                self.assertEqual(resource_finalization_decision(cases[before]), "preserve")
                self.assertEqual(resource_finalization_decision(cases[after]), "remove")
        for name in ("dependency-resolved", "process-resolved"):
            for field in ("task-owned", "authority", "verified"):
                case = dict(cases[name])
                case["consumer-proof"] = dict(case["consumer-proof"], **{field: False})
                self.assertEqual(resource_finalization_decision(case), "preserve")
        for name in ("generated-packages", "required-evidence-durable", "dependency-resolved"):
            for protection in ("dirty", "active", "shared", "persistent", "production",
                               "materially-changed", "protected", "gated", "user-owned",
                               "needed-by-remaining-layer"):
                with self.subTest(resource=name, protection=protection):
                    self.assertEqual(resource_finalization_decision(
                        dict(cases[name], **{protection: True})), "preserve")
            for field in ("information-disposition", "persistent-state-outside", "consumer-state"):
                case = dict(cases[name])
                del case[field]
                self.assertEqual(resource_finalization_decision(case), "preserve")
        for case in cases.values():
            if case["expected-decision"] in {"preserve", "reconcile"}:
                exception = case["retained-exception"]
                for field in ("target", "condition", "owner", "next-action"):
                    self.assertTrue(exception[field].strip())
        terminal = payload["terminal-cases"][0]
        for field in ("required-work-integrated", "required-delivery-verified"):
            case = dict(terminal)
            del case[field]
            self.assertEqual(terminal_finalization_decision(case), "do-not-finalize")
        for disposition in ("cancelled", "superseded"):
            self.assertEqual(terminal_finalization_decision(dict(terminal, **{
                "disposition": disposition, "required-work-integrated": False,
                "required-delivery-verified": False,
            })), "begin-finalization")
        report = payload["report-cases"][0]
        for field in ("target", "condition", "owner", "next-action", "retention-justified"):
            exception = dict(report["retained-exceptions"][0])
            del exception[field]
            self.assertEqual(finalization_report(dict(report, **{
                "retained-exceptions": [exception],
            })), "closed-not-fully-finalized")

    def test_workspace_isolation_cases_cover_every_selection_branch(
        self,
    ) -> None:
        payload = json.loads(
            read_text("tests/fixtures/workspace_isolation_cases.json")
        )
        cases = {
            case["id"]: {**payload["case_defaults"], **case}
            for case in payload["cases"]
        }

        self.assertEqual(payload["schema"], 1)
        self.assertEqual(
            set(cases),
            {
                "mutating",
                "read-only",
                "independent",
                "overlapping",
                "dirty",
                "active",
                "ambiguous",
                "moving-base",
                "owned-continuation",
                "unproven-continuation",
            },
        )
        self.assertEqual(
            set(payload["contract"]["start_record_fields"]),
            {
                "intended-base",
                "branch",
                "workspace-path",
                "ownership",
                "starting-head",
            },
        )

        for case in cases.values():
            with self.subTest(case=case["id"]):
                self.assertEqual(
                    workspace_isolation_decision(case),
                    case["expected_decision"],
                )

        for case_id in ("overlapping", "moving-base"):
            with self.subTest(unrelated_continuation=case_id):
                self.assertEqual(
                    cases[case_id]["unrelated_work_decision"], "continue"
                )

        unsafe_reuse = dict(cases["ambiguous"], reuse_existing=True)
        self.assertEqual(
            workspace_isolation_decision(unsafe_reuse),
            "stop-affected-writer",
        )

        unknown_independence = dict(
            cases["independent"], independence="unknown"
        )
        self.assertEqual(
            workspace_isolation_decision(unknown_independence),
            "stop-affected-writer",
        )

        unknown_ownership = dict(
            cases["mutating"], selected_ownership_known=False
        )
        self.assertEqual(
            workspace_isolation_decision(unknown_ownership),
            "stop-affected-writer",
        )

        interfering_reader = dict(
            cases["read-only"], interferes_with_writer=True
        )
        self.assertEqual(
            workspace_isolation_decision(interfering_reader),
            "stop-affected-work",
        )

        missing_record = dict(cases["mutating"])
        del missing_record["start_record"]
        self.assertEqual(
            workspace_isolation_decision(missing_record),
            "stop-affected-writer",
        )

        missing_claim = dict(cases["mutating"])
        missing_claim["ownership_claims"] = []
        self.assertEqual(
            workspace_isolation_decision(missing_claim),
            "stop-affected-writer",
        )

        independent_claims = cases["independent"]["ownership_claims"]
        self.assertEqual(len(independent_claims), 2)
        for resource in ("branch", "workspace", "file-set"):
            duplicate = dict(cases["independent"])
            duplicate["ownership_claims"] = [
                dict(claim) for claim in independent_claims
            ]
            duplicate["ownership_claims"][1][resource] = (
                duplicate["ownership_claims"][0][resource]
            )
            with self.subTest(duplicate_resource=resource):
                self.assertEqual(
                    workspace_isolation_decision(duplicate),
                    "stop-affected-writer",
                )

    def test_wayfinder_maps_only_the_visible_github_frontier(self) -> None:
        skill = read_text("skills/operations/procedures/wayfinder/index.md")
        normalized = " ".join(skill.split())
        wayfinder = frontmatter_metadata("skills/operations/procedures/wayfinder/index.md")
        self.assertNotIn("handoff-skill", wayfinder)
        self.assertEqual(
            wayfinder["completion"], "resolved-decisions-and-workflow-continuation"
        )
        for required in (
            'owning repository',
            'dependent decisions',
            "regardless of predicted session length",
            'never implements the destination',
            'Refer to Issues by descriptive linked titles',
            "## Question",
            "## Type",
            '## Typed routing',
            "Research (AFK)",
            "Prototype (HITL)",
            "Grilling (HITL)",
            "Task (HITL or AFK)",
            "[research](../research/index.md) procedure",
            "[prototype](../prototype/index.md) procedure",
            'without another workflow-selection question',
            "breadth-first",
            'visible frontier',
            "native blocking",
            'assign it before work',
            'Never impersonate the human',
            "Publish only after approval",
            'close the Issue',
            'Stop when a reliable spec can be stated',
        ):
            self.assertIn(required, normalized)
        for forbidden in (
            "setup-matt-pocock-skills",
            "local-markdown",
            "Fire the research subagents",
            "100K",
            "more than one agent session can hold",
        ):
            self.assertNotIn(forbidden, skill)

        router = read_text("skills/operations/SKILL.md")
        normalized_router = " ".join(router.split())
        self.assertIn(
            'Map dependent unresolved decisions',
            normalized_router,
        )
        self.assertNotIn(
            "use `wayfinder` only when a large effort still has an unclear",
            normalized_router,
        )

    def test_prototype_answers_a_typed_decision_issue(self) -> None:
        skill = " ".join(read_text("skills/operations/procedures/prototype/index.md").split())
        for required in (
            "Prototype Decision Issue",
            "without another human selection",
            "[LOGIC.md](LOGIC.md)",
            "[UI.md](UI.md)",
            'smallest smoke check',
            "authorized decision-maker",
            "resume the owning workflow's next incomplete step",
            "decision evidence, not production code",
            "owning GitHub Issue",
            "throwaway branch",
        ):
            self.assertIn(required, skill)

    def test_research_answers_a_typed_decision_issue(self) -> None:
        skill = " ".join(read_text("skills/operations/procedures/research/index.md").split())
        for required in (
            "Research Decision Issue",
            "without asking the human to select it",
            "primary sources",
            "facts from inference",
            "owning GitHub Issue",
            "background agent",
        ):
            self.assertIn(required, skill)

    def test_grilling_keeps_the_exhaustive_frontier(self) -> None:
        skill = read_text("skills/operations/procedures/grilling/index.md")
        self.assertIn("Interview the user relentlessly", skill)
        self.assertIn("Ask the whole frontier in one round", skill)
        self.assertIn("frontier is empty", skill)
        self.assertNotIn("question limit", skill)

    def test_readme_explains_package_and_registry_boundaries(self) -> None:
        readme = read_text("README.md")
        for required in (
            "Skill Catalogue",
            "Product Registry",
            "Plugin Registry",
            "fresh session",
            "duplicate",
        ):
            self.assertIn(required, readme)

    def test_readme_explains_project_direction_runtime_and_limits(self) -> None:
        readme = read_text("README.md")
        normalized = " ".join(readme.split())
        self.assertNotIn("The workflow Skills are human-controlled.", readme)
        self.assertNotIn("human-controlled planning workflows", readme)
        for required in (
            "VISION.md`, `MISSION.md`, and `OBJECTIVE.md",
            "model-invocable",
            "Project Direction procedure selected through",
            "SessionStart",
            "UserPromptSubmit",
            "SubagentStart",
            "8,192 bytes per file",
            "16,384 bytes combined",
            'upstream',
            "ahead/behind",
            "`potentially_stale`",
            "without network access or checkout mutation",
            "does not prove reinjection after a subagent's private compaction",
            "review and trust",
        ):
            with self.subTest(required=required):
                self.assertIn(required, normalized)

    def test_readme_trusts_each_repository_for_grok_project_rules(self) -> None:
        # Grok 1.0.44 skips a repository's own AGENTS.md until the folder is
        # trusted; grok -p skips it silently (#167).
        normalized = " ".join(read_text("README.md").split())
        for required in (
            "grok --trust inspect",
            "`grok -p` silently skips the file",
            "`Project trusted: yes`",
            '`"projectTrusted": true`',
            "subdirectories and Git worktrees",
        ):
            with self.subTest(required=required):
                self.assertIn(required, normalized)

    def test_readme_records_per_harness_lifecycle_delivery(self) -> None:
        readme = read_text("README.md")
        normalized = " ".join(readme.split())
        self.assertNotIn("Claude lifecycle-hook acceptance is not claimed", readme)
        self.assertNotIn("OpenCode uses shared Skills", readme)
        for required in (
            "| Delivering events | Ignored or inert events"
            " | Delivery mechanism | Fallback that still applies |",
            "| Codex | `SessionStart`, `UserPromptSubmit`, `SubagentStart` |",
            "| Claude Code | `SessionStart`, `UserPromptSubmit`, `SubagentStart` |",
            "| Grok Build | `PreToolUse`, on the first tool call of a session |",
            "| OpenCode | Every session, appended to the system prompt |",
        ):
            with self.subTest(required=required):
                self.assertIn(required, readme)
        # On both packaged-hook harnesses the loader answers PreToolUse only with the
        # Elon gate; the harnesses themselves do deliver PreToolUse output (#176).
        self.assertEqual(
            readme.count(
                "The loader emits nothing on `PreToolUse`; it runs only the Elon gate | Plugin hook"
            ),
            2,
        )
        self.assertNotIn("`PreToolUse` delivers nothing", readme)
        self.assertNotIn("| None identified |", readme)
        for required in (
            "`UserPromptSubmit` and `SubagentStart` delivery was not separately exercised live",
        ):
            with self.subTest(required=required):
                self.assertIn(required, normalized)

    def test_instructions_say_harness_for_the_program_and_machine_for_the_computer(self) -> None:
        # Chromeria's system glossary avoids "host" for both meanings (#213).
        # Only the ADR's unchanged file path and the UI prototype's host page,
        # the existing page that hosts variants, may keep the word.
        allowed = {
            "global/AGENTS.md": ("0001-persistent-host-automation.md",),
            "skills/operations/procedures/prototype/UI.md": ("Choose the host", "sensible host",
                                                             "possible host", "existing\n   host"),
        }
        paths = ["global/AGENTS.md", "GLOSSARY.md", "AGENTS.md"] + sorted(
            str(path.relative_to(ROOT)) for path in (ROOT / "skills/operations").rglob("*")
            if path.is_file() and path.suffix in {".md", ".json"})
        for relative in paths:
            text = read_text(relative)
            for phrase in allowed.get(relative, ()):
                text = re.sub(phrase, "", text)
            with self.subTest(path=relative):
                self.assertEqual(re.findall(r"\bhosts?\b", text, flags=re.IGNORECASE), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)

"""Parse the Project Direction hook block back into one payload."""

from __future__ import annotations

import json

BLOCK_START = "<<<AGENTSMD_PROJECT_DIRECTION_V1>>>"
BLOCK_END = "<<<END_AGENTSMD_PROJECT_DIRECTION_V1>>>"
# The user's exact wording (#201), so the oracle does not come from the loader.
REMINDER = (
    "Reply rules: result first, at most three sentences unless asked or a risk "
    "needs more. Apply the Elon method in your reasoning before any design "
    "recommendation; don't paste the record into chat. Before writing "
    "unverified, probably, not checked, or I don't know about something you "
    "can check within reach and authority, check it first. Do every step you "
    "can yourself: log in, click, get codes from the vault, email or messages, "
    "and sign when you have the access and authority. Hand a step to the user "
    "only when they alone can do it or you lack permission."
)


def block_end(nonce: str) -> str:
    return f"<<<END_AGENTSMD_PROJECT_DIRECTION_V1 {nonce}>>>"


def expand_git(raw: dict) -> dict:
    """Expand compact wire git metadata back to the canonical structured shape."""
    if isinstance(raw.get("branch"), dict) and "name" in raw["branch"]:
        return raw
    b = raw.get("branch")
    if isinstance(b, str):
        branch = {"state": "branch", "name": b}
    elif isinstance(b, dict) and b.get("state") == "detached":
        branch = {"state": "detached", "name": None}
    elif isinstance(b, dict):
        branch = {"state": "unknown", "name": None, "reason": b.get("reason")}
    else:
        branch = {"state": "unknown", "name": None, "reason": None}

    h = raw.get("head")
    if isinstance(h, str):
        head = {"state": "known", "sha": h}
    elif isinstance(h, dict):
        head = {"state": "unknown", "sha": None, "reason": h.get("reason")}
    else:
        head = {"state": "unknown", "sha": None, "reason": None}

    u = raw.get("upstream")
    if isinstance(u, str):
        upstream = {"state": "known", "ref": u}
    elif isinstance(u, dict):
        upstream = {"state": "unknown", "ref": u.get("ref"), "reason": u.get("reason")}
    elif branch["state"] == "detached":
        upstream = {"state": "unknown", "ref": None, "reason": "detached_head"}
    elif branch["state"] != "branch":
        upstream = {"state": "unknown", "ref": None, "reason": "branch_unknown"}
    elif head["state"] != "known":
        upstream = {"state": "unknown", "ref": None, "reason": "head_unknown"}
    else:
        upstream = {"state": "unknown", "ref": None, "reason": "not_configured"}

    d = raw.get("divergence")
    if isinstance(d, dict) and "ahead" in d:
        divergence = {"state": "known", "ahead": d["ahead"], "behind": d["behind"]}
    elif isinstance(d, dict):
        divergence = {"state": "unknown", "ahead": None, "behind": None, "reason": d.get("reason")}
    elif upstream["state"] != "known":
        divergence = {"state": "unknown", "ahead": None, "behind": None, "reason": "upstream_unknown"}
    else:
        divergence = {"state": "known", "ahead": 0, "behind": 0}

    p = raw.get("project_direction_diff")
    if isinstance(p, list):
        diff = {"state": "known", "files": p}
    elif isinstance(p, dict):
        diff = {"state": "unknown", "files": None, "reason": p.get("reason")}
    elif divergence["state"] != "known":
        diff = {"state": "unknown", "files": None, "reason": "divergence_unknown"}
    elif divergence["behind"] == 0:
        diff = {"state": "not_applicable", "files": [], "reason": "upstream_not_ahead_of_head"}
    else:
        diff = {"state": "known", "files": []}

    return {
        "branch": branch,
        "head": head,
        "upstream": upstream,
        "divergence": divergence,
        "project_direction_diff": diff,
    }


def parse_block(context: str) -> dict:
    """Return the JSON header with each section restored as a content field.

    A trailing conversation reminder is not part of the block and is dropped.
    Compact wire git structs are expanded to the canonical structured shape.
    """
    context = context.removesuffix("\n\n" + REMINDER)
    if not context.startswith(BLOCK_START + "\n"):
        raise ValueError("missing block start")
    header_line, _, rest = context[len(BLOCK_START) + 1 :].partition("\n")
    payload = json.loads(header_line)
    if isinstance(payload.get("git"), dict):
        payload["git"] = expand_git(payload["git"])
    nonce = payload.pop("sections", None)
    # With sections, only the end marker carrying the nonce closes the block.
    end = BLOCK_END if nonce is None else block_end(nonce)
    body, pointer, _ = rest.partition(end + "\n\nAgentsMD: at the start of every task")
    if pointer:
        rest = body + end
    if rest == end:
        rest = ""
    elif rest.endswith("\n" + end):
        rest = rest[: -(len(end) + 1)]
    else:
        raise ValueError("missing block end")
    if nonce is None:
        if rest:
            raise ValueError("sections without a nonce")
        return payload
    prefix = f"<<<AGENTSMD_SECTION {nonce} "
    sections: dict[str, str] = {}
    name = None
    lines: list[str] = []
    for line in rest.split("\n"):
        if line.startswith(prefix) and line.endswith(">>>"):
            if name is not None:
                sections[name] = "\n".join(lines)
            name, lines = line[len(prefix) : -3], []
        elif name is None:
            raise ValueError("text before the first section")
        else:
            lines.append(line)
    if name is not None:
        sections[name] = "\n".join(lines)
    for item in payload.get("files", []):
        if item["name"] in sections:
            item["content"] = sections.pop(item["name"])
    if "PREFERENCES.md" in sections:
        payload["preferences"]["content"] = sections.pop("PREFERENCES.md")
    if sections:
        raise ValueError(f"unexpected sections {sorted(sections)}")
    return payload

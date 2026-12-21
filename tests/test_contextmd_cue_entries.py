#!/usr/bin/env python3
"""ContextMD Cue entries in contextmd-cue/ point to procedures that exist and keep their pinned texts."""

from __future__ import annotations

import hashlib
import re
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / "contextmd-cue"
EXACT_KEY_STORE = ROOT / "contextmd"
# ContextMD's Cue loader skips an entry with any other field.
FIELDS = {"id", "name", "applies", "target"}
MAX_BODY_BYTES = 1800
# Training inputs for q4b-cloud-step64.
TRAINED = {
    "agentsmd-grilling": "d44af593c68166aaaee69013a821fa532fc6096b3f763c8596c77d996a5b155c",
    "agentsmd-research": "e4509a1f68cd32b90860f689735c3ffaa2c4f752aa94f579c69e7a8fc8abe0cd",
    "agentsmd-prototype": "59b4720e95acc6bcac67580b0ee13381fda1ea27c9937ddfecc2b65add4a33d9",
    "agentsmd-reflection": "60866d7b0ec4afdaf60782692ca69d5227a997c68f6c805d99573a2c79f3a027",
    "agentsmd-finalization": "ca7dd7baa92af921b7e3b5733e180cd96bcea63a30be5e7dd4ef4f422b17f4f7",
    "agentsmd-specify": "502efd2f7b4d34addbb234eeca8979258f5ed80a1e507f79c611af316c3de5bf",
    "agentsmd-project-direction": "6447bc0153960f6c8f70906ec5bc9c038b437df29a6b8214c67fcae2ebe84657",
    "agentsmd-reconciliation": "dc7f8724a1713054294530de85e9ec478a33ea8ec08d461af0862de15d778bcb",
    "agentsmd-wayfinder": "cd6cb28cf198a9694f898bcbecfdfeff904c9f446c12486c03656c1064bf3fc3",
}

# Reviewed inputs for the next retrain (toolboxmd/contextmd#4).
V2 = {
    "agentsmd-diagnosis": "df7dbc74b9a01abb678ad1092456429cad5bf88f7cc6468c2d9475e43badaf14",
    "agentsmd-reflection": "9518c8a1431f77955d4b6b05630667f6839f0e831b1be414cdcccd997966ae57",
    "agentsmd-research": "71d9ae4bc4190f9692e3eb94758d6f4053c9fb0b2940efd20d5da83fb4a33353",
    "agentsmd-software-design": "33ff6b87e2973c95d4b300efc685542ea1a831afec60c70871610a616d2b142b",
}


def parse(path: Path) -> tuple[dict[str, list[str]], str] | None:
    match = re.match(r"---\n(.*?)\n---\n(.*)", path.read_text(encoding="utf-8"), re.S)
    if not match:
        return None
    fields: dict[str, list[str]] = {}
    for line in match.group(1).splitlines():
        key, _, value = line.partition(":")
        fields.setdefault(key.strip(), []).append(value.strip())
    return fields, match.group(2).strip()


def problems(path: Path, skills: Path = ROOT / "skills") -> list[str]:
    """Why ContextMD's Cue loader would skip this entry or its pointer would lead nowhere; empty when valid."""
    parsed = parse(path)
    if parsed is None:
        return ["no front matter"]
    fields, body = parsed
    found = [f"unknown field {k!r}" for k in sorted(set(fields) - FIELDS)]
    for key in ("id", "name", "applies", "target"):
        values = fields.get(key, [])
        if len(values) != 1 or not values[0]:
            found.append(f"needs one {key}")
    targets = fields.get("target", [])
    if len(targets) == 1 and targets[0]:
        if targets[0].startswith(("/", "~")):
            found.append("target must be relative to resolve in every clone")
        else:
            resolved = (path.parent / targets[0]).resolve()
            if not resolved.is_relative_to(skills.resolve()) or not resolved.is_file():
                found.append(f"target {targets[0]} is not a file under skills/")
    if not body:
        found.append("empty body")
    elif len(body.encode()) > MAX_BODY_BYTES:
        found.append("body over the size limit")
    return found


def entries(store: Path = STORE) -> list[Path]:
    return [p for p in sorted(store.glob("*.md")) if p.name.lower() != "readme.md"]


class ContextmdCueEntries(unittest.TestCase):
    def test_each_entry_loads_and_points_to_a_procedure_in_this_repository(self):
        self.assertTrue(entries())
        for path in entries() + entries(STORE / "v2"):
            with self.subTest(entry=path.name):
                self.assertEqual(problems(path), [])

    def pinned_texts(self, store):
        paths = entries(store)
        texts = {}
        for path in paths:
            fields, _ = parse(path)
            applies = fields["applies"][0]
            if applies.startswith("'") and applies.endswith("'"):
                applies = applies[1:-1].replace("''", "'")
            texts[fields["id"][0]] = f"{fields['name'][0]}: {applies}"
        self.assertEqual(len(texts), len(paths), "ids must be unique")
        return {key: hashlib.sha256(text.encode()).hexdigest() for key, text in texts.items()}

    def test_cue_inputs_match_their_pinned_texts(self):
        served = self.pinned_texts(STORE)
        staged = self.pinned_texts(STORE / "v2")
        self.assertEqual(staged, V2)
        for entry_id, digest in TRAINED.items():
            with self.subTest(entry=entry_id):
                self.assertEqual(served[entry_id], digest)
        for entry_id, digest in staged.items():
            with self.subTest(entry=entry_id):
                self.assertNotEqual(served[entry_id], digest)

    def test_the_cue_folder_is_not_inside_the_exact_key_store(self):
        self.assertFalse(STORE.resolve().is_relative_to(EXACT_KEY_STORE.resolve()))
        self.assertFalse(EXACT_KEY_STORE.resolve().is_relative_to(STORE.resolve()))

    def test_entries_the_loader_would_skip_are_caught(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "skills").mkdir()
            (root / "skills/proc.md").write_text("x")
            store = root / "contextmd-cue"
            store.mkdir()
            good = "id: x\nname: X\napplies: When x.\ntarget: ../skills/proc.md"
            cases = {
                "good": (good, []),
                "exact-key-field": (good + "\ncommand: git commit", ["unknown field 'command'"]),
                "no-applies": (good.replace("applies: When x.", "applies:"), ["needs one applies"]),
                "absolute-target": (good.replace("../skills/proc.md", "/skills/proc.md"),
                                    ["target must be relative to resolve in every clone"]),
                "missing-target": (good.replace("proc.md", "gone.md"),
                                   ["target ../skills/gone.md is not a file under skills/"]),
            }
            for name, (front, expected) in cases.items():
                path = store / f"{name}.md"
                path.write_text(f"---\n{front}\n---\nFollow it.\n")
                with self.subTest(case=name):
                    self.assertEqual(problems(path, root / "skills"), expected)


if __name__ == "__main__":
    unittest.main()

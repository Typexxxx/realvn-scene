"""An empty reading of a card's picture is a failure, not a saved reference. Fake readers only; nothing is looked at.

    python_embeded/python.exe -B ComfyUI/custom_nodes/comfyui_scene_memory/tests/test_reference_empty.py
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base

from smcards import reference_jobs

SHA = "ab" * 32


def subject(n, appearance=("long black hair", "green eyes"), clothing=("black corset",)):
    return {"subject_id": f"subject_{n}", "identity_candidates": [], "appearance": list(appearance), "clothing": list(clothing),
            "pose": "", "spatial_position": "", "expression": "", "uncertainty": []}


def record(subjects, tags=()):
    vision = {"subjects": subjects, "composition": "", "rendering_style": "", "lighting": "", "materials_textures": "", "background": ""}
    return {"image_id": SHA, "tagger_runs": [{"model_id": "pixai", "tags": [
        {"tag": t, "category": "general", "score": .9} for t in tags]}], "vision_analysis": vision}


class EmptyReading(unittest.TestCase):
    def setUp(self):
        self.user = Path(tempfile.mkdtemp(dir=base.TEMP))
        (self.user / "scene_memory").mkdir()
        self.path = self.user / "pic.png"
        self.path.write_bytes(b"x")
        self.reads = 0

    def collect(self, rec, character="Heather"):
        def describe(path):
            self.reads += 1
            return rec
        payload = {"source": "janitor", "source_url": "u", "character": character, "card_text": "card",
                   "images": [{"sha256": SHA, "path": str(self.path), "nearby_text": "", "url": ""}]}
        ask = lambda prompt: (json.dumps({"characters": [{"name": "Heather", "appearance": "", "role": "main"}]})  # noqa: E731
                              if "List the characters" in prompt else "heather")
        return reference_jobs.collect(self.user, payload, describe=describe, ask=ask)

    def row(self):
        rows = json.loads((self.user / "scene_memory" / "characters.json").read_text(encoding="utf-8"))
        return next(r for r in rows if r["name"] == "Heather")

    def test_two_subjects_for_one_character_give_the_first_ones_look(self):
        self.assertEqual(self.collect(record([subject(1), subject(2, ("short blonde hair",), ())])), ["saved"])
        self.assertEqual(self.row()["reference"]["look"]["appearance"], ["long black hair", "green eyes"])

    def test_no_subjects_uses_the_taggers_hair_eyes_makeup_piercings(self):
        tags = ["long hair", "black hair", "green eyes", "choker", "dark lipstick", "ear piercing", "1girl", "couch"]
        self.assertEqual(self.collect(record([], tags)), ["saved"])
        got = self.row()["reference"]["look"]["appearance"]
        self.assertTrue({"black hair", "green eyes", "choker", "dark lipstick", "ear piercing"} <= set(got), got)
        self.assertNotIn("couch", got)

    def test_nothing_to_read_saves_no_reference_and_is_read_again(self):
        self.assertEqual(self.collect(record([])), ["no_description"])
        self.assertNotIn("reference", self.row())
        self.collect(record([]))
        self.assertEqual(self.reads, 2)  # the empty reading was not kept as a finished record

    def test_an_old_empty_record_is_read_again_and_heals(self):
        analysis = self.path.parent / "analysis"
        analysis.mkdir()
        (analysis / f"{SHA}.json").write_text(json.dumps(
            {"image_id": SHA, "tagger_runs": record([])["tagger_runs"], "vision_analysis": record([])["vision_analysis"]}), encoding="utf-8")
        self.assertEqual(self.collect(record([subject(1)])), ["saved"])
        self.assertEqual(self.reads, 1)
        self.assertEqual(self.row()["reference"]["look"]["appearance"], ["long black hair", "green eyes"])


if __name__ == "__main__":
    unittest.main()

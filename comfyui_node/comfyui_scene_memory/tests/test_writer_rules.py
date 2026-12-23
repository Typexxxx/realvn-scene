"""Writer brief: one safety tag chosen from the idea, every sheet look tag kept, names copied exactly. No GPU.

    python_embeded\python.exe -B ComfyUI\custom_nodes\comfyui_scene_memory\tests\test_writer_rules.py
"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base
from test_anima_prompting import SETTINGS, node_module

from smcards import character_lookup, characters, recipe_planner

SHEET = [{"name": "Tamsin", "aliases": [], "tags": "tamsin, one-punch man",
          "look": "short hair, curly hair, green hair, green eyes",
          "outfits": {"default": "tight dress, black dress, high slit"}, "version": "adult"},
         {"name": "Rias Gremory", "aliases": ["Rias"], "tags": "rias gremory, high school dxd",
          "look": "long hair, red hair, blue eyes", "outfits": {"default": "kuoh academy school uniform"}}]
MODES = ({}, {"prompt_only": True}, {"prompt_only": True, "faithful": True})


class WriterRules(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(character_lookup, "lookup", return_value=None))
        self.path = base.TEMP/"user"/"scene_memory"/"characters.json"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(SHEET), encoding="utf-8")
        self.addCleanup(lambda: self.path.unlink(missing_ok=True))

    def build(self, idea="Tamsin and Rias Gremory talking", **options):
        node = node_module()
        node.library = mock.Mock()
        node.library.return_value.approved.return_value = []
        with mock.patch.object(recipe_planner, "writer_hints", return_value=""):
            return node.WriterBrief().build(idea, "Anima", 1, 0, 0, "selected profile",
                settings_override=dict(SETTINGS), context_override={"examples": [], "guidance": []}, **options)[0]

    def test_writer_must_pick_exactly_one_safety_tag_that_fits_the_idea(self):
        for options in MODES:
            brief = self.build(**options)
            for part in ("exactly one safety tag", "safe, sensitive, nsfw, explicit", "content level"):
                self.assertIn(part, brief, options)

    def test_every_sheet_look_tag_must_appear_in_the_prompt(self):
        for options in MODES:
            brief = self.build(**options)
            self.assertIn("Every tag and look tag", brief, options)
            self.assertIn("hair, eyes and the outfit pieces", brief, options)
            for tag in ("short hair, curly hair, green hair, green eyes", "tight dress, black dress, high slit",
                        "long hair, red hair, blue eyes"):
                self.assertIn(tag, brief, options)

    def test_names_must_be_copied_exactly_as_spelled_in_the_sheet(self):
        for options in MODES:
            brief = self.build(**options)
            self.assertIn("exactly as spelled", brief, options)
            self.assertIn("rias gremory, high school dxd", brief, options)

    def test_no_sheet_rules_when_no_character_is_named(self):
        self.assertNotIn("exactly as spelled", self.build("an empty harbor at sunrise"))

    def test_pre_resolved_empty_sheet_does_not_read_characters(self):
        with mock.patch.object(characters, "load_characters") as load:
            brief = self.build("Tamsin at the pier", sheet_text="")
        load.assert_not_called()
        self.assertNotIn("Character sheet", brief)

    def test_named_characters_use_only_available_appearance_evidence_in_every_mode(self):
        row = {"name": "Lyra", "reference": {"canon": {"character_tag": "lyra", "series_tag": "glass_harbor"}}}
        unspecified = "Appearance and outfit are unspecified. Use the supplied name or tag and omit unsupported details."
        for options in MODES:
            with self.subTest(options=options):
                self.path.write_text(json.dumps([row]), encoding="utf-8")
                brief = self.build("Lyra walks along the pier", **options)
                self.assertIn("canon tag: lyra; series tag: glass_harbor", brief)
                self.assertIn(unspecified, brief)
                partial = {**row, "look": "silver hair"}
                self.path.write_text(json.dumps([partial]), encoding="utf-8")
                brief = self.build("Lyra walks along the pier", **options)
                self.assertIn("silver hair", brief)
                self.assertNotIn(unspecified, brief)
                rule = "For every named character, use only appearance and outfit details from the request or character sheet."
                self.assertIn(rule, brief)
                unknown = self.build("Captain Aster wears a red coat by the pier", **options)
                self.assertIn(rule, unknown)
                self.assertIn("Captain Aster wears a red coat", unknown)
                self.assertNotIn("Character sheet", unknown)
                unnamed = self.build("an empty harbor at sunrise", **options)
                self.assertNotIn("Character sheet", unnamed)
                self.assertNotIn(unspecified, unnamed)
                self.assertIn("Keep every pose, body position, camera angle, framing and composition detail", unnamed)

    def test_prompt_only_creative_clothing_applies_to_unnamed_characters(self):
        rule = "Choose clothing that fits the scene for unnamed characters when the request leaves it open."
        unknown = self.build("Captain Aster reads on the pier", prompt_only=True)
        unnamed = self.build("An adult sailor reads on the pier", prompt_only=True)
        self.assertNotIn("clothing and props that fit the character", unknown)
        self.assertIn(rule, unknown)
        self.assertIn(rule, unnamed)

    def test_adult_scenes_stay_adult_and_keep_their_genders(self):
        for options in MODES:
            brief = self.build(**options)
            self.assertIn("Every person in it is clearly an adult", brief, options)
            self.assertIn("two women are 2girls, yuri, with no 1boy", brief, options)

    def test_head_count_rule_in_instructions(self):
        head = node_module().HEAD_COUNT
        for tag in ("1girl", "1boy", "2girls", "solo"):
            self.assertIn(tag, head)
        for options in MODES:
            brief = self.build(**options)
            self.assertIn(node_module().SEX_NUDITY, brief, options)
            self.assertIn(head, brief, options)

    def test_school_and_solo_rules(self):
        for options in MODES:
            brief = self.build(**options)
            self.assertIn("no school uniforms, school settings, students or teacher roles", brief, options)
            self.assertIn("solo only with exactly one person", brief, options)

    def test_prompt_only_schema_caps_the_prompt_length(self):
        header = 'SceneMemorySettings ' + json.dumps({"context_tokens": 8192, "output_tokens": 1024, "prompt_only": True})
        payload = node_module().LocalWriter.payload(header + "\nbrief", "m", 1, "GPU", 8192, 1024)
        self.assertLessEqual(payload["format"]["properties"]["prompt"]["maxLength"], 2000)

    def test_sheet_function_carries_the_rules(self):
        text = characters.sheet_for("Tamsin", SHEET)
        self.assertIn("Every tag and look tag", text)
        self.assertIn("exactly as spelled", text)


if __name__ == "__main__":
    unittest.main()

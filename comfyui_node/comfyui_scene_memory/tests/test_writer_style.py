"""Writer brief keeps every pose detail, and speaks each render model's prompt style. No GPU, no renders.

    python_embeded\\python.exe -B ComfyUI\\custom_nodes\\comfyui_scene_memory\\tests\\test_writer_style.py
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base
from test_anima_prompting import SETTINGS, node_module

from smcards import model_settings, recipe_planner, render_profiles

USER = base.TEMP/"user"/"scene_memory"
STYLE = {"quality_tags": ["masterpiece", "best quality", "score_9"], "rating_tags": ["safe"],
         "format": "tags, then one short sentence", "trigger_words": ["newest"], "avoid": ["underscores"],
         "notes": "Use lowercase tags."}
IDEA = "wheel pose, high three-quarter back angle, legs on the LEFT of the frame, head on the RIGHT"


def build(idea=IDEA, checkpoint="", **options):
    node = node_module()
    node.library = mock.Mock()
    node.library.return_value.approved.return_value = []
    context = {"examples": [], "guidance": []}
    with mock.patch.object(recipe_planner, "writer_hints", return_value=""), \
         mock.patch.object(render_profiles, "profiles", return_value=[]):
        return node.WriterBrief().build(idea, "Anima", 1, 0, 0, "selected profile", checkpoint=checkpoint,
            settings_override=dict(SETTINGS), context_override=context, **options)[0]


class PoseDetail(unittest.TestCase):
    RULE = "every pose, body position, camera angle, framing and composition detail"

    def test_every_mode_demands_all_pose_detail_as_tags_plus_one_sentence(self):
        for options in ({}, {"prompt_only": True}, {"prompt_only": True, "faithful": True}):
            brief = build(**options)
            for part in (self.RULE, "as tags", "one short sentence", "Never drop"):
                self.assertIn(part, brief, options)

    def test_the_word_limit_never_beats_a_stated_pose(self):
        for options in ({}, {"prompt_only": True}, {"prompt_only": True, "faithful": True}):
            self.assertIn("rather than drop", build(**options), options)

    def test_the_writer_may_pick_a_framing_only_when_the_idea_gives_none(self):
        brief = build()
        self.assertNotIn("Pick one framing.", brief)
        self.assertIn("Pick one framing only when the request gives none", brief)

    def test_the_idea_text_is_still_last(self):
        self.assertTrue(build(prompt_only=True, faithful=True).rstrip().endswith(IDEA))


class StyleSheet(unittest.TestCase):
    def setUp(self):
        USER.mkdir(parents=True, exist_ok=True)
        self.path = USER/"model_settings.json"
        self.addCleanup(lambda: self.path.unlink(missing_ok=True))

    def write(self, entry):
        self.path.write_text(json.dumps({"diffusion_models": {"m.safetensors": {"cfg": 4, **entry}}}), encoding="utf-8")
        return model_settings.load(base.TEMP/"user")

    def test_prompt_style_is_loaded_and_formatted(self):
        text = self.write({"prompt_style": STYLE}).style_text("m.safetensors")
        for part in ("masterpiece, best quality, score_9", "safe", "tags, then one short sentence", "newest",
                     "underscores", "Use lowercase tags"):
            self.assertIn(part, text)

    def test_no_style_or_bad_style_gives_nothing(self):
        for entry in ({}, {"prompt_style": "oops"}, {"prompt_style": {"quality_tags": 5}}):
            self.assertEqual(self.write(entry).style_text("m.safetensors"), "", entry)
        self.assertEqual(self.write({}).style_text("unknown.safetensors"), "")

    def test_the_resolved_entry_keeps_the_other_settings(self):
        self.assertEqual(self.write({"prompt_style": STYLE}).model("m.safetensors")["cfg"], 4)


class StyleInBrief(unittest.TestCase):
    def setUp(self):
        USER.mkdir(parents=True, exist_ok=True)
        self.path = USER/"model_settings.json"
        self.path.write_text(json.dumps({"diffusion_models": {"m.safetensors": {"cfg": 4, "prompt_style": STYLE}}}),
                             encoding="utf-8")
        self.addCleanup(lambda: self.path.unlink(missing_ok=True))

    def test_a_known_model_adds_its_style(self):
        brief = build(checkpoint="m.safetensors", prompt_only=True)
        self.assertIn("Prompt style for the render model m.safetensors", brief)
        self.assertIn("Use lowercase tags", brief)
        self.assertIn("avoid", brief.casefold())

    def test_no_model_or_an_unknown_model_adds_nothing(self):
        self.assertNotIn("Prompt style for the render model", build(prompt_only=True))
        self.assertNotIn("Prompt style for the render model", build(checkpoint="other.safetensors", prompt_only=True))

    def test_the_app_adds_quality_tags_so_the_preview_brief_leaves_them_out(self):
        brief = build(checkpoint="m.safetensors", prompt_only=True)
        self.assertIn("Do not write quality or score tags", brief)
        self.assertNotIn("score_9", brief)

    def test_the_workflow_brief_uses_the_models_own_quality_tags(self):
        self.assertIn("exact quality tags: masterpiece, best quality, score_9.", build(checkpoint="m.safetensors"))

    def test_the_style_comes_before_the_idea(self):
        brief = build(checkpoint="m.safetensors", prompt_only=True)
        self.assertLess(brief.index("Prompt style for the render model"), brief.index("Requested idea:"))


if __name__ == "__main__":
    unittest.main()

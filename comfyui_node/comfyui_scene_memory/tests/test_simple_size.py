"""A requested width/height reaches a simple-graph (writer profile) recipe; everything else stays the profile's.

    python_embeded/python.exe -B ComfyUI/custom_nodes/comfyui_scene_memory/tests/test_simple_size.py
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_chat_render as chat
import test_model_settings as sheets

from smcards import chat_render, recipe_planner, writer_profiles

SETTINGS = {"steps": 20, "cfg": 4, "width": 832, "height": 1216, "sampler": "euler", "scheduler": "simple"}
SIZE = {"width": 1216, "height": 832}


class PlanSimpleSize(sheets.LoraBoost):
    def setUp(self):
        super().setUp()
        self.profile["settings"] = dict(SETTINGS)

    def plan(self, render_options=None):
        with mock.patch.object(writer_profiles.WriterProfiles, "get", return_value=self.profile), \
             mock.patch.object(writer_profiles.WriterProfiles, "__init__", return_value=None):
            return recipe_planner.plan_recipe("a lighthouse at dusk", writer_profile="writer-x", max_loras=1,
                                              render_options=render_options)

    def test_size_overrides_only_width_and_height(self):
        recipe = self.plan({"render_settings": {**SIZE, "steps": 99}})  # steps is not taken from the request
        self.assertEqual(recipe["settings"], {**SETTINGS, **SIZE})
        self.assertNotIn("render_settings", recipe)

    def test_no_size_keeps_the_profile_settings(self):
        for options in (None, {}, {"render_settings": {"steps": 9}}):
            self.assertEqual(self.plan(options)["settings"], SETTINGS)

    def test_the_overridden_recipe_still_validates(self):
        recipe = self.plan({"render_settings": SIZE})
        with mock.patch.object(writer_profiles.WriterProfiles, "get", return_value=self.profile), \
             mock.patch.object(writer_profiles.WriterProfiles, "__init__", return_value=None):
            recipe_planner.validate_recipe(recipe)
            for bad in ({"width": "x"}, {"width": 1217}, {"height": 8192}, {"steps": 3}):
                with self.assertRaises(ValueError, msg=str(bad)):
                    recipe_planner.validate_recipe({**recipe, "settings": {**recipe["settings"], **bad}})

    def test_a_bad_size_is_refused(self):
        for bad in ({"width": "x"}, {"width": 1217}, {"height": True}, {"width": 8192}):
            with self.assertRaises(ValueError, msg=str(bad)):
                self.plan({"render_settings": bad})


class ChatSendsSize(chat.MakeImage):
    def test_a_size_reaches_the_simple_graph_plan(self):
        writer = chat.Writer()
        with mock.patch.object(chat_render, "full_profile_for", return_value=None):
            self.make(writer, render_selection={"writer_auto": True, "render_settings": {**SIZE, "steps": 9}})
        plan = writer.calls[1][1]
        self.assertEqual((plan["writer_profile"], plan["render_settings"]), ("writer-abc", SIZE))

    def test_no_size_sends_no_render_settings(self):
        for selection in ({"writer_auto": True}, {"writer_auto": True, "render_settings": {"steps": 9}}):
            writer = chat.Writer()
            with mock.patch.object(chat_render, "full_profile_for", return_value=None):
                self.make(writer, render_selection=selection)
            self.assertNotIn("render_settings", writer.calls[1][1])


if __name__ == "__main__":
    unittest.main()

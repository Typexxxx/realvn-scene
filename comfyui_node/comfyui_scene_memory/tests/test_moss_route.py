"""MOSS-Image in the chat: the Writer preview keeps a render-profile lock for MOSS (it has no Writer-profile template,
so writer_auto cannot pick for it), and the chat plans the locked render profile. Fakes only, nothing rendered.

    python_embeded\\python.exe -B ComfyUI\\custom_nodes\\comfyui_scene_memory\\tests\\test_moss_route.py
"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_vn_moment import preview

from smcards import recipe_planner

ANSWER = json.dumps({"prompt": "a woman reads on a boat", "rating": "safe"})
MOSS = {"id": "moss-full", "checkpoint": "moss-image.safetensors"}


def ask(**extra):
    with mock.patch.object(recipe_planner, "choose_profile", return_value=(MOSS, "Locked to the requested render profile.")) as chosen:
        reply, sent = preview(ANSWER, profile="MOSS-Image", **extra)
    return reply, sent, chosen


class MossPreview(unittest.TestCase):
    def test_a_render_profile_lock_picks_the_moss_checkpoint(self):
        reply, sent, chosen = ask(render_selection={"locked": "moss-full"})
        self.assertEqual((reply["checkpoint"], reply["render_profile"]), ("moss-image.safetensors", "moss-full"))
        self.assertEqual(chosen.call_args.kwargs["locked"], "moss-full")
        self.assertEqual(chosen.call_args.kwargs["family"], "MOSS-Image")

    def test_the_moss_brief_is_the_moss_family_brief(self):
        _, sent, _ = ask(render_selection={"locked": "moss-full"})
        self.assertIn("MOSS-Image", sent["messages"][0]["content"])
        self.assertEqual(list(sent["format"]["properties"]), ["prompt", "rating"])

    def test_writer_auto_is_still_ignored_for_moss_and_other_families_without_a_template(self):
        for profile, selection in (("MOSS-Image", {"writer_auto": True}), ("Wan 2.2", {"locked": "wan-profile"}),
                                   ("MOSS-Image", None)):
            with self.subTest(profile, selection=selection), \
                 mock.patch.object(recipe_planner, "choose_profile", return_value=(MOSS, "x")) as chosen:
                reply, _ = preview(ANSWER, profile=profile, **({"render_selection": selection} if selection else {}))
                chosen.assert_not_called()
                self.assertEqual((reply["checkpoint"], reply["render_profile"]), ("", ""))


if __name__ == "__main__":
    unittest.main()

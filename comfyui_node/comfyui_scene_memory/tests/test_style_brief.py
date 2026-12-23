"""The <<LOOK>> slot of the writer brief: built by WriterBrief, accepted by the preview route. No GPU, no Ollama.

    python_embeded\\python.exe -B ComfyUI\\custom_nodes\\comfyui_scene_memory\\tests\\test_style_brief.py
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base  # noqa: F401  (stubs ComfyUI for the node under test)
from test_anima_prompting import SETTINGS, node_module
from test_vn_moment import preview

from smcards import recipe_planner, writer_preview

BLOCK = "<<LOOK>>\ncharacter: odile\nlook: long hair, green eyes\ntriggers: @aniod\n<</LOOK>>"
RULE = ("Reference picture of the main character (the picture decides hair, eyes and art style; "
        "the request decides outfit, pose and setting; write every trigger word exactly as given):")
MODES = ({}, {"prompt_only": True}, {"prompt_only": True, "faithful": True})


def build(**options):
    node = node_module()
    node.library = mock.Mock()
    node.library.return_value.approved.return_value = []
    with mock.patch.object(recipe_planner, "writer_hints", return_value=""):
        return node.WriterBrief().build("Odile reads", "Anima", 1, 0, 0, "selected profile",
            settings_override=dict(SETTINGS), context_override={"examples": [], "guidance": []},
            sheet_text="\nCharacter sheet:\n- Odile: white hair\n", **options)[0]


class BriefTests(unittest.TestCase):
    def test_look_slot_sits_after_the_character_sheet_and_before_the_request_in_every_mode(self):
        for options in MODES:
            brief = build(look_text=BLOCK, **options)
            self.assertIn(RULE + "\n" + BLOCK, brief, options)
            self.assertLess(brief.index("Character sheet:"), brief.index(RULE), options)
            self.assertLess(brief.index("<</LOOK>>"), brief.index("Requested idea:"), options)

    def test_no_look_text_means_no_slot_and_the_brief_is_unchanged(self):
        for options in MODES:
            brief = build(**options)
            self.assertNotIn("<<LOOK>>", brief)
            self.assertNotIn(RULE, brief)
            self.assertEqual(brief, build(look_text="", **options))


def sent_text(request):
    return "\n".join(message["content"] for message in request["messages"])


class PreviewRouteTests(unittest.TestCase):
    def test_the_route_passes_the_look_text_into_the_brief(self):
        _, sent = preview('{"prompt": "safe, 1girl, reading"}', look=BLOCK)
        self.assertIn(BLOCK, sent_text(sent))

    def test_without_look_the_brief_has_no_slot(self):
        _, sent = preview('{"prompt": "safe, 1girl, reading"}')
        self.assertNotIn("<<LOOK>>", sent_text(sent))

    def test_a_look_that_is_not_text_or_too_long_is_refused(self):
        for bad in (5, ["x"], "x" * 2001):
            with self.subTest(look=bad), self.assertRaises(writer_preview.web.HTTPBadRequest):
                preview('{"prompt": "safe, 1girl"}', look=bad)


if __name__ == "__main__":
    unittest.main()

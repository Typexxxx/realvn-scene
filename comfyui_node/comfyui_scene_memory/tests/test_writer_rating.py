"""The writer's "rating" answer: the brief sentence, the schema field after "prompt", and the parsed value in the
preview reply. The trained writer relies on this exact sentence.
No GPU, no Ollama, nothing rendered.

    python_embeded/python.exe -B ComfyUI/custom_nodes/comfyui_scene_memory/tests/test_writer_rating.py
"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_anima_prompting import SETTINGS, node_module
from test_vn_moment import payload, preview

from smcards import recipe_planner, writer_preview

ASKED = ('Return one JSON object with the complete positive "prompt" string and a "rating": one of safe, sensitive, '
         'nsfw, explicit, the content level the prompt shows.')
OLD = 'Return one JSON object containing only the complete positive "prompt" string.'
RATINGS = ["safe", "sensitive", "nsfw", "explicit"]


def build(**options):
    node = node_module()
    node.library = mock.Mock()
    node.library.return_value.approved.return_value = []
    with mock.patch.object(recipe_planner, "writer_hints", return_value=""):
        return node.WriterBrief().build("a kiss in a tavern", "Anima", 1, 0, 0, "selected profile",
            settings_override=dict(SETTINGS), context_override={"examples": [], "guidance": []}, **options)[0]


class RatingInBrief(unittest.TestCase):
    def test_both_prompt_only_briefs_ask_for_the_rating(self):
        for options in ({"prompt_only": True}, {"prompt_only": True, "faithful": True}):
            with self.subTest(options):
                text = build(**options)
                self.assertIn(ASKED, text)
                self.assertNotIn(OLD, text)

    def test_the_full_scene_brief_is_unchanged(self):
        text = build()
        self.assertNotIn(ASKED, text)
        self.assertNotIn(OLD, text)


class RatingInSchema(unittest.TestCase):
    def test_rating_follows_the_prompt(self):
        schema = payload(prompt_only=True)["format"]
        self.assertEqual(list(schema["properties"]), ["prompt", "rating"])
        self.assertEqual(schema["properties"]["rating"], {"type": "string", "enum": RATINGS})
        self.assertEqual(schema["required"], ["prompt", "rating"])

    def test_moment_stays_first(self):
        schema = payload(prompt_only=True, moment=True)["format"]
        self.assertEqual(list(schema["properties"]), ["moment", "prompt", "rating"])
        self.assertEqual(schema["required"], ["moment", "prompt", "rating"])

    def test_the_full_scene_schema_has_no_rating(self):
        self.assertNotIn("rating", payload()["format"]["properties"])


class RatingInReply(unittest.TestCase):
    def setUp(self):
        writer_preview._RATING_LOGGED = False

    def test_a_valid_rating_is_returned(self):
        for value in RATINGS:
            with self.subTest(value):
                draft, sent = preview(json.dumps({"prompt": f"{value}, 1girl, boat", "rating": value}))
                self.assertEqual(draft["rating"], value)
                self.assertEqual(list(sent["format"]["properties"]), ["prompt", "rating"])
                self.assertIn(ASKED, sent["messages"][0]["content"])

    def test_case_and_spaces_are_forgiven(self):
        self.assertEqual(preview(json.dumps({"prompt": "nsfw, 1girl", "rating": " NSFW "}))[0]["rating"], "nsfw")

    def test_missing_or_invalid_rating_is_left_out(self):
        for raw in ({"prompt": "safe, 1girl, boat"}, {"prompt": "safe, 1girl", "rating": "adult"},
                    {"prompt": "safe, 1girl", "rating": 3}, {"prompt": "safe, 1girl", "rating": None}):
            with self.subTest(raw=raw):
                draft, _ = preview(json.dumps(raw))
                self.assertNotIn("rating", draft)
                self.assertTrue(draft["prompt"].endswith("1girl, boat") or draft["prompt"].endswith("1girl"))

    def test_a_plain_text_answer_has_no_rating_and_no_crash(self):
        self.assertNotIn("rating", preview("safe, 1girl, boat")[0])

    def test_the_problem_is_logged_once(self):
        with self.assertLogs(level="WARNING") as logged:
            preview(json.dumps({"prompt": "safe, 1girl"}))
            preview(json.dumps({"prompt": "safe, 1girl", "rating": "adult"}))
        self.assertEqual(len([line for line in logged.output if "rating" in line]), 1)

    def test_a_valid_rating_logs_nothing(self):
        with self.assertNoLogs(level="WARNING"):
            preview(json.dumps({"prompt": "nsfw, 1girl", "rating": "nsfw"}))


class RatingOf(unittest.TestCase):
    def setUp(self):
        writer_preview._RATING_LOGGED = True  # keep the log quiet here

    def test_values(self):
        for raw, expected in ((json.dumps({"rating": "explicit"}), "explicit"), (json.dumps({"rating": "Safe"}), "safe"),
                              (json.dumps({"rating": "x"}), None), (json.dumps([1]), None), ("not json", None), (None, None)):
            with self.subTest(raw=raw):
                self.assertEqual(writer_preview.rating_of(raw), expected)


if __name__ == "__main__":
    unittest.main()

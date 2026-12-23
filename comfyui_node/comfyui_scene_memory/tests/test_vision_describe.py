"""Character description job: the vision model call is stubbed."""
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base

from smcards import vision_analysis


STYLE = {"palette": "muted", "line_weight": "fine", "rendering": "soft cel", "skin_tone": "fair"}
GOOD = {"description": "d", "style_notes": "soft light", **STYLE}


class Describe(unittest.TestCase):
    def setUp(self):
        vision_analysis.DESCRIBE_CACHE.clear()
        self.path = Path(tempfile.mkdtemp(dir=base.TEMP))/"x.png"
        Image.new("RGB", (8, 8), "red").save(self.path)

    def run_with(self, content):
        calls = []
        def fake(path, payload=None):
            calls.append((path, payload))
            return {"message": {"content": content}}
        with mock.patch.object(vision_analysis, "request", fake):
            return vision_analysis.describe_character(self.path), calls

    def test_describe_returns_fields(self):
        result, calls = self.run_with(json.dumps(GOOD))
        self.assertEqual(result, {"description": "d", "model": vision_analysis.DESCRIBE_MODEL, "style": STYLE,
                                  "art_style": "soft cel, muted palette, fine lines, fair skin; soft light"})
        payload = calls[0][1]
        self.assertEqual(payload["format"]["properties"]["palette"]["enum"], vision_analysis.ENUMS["palette"])
        self.assertEqual(payload["options"]["num_predict"], 700)
        self.assertEqual(payload["messages"][0]["content"], vision_analysis.DESCRIBE_PROMPT)

    def test_bad_vision_output_stores_nothing(self):
        for content in ("not json", "", json.dumps({"description": "d"}), json.dumps({**GOOD, "style_notes": 3}), "[1]"):
            self.assertIsNone(self.run_with(content)[0])
        self.assertEqual(vision_analysis.DESCRIBE_CACHE, {})

    def test_unload_failure_does_not_replace_result(self):
        def fake(path, payload=None):
            if payload and payload["messages"] == []:
                raise OSError("unload failed")
            return {"message": {"content": json.dumps(GOOD)}}
        with mock.patch.object(vision_analysis, "request", fake):
            self.assertEqual(vision_analysis.describe_character(self.path)["description"], "d")

    def test_describe_rejects_out_of_enum(self):
        for bad in ({**GOOD, "palette": "neon"}, {k: v for k, v in GOOD.items() if k != "skin_tone"}, {**GOOD, "rendering": ""}):
            self.assertIsNone(self.run_with(json.dumps(bad))[0])
        self.assertEqual(vision_analysis.DESCRIBE_CACHE, {})

    def test_style_enum_case_and_space_tolerant(self):
        for rendering, expected in ((" painterly ", "painterly"), ("3d RENDER", "3D render")):
            with self.subTest(rendering=rendering):
                vision_analysis.DESCRIBE_CACHE.clear()
                result, _ = self.run_with(json.dumps({
                    **GOOD, "palette": "Muted", "line_weight": " FINE ",
                    "rendering": rendering, "skin_tone": " FAIR ",
                }))
                self.assertIsNotNone(result)
                self.assertEqual(result["style"], {**STYLE, "rendering": expected})
                self.assertEqual(result["art_style"], f"{expected}, muted palette, fine lines, fair skin; soft light")

    def test_style_enum_unknown_still_rejected(self):
        result, _ = self.run_with(json.dumps({**GOOD, "rendering": " Unlisted Technique "}))
        self.assertIsNone(result)
        self.assertEqual(vision_analysis.DESCRIBE_CACHE, {})

    def test_describe_cached_per_asset(self):
        good = json.dumps(GOOD)
        first, calls = self.run_with(good)
        with mock.patch.object(vision_analysis, "request", side_effect=AssertionError("called again")):
            self.assertEqual(vision_analysis.describe_character(self.path), first)


class AnalyseImage(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=base.TEMP)
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "filename_only_hint.png"
        Image.new("RGB", (8, 8), "red").save(self.path)
        self.subject = {
            "subject_id": "subject_1",
            "identity_candidates": [],
            "appearance": ["short black hair"],
            "clothing": ["red coat"],
            "pose": "standing",
            "spatial_position": "foreground left",
            "expression": "smiling",
            "uncertainty": ["eye color obscured"],
        }
        self.analysis = {
            "subjects": [self.subject],
            "composition": "medium shot",
            "rendering_style": ["ink outlines"],
            "lighting": ["soft daylight"],
            "materials_textures": ["woven fabric"],
            "background": "stone wall",
        }

    def run_with(self, content, **options):
        with mock.patch.object(vision_analysis, "request", return_value={"message": {"content": content}}) as request:
            return vision_analysis.analyse_image(self.path, **options), request

    def test_analysis_schema_parsed(self):
        result, request = self.run_with(json.dumps(self.analysis))
        self.assertEqual(result, self.analysis)
        endpoint, payload = request.call_args_list[0].args
        self.assertEqual(endpoint, "/api/chat")
        self.assertEqual(payload["model"], vision_analysis.DESCRIBE_MODEL)
        schema = payload["format"]
        self.assertCountEqual(schema["required"], self.analysis)
        subject_schema = schema["properties"]["subjects"]["items"]
        self.assertCountEqual(subject_schema["required"], self.subject)
        self.assertEqual(subject_schema["properties"]["appearance"]["items"]["type"], "string")

    def test_two_subjects_kept_separate(self):
        second = {
            **self.subject,
            "subject_id": "subject_2",
            "identity_candidates": ["Mara Vale"],
            "appearance": ["silver hair"],
            "clothing": ["blue jacket"],
            "spatial_position": "background right",
            "uncertainty": ["identity uncertain"],
        }
        analysis = {**self.analysis, "subjects": [self.subject, second]}
        result, _ = self.run_with(json.dumps(analysis))
        self.assertEqual(result["subjects"], [self.subject, second])

    def test_no_tagger_input_in_prompt(self):
        result, request = self.run_with(json.dumps(self.analysis), model="vision-test")
        _, payload = request.call_args_list[0].args
        self.assertEqual(payload["model"], "vision-test")
        self.assertEqual(result, self.analysis)
        message, = payload["messages"]
        self.assertEqual(set(message), {"role", "content", "images"})
        self.assertEqual(message["role"], "user")
        self.assertEqual(len(message["images"]), 1)
        for external_context in ("tagger", "filename_only_hint", "mara vale"):
            self.assertNotIn(external_context, message["content"].casefold())
        self.assertIn("visible", message["content"].casefold())

    def test_bad_json_returns_none_logged(self):
        invalid_subject = {**self.subject, "clothing": "red coat"}
        for content in ("not json", "", "[]", json.dumps({**self.analysis, "subjects": [invalid_subject]})):
            with self.subTest(content=content):
                with self.assertLogs(vision_analysis.__name__, level="WARNING") as logs:
                    result, _ = self.run_with(content)
                self.assertIsNone(result)
                self.assertIn("Image analysis", logs.output[0])


if __name__ == "__main__":
    unittest.main()

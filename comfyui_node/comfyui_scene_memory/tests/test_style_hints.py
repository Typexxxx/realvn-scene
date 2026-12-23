"""Reference-style matching and chat planning without model calls or renders."""
import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_chat_render as chat

from smcards import characters, chat_render, model_settings, recipe_planner, recipe_routes, render_profiles, style_hints
from smcards.feedback import Feedback
from smcards.style_hints import style_terms


class StyleTerms(unittest.TestCase):
    def test_old_style_rows_still_give_terms(self):
        self.assertTrue(
            {"greyscale", "black and white", "manga", "detailed lines", "fine lines", "fair skin"}
            <= style_terms({"palette": "monochrome", "rendering": "detailed manga lineart",
                            "line_weight": "fine", "skin_tone": "fair"})
        )
        self.assertEqual(style_terms({"rendering": "3D render"}), {"3d", "render"})
        self.assertIn("realism", style_terms({"rendering": "semi-realistic"}))

    def test_style_terms_unknown_values_ignored(self):
        self.assertEqual(style_terms({"palette": "invalid", "rendering": ["other"], "extra": "warm"}), set())
        self.assertEqual(style_terms(None, "Watercolor, with a Soft mood and that style."), {"watercolor", "soft"})

    def test_art_style_words_only_when_style_missing(self):
        self.assertEqual(style_terms({}, "Watercolor soft"), {"watercolor", "soft"})
        self.assertEqual(style_terms({"palette": "warm"}, "Watercolor soft flat"), {"warm"})

    def test_new_style_fields_give_search_terms(self):
        terms = style_terms({"style_family": "watercolor", "shading": "2-tone cel", "lighting": "golden hour",
                             "palette": "neon", "composition": "cowboy shot", "detail": "highly detailed"})
        self.assertTrue({"watercolor", "cel shading", "golden hour", "neon", "cowboy shot", "highly detailed"} <= terms)

    def test_word_overlap_counts_punctuation_variants_once(self):
        terms = style_terms({"palette": "high-contrast"}, style_tags=["high contrast"])
        self.assertEqual(style_hints.matching_style_terms(terms, "A high-contrast palette"), {"high contrast"})

    def test_style_score_counts_equal_fields_family_double(self):
        reference = {"style_family": " 90s  retro anime ", "palette": "Pastel", "lighting": "unknown", "shading": "invalid",
                     "extra": "same", "detail": None}
        label = {"style_family": "90s retro anime", "palette": "pastel", "lighting": " UNKNOWN ", "shading": "invalid",
                 "extra": "same", "detail": None, "composition": "portrait"}
        self.assertEqual(style_hints.style_score(reference, label), 3)

    def test_load_labels_reads_rows_and_supports_missing_file(self):
        rows = {"model.safetensors": {"kind": "checkpoint", "style_family": "watercolor", "edited": True}}
        with tempfile.TemporaryDirectory() as directory:
            user_dir = Path(directory)
            self.assertEqual(style_hints.load_labels(user_dir), {})
            path = user_dir / "scene_memory" / "model_style_labels.json"
            path.parent.mkdir()
            path.write_text(json.dumps({"version": 1, "rows": rows}), encoding="utf-8-sig")
            self.assertEqual(style_hints.load_labels(user_dir), rows)

    def test_bad_label_file_reports_word_overlap_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / "scene_memory"
            folder.mkdir()
            path = folder / "model_style_labels.json"
            for contents in ("{", '{"rows": []}'):
                with self.subTest(contents=contents):
                    path.write_text(contents, encoding="utf-8")
                    with self.assertLogs(style_hints.__name__, level="WARNING") as logs:
                        self.assertEqual(style_hints.load_labels(Path(directory)), {})
                    self.assertIn(path.name, logs.output[0])


class ReferenceChat(unittest.TestCase):
    def test_make_image_sends_reference_style_through_route_without_locking(self):
        identity = "a" * 32
        rows = [
            {"name": "Iona", "reference": {"style": {"palette": "dark"}}},
            {"name": "Sable", "aliases": ["Sab"], "reference": {"style": {"rendering": "painterly"}}},
            {"name": "Vale"},
        ]
        expected = sorted({"painterly", "painting", "brush", "soft"})
        with tempfile.TemporaryDirectory() as directory:
            writer = chat.Writer()
            saved = Path(directory)/"chat_requests"
            with mock.patch.object(characters, "load_characters", return_value=rows),                  mock.patch.object(chat_render.folder_paths, "get_user_directory", return_value=directory):
                body = {"idea": "Vale, Sab, and Iona on a ferry", "request_id": identity}
                result = asyncio.run(chat_render.make_image(writer, saved, body))
                retried = asyncio.run(chat_render.make_image(writer, saved, body))
        self.assertEqual(writer.steps(), ["preview", "plan-recipe", "render", "render"])
        self.assertEqual(writer.calls[0][1]["render_selection"], {"writer_auto": True})
        self.assertEqual(writer.calls[1][1]["style_hint"], expected)
        self.assertEqual(retried, result)

    def test_plan_route_filters_style_hint(self):
        handlers = {}

        class Routes:
            def post(self, path):
                return lambda fn: handlers.setdefault(path, fn)

            def get(self, path):
                return lambda fn: fn

        recipe_routes.register_recipe_routes(Routes())
        route = handlers["/scene-memory/writer/plan-recipe"]
        fields = {"style": {"style_family": "watercolor"}}
        structured = {**fields, "style_tags": ["limited palette"]}
        long_description = " ".join(f"color{chr(97 + i // 26)}{chr(97 + i % 26)}" for i in range(65))
        for hint, expected in ((["a", "b"], {"a", "b"}), ("a", frozenset()), ([1], frozenset()),
                               (["x"] * 65, frozenset()), (structured, structured),
                               ({**structured, "ignored": "value"}, structured),
                               ({**fields, "style_tags": ["x"] * 65}, fields),
                               ({**fields, "style_tags": ["limited palette", 1]}, fields),
                               ({"art_style": long_description}, {})):
            with self.subTest(hint=hint),                  mock.patch.object(recipe_routes, "plan_recipe", return_value={"id": "f" * 32}) as planner,                  mock.patch.object(recipe_routes, "save_recipe"):
                class Request:
                    async def json(self):
                        return {"scene": "x", "style_hint": hint}
                asyncio.run(route(Request()))
                self.assertEqual(planner.call_args.kwargs["style_hint"], expected)

    def test_make_image_sends_structured_reference_to_planner(self):
        style = {"style_family": "watercolor", "palette": "muted"}
        rows = [{"name": "Sable", "aliases": ["Sab"], "reference": {"style": style, "style_tags": ["limited palette"],
                                                                    "canon": {"character_tag": "sable"}}}]
        with tempfile.TemporaryDirectory() as directory:
            writer = chat.Writer()
            with mock.patch.object(characters, "load_characters", return_value=rows):
                asyncio.run(chat_render.make_image(writer, Path(directory), {"idea": "Sab on a ferry"}))
        self.assertEqual(writer.calls[1][1]["style_hint"], {"style": style, "style_tags": ["limited palette"]})
        self.assertEqual(writer.calls[0][1]["render_selection"], {"writer_auto": True})

    def test_recipe_records_canon_and_style(self):
        handlers = {}

        class Routes:
            def post(self, path):
                return lambda fn: handlers.setdefault(path, fn)

            def get(self, path):
                return lambda fn: fn

        class Request:
            def __init__(self, body):
                self.body = body

            async def json(self):
                return self.body

        recipe_routes.register_recipe_routes(Routes())
        route = handlers["/scene-memory/writer/plan-recipe"]
        recipe_id = "f" * 32
        idea = "Sab and Iona on a ferry"
        scene = "(sable, iona), two friends waiting on a ferry"
        fields = {"canon_tag": "sable", "style": {"style_family": "watercolor"},
                  "style_tags": ["limited palette", "fine lines"]}
        lookup_fields = {"canon_tag": "sable_(harbor)"}
        expanded = sorted(style_terms(fields["style"], style_tags=fields["style_tags"]))
        changed_rows = [{"name": "Sable", "aliases": ["Sab"], "reference": {"style": {"palette": "neon"}}},
                        {"name": "Iona", "reference": {"style": {"palette": "dark"}}}]

        with tempfile.TemporaryDirectory() as directory, \
             mock.patch.object(recipe_routes.folder_paths, "get_user_directory", return_value=directory), \
             mock.patch.object(characters, "load_characters", return_value=changed_rows) as load, \
             mock.patch.object(recipe_routes, "plan_recipe", side_effect=lambda *a, **k: {"id": recipe_id}) as planner:
            store = Feedback(directory)

            def save(settings):
                return store.save_draft("Anima", "fixture", idea, scene, "", {}, settings)

            draft = save({"character_reference": {**fields, "other": "ignored"}})
            lookup = save({"character_reference": lookup_fields})
            legacy = save({"model": "fixture"})
            for body, expected in (({"draft_id": draft}, fields), ({"draft_id": lookup}, lookup_fields),
                                   ({"draft_id": legacy}, {}), ({"draft_id": "0" * 32}, {}),
                                   ({"draft_id": []}, {}), ({}, {}),
                                   ({"draft_id": draft, "scene": "A replacement scene"}, {})):
                with self.subTest(body=body):
                    request = Request({"scene": scene, "style_hint": expanded, **body})
                    response = asyncio.run(route(request))
                    actual = recipe_routes.read_recipe(recipe_id)
                    self.assertEqual(actual, {"id": recipe_id, **expected})
                    self.assertEqual(json.loads(response.body), actual)
                    self.assertEqual(planner.call_args.kwargs["style_hint"], frozenset(expanded))
            load.assert_not_called()

    def test_chat_keeps_comparable_fields_in_old_reference(self):
        style = {"palette": "pastel", "line_weight": "fine", "rendering": "soft cel", "skin_tone": "fair"}
        rows = [{"name": "Sable", "reference": {"style": style}}]
        with mock.patch.object(characters, "load_characters", return_value=rows):
            self.assertEqual(chat_render.reference_style_for("Sable on a ferry"), {"style": style})

    def test_chat_combines_style_tags_and_free_text_when_fields_are_missing(self):
        rows = [{"name": "Sable", "reference": {"style_tags": ["limited palette"], "art_style": "watercolor"}}]
        with mock.patch.object(characters, "load_characters", return_value=rows):
            self.assertEqual(chat_render.reference_style_for("Sable on a ferry"),
                             {"style_tags": ["limited palette", "watercolor"]})

    def test_simple_recipe_can_select_style_without_scene_overlap(self):
        common = {"enabled": True, "modality": "image", "family": "Anima", "stage": "", "negative": "",
                  "id": "simple", "checkpoint": "model.safetensors", "components": {},
                  "component_hashes": {}, "template_sha256": "fixture"}
        loras = {role + ".safetensors": {"role": role, "strength": 0.6, "description": "cel shading"}
                 for role in ("style", "pose")}
        loras["pigment.safetensors"] = {"role": "style", "strength": 0.6, "description": "pigment texture"}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in loras:
                path = root/name
                path.write_bytes((2).to_bytes(8, "little") + b"{}")
                path.with_suffix(".metadata.json").write_text(json.dumps({"base_model": "Anima"}), encoding="utf-8")
            data_dir = root / "scene_memory"
            data_dir.mkdir()
            (data_dir / "model_style_labels.json").write_text(json.dumps({"version": 1, "rows": {
                "pigment.safetensors": {"kind": "lora", "style_family": "watercolor"},
            }}), encoding="utf-8")
            with mock.patch.object(recipe_planner, "profiles", return_value=[common]), \
                 mock.patch.object(recipe_planner, "get_profile", return_value=common), \
                 mock.patch.object(model_settings, "load", return_value=model_settings.Sheet({"loras": loras})), \
                 mock.patch.object(chat_render.folder_paths, "get_user_directory", return_value=directory), \
                 mock.patch.object(chat_render.folder_paths, "get_filename_list", return_value=list(loras)), \
                 mock.patch.object(chat_render.folder_paths, "get_full_path", side_effect=lambda category, name: str(root/name)):
                scene = "Two friends waiting for the ferry"
                self.assertEqual(recipe_planner.plan_recipe(scene)["stack"], [])
                styled = recipe_planner.plan_recipe(scene, style_hint={"cel shading"})
                matched = recipe_planner.plan_recipe(scene, style_hint={"style": {"style_family": "watercolor"}})
        self.assertEqual([row["file"] for row in styled["stack"]], ["style.safetensors"])
        self.assertEqual([row["file"] for row in matched["stack"]], ["pigment.safetensors"])

    def test_checkpoint_matches_raw_sheet_description(self):
        common = {"enabled": True, "modality": "image", "family": "Anima"}
        rows = [{**common, "id": "a", "checkpoint": "neutral.safetensors"},
                {**common, "id": "b", "checkpoint": "comic.safetensors"}]
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)/"scene_memory"
            folder.mkdir()
            (folder/"model_settings.json").write_text(json.dumps({
                "diffusion_models": {
                    "neutral.safetensors": {"best_for": "mountain landscapes"},
                    "comic.safetensors": {"description": "cel shading"},
                },
                "model_b_policy": {"default": {"mode": "writer"}},
            }), encoding="utf-8")
            with mock.patch.object(recipe_planner, "profiles", return_value=rows), \
                 mock.patch.object(chat_render.folder_paths, "get_user_directory", return_value=directory):
                hint = {"cel shading"}
                self.assertEqual(recipe_planner.choose_profile("a ferry", style_hint=hint)[0]["id"], "b")
                self.assertEqual(recipe_planner.pick_model_b("a ferry", model_settings.load(),
                                                            "neutral.safetensors", style_hint=hint),
                                 "comic.safetensors")


if __name__ == "__main__":
    unittest.main()

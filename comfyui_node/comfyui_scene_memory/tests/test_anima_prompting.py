"""Anima prompting follows the official model card (circlestone-labs/Anima).

    python_embeded/python.exe -B ComfyUI/custom_nodes/comfyui_scene_memory/tests/test_anima_prompting.py
"""
import asyncio
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base

from smcards import characters, model_settings, recipe_planner, recipe_routes, tagger, writer_preview, writer_profiles
from smcards.feedback import Feedback


class AnimaNegative(unittest.TestCase):
    def saved(self, family, encoder, vae):
        root = Path(tempfile.mkdtemp(dir=base.TEMP))
        for name in ("model.safetensors", "encoder.safetensors", "vae.safetensors"):
            (root/name).write_bytes(name.encode())
        inventory = [{"id": 1, "category": "diffusion_models", "name": "model.safetensors", "installed": True,
                      "family": family, "reason": ""},
                     {"category": "text_encoders", "name": "encoder.safetensors", "installed": True, "component": encoder},
                     {"category": "vae", "name": "vae.safetensors", "installed": True, "component": vae}]
        samplers = types.ModuleType("comfy.samplers")
        samplers.KSampler = types.SimpleNamespace(SAMPLERS=["euler"], SCHEDULERS=["simple"])
        body = {"checkpoint_id": 1, "family": family, "text_encoders": "encoder.safetensors", "vae": "vae.safetensors",
                "settings": {"sampler": "euler", "scheduler": "simple", "steps": 20, "cfg": 4,
                             "width": 832, "height": 1216}}
        registry = writer_profiles.WriterProfiles(tempfile.mkdtemp(dir=base.TEMP))
        with mock.patch.dict(sys.modules, {"comfy.samplers": samplers}), \
             mock.patch.object(registry, "catalog", return_value=inventory), \
             mock.patch.object(writer_profiles.folder_paths, "get_full_path", lambda category, name: str(root/name)):
            return registry.save(body)

    def test_anima_profile_uses_the_recommended_negative(self):
        builtin = json.loads((base.ROOT/"anima-baseline.profile.json").read_text())["negative"]
        self.assertEqual(self.saved("Anima", "anima", "wan16")["negative"], builtin)

    def test_other_families_keep_an_empty_negative(self):
        self.assertEqual(self.saved("Krea 2", "krea2", "wan16")["negative"], "")


class AnimaInstructions(unittest.TestCase):
    def guide(self):
        return node_module().TARGET_GUIDES["Anima"]

    def test_guide_states_the_tag_rules(self):
        guide = self.guide()
        for rule in ("spaces instead of underscores", "safety tag", "1girl", "no humans", "series",
                     "with @ in front", "who wears or holds what"):
            self.assertIn(rule, guide)
        self.assertNotIn("hand placement", guide)

    def test_guide_keeps_the_tag_order(self):
        guide = self.guide()
        places = [guide.index(part) for part in ("safety tag", "1girl", "series", "artist", "clothing")]
        self.assertEqual(places, sorted(places))


def node_module():
    """The brief builder, without registering any ComfyUI nodes or routes."""
    source = (base.ROOT/"__init__.py").read_text(encoding="utf-8")
    module = types.ModuleType("smcards.node_under_test")
    module.__package__ = "smcards"
    module.__file__ = str(base.ROOT/"__init__.py")
    exec(compile(source[:source.index("NODE_CLASS_MAPPINGS = {")], module.__file__, "exec"), module.__dict__)
    return module


SETTINGS = {"detail": "concise", "context_tokens": 8192, "output_tokens": 1024, "score_prefix": "score_8",
            "model": "m", "no_thinking": True, "model_digest": ""}


class Brief(unittest.TestCase):
    def build(self, **options):
        node = node_module()
        node.library = mock.Mock()
        node.library.return_value.approved.return_value = []
        context = {"examples": [{"id": "r", "prompt": "IMPORTED REFERENCE", "visual_notes": ""}], "guidance": []}
        with mock.patch.object(recipe_planner, "writer_hints", return_value="\nADAPTER HINTS\n"):
            return node.WriterBrief().build("a lighthouse", "Anima", 1, 0, 0, "selected profile",
                settings_override=dict(SETTINGS), context_override=context, **options)[0]

    def test_a_typed_request_gets_no_references_or_adapter_hints(self):
        brief = self.build(prompt_only=True, faithful=True)
        self.assertNotIn("IMPORTED REFERENCE", brief)
        self.assertNotIn("ADAPTER HINTS", brief)
        self.assertNotIn("original scene", brief)
        for part in ("Rewrite faithfully", "no humans", "@", "Never copy", "Do not write quality or score tags"):
            self.assertIn(part, brief)
        self.assertNotIn("exact quality tags", brief)

    def test_an_invented_scene_keeps_references_and_hints(self):
        brief = self.build(prompt_only=True)
        for part in ("original scene", "IMPORTED REFERENCE", "ADAPTER HINTS", "Do not write quality or score tags"):
            self.assertIn(part, brief)

    def test_workflow_nodes_ask_the_model_for_all_quality_tags(self):
        self.assertIn("exact quality tags: score_8, masterpiece, best quality.", self.build())


FIXTURE = [{"name": "Marta Kessler", "aliases": ["Marta"],
            "tags": "kessler marta, starwell chronicle",
            "look": "long hair, purple hair, brown eyes, large breasts",
            "outfits": {"default": "black tank top, red shorts", "nerv jacket": "red jacket, nerv uniform"},
            "version": "adult"}]


class CharacterMemory(unittest.TestCase):
    """A named character brings tags and look into the brief, also on the faithful path."""

    def setUp(self):
        vocabulary = mock.patch.object(tagger, "character_tags", return_value={})
        vocabulary.start()
        self.addCleanup(vocabulary.stop)
        self.path = base.TEMP/"user"/"scene_memory"/"characters.json"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(FIXTURE), encoding="utf-8")
        self.addCleanup(lambda: self.path.unlink(missing_ok=True))

    def build(self, idea, faithful=True):
        node = node_module()
        node.library = mock.Mock()
        node.library.return_value.approved.return_value = []
        context = {"examples": [], "guidance": []}
        with mock.patch.object(recipe_planner, "writer_hints", return_value=""):
            return node.WriterBrief().build(idea, "Anima", 1, 0, 0, "selected profile",
                settings_override=dict(SETTINGS), context_override=context, prompt_only=True, faithful=faithful)[0]

    def test_a_named_character_adds_tags_and_look(self):
        brief = self.build("Marta Kessler drinking a beer")
        for part in ("kessler marta, starwell chronicle", "long hair, purple hair, brown eyes"):
            self.assertIn(part, brief)

    def test_an_alias_works_in_any_case_as_a_whole_word(self):
        self.assertIn("starwell chronicle", self.build("MARTA on a couch"))
        self.assertNotIn("starwell chronicle", self.build("a misatohouse at night"))

    def test_an_unknown_name_changes_nothing(self):
        brief = self.build("Captain Ilse reading a map")
        self.assertNotIn("Character sheet", brief)
        self.assertNotIn("neon genesis", brief)

    def test_the_default_outfit_is_used_when_the_idea_names_no_clothes(self):
        self.assertIn("black tank top, red shorts", self.build("Marta drinking a beer"))

    def test_the_ideas_own_clothing_overrides_the_default_outfit(self):
        brief = self.build("Marta in a blue bikini at the beach")
        self.assertNotIn("black tank top, red shorts", brief)
        self.assertIn("starwell chronicle", brief)

    def test_a_named_outfit_uses_that_outfits_tags(self):
        brief = self.build("Marta in her nerv jacket")
        self.assertIn("red jacket, nerv uniform", brief)
        self.assertNotIn("black tank top, red shorts", brief)

    def test_a_missing_file_changes_nothing(self):
        self.path.unlink()
        self.assertNotIn("Character sheet", self.build("Marta drinking a beer"))

    def test_the_faithful_brief_says_to_add_nothing_beyond_the_idea_and_sheet(self):
        self.assertIn("Add no details beyond the request and the character sheet", self.build("a lighthouse"))

class PreviewResult(unittest.TestCase):
    def preview(self, idea, written, checkpoint="", sheet=None):
        found = {}

        class Routes:
            def __getattr__(self, method):
                return lambda path: lambda handler: found.setdefault((method, path), handler)

        server = mock.Mock(routes=Routes())
        server.app.middlewares = []
        store = mock.Mock()
        store.settings.return_value = dict(SETTINGS)
        store.retrieve_context.return_value = {"examples": [{"prompt": "IMPORTED REFERENCE"}], "guidance": []}
        store.save_draft.return_value = "draft"
        gpu = mock.Mock(active=False)
        gpu.run = mock.AsyncMock(return_value=("raw", {}))
        builder = mock.Mock()
        builder.return_value.build.return_value = ("brief", "", "")
        body = {"profile": "Anima", "idea": idea, "render_selection": None, "checkpoint": checkpoint}
        request = mock.Mock(query={}, json=mock.AsyncMock(return_value=body))
        request.transport.is_closing.return_value = False
        model = [{"name": "m", "digest": "", "can_write": True, "supports_no_thinking": False}]
        with mock.patch.object(writer_preview, "WriterGPU", return_value=gpu), \
             mock.patch.object(writer_preview, "feedback_store", return_value=store), \
             mock.patch.object(writer_preview, "installed_models", mock.AsyncMock(return_value=model)), \
             mock.patch.object(writer_preview, "parse_response", return_value=({"prompt": written}, "")), \
             mock.patch.object(recipe_planner, "writer_hints", return_value=""), \
             mock.patch.object(writer_preview.model_settings, "load", return_value=sheet or model_settings.Sheet({})), \
             mock.patch.object(base.package, "WriterBrief", builder, create=True), \
             mock.patch.object(base.package, "LocalWriter", mock.Mock(), create=True), \
             mock.patch.object(base.package, "scene_direction", lambda idea, *a: idea or "Invent one", create=True):
            writer_preview.register_preview_routes(server)
            reply = asyncio.run(found[("post", "/scene-memory/writer/preview")](request))
        return json.loads(reply.text), builder.return_value.build.call_args.kwargs

    def test_quality_tags_are_added_once_by_the_app(self):
        for written in ("safe, 1girl, boat", "score_5, best quality, safe, 1girl, boat",
                        "masterpiece, safe, 1girl, best quality, boat"):
            with self.subTest(written=written):
                draft, _ = self.preview("a boat", written)
                self.assertEqual(draft["prompt"], "score_8, masterpiece, best quality, safe, 1girl, boat")

    def test_the_chosen_models_own_quality_tags_replace_the_fixed_list(self):
        sheet = model_settings.Sheet({"diffusion_models": {"m.safetensors": {
            "prompt_style": {"quality_tags": ["masterpiece", "best quality", "score_9"]}}}})
        draft, _ = self.preview("a boat", "score_5, safe, boat", "m.safetensors", sheet)
        self.assertEqual(draft["prompt"], "masterpiece, best quality, score_9, safe, boat")

    def test_a_model_without_a_style_keeps_the_fixed_list(self):
        sheet = model_settings.Sheet({"diffusion_models": {"m.safetensors": {"cfg": 4}}})
        draft, _ = self.preview("a boat", "safe, boat", "m.safetensors", sheet)
        self.assertEqual(draft["prompt"], "score_8, masterpiece, best quality, safe, boat")

    def test_a_prompt_cut_by_the_length_cap_loses_its_partial_last_tag(self):
        written = "safe, 1girl, " + "boat, " * 247 + "half a ta"
        draft, _ = self.preview("a boat", written[:1500])
        self.assertTrue(draft["prompt"].endswith("boat") and "half" not in draft["prompt"], draft["prompt"][-20:])
        draft, _ = self.preview("a boat", "safe, 1girl, boat, half")  # short prompts are never trimmed
        self.assertTrue(draft["prompt"].endswith("half"))

    def test_a_capped_prompt_drops_repeated_tags_keeping_the_first(self):
        written = ("safe, 1girl, " + "boat, red, " * 140)[:1500]
        draft, _ = self.preview("a boat", written)
        self.assertTrue(draft["prompt"].endswith("safe, 1girl, boat, red"), draft["prompt"][-40:])

    def test_sentences_survive(self):
        draft, _ = self.preview("a boat", "safe, no humans, boat. The boat is red, and it floats.")
        self.assertEqual(draft["prompt"],
                         "score_8, masterpiece, best quality, safe, no humans, boat. The boat is red, and it floats.")

    def test_a_typed_request_is_rewritten_without_references(self):
        draft, options = self.preview("a boat", "safe, boat")
        self.assertTrue(options["faithful"])
        self.assertEqual(draft["context"]["examples"], [])

    def test_an_empty_request_still_uses_references(self):
        draft, options = self.preview("", "safe, boat")
        self.assertFalse(options["faithful"])
        self.assertEqual(len(draft["context"]["examples"]), 1)


class PreviewEvidence(unittest.IsolatedAsyncioTestCase):
    async def test_json_and_stream_carry_the_writer_evidence_into_recipes(self):
        node = node_module()
        node.library = mock.Mock()
        node.library.return_value.approved.return_value = []
        rows = [
            {"name": "Vale", "reference": {"canon": {"character_tag": "vale_marsh"},
                "look": {"appearance": ["blue eyes"]}, "style": {"palette": "dark"}}},
            {"name": "Sable", "aliases": ["Sab"], "reference": {"canon": {"character_tag": "sable_coast",
                "series_tag": "ferry_stories"}, "look": {"appearance": ["silver hair"]},
                "style": {"palette": "muted"}, "style_tags": ["muted color", "limited palette"]}},
        ]
        expected = {"canon_tag": "sable_coast", "style": {"palette": "muted"},
                    "style_tags": ["muted color", "limited palette"]}
        prompt = "safe, 2girls, Sable, Vale, ferry"
        body = {"profile": "Anima", "idea": "Sab and Vale on a ferry", "settings": SETTINGS}
        model = {"name": "m", "digest": "", "can_write": True, "supports_no_thinking": False}
        gpu = mock.Mock(active=False)
        gpu.run = mock.AsyncMock(return_value=(json.dumps({"prompt": prompt}), {}))
        stream = mock.Mock(prepare=mock.AsyncMock(), write=mock.AsyncMock())
        server = mock.Mock(routes=writer_preview.web.RouteTableDef())
        server.app.middlewares = []
        with tempfile.TemporaryDirectory() as directory, \
             mock.patch.object(node.folder_paths, "get_user_directory", return_value=directory), \
             mock.patch.object(writer_preview, "WriterGPU", return_value=gpu), \
             mock.patch.object(writer_preview, "installed_models", mock.AsyncMock(return_value=[model])), \
             mock.patch.object(writer_preview.web, "StreamResponse", return_value=stream), \
             mock.patch.object(characters, "load_characters", wraps=characters.load_characters) as load, \
             mock.patch.object(base.package, "WriterBrief", node.WriterBrief, create=True), \
             mock.patch.object(base.package, "LocalWriter", node.LocalWriter, create=True), \
             mock.patch.object(base.package, "scene_direction", node.scene_direction, create=True):
            store = Feedback(directory)
            path = Path(directory)/"scene_memory"/"characters.json"
            writer_preview.register_preview_routes(server)
            handler = next(route.handler for route in server.routes
                           if route.method == "POST" and route.path == "/scene-memory/writer/preview")
            plan = next(route.handler for route in server.routes
                        if route.method == "POST" and route.path == "/scene-memory/writer/plan-recipe")
            receipts = []
            briefs = []
            for query in ({}, {"stream": "1"}):
                with self.subTest(query=query):
                    path.write_text(json.dumps(rows), encoding="utf-8")
                    load.reset_mock()
                    request = mock.Mock(query=query, json=mock.AsyncMock(return_value=body))
                    request.transport.is_closing.return_value = False
                    reply = await handler(request)
                    load.assert_called_once_with(directory)
                    if query:
                        events = [json.loads(call.args[0]) for call in stream.write.await_args_list]
                        receipt = next(event["draft"] for event in events if "draft" in event)
                    else:
                        receipt = json.loads(reply.text)
                    draft = store.draft(receipt["draft_id"])
                    self.assertEqual(draft["prompt"], receipt["prompt"])
                    snapshot = json.loads(draft["settings"])
                    captured = gpu.run.await_args.args[1]["messages"][0]["content"]
                    self.assertEqual(snapshot["brief"].split("\n", 1)[1], captured)
                    for evidence in ("sable_coast", "ferry_stories", "silver hair", "vale_marsh", "blue eyes"):
                        self.assertIn(evidence, captured)
                    self.assertEqual(snapshot.get("character_reference"), expected)
                    path.write_text("[]", encoding="utf-8")
                    recipe_id = f"{len(receipts) + 1:032x}"
                    planning = mock.Mock(json=mock.AsyncMock(return_value={
                        "scene": receipt["prompt"], "draft_id": receipt["draft_id"]}))
                    with mock.patch.object(recipe_routes, "plan_recipe", return_value={"id": recipe_id}):
                        await plan(planning)
                    self.assertEqual(recipe_routes.read_recipe(recipe_id), {"id": recipe_id, **expected})
                    receipts.append(receipt["draft_id"])
                    briefs.append(captured)
            if len(briefs) == 2:
                self.assertEqual(briefs[0], briefs[1])
                self.assertNotEqual(receipts[0], receipts[1])


class ArtistTags(unittest.TestCase):
    """The model is unreliable with "@", so the app settles it from the request."""

    def written(self, idea, model_text):
        return PreviewResult.preview(self, idea, model_text)[0]["prompt"].removeprefix(
            "score_8, masterpiece, best quality, ")

    def test_a_named_artist_gets_the_at_sign(self):
        self.assertEqual(self.written("a witch, by the artist veyl", "safe, 1girl, veyl, witch"),
                         "safe, 1girl, @veyl, witch")

    def test_a_dropped_artist_is_restored(self):
        self.assertEqual(self.written("an old man at night, by the artist big chungus.", "safe, 1boy, old man"),
                         "safe, 1boy, @big chungus, old man")

    def test_a_character_loses_the_at_sign(self):
        self.assertEqual(self.written("Selma from Glass Harbor", "safe, 1girl, @selma glass harbor, office"),
                         "safe, 1girl, selma glass harbor, office")

    def test_an_artist_as_a_subject_adds_nothing(self):
        self.assertEqual(self.written("a street artist painting a wall", "safe, 1girl, street artist"),
                         "safe, 1girl, street artist")

    def test_an_artist_named_without_the_word_is_kept(self):
        self.assertEqual(self.written("a witch by veyl", "safe, 1girl, @veyl, witch"), "safe, 1girl, @veyl, witch")

    def test_invented_scenes_are_left_alone(self):
        self.assertEqual(self.written("", "safe, 1girl, @korvin, boat"), "safe, 1girl, @korvin, boat")


if __name__ == "__main__":
    unittest.main()

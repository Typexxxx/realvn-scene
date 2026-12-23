"""Model card pipeline regressions. Runs against a temporary directory, without ComfyUI.

    python_embeded\\python.exe -B ComfyUI\\custom_nodes\\comfyui_scene_memory\\tests\\test_card_fixes.py
"""
import asyncio
import copy
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
TEMP = Path(tempfile.mkdtemp(prefix="scene-memory-cards-"))
LORAS = TEMP/"loras"
OUTPUT = TEMP/"output"
for directory in (LORAS, OUTPUT, TEMP/"user"):
    directory.mkdir()


def stub(name, **values):
    module = types.ModuleType(name)
    module.__dict__.update(values)
    sys.modules[name] = module
    return module


stub("folder_paths",
     get_user_directory=lambda: str(TEMP/"user"),
     get_output_directory=lambda: str(OUTPUT),
     get_full_path=lambda category, name: str(LORAS/name) if (LORAS/name).is_file() else None,
     get_filename_list=lambda category: [path.name for path in LORAS.glob("*.safetensors")])
comfy = stub("comfy")
comfy.sd = stub("comfy.sd")
comfy.utils = stub("comfy.utils")
stub("comfy.cli_args", args=types.SimpleNamespace(tls_keyfile=None, tls_certfile=None))
stub("comfy_api")
stub("comfy_api.latest", Types=object)
stub("nodes", SaveImage=object)
stub("server", PromptServer=object)
package = stub("smcards")
package.__path__ = [str(ROOT)]

from smcards import card_pipeline, model_cards, recipe_planner, recipe_routes, render_profiles, writer_profiles

REVISION = card_pipeline.PIPELINE_REVISION


class FakeRender:
    """A queue that finishes each submitted job at once, successfully or not."""

    def __init__(self, fail=0):
        self.fail, self.submitted, self.history, self.files = fail, [], {}, {}

    def outputs(self, attempt):
        return self.files.get(attempt, [])

    async def api(self, path):
        if path == "/queue":
            return {"queue_running": [], "queue_pending": []}
        key = path.rsplit("/", 1)[-1]
        return {key: self.history[key]} if key in self.history else {}

    async def submit(self, attempt, payload):
        if attempt in self.submitted:
            raise AssertionError("A run ID was submitted twice.")
        self.submitted.append(attempt)
        self.history[attempt] = {"status": {}}
        if self.fail:
            self.fail -= 1
            return
        (OUTPUT/f"{attempt}.png").write_bytes(b"png")
        self.files[attempt] = [{"file": f"{attempt}.png"}]


def pipeline(render=None):
    result = object.__new__(card_pipeline.CardPipeline)
    result.cards = model_cards.CardStore(Path(tempfile.mkdtemp(dir=TEMP)))
    result.render = render or FakeRender()
    result.gpu = types.SimpleNamespace(blocked=lambda: False)
    result.planned, result.compared = [], []

    def make_pair(card, number):
        result.planned.append(number)
        serial = len(result.planned)
        return {"a": f"{serial:02}{'a'*30}", "b": f"{serial:02}{'b'*30}", "effective_prompt": "boat"}

    async def vision(paths, context, schema, instructions):
        result.compared.append(len(paths))
        return {"value": {"difference": "Fresh difference.", "uncertainty": "low"}}

    result.make_pair, result.vision = make_pair, vision
    return result


def card(words=("meta_word",), tier="local_metadata"):
    machine = ["meta_word", "other_word"] if tier == "human" else list(words)
    return {"id": 1, "filename": "style.safetensors", "profile_id": "profile",
            "generated": {"trained_words": {"value": machine, "tier": "local_metadata"}},
            "fields": {"trained_words": {"value": list(words), "tier": tier}}}


def compare(runner, item, folder):
    with mock.patch.object(recipe_routes, "read_recipe", lambda identity: {"id": identity}), \
         mock.patch.object(render_profiles, "build_graph", lambda recipe: {}):
        return asyncio.run(runner.compare(item, folder))


def card_folder():
    folder = Path(tempfile.mkdtemp(dir=TEMP))
    (folder/"ab").mkdir()
    (folder/"previews").mkdir()
    (folder/"vision").mkdir()
    return folder


class RetryAfterFailedRender(unittest.TestCase):
    def test_resume_renders_again_under_a_new_run_id(self):
        runner, folder = pipeline(FakeRender(fail=1)), card_folder()
        with self.assertRaises(ValueError):
            compare(runner, card(), folder)
        compare(runner, card(), folder)
        self.assertEqual(len(set(runner.render.submitted)), len(runner.render.submitted))
        self.assertEqual(len(runner.render.submitted), 7)
        self.assertEqual(runner.planned, [0, 1, 2])

    def test_output_that_lands_during_the_check_is_collected(self):
        render = FakeRender()
        seen = []
        finished = render.outputs

        def late(attempt):
            seen.append(attempt)
            return [] if seen.count(attempt) == 2 else finished(attempt)

        render.outputs = late
        compare(pipeline(render), card(), card_folder())


class EvidenceCache(unittest.TestCase):
    def test_finished_pairs_are_reused_on_resume(self):
        runner, folder = pipeline(), card_folder()
        compare(runner, card(), folder)
        compare(runner, card(), folder)
        self.assertEqual((len(runner.render.submitted), len(runner.compared)), (6, 3))

    def test_pairs_are_redone_after_a_pipeline_revision(self):
        runner, folder = pipeline(), card_folder()
        compare(runner, card(), folder)
        with mock.patch.object(card_pipeline, "PIPELINE_REVISION", REVISION+1):
            compare(runner, card(), folder)
        self.assertEqual((len(runner.render.submitted), len(runner.compared)), (12, 6))

    def test_pairs_are_redone_when_the_reviewed_trigger_changes(self):
        runner, folder = pipeline(), card_folder()
        compare(runner, card(), folder)
        compare(runner, card(["better word"], "human"), folder)
        self.assertEqual(len(runner.render.submitted), 12)

    def test_preview_analysis_is_redone_after_a_pipeline_revision(self):
        runner, folder = pipeline(), card_folder()

        async def vision(paths, context, schema, instructions):
            runner.compared.append(1)
            return {"value": {"type": "style", "style_family": "flat", "traits": [],
                              "observations": "ok", "uncertainty": "low"}}

        runner.vision = vision
        sources = {"previews": [{"file": "01.jpg", "sha256": "abc", "prompt": ""}]}
        asyncio.run(runner.previews(sources, folder))
        asyncio.run(runner.previews(sources, folder))
        self.assertEqual(len(runner.compared), 1)
        with mock.patch.object(card_pipeline, "PIPELINE_REVISION", REVISION+1):
            asyncio.run(runner.previews(sources, folder))
        self.assertEqual(len(runner.compared), 2)

    def test_new_revision_drops_generated_evidence_and_keeps_human_edits(self):
        store = model_cards.CardStore(Path(tempfile.mkdtemp(dir=TEMP)))
        store.update(1, {"pipeline_revision": 1, "pairs": [{"pair": "01"}], "consensus": {"type": "style"},
                         "fields": {"preview_traits": model_cards.field(["grain"], "preview_consensus", .65)}})
        store.review(1, 0, {"type": "pose"})
        current = store.update(1, {"pipeline_revision": 2}, state="queued")
        self.assertNotIn("preview_traits", current["fields"])
        self.assertFalse(current.get("pairs"))
        self.assertFalse(current.get("consensus"))
        self.assertEqual(current["fields"]["type"]["value"], "pose")


class HumanEdits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        (LORAS/"style.safetensors").write_bytes((2).to_bytes(8, "little")+b"{}")
        (LORAS/"style.metadata.json").write_text(json.dumps(
            {"base_model": "Anima", "civitai": {"trainedWords": ["meta_word", "other_word"]}}), encoding="utf-8")

    def plan(self, item):
        profile = {"id": "profile", "enabled": True, "modality": "image", "family": "Anima", "stage": "",
                   "checkpoint": "anima.safetensors", "components": {}, "component_hashes": {},
                   "template_sha256": "t", "negative": "", "checkpoint_id": 1, "settings": {}}

        class Profiles:
            def get(self, identity):
                return copy.deepcopy(profile)

        with mock.patch.object(writer_profiles, "WriterProfiles", Profiles):
            pair = card_pipeline.CardPipeline.make_pair(item, 0)
            with_lora = recipe_routes.read_recipe(pair["b"])
            recipe_planner.validate_recipe(with_lora)
        return with_lora

    def test_metadata_trigger_is_still_used(self):
        self.assertIn("meta_word", self.plan(card(["meta_word", "other_word"]))["positive"])

    def test_reviewed_trigger_outside_the_metadata_is_rendered(self):
        recipe = self.plan(card(["corrected word"], "human"))
        self.assertIn("corrected word", recipe["positive"])
        self.assertNotIn("meta_word", recipe["positive"])

    def test_cleared_trigger_renders_without_one(self):
        recipe = self.plan(card([], "human"))
        self.assertNotIn("meta_word", recipe["positive"])
        self.assertEqual(recipe["stack"][0]["triggers"], [])

    def test_unreviewed_words_cannot_bypass_the_metadata_check(self):
        with self.assertRaises(ValueError):
            self.plan(card(["invented word"]))

    def run_process(self, role, human_type):
        runner = pipeline()
        runner.cards.update(1, {"category": "loras", "role_hint": role, "name": "x"})
        fields = {"type": model_cards.field(role, "pilot_candidate", .45),
                  "base_model": model_cards.field("Anima", "local_metadata", .9),
                  "description": model_cards.field("d", "local_metadata", .5),
                  "style_family": model_cards.field("unknown", "unresolved", 0)}
        runner.local = lambda item: (fields, {})

        async def sources(item, details, folder):
            return {"previews": []}

        async def previews(found, folder):
            runner.cards.review(1, 0, {"type": human_type})  # saved while the card is running
            return {}

        async def run_pairs(item, folder):
            runner.compared.append(item["id"])
            return []

        runner.sources, runner.previews, runner.compare = sources, previews, run_pairs
        asyncio.run(runner.process(runner.cards.get(1)))
        return runner.compared

    def test_reviewed_type_turns_pairs_off(self):
        self.assertEqual(self.run_process("style", "character"), [])

    def test_reviewed_type_turns_pairs_on(self):
        self.assertEqual(self.run_process("character", "style"), [1])


class VisionText(unittest.TestCase):
    def test_schemas_cap_text_far_above_the_stored_length(self):
        # Without a cap the local model runs to its token limit and returns broken JSON.
        for schema in (card_pipeline.PREVIEW_SCHEMA, card_pipeline.DIFF_SCHEMA):
            texts = [rule for rule in schema["properties"].values() if rule == {"type": "string", "maxLength": 900}]
            self.assertEqual(len(texts), 2, schema["properties"])

    def test_comparison_keeps_only_the_first_sentence(self):
        runner = pipeline()

        async def vision(paths, context, schema, instructions):
            return {"value": {"difference": "B shows a red boat, A does not. "+"The color changed. "*4,
                              "uncertainty": "low"}}

        runner.vision = vision
        self.assertEqual(compare(runner, card(), card_folder())[0]["difference"], "B shows a red boat, A does not.")

    def test_long_comparison_is_shortened_at_a_sentence_end(self):
        runner = pipeline()
        sentence = "The brushwork in B is visibly thicker than in A. "

        async def vision(paths, context, schema, instructions):
            return {"value": {"difference": sentence*30, "uncertainty": "word "*200}}

        runner.vision = vision
        result = compare(runner, card(), card_folder())[0]
        self.assertLessEqual(len(result["difference"]), 320)
        self.assertTrue(result["difference"].endswith("than in A."), result["difference"][-40:])
        self.assertLessEqual(len(result["uncertainty"]), 320)
        self.assertTrue(result["uncertainty"].endswith("word…"), result["uncertainty"][-20:])

    def test_long_preview_text_is_shortened_at_a_sentence_end(self):
        runner, folder = pipeline(), card_folder()
        sentence = "The linework is clean and even across the whole picture. "

        async def vision(paths, context, schema, instructions):
            return {"value": {"type": "style", "style_family": "flat", "traits": [],
                              "observations": sentence*30, "uncertainty": "low"}}

        runner.vision = vision
        asyncio.run(runner.previews({"previews": [{"file": "01.jpg", "sha256": "abc", "prompt": ""}]}, folder))
        stored = json.loads((folder/"vision"/"01.json").read_text(encoding="utf-8"))["value"]["observations"]
        self.assertLessEqual(len(stored), 320)
        self.assertTrue(stored.endswith("picture."), stored[-40:])


class StyleFamily(unittest.TestCase):
    def apply(self, role):
        fields = {"type": model_cards.field(role, "pilot_candidate", .45),
                  "style_family": model_cards.field("unknown", "unresolved", 0)}
        model_cards.apply_consensus(fields, role, {"type": "character", "style_family": "painterly"})
        return fields["style_family"]

    def test_style_lora_keeps_family_when_preview_types_disagree(self):
        self.assertEqual((self.apply("style")["value"], self.apply("style")["confidence"]), ("painterly", .45))

    def test_concept_lora_does_not_claim_a_family(self):
        self.assertEqual(self.apply("concept")["value"], "unknown")


if __name__ == "__main__":
    unittest.main()

"""Render submit, preview retry, model identity and text-only previews. Same stubs as test_card_fixes; no ComfyUI, GPU or queue.

    python_embeded/python.exe -B ComfyUI/custom_nodes/comfyui_scene_memory/tests/test_render_submit_and_models.py
"""
import asyncio
import io
import json
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base
from aiohttp import web
from PIL import Image

from smcards import card_pipeline, card_routes, comfy_batch, recipe_planner, recipe_routes, routing, writer_preview, writer_profiles, writer_runtime


def handlers():
    found = {}

    class Routes:
        def __getattr__(self, method):
            return lambda path: lambda handler: found.setdefault((method, path), handler)

    recipe_routes.register_recipe_routes(Routes())
    return found


class RenderSubmit(unittest.TestCase):
    """Item 10: resubmitting a recipe must be safe."""

    IDENTITY = "ab" * 16

    def submit(self, render, outputs=(), busy=False, method="post"):
        render.files[str(uuid.UUID(hex=self.IDENTITY))] = list(outputs)

        class Service(comfy_batch.ComfyBatch):
            def __init__(self, server):
                pass

            async def api(self, path, body=None):
                return await render.api(path)

            async def submit(self, attempt, payload):
                await render.submit(attempt, payload)

            outputs = staticmethod(render.outputs)

        recipe = {"id": self.IDENTITY, "modality": "image", "version": 1}
        handler = handlers()[(method, "/scene-memory/writer/recipes/{identity}/render")]
        if busy:
            writer_runtime.BATCH_ACTIVE.set()
        try:
            with mock.patch.object(comfy_batch, "ComfyBatch", Service), \
                 mock.patch.object(recipe_routes, "read_recipe", return_value=recipe), \
                 mock.patch.object(recipe_routes, "build_graph", return_value={}), \
                 mock.patch.object(sys.modules["server"], "PromptServer", mock.Mock()):
                request = type("Request", (), {"match_info": {"identity": self.IDENTITY}})
                return asyncio.run(handler(request))
        finally:
            writer_runtime.BATCH_ACTIVE.clear()

    def test_finished_render_is_not_queued_again_after_history_is_lost(self):
        render = base.FakeRender()
        reply = self.submit(render, outputs=[{"file": "done.png"}])
        self.assertEqual((reply.status, render.submitted), (200, []))

    def test_status_finds_a_saved_image_after_history_is_lost(self):
        for outputs, expected in (([{"file": "done.png"}], {"state": "complete", "images": ["done.png"]}),
                                  ([], {"state": "not queued"})):
            reply = self.submit(base.FakeRender(), outputs=outputs, method="get")
            self.assertEqual(json.loads(reply.text), expected)

    def test_resubmit_of_a_queued_render_is_acknowledged_during_a_batch(self):
        render = base.FakeRender()
        render.history[str(uuid.UUID(hex=self.IDENTITY))] = {"status": {}}
        reply = self.submit(render, busy=True)
        self.assertEqual((reply.status, render.submitted), (200, []))


class PreviewRetry(unittest.TestCase):
    """Item 7: a failed Civitai download must be retryable."""

    def setUp(self):
        self.runner = base.pipeline()
        self.folder = base.model_cards.CardStore.folder(self.runner.cards, 1)
        picture = io.BytesIO()
        Image.new("RGB", (8, 8)).save(picture, "PNG")
        self.picture = picture.getvalue()

    def fetch_sources(self, broken=(), count=1):
        picture = self.picture
        images = [{"type": "image", "nsfwLevel": 1, "url": f"https://image.civitai.com/{n}.png"} for n in range(count)]

        class Importer:
            def __init__(self, *args):
                pass

            async def fetch(self, http, url, api=False, hosts=None):
                if any(part in url for part in broken):
                    raise TimeoutError("timed out")
                if api:
                    return json.dumps({"id": 5, "description": "d", "images": images}).encode()
                return picture

        with mock.patch.object(card_pipeline, "ReferenceImporter", Importer):
            return asyncio.run(self.runner.sources({"id": 1}, {"version_id": 5}, self.folder))

    def test_failed_preview_is_fetched_again(self):
        first = self.fetch_sources(broken=["0.png"])
        self.assertEqual((first["incomplete"], len(first["previews"])), (True, 0))
        second = self.fetch_sources()
        self.assertEqual((second["incomplete"], len(second["previews"])), (False, 1))

    def test_unreachable_page_is_marked_incomplete(self):
        self.assertTrue(self.fetch_sources(broken=["api/v1"])["incomplete"])

    def test_one_failure_among_enough_previews_is_complete(self):
        # The duplicate pictures collapse, so use distinct ones.
        colours = iter(((1, 0, 0), (0, 2, 0), (0, 0, 3)))

        def distinct(data):
            return bytes(next(colours))

        with mock.patch.object(card_pipeline, "image_bytes", distinct):
            self.assertFalse(self.fetch_sources(broken=["0.png"], count=4)["incomplete"])

    def retry(self, sources):
        found = handlers_for_cards(self.runner)
        self.runner.cards.update(1, {"sources": sources}, state="review")
        request = type("Request", (), {"match_info": {"identity": "1"}})
        with mock.patch.object(self.runner, "start", create=True):
            asyncio.run(found[("post", "/scene-memory/writer/cards/api/{identity}/retry")](request))
        return self.runner.cards.get(1)["status"]

    def test_review_card_with_failed_downloads_can_retry(self):
        self.assertEqual(self.retry({"incomplete": True}), "queued")

    def test_complete_review_card_still_refuses_retry(self):
        with self.assertRaises(web.HTTPConflict):
            self.retry({"incomplete": False})


class ModelIdentity(unittest.TestCase):
    """Item 8: a Writer model ID follows the file's bytes, not its name."""

    def setUp(self):
        self.models = Path(tempfile.mkdtemp(dir=base.TEMP))
        self.registry = writer_profiles.WriterProfiles(tempfile.mkdtemp(dir=base.TEMP))
        patch = mock.patch.object(writer_profiles.folder_paths, "get_full_path",
                                  lambda category, name: str(self.models/name))
        patch.start()
        self.addCleanup(patch.stop)

    def identity(self, name, content=None):
        if content is not None:
            (self.models/name).write_bytes(content)
        return self.registry.identity("diffusion_models", name)

    def test_unchanged_file_keeps_its_id(self):
        self.assertEqual(self.identity("a.safetensors", b"one"), self.identity("a.safetensors"))

    def test_renamed_file_keeps_its_id(self):
        first = self.identity("a.safetensors", b"one")
        (self.models/"a.safetensors").rename(self.models/"b.safetensors")
        self.assertEqual(self.identity("b.safetensors"), first)

    def test_replaced_file_gets_a_new_id(self):
        first = self.identity("a.safetensors", b"one")
        self.assertNotEqual(self.identity("a.safetensors", b"second model"), first)

    def test_original_file_is_recognised_after_its_name_is_reused(self):
        first = self.identity("a.safetensors", b"one")
        second = self.identity("a.safetensors", b"second model")
        self.assertEqual(self.identity("old.safetensors", b"one"), first)
        self.assertEqual(self.identity("a.safetensors"), second)

    def test_existing_id_without_a_hash_is_adopted(self):
        with self.registry.store.connection() as db:
            db.execute("INSERT INTO writer_model_ids VALUES(7,'diffusion_models','a.safetensors')")
        self.assertEqual(self.identity("a.safetensors", b"one"), 7)


class MissingBaseModel(unittest.TestCase):
    """Item 9: no base model in the metadata must not become "Anima"."""

    def local(self, header):
        content = json.dumps({"__metadata__": header}).encode()
        path = base.LORAS/"plain.safetensors"
        path.write_bytes(len(content).to_bytes(8, "little") + content)
        card = {"category": "loras", "filename": path.name, "role_hint": "style",
                "sha256": card_pipeline.digest(path)}
        return base.pipeline().local(card)[0]["base_model"]

    def test_missing_base_model_is_unresolved(self):
        value = self.local({})
        self.assertEqual((value["value"], value["tier"], value["confidence"]), ("unknown", "unresolved", 0))

    def test_declared_base_model_is_kept(self):
        value = self.local({"ss_base_model_version": "sdxl"})
        self.assertEqual((value["value"], value["tier"]), ("sdxl", "local_metadata"))

    def test_placeholder_unknown_is_unresolved(self):
        value = self.local({"ss_base_model_version": "Unknown"})
        self.assertEqual((value["value"], value["tier"], value["confidence"]), ("unknown", "unresolved", 0))

    def test_placeholder_from_the_inventory_gives_way_to_a_declared_base(self):
        row = {"path": str(base.LORAS/"plain.safetensors"), "base_model": "Unknown"}
        with mock.patch.object(card_pipeline.ResourceIndex, "snapshot", return_value=([row], None, None)):
            self.assertEqual(self.local({"ss_base_model_version": "sdxl"})["value"], "sdxl")

    def test_civitai_placeholder_is_not_a_conflict(self):
        known = base.model_cards.field("sdxl", "local_metadata", .9)
        self.assertFalse(self.conflict(known, "Unknown"))
        self.assertTrue(self.conflict(known, "SD 1.5"))

    def test_unresolved_base_is_not_a_conflict(self):
        self.assertFalse(self.conflict(base.model_cards.field("unknown", "unresolved", 0), "SDXL 1.0"))

    def conflict(self, base_field, civitai):
        runner = base.pipeline()
        runner.cards.update(1, {"category": "checkpoints", "role_hint": "unknown"}, state="running")
        fields = {"base_model": base_field,
                  "description": base.model_cards.field("d", "local_metadata", .5),
                  "type": base.model_cards.field("unknown", "pilot_candidate", .45),
                  "style_family": base.model_cards.field("unknown", "unresolved", 0)}

        async def sources(card, details, folder):
            return {"previews": [], "base_model": civitai}

        runner.local, runner.sources = lambda card: (fields, {}), sources
        asyncio.run(runner.process(runner.cards.get(1)))
        return runner.cards.get(1)["conflict"]


class TextOnlyPreview(unittest.TestCase):
    """Item 11: a family without a render template still previews text."""

    def preview(self, family, selection):
        found = {}

        class Routes:
            def __getattr__(self, method):
                return lambda path: lambda handler: found.setdefault((method, path), handler)

        server = mock.Mock(routes=Routes())
        server.app.middlewares = []
        store = mock.Mock()
        store.settings.return_value = {"detail": next(iter(base_words())), "context_tokens": 8192,
            "output_tokens": 1024, "model": "m", "no_thinking": True, "score_prefix": "", "model_digest": ""}
        store.retrieve_context.return_value = {"examples": []}
        store.save_draft.return_value = "draft"
        gpu = mock.Mock(active=False)
        gpu.run = mock.AsyncMock(return_value=("raw", {}))
        builder = mock.Mock()
        builder.return_value.build.return_value = ("brief", "", "")
        body = {"profile": family, "idea": "boat", "render_selection": selection}
        request = mock.Mock(query={}, json=mock.AsyncMock(return_value=body))
        request.transport.is_closing.return_value = False
        model = [{"name": "m", "digest": "d", "can_write": True, "supports_no_thinking": False}]
        package = base.package
        with mock.patch.object(writer_preview, "WriterGPU", return_value=gpu),              mock.patch.object(writer_preview, "feedback_store", return_value=store),              mock.patch.object(writer_preview, "installed_models", mock.AsyncMock(return_value=model)),              mock.patch.object(writer_preview, "parse_response", return_value=({"prompt": "A boat."}, "")),              mock.patch.object(recipe_planner, "writer_hints", return_value=""),              mock.patch.object(package, "WriterBrief", builder, create=True),              mock.patch.object(package, "LocalWriter", mock.Mock(), create=True),              mock.patch.object(package, "scene_direction", lambda idea, *a: idea, create=True):
            writer_preview.register_preview_routes(server)
            reply = asyncio.run(found[("post", "/scene-memory/writer/preview")](request))
        return json.loads(reply.text)

    def test_text_only_families_preview_without_a_render_profile(self):
        for family in ("Wan 2.2", "Other video", "MOSS-Image"):
            for selection in ({"writer_auto": True}, {"writer_profile": "writer-x"}, {}):
                with self.subTest(family=family, selection=selection):
                    draft = self.preview(family, selection)
                    self.assertEqual((draft["prompt"], draft["render_profile"]), ("A boat.", ""))


class GeneralStillAdapters(unittest.TestCase):
    """Item 12: "General still" matches SDXL or SD 1.5 LoRAs of the checkpoint's own architecture."""

    SDXL_KEY = "conditioner.embedders.1.model.ln_final.weight"
    SD15_KEY = "cond_stage_model.transformer.text_model.final_layer_norm.weight"

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(dir=base.TEMP))
        for name, family in (("xl", "SDXL 1.0"), ("illustrious", "Illustrious"), ("old", "SD 1.5"),
                             ("anime", "Anima")):
            self.write(f"lighthouse_{name}.safetensors", {})
            (self.root/f"lighthouse_{name}.metadata.json").write_text(
                json.dumps({"base_model": family, "model_name": "lighthouse", "civitai": {"trainedWords": ["beacon"]}}))
        names = lambda category: [p.name for p in self.root.glob("lighthouse_*.safetensors")]
        for name, value in (("get_full_path", lambda category, name: str(self.root/name)),
                            ("get_filename_list", names)):
            patch = mock.patch.object(routing.folder_paths, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def write(self, name, tensors):
        content = json.dumps(tensors).encode()
        (self.root/name).write_bytes(len(content).to_bytes(8, "little") + content + name.encode())

    def ranked(self, family, key):
        self.write("checkpoint.safetensors", {key: {}} if key else {})
        rows = routing.rank_candidates("a lighthouse at dusk", family, "", checkpoint="checkpoint.safetensors")
        return sorted(row[1][11:-12] for row in rows)

    def test_sdxl_checkpoint_matches_sdxl_adapters(self):
        self.assertEqual(self.ranked("General still", self.SDXL_KEY), ["illustrious", "xl"])

    def test_sd15_checkpoint_matches_sd15_adapters(self):
        self.assertEqual(self.ranked("General still", self.SD15_KEY), ["old"])

    def test_unrecognised_checkpoint_allows_either_still_family(self):
        self.assertEqual(self.ranked("General still", None), ["illustrious", "old", "xl"])

    def test_sd2_checkpoint_takes_no_still_adapters(self):
        self.assertEqual(self.ranked("General still", "cond_stage_model.model.ln_final.weight"), [])

    def test_training_header_name_for_sd15_is_recognised(self):
        self.assertTrue(routing.compatible_base("sd_v1", "General still"))

    def test_other_families_are_unchanged(self):
        self.assertEqual(self.ranked("Anima", self.SDXL_KEY), ["anime"])

    def test_selected_adapter_passes_planning_and_validation(self):
        self.write("checkpoint.safetensors", {self.SDXL_KEY: {}})
        digest = routing.file_hash(self.root/"checkpoint.safetensors", None)
        profile = {"id": "writer-x", "checkpoint_id": 1, "enabled": True, "modality": "image",
                   "family": "General still", "stage": "", "checkpoint": "checkpoint.safetensors",
                   "components": {"checkpoints": "checkpoint.safetensors"},
                   "component_hashes": {"checkpoints": digest}, "template_sha256": "t", "negative": "",
                   "settings": {}}

        def plan(name):
            with mock.patch.object(writer_profiles.WriterProfiles, "get", return_value=profile), \
                 mock.patch.object(writer_profiles.WriterProfiles, "__init__", return_value=None):
                return recipe_planner.plan_recipe("a lighthouse at dusk", writer_profile="writer-x",
                    adapter_selection=[{"file": f"lighthouse_{name}.safetensors"}])

        self.assertEqual(len(plan("xl")["stack"]), 1)
        with self.assertRaisesRegex(ValueError, "incompatible"):
            plan("old")


def base_words():
    from smcards.feedback import WORDS
    return WORDS


def handlers_for_cards(runner):
    found = {}

    class Routes:
        def __getattr__(self, method):
            return lambda path: lambda handler: found.setdefault((method, path), handler)

    with mock.patch.object(card_routes, "CardPipeline", lambda server: runner):
        card_routes.register_card_routes(type("Server", (), {"routes": Routes()}))
        overview = found[("get", "/scene-memory/writer/cards/api")]
        with mock.patch.object(runner, "start", create=True):
            asyncio.run(overview(None))
    return found


if __name__ == "__main__":
    unittest.main()

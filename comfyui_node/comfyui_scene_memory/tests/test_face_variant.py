"""Face-only repaint of a finished scene image. No ComfyUI, GPU or renders.

    python_embeded/python.exe -B ComfyUI/custom_nodes/comfyui_scene_memory/tests/test_face_variant.py
"""
import asyncio
import json
import sys
import unittest
import uuid
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base
import test_full_profiles as full
import test_render_submit_and_models as open_fixes
from aiohttp import web

from smcards import comfy_batch, face_variant, recipe_routes


class Expressions(unittest.TestCase):
    def test_the_28_emotica_names_each_have_wording(self):
        self.assertEqual(len(face_variant.EXPRESSIONS), 28)
        self.assertEqual(face_variant.EXPRESSIONS["embarrassment"], "The person looks shy and awkward.")
        self.assertTrue(all(isinstance(v, str) and v for v in face_variant.EXPRESSIONS.values()))


class FaceGraph(unittest.TestCase):
    setUp = full.Build.setUp  # borrow the graph builder, not its tests
    build = full.Build.build

    def face(self):
        graph = self.build("anima-full", "anima-aesthetic-v1.1.safetensors")
        return face_variant.face_graph(graph, "Anima/x.png", "The person looks happy.")

    def of(self, graph, cls):
        return {k: n for k, n in graph.items() if n["class_type"] == cls}

    def test_only_one_face_detailer_on_the_loaded_image_remains(self):
        graph = self.face()
        detailers = self.of(graph, "FaceDetailer")
        self.assertEqual(len(detailers), 1)
        (node,) = detailers.values()
        loader = graph[node["inputs"]["image"][0]]
        self.assertEqual(loader, {"class_type": "LoadImage", "inputs": {"image": "Anima/x.png [output]"}})
        self.assertEqual((node["inputs"]["denoise"], node["inputs"]["guide_size"]), (0.5, 640))

    def test_the_detailer_prompt_carries_the_expression(self):
        graph = self.face()
        (node,) = self.of(graph, "FaceDetailer").values()
        positive = graph[node["inputs"]["positive"][0]]
        self.assertEqual(positive["class_type"], "CLIPTextEncode")
        self.assertEqual(positive["inputs"]["clip"], node["inputs"]["clip"])
        joined = graph[positive["inputs"]["text"][0]]  # the router's text (LoRA triggers, lighting) + the expression
        self.assertEqual(joined["class_type"], "StringConcatenate")
        self.assertEqual(joined["inputs"]["string_a"], ["1012", 2])
        self.assertEqual(joined["inputs"]["string_b"], ", The person looks happy.")

    def test_the_save_copies_the_primary_save(self):
        graph = self.face()
        (save,) = self.of(graph, "SceneMemoryTrackedSave").values()
        built = self.build("anima-full", "anima-aesthetic-v1.1.safetensors")
        self.assertEqual(save["inputs"]["filename_prefix"], built["249"]["inputs"]["filename_prefix"])

    def test_no_scene_sampling_or_writer_runs_and_one_save_is_left(self):
        graph = self.face()
        for cls in ("KSampler", "KSamplerAdvanced", "SceneMemoryOllama", "EmptyLatentImage", "PreviewImage"):
            self.assertEqual(self.of(graph, cls), {}, cls)
        (save,) = self.of(graph, "SceneMemoryTrackedSave").values()
        self.assertEqual(graph[save["inputs"]["images"][0]]["class_type"], "FaceDetailer")
        self.assertIs(save["inputs"]["primary_output"], True)  # the status route finds only primary outputs
        for node in graph.values():  # every link points at a node that is still there
            for value in node["inputs"].values():
                if isinstance(value, list) and len(value) == 2 and isinstance(value[0], str):
                    self.assertIn(value[0], graph)

    def test_a_graph_without_a_face_detailer_is_refused(self):
        graph = {"1": {"class_type": "VAEDecode", "inputs": {}}}  # neither a detailer nor a sampler to copy
        with self.assertRaises(face_variant.NoFaceDetailer):
            face_variant.face_graph(graph, "x.png", "p")


class FaceRoutes(unittest.TestCase):
    IDENTITY = "ab" * 16
    SCENE = {"1": {"class_type": "FaceDetailer", "inputs": {"image": ["2", 0], "clip": ["3", 1], "positive": ["5", 0]}},
             "5": {"class_type": "CLIPTextEncode", "inputs": {"text": "a woman", "clip": ["3", 1]}},
             "2": {"class_type": "KSampler", "inputs": {}},
             "3": {"class_type": "CheckpointLoaderSimple", "inputs": {}},
             "4": {"class_type": "SceneMemoryTrackedSave", "inputs": {"images": ["1", 0], "run": ["3", 0]}}}

    def setUp(self):
        self.render, self.payloads = base.FakeRender(), {}
        self.face_id = str(uuid.uuid5(uuid.UUID(hex=self.IDENTITY), "joy"))

    def call(self, method, expression="joy", scene=("done.png",), graph=None):
        self.render.files[str(uuid.UUID(hex=self.IDENTITY))] = [{"file": f} for f in scene]
        render, payloads = self.render, self.payloads

        class Service(comfy_batch.ComfyBatch):
            def __init__(self, server):
                pass

            async def api(self, path, body=None):
                return await render.api(path)

            async def submit(self, attempt, payload):
                payloads[attempt] = payload
                await render.submit(attempt, payload)

            outputs = staticmethod(render.outputs)

        recipe = {"id": self.IDENTITY, "modality": "image", "version": 1, "positive": "a woman"}

        class Request:
            match_info = {"identity": self.IDENTITY}
            query = {"expression": expression}

            async def json(self):
                return {"expression": expression}

        handler = open_fixes.handlers()[(method, "/scene-memory/writer/recipes/{identity}/face")]
        with mock.patch.object(comfy_batch, "ComfyBatch", Service), \
             mock.patch.object(recipe_routes, "read_recipe", return_value=recipe), \
             mock.patch.object(recipe_routes, "build_graph", return_value=graph or self.SCENE), \
             mock.patch.object(sys.modules["server"], "PromptServer", mock.Mock()):
            try:
                return asyncio.run(handler(Request()))
            except web.HTTPException as exc:
                return exc

    def test_an_unknown_expression_is_refused(self):
        self.assertEqual(self.call("post", expression="smug").status, 400)

    def test_a_recipe_without_a_finished_image_is_refused(self):
        reply = self.call("post", scene=())
        self.assertEqual((reply.status, json.loads(reply.text)), (409, {"error": "no_image"}))

    def test_a_face_is_submitted_under_its_own_id_on_the_scene_image(self):
        reply = self.call("post")
        self.assertEqual((reply.status, json.loads(reply.text)), (202, {"prompt_id": self.face_id}))
        graph = self.payloads[self.face_id]["graph"]
        loads = [n for n in graph.values() if n["class_type"] == "LoadImage"]
        self.assertEqual(loads[0]["inputs"]["image"], "done.png [output]")
        texts = [n["inputs"]["string_b"] for n in graph.values() if n["class_type"] == "StringConcatenate"]
        self.assertEqual(texts, [", The person looks happy."])

    def test_a_finished_face_is_not_submitted_again(self):
        self.render.files[self.face_id] = [{"file": "face.png"}]
        reply = self.call("post")
        self.assertEqual((reply.status, self.render.submitted), (200, []))

    def test_a_model_without_a_face_detailer_says_so(self):
        reply = self.call("post", graph={"2": {"class_type": "VAEDecode", "inputs": {}}})
        self.assertEqual((reply.status, json.loads(reply.text)), (409, {"error": "no_face_detailer"}))
        self.assertEqual(self.render.submitted, [])

    def test_a_failed_face_run_is_retried_under_a_fresh_id(self):
        self.render.history[self.face_id] = {"status": {}}  # finished, no image
        reply = self.call("post")
        self.assertEqual(reply.status, 202)
        self.assertNotEqual(json.loads(reply.text)["prompt_id"], self.face_id)
        self.assertEqual(len(self.render.submitted), 1)

    def test_status_reports_the_face_image(self):
        self.render.files[self.face_id] = [{"file": "face.png"}]
        reply = self.call("get")
        self.assertEqual(json.loads(reply.text), {"state": "complete", "images": ["face.png"]})


class SimpleGraph(unittest.TestCase):
    """The writer's simple graph (one KSampler, as chat renders use) gets a face detailer built from its own parts."""

    def setUp(self):
        graph = json.loads((Path(__file__).parent / "fixtures" / "simple_v2_graph.json").read_text(encoding="utf-8-sig"))
        self.graph = face_variant.face_graph(graph, "SceneMemory/x.png", "The person looks shy and awkward.")
        (self.node,) = [n["inputs"] for n in self.graph.values() if n["class_type"] == "FaceDetailer"]

    def test_the_detailer_uses_the_graphs_model_vae_prompts_and_sampler(self):
        n = self.node
        self.assertEqual((n["model"], n["clip"], n["vae"], n["negative"]), (["4", 0], ["4", 1], ["3", 0], ["7", 0]))
        self.assertEqual((n["steps"], n["cfg"], n["sampler_name"], n["scheduler"]), (35, 4.5, "dpmpp_2m", "simple"))
        self.assertEqual(self.graph[n["bbox_detector"][0]],
                         {"class_type": "UltralyticsDetectorProvider", "inputs": {"model_name": "bbox/face_yolov8m.pt"}})
        joined = self.graph[self.graph[n["positive"][0]]["inputs"]["text"][0]]["inputs"]
        self.assertEqual((joined["string_a"], joined["string_b"]), (["4", 2], ", The person looks shy and awkward."))

    def test_no_scene_is_sampled(self):
        kinds = {n["class_type"] for n in self.graph.values()}
        self.assertFalse(kinds & {"KSampler", "EmptyLatentImage", "VAEDecode"}, kinds)
        self.assertIn("LoadImage", kinds)


if __name__ == "__main__":
    unittest.main()

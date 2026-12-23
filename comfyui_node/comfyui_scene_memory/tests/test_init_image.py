"""img2img from a saved picture: the empty latent becomes a VAE-encoded image and the sampler denoises less. No renders.

    python_embeded/python.exe -B ComfyUI/custom_nodes/comfyui_scene_memory/tests/test_init_image.py
"""
import asyncio
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

from aiohttp import web

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base
import test_model_settings as sheets

from smcards import recipe_planner, recipe_routes, render_profiles, workflow_controls, writer_profiles

ROOM = "Anima/room_00001_.png"
INIT = {"image": ROOM, "denoise": 0.62}


def graph(latent="EmptyLatentImage", sampler="KSampler", **sampler_inputs):
    return {"4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "m.safetensors"}},
            "5": {"class_type": latent, "inputs": {"width": 832, "height": 1216, "batch_size": 1}},
            "3": {"class_type": sampler, "inputs": {"latent_image": ["5", 0], "steps": 35,
                                                    **({"denoise": 1.0} if sampler == "KSampler" else {}), **sampler_inputs}},
            "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}}}


def dangling(value):
    """Links that point at a node the graph does not have."""
    return [(key, name) for key, node in value.items() for name, link in node["inputs"].items()
            if isinstance(link, list) and len(link) == 2 and isinstance(link[0], str) and link[0] not in value]


class ApplyInitImage(unittest.TestCase):
    def test_init_image_replaces_empty_latent(self):
        value = graph()
        workflow_controls.apply_init_image(value, INIT)
        (loader,) = set(value) - {"3", "4", "5", "8"}
        self.assertEqual(loader, "9")  # the highest numeric id plus one
        self.assertEqual(value["5"], {"class_type": "VAEEncode", "inputs": {"pixels": [loader, 0], "vae": ["4", 2]}})
        self.assertEqual(value[loader], {"class_type": "LoadImage", "inputs": {"image": ROOM + " [output]"}})
        self.assertEqual(value["3"]["inputs"]["denoise"], 0.62)
        self.assertEqual(value["3"]["inputs"]["latent_image"], ["5", 0])

    def test_init_image_sets_start_step_on_advanced_sampler(self):
        value = graph(sampler="KSamplerAdvanced", add_noise="disable", start_at_step=0)
        workflow_controls.apply_init_image(value, INIT)
        self.assertEqual((value["3"]["inputs"]["start_at_step"], value["3"]["inputs"]["add_noise"]), (13, "enable"))

    def test_init_image_takes_sd3_latent(self):
        value = graph(latent="EmptySD3LatentImage")
        workflow_controls.apply_init_image(value, INIT)
        self.assertEqual(value["5"]["class_type"], "VAEEncode")
        self.assertEqual(value["3"]["inputs"]["denoise"], 0.62)

    def test_the_vae_comes_from_the_decoder_of_the_sampler_that_reads_the_latent(self):
        value = {"7": {"class_type": "VAEDecode", "inputs": {"samples": ["6", 0], "vae": ["99", 0]}}, **graph()}  # an unrelated decoder, first
        workflow_controls.apply_init_image(value, INIT)
        self.assertEqual(value["5"]["inputs"]["vae"], ["4", 2])

    def test_init_image_refuses_zero_or_two_empty_latents(self):
        none = graph()
        del none["5"]
        two = graph()
        two["6"] = {"class_type": "EmptySD3LatentImage", "inputs": {"width": 64, "height": 64, "batch_size": 1}}
        for value in (none, two):
            with self.assertRaises(ValueError):
                workflow_controls.apply_init_image(value, INIT)

    def test_init_image_refuses_a_graph_it_cannot_wire(self):
        no_decoder = graph()
        del no_decoder["8"]
        unread = graph()
        unread["3"]["inputs"]["latent_image"] = ["4", 0]
        steps_linked = graph(sampler="KSamplerAdvanced", add_noise="disable", start_at_step=0)
        steps_linked["3"]["inputs"]["steps"] = ["2", 0]
        for value in (no_decoder, unread, steps_linked):
            with self.assertRaises(ValueError):
                workflow_controls.apply_init_image(value, INIT)

    def test_any_other_sampler_is_refused_by_name(self):
        value = graph(sampler="SamplerCustom")
        with self.assertRaisesRegex(ValueError, "SamplerCustom"):
            workflow_controls.apply_init_image(value, INIT)

    def test_real_templates_take_init_image(self):
        graphs = {path.name: json.loads(path.read_text(encoding="utf-8")) for path in base.ROOT.glob("*.workflow.json")}
        writer = json.loads((base.ROOT/"Scene Memory Writer.json").read_text(encoding="utf-8"))
        graphs["Scene Memory Writer.json"] = writer["extra"]["scene_memory_api"]  # the simple graph (version 2 recipes)
        checked = 0
        for name, value in graphs.items():
            latents = [key for key, node in value.items() if node["class_type"] in ("EmptyLatentImage", "EmptySD3LatentImage")]
            if len(latents) != 1:
                continue
            readers = [key for key, node in value.items() if node["inputs"].get("latent_image") == [latents[0], 0]]
            with self.subTest(name):
                workflow_controls.apply_init_image(value, INIT)
                self.assertTrue(readers)
                for key in readers:
                    inputs = value[key]["inputs"]
                    self.assertTrue(inputs.get("denoise") == 0.62 or "start_at_step" in inputs, key)
                self.assertEqual(dangling(value), [])
                checked += 1
        self.assertGreaterEqual(checked, 4)


class BuildGraph(unittest.TestCase):
    def test_a_version_2_recipe_with_init_image_gets_it_applied(self):
        recipe = {"version": 2, "init_image": INIT}
        with mock.patch.object(recipe_planner, "validate_recipe", return_value={}), \
             mock.patch.object(writer_profiles, "compile_graph", side_effect=lambda _: graph()):
            built = render_profiles.build_graph(recipe)
            plain = render_profiles.build_graph({"version": 2})
        self.assertEqual(built["5"]["class_type"], "VAEEncode")
        self.assertEqual(plain["5"]["class_type"], "EmptyLatentImage")

    def test_a_full_workflow_recipe_with_init_image_gets_it_applied(self):
        profile = json.loads((base.ROOT/"anima-full.profile.json").read_text(encoding="utf-8"))
        recipe = {"version": 1, "checkpoint": "m.safetensors", "positive": "1girl", "seed": 5}
        with mock.patch.object(recipe_planner, "validate_recipe", return_value=profile), \
             mock.patch.object(render_profiles, "directory", return_value=base.ROOT):
            built = render_profiles.build_graph({**recipe, "init_image": INIT})
            plain = render_profiles.build_graph(recipe)
        self.assertEqual(built["633"]["class_type"], "VAEEncode")
        self.assertEqual(built["525"]["inputs"]["denoise"], 0.62)
        self.assertEqual(plain["633"]["class_type"], "EmptyLatentImage")
        self.assertEqual(plain["525"]["inputs"]["denoise"], 1)


class PlannerChecks(sheets.LoraBoost):
    def plan(self, render_options=None):  # the simple-graph path, as test_simple_size does
        self.profile["settings"] = {"steps": 20, "cfg": 4, "width": 832, "height": 1216, "sampler": "euler", "scheduler": "simple"}
        with mock.patch.object(writer_profiles.WriterProfiles, "get", return_value=self.profile), \
             mock.patch.object(writer_profiles.WriterProfiles, "__init__", return_value=None):
            return recipe_planner.plan_recipe("a lighthouse at dusk", writer_profile="writer-x", max_loras=1,
                                              render_options=render_options)

    def test_planner_checks_init_image(self):
        for bad in ({"image": ROOM, "denoise": 0}, {"image": ROOM, "denoise": 1.5}, {"image": ROOM, "denoise": True},
                    {"image": ROOM, "denoise": "0.6"}, {"image": ROOM}, {"image": "", "denoise": 0.5},
                    {"image": 5, "denoise": 0.5}, {"denoise": 0.5}, "room.png"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    recipe_planner._check_init_image(bad)
                with self.assertRaises(ValueError):
                    self.plan({"init_image": bad})
                with self.assertRaises(ValueError):
                    recipe_planner.full_controls({"checkpoint": "m.safetensors"}, {"init_image": bad})
        for good in (INIT, {"image": ROOM, "denoise": 1}):
            self.assertEqual(recipe_planner._check_init_image(good), good)

    def test_a_good_init_image_lands_in_the_recipe_on_both_plan_paths(self):
        self.assertEqual(self.plan({"init_image": INIT})["init_image"], INIT)  # simple graph (writer profile)
        controls = recipe_planner.full_controls({"checkpoint": "m.safetensors"}, {"init_image": INIT})
        self.assertEqual(controls["init_image"], INIT)  # full workflow (bindings)
        self.assertNotIn("init_image", self.plan())
        self.assertNotIn("init_image", recipe_planner.full_controls({"checkpoint": "m.safetensors"}, {}))


class PlanRoute(unittest.TestCase):
    def test_the_plan_route_hands_init_image_to_the_planner(self):
        routes = web.RouteTableDef()
        recipe_routes.register_recipe_routes(routes)
        handler = next(row.handler for row in routes if row.method == "POST" and row.path == "/scene-memory/writer/plan-recipe")
        request = mock.Mock(json=mock.AsyncMock(return_value={"scene": "an empty tavern", "init_image": INIT}))
        with mock.patch.object(recipe_routes, "plan_recipe", return_value={"id": "a" * 32}) as planner,              mock.patch.object(recipe_routes, "save_recipe"):
            asyncio.run(handler(request))
        self.assertEqual(planner.call_args.args[-1], {"init_image": INIT})


if __name__ == "__main__":
    unittest.main()

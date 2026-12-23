"""The 'anima-full' profile family: template, per-model loader and sampler settings, per-request stage switches.
No ComfyUI, GPU or renders.

    python_embeded/python.exe -B ComfyUI/custom_nodes/comfyui_scene_memory/tests/test_full_profiles.py
"""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base
import test_model_settings as sheets

from smcards import model_settings, recipe_planner, render_profiles

NODE = Path(base.ROOT)
FULL = json.loads((NODE/"anima-full.profile.json").read_text(encoding="utf-8")) if (NODE/"anima-full.profile.json").exists() else None


def manifests():
    """The shipped anima-full profile, plus invented per-model copies of it that load a plain UNet file."""
    found = {"anima-full": json.loads((NODE/"anima-full.profile.json").read_text(encoding="utf-8"))}
    for key, checkpoint in (("anima-full-anima-base-v1-0", "anima-base-v1.0.safetensors"),
                            ("anima-full-fn-moment", "Fn-Moment-Anima-29B-V5.safetensors")):
        row = json.loads(json.dumps(found["anima-full"]))
        row["components"].pop("checkpoints")
        row["components"]["diffusion_models"] = checkpoint
        found[key] = {**row, "id": key, "checkpoint": checkpoint, "loader": "unet", "workflow_profile": "anima-full"}
    return found


def recipe(**extra):
    return {"version": 1, "id": "r", "profile_id": "anima-full", "checkpoint": "m.safetensors", "seed": 7,
            "positive": "a lighthouse", "neutral_scene": "a lighthouse", "stack": [], **extra}


class Template(unittest.TestCase):
    def setUp(self):
        self.graph = json.loads((NODE/"anima-full.workflow.json").read_text(encoding="utf-8"))

    def test_bound_nodes_exist_and_the_in_graph_planner_is_gone(self):
        profile = manifests()["anima-full"]
        for name, node_id in profile["bindings"].items():
            if isinstance(node_id, str):
                self.assertIn(node_id, self.graph, name)
        self.assertNotIn("1015", self.graph)  # the in-graph planner picks a profile itself; the writer does that
        self.assertEqual(self.graph["1012"]["inputs"]["positive"], ["1011", 0])

    def test_node_210_is_the_users_recipe_checkpoint_loader(self):
        node = self.graph["210"]
        self.assertEqual(node["class_type"], "SceneMemoryRecipeCheckpoint")
        self.assertEqual(set(node["inputs"]), {"recipe"})
        self.assertEqual(self.graph["1012"]["inputs"]["model"], ["210", 0])

    def test_the_prompt_remix_is_switched_off(self):
        self.assertEqual(self.graph["1007"]["inputs"]["remix_chance"], 0)

    def test_the_stage_switches_and_one_step_restore_are_where_the_profile_says(self):
        stages = manifests()["anima-full"]["bindings"]["stages"]
        self.assertEqual({key: self.graph[node]["class_type"] for key, node in stages.items()},
                         {"refine": "ImpactSwitch", "background": "ImpactSwitch", "detail": "ImpactSwitch", "seedvr2": "ImpactSwitch"})
        self.assertEqual(self.graph["246"]["inputs"]["steps"], 1)


class Manifests(unittest.TestCase):
    def test_the_shipped_anima_full_profile_stays_disabled_until_smoke_rendered(self):
        directory = Path(tempfile.mkdtemp(dir=base.TEMP))
        with mock.patch.object(render_profiles, "directory", return_value=directory), \
             mock.patch.object(render_profiles.folder_paths, "get_full_path", lambda category, name: "x", create=True):
            rows = {row["id"]: row for row in render_profiles._profiles()}
        row = rows["anima-full"]
        self.assertEqual((row["template_valid"], row["enabled"], row["components"]["checkpoints"]),
                         (True, False, "anima-aesthetic-v1.1.safetensors"))


class Build(unittest.TestCase):
    def setUp(self):
        self.directory = Path(tempfile.mkdtemp(dir=base.TEMP))
        (self.directory/"anima-full.workflow.json").write_bytes((NODE/"anima-full.workflow.json").read_bytes())
        self.profiles = manifests()
        self.user = tempfile.mkdtemp(dir=base.TEMP)
        sheets.write_sheet(self.user)
        for patch in (mock.patch.object(render_profiles, "directory", return_value=self.directory),
                      mock.patch.object(model_settings.folder_paths, "get_user_directory", return_value=self.user)):
            patch.start()
            self.addCleanup(patch.stop)

    def build(self, profile_id, checkpoint, **extra):
        profile = self.profiles[profile_id]
        with mock.patch.object(recipe_planner, "validate_recipe", return_value=profile):
            return render_profiles.build_graph(recipe(profile_id=profile_id, checkpoint=checkpoint, **extra))

    def profile_for(self, name):
        return next(key for key, row in self.profiles.items() if row["checkpoint"] == name)

    def samplers(self, graph, skip=("246",)):
        return {key: node for key, node in graph.items() if node["class_type"] in ("KSampler", "KSamplerAdvanced", "FaceDetailer") and key not in skip}

    def test_a_unet_model_gets_a_unet_loader_and_the_checkpoint_model_a_checkpoint_loader(self):
        graph = self.build("anima-full", "anima-aesthetic-v1.1.safetensors")
        self.assertEqual((graph["210"]["class_type"], graph["210"]["inputs"]["ckpt_name"]),
                         ("CheckpointLoaderSimple", "anima-aesthetic-v1.1.safetensors"))
        name = "Fn-Moment-Anima-29B-V5.safetensors"
        graph = self.build(self.profile_for(name), name)
        self.assertEqual((graph["210"]["class_type"], graph["210"]["inputs"]["unet_name"]), ("UNETLoader", name))
        self.assertEqual(json.loads(graph["1012"]["inputs"]["recipe"])["checkpoint"], name)

    def test_anima_base_v1_0_loads_through_unet_loader_with_the_working_clip_and_reaches_the_samplers(self):
        name = "anima-base-v1.0.safetensors"
        graph = self.build("anima-full-anima-base-v1-0", name)
        self.assertEqual((graph["210"]["class_type"], graph["210"]["inputs"]["unet_name"]), ("UNETLoader", name))
        self.assertEqual({k for k in graph if graph[k]["class_type"] == "UNETLoader" and graph[k]["inputs"]["unet_name"] == name}, {"210"})
        self.assertEqual((graph["211"]["class_type"], graph["211"]["inputs"]["clip_name"], graph["211"]["inputs"]["type"]),
                         ("CLIPLoader", "waiANIMA_v10Base10_txt.safetensors", "stable_diffusion"))  # same as the validated anima-baseline graph
        self.assertEqual(graph["212"]["inputs"]["vae_name"], "qwen_image_vae.safetensors")
        self.assertEqual((graph["1012"]["inputs"]["model"], graph["1012"]["inputs"]["clip"]), (["210", 0], ["211", 0]))
        self.assertEqual((graph["946"]["class_type"], graph["946"]["inputs"]["model"], graph["946"]["inputs"]["shift"]), ("ModelSamplingAuraFlow", ["1012", 0], 3))
        self.assertEqual(graph["525"]["inputs"]["model"], ["946", 0])

    def test_sheet_settings_reach_every_sampler_steps_cfg_and_size(self):
        name = "Fn-Moment-Anima-29B-V5.safetensors"
        graph = self.build(self.profile_for(name), name)
        self.assertEqual((graph["470"]["inputs"]["expression"], graph["471"]["inputs"]["expression"]), ("42", "4.0"))
        for key, node in self.samplers(graph).items():
            self.assertEqual((node["inputs"]["sampler_name"], node["inputs"]["scheduler"]), ("euler_ancestral", "sgm_uniform"), key)  # the sheet has no scheduler for this model, so the template keeps its own
        self.assertEqual((graph["633"]["inputs"]["width"], graph["633"]["inputs"]["height"]), (1280, 1856))

    def test_the_one_step_restore_keeps_its_own_sampler(self):
        before = json.loads((self.directory/"anima-full.workflow.json").read_text())["246"]["inputs"]
        name = "Fn-Moment-Anima-29B-V5.safetensors"
        graph = self.build(self.profile_for(name), name)
        self.assertEqual({k: graph["246"]["inputs"][k] for k in ("steps", "cfg", "sampler_name", "scheduler")},
                         {k: before[k] for k in ("steps", "cfg", "sampler_name", "scheduler")})

    def test_a_model_the_sheet_does_not_know_keeps_the_template_values(self):
        template = json.loads((self.directory/"anima-full.workflow.json").read_text())
        graph = self.build("anima-full", "unknown-model.safetensors")
        self.assertEqual(graph["470"]["inputs"], template["470"]["inputs"])
        self.assertEqual(graph["525"]["inputs"]["sampler_name"], template["525"]["inputs"]["sampler_name"])

    def test_a_request_can_override_the_sheet(self):
        graph = self.build("anima-full", "x.safetensors", render_settings={"steps": 12, "cfg": 3.5, "sampler": "dpmpp_2m",
                                                                           "scheduler": "karras", "width": 1024, "height": 1024})
        self.assertEqual((graph["470"]["inputs"]["expression"], graph["471"]["inputs"]["expression"]), ("12", "3.5"))
        self.assertEqual(graph["525"]["inputs"]["sampler_name"], "dpmpp_2m")
        self.assertEqual((graph["633"]["inputs"]["width"], graph["633"]["inputs"]["height"]), (1024, 1024))

    def test_stage_switches_are_set_per_request(self):
        default = self.build("anima-full", "x.safetensors")
        ids = self.profiles["anima-full"]["bindings"]["stages"]
        self.assertEqual([default[ids[k]]["inputs"]["select"] for k in ("refine", "background", "detail", "seedvr2")], [1, 1, 1, 1])
        graph = self.build("anima-full", "x.safetensors", stages={"refine": False, "background": False, "detail": False, "seedvr2": "off"})
        self.assertEqual([graph[ids[k]]["inputs"]["select"] for k in ("refine", "background", "detail", "seedvr2")], [2, 3, 2, 2])
        graph = self.build("anima-full", "x.safetensors", stages={"seedvr2": "full"})
        self.assertEqual(graph[ids["seedvr2"]]["inputs"]["select"], 3)
        self.assertEqual(graph[ids["refine"]]["inputs"]["select"], 1)

    def test_a_bad_stage_request_is_refused(self):
        for bad in ({"warp": True}, {"refine": "maybe"}, {"seedvr2": "huge"}):
            with self.assertRaises(ValueError):
                self.build("anima-full", "x.safetensors", stages=bad)

    def test_the_seed_and_the_recipe_still_reach_the_graph(self):
        graph = self.build("anima-full", "x.safetensors")
        self.assertEqual(graph["525"]["inputs"]["seed"], 7)
        self.assertEqual(graph["1011"]["inputs"], {"value": "a lighthouse"})

    def seeds(self, graph):
        """Effective seed of every sampler and detailer, following a link to a primitive number."""
        out = {}
        for key, node in graph.items():
            if node["class_type"] in ("KSampler", "KSamplerAdvanced", "FaceDetailer"):
                value = node["inputs"].get("seed", node["inputs"].get("noise_seed"))
                out[key] = graph[value[0]]["inputs"]["value"] if isinstance(value, list) else value
        return out

    def reachable(self, graph):
        """Node ids that ComfyUI would execute: everything the output nodes depend on."""
        todo = [k for k, n in graph.items() if n["class_type"] in ("SceneMemoryTrackedSave", "SaveImage", "PreviewImage")]
        seen = set()
        while todo:
            key = todo.pop()
            if key in seen or key not in graph:
                continue
            seen.add(key)
            inputs = graph[key]["inputs"]
            if graph[key]["class_type"] == "ImpactSwitch":  # lazy: only the selected input is evaluated
                inputs = {k: v for k, v in inputs.items() if not k.startswith("input") or k == f"input{inputs['select']}"}
            todo += [v[0] for v in inputs.values() if isinstance(v, list)]
        return seen

    def test_quick_skips_stage2_passes(self):
        full = self.build("anima-full", "x.safetensors")
        self.assertTrue({"228", "935"} <= self.reachable(full))  # the full tier is unchanged
        quick = self.build("anima-full", "x.safetensors", stages={"refine": False, "background": False, "detail": False, "seedvr2": "off"})
        self.assertFalse({"228", "935", "101", "102"} & self.reachable(quick))
        self.assertTrue({"525", "249"} <= self.reachable(quick))
        kept = self.build("anima-full", "x.safetensors", stages={"refine": True})
        self.assertTrue({"228", "935"} <= self.reachable(kept))  # asking for the refinement keeps it

    def test_second_model_without_a_shift_node_is_refused_not_a_crash(self):
        graph = {"1": {"class_type": "KSampler", "inputs": {"model": ["2", 0]}}}
        with self.assertRaises(ValueError) as caught:
            from smcards import workflow_controls
            workflow_controls.apply_second_model(graph, {"primary_sampler": "1", "router": "2"}, {"model": "b.safetensors"})
        self.assertIn("second model", str(caught.exception).lower())

    def test_second_model_with_a_workflow_missing_its_router_binding_is_a_value_error(self):
        from smcards import workflow_controls
        graph = {"1": {"class_type": "KSampler", "inputs": {"model": ["9", 0]}},
                 "9": {"class_type": "ModelSamplingAuraFlow", "inputs": {"shift": 3, "sampling": "x"}}}
        with self.assertRaises(ValueError) as caught:
            workflow_controls.apply_second_model(graph, {"primary_sampler": "1"}, {"model": "b.safetensors"})
        self.assertIn("router", str(caught.exception))

    def test_stage_seeds_follow_request_seed(self):
        first, second = (self.seeds(self.build("anima-full", "x.safetensors", seed=seed)) for seed in (7, 8))
        self.assertEqual(set(first), {"228", "246", "525", "531", "533", "707", "935", "989"})
        for key in first:
            self.assertNotEqual(first[key], second[key], key)
        self.assertEqual((first["525"], second["525"]), (7, 8))  # the primary sampler keeps the request seed itself
        own = {key: value for key, value in first.items() if key != "989"}  # 707 and 989 share one seed node
        self.assertEqual(len(set(own.values())), len(own))  # no two other stages share a seed

    def test_stage_seeds_deterministic(self):
        self.assertEqual(self.build("anima-full", "x.safetensors", seed=7), self.build("anima-full", "x.safetensors", seed=7))
        for seed in self.seeds(self.build("anima-full", "x.safetensors", seed=2147483646)).values():
            self.assertTrue(0 <= seed < 2**50)

    def test_stage_seeds_follow_the_seed_on_model_b_paths_too(self):
        second = {"model": "b.safetensors", "loras": [], "start_fraction": 0.5}
        first, other = (self.seeds(self.build("anima-full", "x.safetensors", seed=seed, second_model=second)) for seed in (7, 8))
        for key in first:
            self.assertNotEqual(first[key], other[key], key)


class SecondModel(Build):
    BASE = "anima-base-v1.0.safetensors"
    B = "waiANIMA_v10Base10.safetensors"
    PROFILE = "anima-full-anima-base-v1-0"
    GOLDEN = "2968f1ffe4dde2c2f5e83984499e0f1ebf72525cc7c83059713969ec4f9d8c1c"  # graph hash with seed 7

    def two(self, **second):
        return self.build(self.PROFILE, self.BASE, second_model={"model": self.B, **second})

    def test_without_second_model_the_graph_is_what_it_was_apart_from_the_prefix(self):
        graph = self.build(self.PROFILE, self.BASE)
        self.assertEqual(graph["249"]["inputs"]["filename_prefix"], "Anima/" + self.PROFILE)
        graph["249"]["inputs"]["filename_prefix"] = "Anima/scene"
        self.assertEqual(hashlib.sha256(json.dumps(graph, sort_keys=True).encode()).hexdigest(), self.GOLDEN)

    def test_b_gets_its_own_unet_shift_and_lora_chain_in_order(self):
        graph = self.two(loras=[["a.safetensors", 0.5], ["b.safetensors", 0.25]])
        unets = [k for k, n in graph.items() if n["class_type"] == "UNETLoader" and n["inputs"]["unet_name"] == self.B]
        self.assertEqual(len(unets), 1)
        shift = next(k for k, n in graph.items() if n["class_type"] == "ModelSamplingAuraFlow" and n["inputs"]["model"] == [unets[0], 0])
        self.assertEqual({k: graph[shift]["inputs"][k] for k in ("shift", "sampling")}, {"shift": 3, "sampling": "flow"})
        first = next(k for k, n in graph.items() if n["class_type"] == "LoraLoaderModelOnly" and n["inputs"]["model"] == [shift, 0])
        second = next(k for k, n in graph.items() if n["class_type"] == "LoraLoaderModelOnly" and n["inputs"]["model"] == [first, 0])
        self.assertEqual([(graph[k]["inputs"]["lora_name"], graph[k]["inputs"]["strength_model"]) for k in (first, second)],
                         [("a.safetensors", 0.5), ("b.safetensors", 0.25)])
        self.assertEqual(graph["228"]["inputs"]["model"], [second, 0])

    def test_every_model_consumer_after_stage_1_uses_b_and_stage_1_and_seedvr2_do_not(self):
        graph = self.two(loras=[["a.safetensors", 0.5]])
        lora = next(k for k, n in graph.items() if n["class_type"] == "LoraLoaderModelOnly")
        self.assertEqual(graph["525"]["inputs"]["model"], ["946", 0])
        self.assertEqual(graph["946"]["inputs"]["model"], ["1012", 0])
        self.assertEqual(graph["240"]["class_type"], "UNETLoader")
        self.assertEqual(graph["246"]["inputs"]["model"], ["240", 0])
        for key in ("228", "935", "531", "533", "707", "988"):
            self.assertEqual(graph[key]["inputs"]["model"], [lora, 0], key)
        stray = [k for k, n in graph.items() if k not in ("525",) and n["class_type"] != "ModelSamplingAuraFlow" and n["inputs"].get("model") in (["946", 0], ["1012", 0])]
        self.assertEqual(stray, [])

    def test_without_loras_b_goes_straight_from_the_shift(self):
        graph = self.two()
        self.assertFalse([n for n in graph.values() if n["class_type"] == "LoraLoaderModelOnly"])
        shift = next(k for k, n in graph.items() if n["class_type"] == "ModelSamplingAuraFlow" and n["inputs"]["model"][0] != "1012")
        self.assertEqual(graph["228"]["inputs"]["model"], [shift, 0])

    def test_start_fraction_replaces_the_stage_2_start(self):
        self.assertEqual(self.build(self.PROFILE, self.BASE)["472"]["inputs"]["expression"], "floor(a * 0.63)")
        self.assertEqual(self.two(start_fraction=0.5)["472"]["inputs"]["expression"], "floor(a * 0.5)")

    def test_a_bad_second_model_is_refused(self):
        for bad in ("x.safetensors", {}, {"model": 3}, {"model": "b", "loras": [["a", 1]] * 4}, {"model": "b", "loras": [["a"]]},
                    {"model": "b", "start_fraction": 0}, {"model": "b", "start_fraction": 1.5}, {"model": "b", "extra": 1}):
            with self.assertRaises(ValueError, msg=str(bad)):
                self.build(self.PROFILE, self.BASE, second_model=bad)


if __name__ == "__main__":
    unittest.main()

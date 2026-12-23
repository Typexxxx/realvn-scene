"""The MOSS and Krea 2 full-workflow profiles, the family field on every profile, and the per-family writer guides.
No ComfyUI, GPU or renders.

    python_embeded/python.exe -B ComfyUI/custom_nodes/comfyui_scene_memory/tests/test_family_profiles.py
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

from smcards import family_guides, model_settings, recipe_planner, render_profiles

NODE = Path(base.ROOT)
KREA = "krea-2-turbo.safetensors"
MOSS_A = "moss-image.safetensors"
SHEET = {"diffusion_models": {
    KREA: {"steps": 8, "cfg": 1, "sampler": "euler", "scheduler": "simple"},
    MOSS_A: {"steps": 25, "cfg": 2.5, "sampler": "er_sde", "scheduler": "simple"},
}}


def manifests(pattern="*.profile.json"):
    return {path.name[:-len(".profile.json")]: json.loads(path.read_text(encoding="utf-8")) for path in NODE.glob(pattern)}


def by_checkpoint(name):
    return next(key for key, row in manifests().items() if row["checkpoint"] == name)


def recipe(profile_id, checkpoint, **extra):
    return {"version": 1, "id": "r", "profile_id": profile_id, "checkpoint": checkpoint, "seed": 7,
            "positive": "a lighthouse", "neutral_scene": "a lighthouse", "stack": [], **extra}


class FamilyField(unittest.TestCase):
    def test_every_profile_names_its_family(self):
        rows = manifests()
        self.assertGreaterEqual(len(rows), 4)
        for name, row in rows.items():
            expected = "moss" if name.startswith("moss-") else "krea" if name.startswith("krea-") else "anima"
            self.assertEqual(row.get("family_key"), expected, name)

    def test_the_display_family_still_matches_the_writer_profile_names(self):
        """`family` is what the planner and the LoRA router compare with the writer's profile ('Krea 2', 'MOSS-Image'); family_key is the lowercase key."""
        rows = manifests()
        self.assertEqual({rows[by_checkpoint(KREA)]["family"], rows[by_checkpoint(MOSS_A)]["family"], rows["anima-full"]["family"]},
                         {"Krea 2", "MOSS-Image", "Anima"})

    def test_a_profile_copy_without_the_key_gets_it_when_loaded(self):
        directory = Path(tempfile.mkdtemp(dir=base.TEMP))
        with mock.patch.object(render_profiles, "directory", return_value=directory), \
             mock.patch.object(render_profiles.folder_paths, "get_full_path", lambda category, name: "x", create=True):
            render_profiles._profiles()
            for path in directory.glob("*.json"):
                if not path.name.endswith(".workflow.json"):
                    value = json.loads(path.read_text())
                    value.pop("family_key", None)
                    path.write_text(json.dumps(value))
            rows = {row["id"]: row for row in render_profiles._profiles()}
        self.assertEqual(rows["anima-full"]["family_key"], "anima")
        self.assertEqual(rows[by_checkpoint(KREA)]["family_key"], "krea")
        self.assertEqual(rows[by_checkpoint(MOSS_A)]["family_key"], "moss")


class Manifests(unittest.TestCase):
    def test_the_components_each_family_needs(self):
        rows = manifests()
        krea = rows[by_checkpoint(KREA)]["components"]
        self.assertEqual(krea, {"diffusion_models": KREA, "text_encoders": "qwen3vl_4b_fp8_scaled.safetensors", "vae": "qwen_image_vae.safetensors"})
        for name in (MOSS_A,):
            self.assertEqual(rows[by_checkpoint(name)]["components"],
                             {"diffusion_models": name, "text_encoders": "qwen3.5_9b_w4a8_gptq.safetensors", "vae": "flux2-vae_small.safetensors"})

    def test_template_hash_is_recorded_and_matches_the_file(self):
        rows = {**manifests("krea-full*.profile.json"), **manifests("moss-full*.profile.json")}
        self.assertEqual(len(rows), 2)
        for key, row in rows.items():
            template = NODE/((row.get("workflow_profile") or row["id"])+".workflow.json")
            self.assertEqual(row["template_sha256"], hashlib.sha256(template.read_bytes()).hexdigest(), key)

    def test_a_missing_encoder_keeps_the_profile_disabled(self):
        directory = Path(tempfile.mkdtemp(dir=base.TEMP))
        have = lambda category, name: None if name in ("qwen3.5_9b_w4a8_gptq.safetensors", "flux2-vae_small.safetensors") else "x"
        with mock.patch.object(render_profiles, "directory", return_value=directory), \
             mock.patch.object(render_profiles.folder_paths, "get_full_path", have, create=True):
            rows = {row["id"]: row for row in render_profiles._profiles()}
        moss = rows[by_checkpoint(MOSS_A)]
        self.assertEqual((moss["enabled"], moss["template_valid"]), (False, True))
        self.assertEqual(set(moss["missing"]), {"qwen3.5_9b_w4a8_gptq.safetensors", "flux2-vae_small.safetensors"})
        self.assertTrue(rows[by_checkpoint(KREA)]["template_valid"])


class Build(unittest.TestCase):
    def setUp(self):
        self.directory = Path(tempfile.mkdtemp(dir=base.TEMP))
        for path in NODE.glob("*.workflow.json"):
            (self.directory/path.name).write_bytes(path.read_bytes())
        self.profiles = manifests()
        user = Path(tempfile.mkdtemp(dir=base.TEMP))
        (user/"scene_memory").mkdir()
        (user/"scene_memory"/"model_settings.json").write_text(json.dumps(SHEET))
        for patch in (mock.patch.object(render_profiles, "directory", return_value=self.directory),
                      mock.patch.object(model_settings.folder_paths, "get_user_directory", return_value=str(user))):
            patch.start()
            self.addCleanup(patch.stop)

    def build(self, checkpoint, **extra):
        key = by_checkpoint(checkpoint)
        with mock.patch.object(recipe_planner, "validate_recipe", return_value=self.profiles[key]):
            return render_profiles.build_graph(recipe(key, checkpoint, **extra))

    def samplers(self, graph):
        return {key: node for key, node in graph.items() if node["class_type"] in ("KSampler", "KSamplerAdvanced", "FaceDetailer")}

    def seeds(self, graph):
        return {key: node["inputs"].get("seed", node["inputs"].get("noise_seed")) for key, node in self.samplers(graph).items()}

    def test_krea_loads_through_unet_loader_with_the_krea2_encoder_and_the_qwen_vae(self):
        graph = self.build(KREA)
        self.assertEqual((graph["210"]["class_type"], graph["210"]["inputs"]["unet_name"]), ("UNETLoader", KREA))
        self.assertEqual({k: graph["211"]["inputs"][k] for k in ("clip_name", "type")}, {"clip_name": "qwen3vl_4b_fp8_scaled.safetensors", "type": "krea2"})
        self.assertEqual((graph["211"]["class_type"], graph["212"]["class_type"], graph["212"]["inputs"]["vae_name"]),
                         ("CLIPLoader", "VAELoader", "qwen_image_vae.safetensors"))
        self.assertEqual((graph["1012"]["inputs"]["model"], graph["1012"]["inputs"]["clip"]), (["210", 0], ["211", 0]))
        self.assertEqual(graph["1012"]["inputs"]["base_model"], "Krea 2")
        self.assertEqual(graph["633"]["class_type"], "EmptySD3LatentImage")

    def test_krea_turbo_samples_in_eight_steps_at_cfg_one(self):
        graph = self.build(KREA)
        self.assertEqual((graph["470"]["inputs"]["expression"], float(graph["471"]["inputs"]["expression"])), ("8", 1.0))
        for key, node in self.samplers(graph).items():
            self.assertEqual((node["inputs"]["sampler_name"], node["inputs"]["scheduler"]), ("euler", "simple"), key)
        self.assertEqual(graph["525"]["inputs"]["model"], ["1012", 0])
        self.assertEqual(graph["525"]["inputs"]["positive"], ["520", 0])
        self.assertEqual(graph["520"]["inputs"]["text"], ["1012", 2])

    def test_moss_loads_with_the_moss_image_encoder_and_the_flux2_vae(self):
        for name in (MOSS_A,):
            graph = self.build(name)
            self.assertEqual((graph["210"]["class_type"], graph["210"]["inputs"]["unet_name"]), ("UNETLoader", name))
            self.assertEqual({k: graph["211"]["inputs"][k] for k in ("clip_name", "type")},
                             {"clip_name": "qwen3.5_9b_w4a8_gptq.safetensors", "type": "moss_image"})
            self.assertEqual(graph["212"]["inputs"]["vae_name"], "flux2-vae_small.safetensors")
            self.assertEqual((graph["633"]["class_type"], graph["1012"]["inputs"]["base_model"]), ("EmptyFlux2LatentImage", "MOSS-Image"))

    def test_moss_samples_with_the_sft_recipe_and_the_negative_is_encoded(self):
        graph = self.build(MOSS_A)
        self.assertEqual((graph["470"]["inputs"]["expression"], float(graph["471"]["inputs"]["expression"])), ("25", 2.5))
        for key, node in self.samplers(graph).items():
            self.assertEqual((node["inputs"]["sampler_name"], node["inputs"]["scheduler"]), ("er_sde", "simple"), key)
        self.assertEqual(graph[graph["525"]["inputs"]["negative"][0]]["class_type"], "CLIPTextEncode")
        width, height = graph["633"]["inputs"]["width"], graph["633"]["inputs"]["height"]
        self.assertEqual((width % 16, height % 16), (0, 0))
        self.assertTrue(1.0 <= width * height / 1e6 <= 1.5)

    def test_krea_size_is_inside_the_turbo_range(self):
        inputs = self.build(KREA)["633"]["inputs"]
        self.assertTrue(all(1024 <= inputs[side] <= 2048 for side in ("width", "height")))

    def test_the_prompt_the_stage_switches_and_the_face_detailer_are_wired(self):
        for name in (KREA, MOSS_A):
            key = by_checkpoint(name)
            graph = self.build(name)
            self.assertEqual(graph["1011"]["inputs"], {"value": "a lighthouse"})
            stages = self.profiles[key]["bindings"]["stages"]
            self.assertEqual(set(stages), {"refine", "detail"})
            self.assertEqual([graph[stages[k]]["class_type"] for k in stages], ["ImpactSwitch", "ImpactSwitch"])
            self.assertEqual(self.build(name, stages={"refine": False, "detail": False}) [stages["refine"]]["inputs"]["select"], 2)
            self.assertEqual([n["class_type"] for n in graph.values()].count("FaceDetailer"), 1)
            self.assertEqual(graph["249"]["inputs"]["primary_output"], True)
            for node_id in self.profiles[key]["bindings"].values():
                if isinstance(node_id, str):
                    self.assertIn(node_id, graph)

    def test_a_stage_the_profile_does_not_have_can_only_be_switched_off(self):
        """The quick tier sends every stage; switching off one that does not exist is already true, switching it on is not possible."""
        off, plain = self.build(KREA, stages={"background": False, "seedvr2": "off"}), self.build(KREA)
        for graph in (off, plain):
            graph["1012"]["inputs"].pop("recipe")  # the recipe text records the request, the graph must not differ
        self.assertEqual(off, plain)
        for bad in ({"background": True}, {"seedvr2": "full"}):
            with self.assertRaises(ValueError):
                self.build(KREA, stages=bad)

    def test_seeds_follow_the_request_seed(self):
        for name in (KREA, MOSS_A):
            first, second = (self.seeds(self.build(name, seed=seed)) for seed in (7, 8))
            self.assertEqual((first["525"], second["525"]), (7, 8))
            self.assertGreaterEqual(len(first), 3)  # stage 1, refine, detailer
            for key in first:
                self.assertNotEqual(first[key], second[key], key)
            self.assertEqual(len(set(first.values())), len(first))
            self.assertEqual(self.build(name, seed=7), self.build(name, seed=7))


class Guides(unittest.TestCase):
    def test_each_family_has_its_own_guide(self):
        guides = {family: family_guides.guide_for(family) for family in ("anima", "moss", "krea")}
        self.assertEqual(len(set(guides.values())), 3)
        self.assertIn("tags", guides["anima"].lower())
        self.assertIn("prose", guides["krea"].lower())
        self.assertIn("natural", guides["moss"].lower())
        self.assertNotIn("danbooru", guides["krea"].lower().replace("not danbooru", "").replace("no danbooru", ""))

    def test_profile_names_and_case_resolve_to_the_same_guide(self):
        self.assertEqual(family_guides.guide_for("Krea 2"), family_guides.guide_for("krea"))
        self.assertEqual(family_guides.guide_for("MOSS-Image"), family_guides.guide_for("moss"))
        self.assertEqual(family_guides.guide_for("Anima"), family_guides.guide_for("anima"))

    def test_the_writer_target_guides_use_the_family_guides(self):
        import test_anima_prompting as prompting
        guides = prompting.node_module().TARGET_GUIDES
        for name in ("Krea 2", "MOSS-Image"):
            self.assertEqual(guides[name], family_guides.guide_for(name))
        self.assertTrue(guides["Anima"].startswith("Write lowercase Danbooru-style tags"))  # unchanged: guide_for("Anima") is a shorter text

    def brief(self, profile, **options):
        import test_anima_prompting as prompting
        node = prompting.node_module()
        node.library = mock.Mock()
        node.library.return_value.approved.return_value = []
        with mock.patch.object(recipe_planner, "writer_hints", return_value=""):
            return node.WriterBrief().build("a lighthouse", profile, 1, 0, 0, "selected profile", settings_override=dict(prompting.SETTINGS),
                                            context_override={"examples": [], "guidance": []}, **options)[0]

    def test_the_pose_rule_asks_prose_families_for_sentences_and_anima_for_tags(self):
        for options in ({"prompt_only": True, "faithful": True}, {"prompt_only": True}, {}):
            anima = self.brief("Anima", **options)
            self.assertIn("Write each one as tags, and add one short sentence for spatial relations", anima)
            for profile in ("Krea 2", "MOSS-Image"):
                brief = self.brief(profile, **options)
                self.assertNotIn("as tags", brief, profile)
                self.assertIn("Keep every pose, body position, camera angle, framing and composition detail the request states.", brief)
                self.assertIn("Write each one as plain descriptive words in a sentence", brief)
                self.assertIn("Go over the word limit rather than drop one.", brief)

    def test_only_anima_gets_the_tag_pose_rule(self):
        import test_anima_prompting as prompting
        node = prompting.node_module()
        for profile in ("General still", "Wan 2.2", "Other video", "Krea 2", "MOSS-Image"):
            self.assertEqual(node.pose_rule(profile), node.PROSE_POSE_RULE, profile)
        self.assertEqual(node.pose_rule("Anima"), node.POSE_RULE)

    def test_an_unknown_family_is_refused(self):
        for bad in ("flux", "", None, 3):
            with self.assertRaises(ValueError):
                family_guides.guide_for(bad)


if __name__ == "__main__":
    unittest.main()

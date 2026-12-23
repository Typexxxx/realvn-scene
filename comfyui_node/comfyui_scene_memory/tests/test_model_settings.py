"""Owner's model settings sheet: parsing, fallback, graph settings, cards, LoRA boost. No ComfyUI, GPU or renders.

    python_embeded\\python.exe -B ComfyUI\\custom_nodes\\comfyui_scene_memory\\tests\\test_model_settings.py
"""
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base

from smcards import model_settings, recipe_planner, routing, writer_profiles

SHEET = {
    "diffusion_models": {
        "anima-base-v1.0.safetensors": {"sampler": ["dpmpp_2m", "euler_ancestral"], "scheduler": "simple",
                                        "cfg": "4-5", "steps": "30-40", "best_for": "the most versatile"},
        "waiANIMA_v10Base10.safetensors": {"sampler": "euler_a", "scheduler": "normal", "cfg": 5, "steps": 30,
                                           "best_for": "unknown"},
    },
    "user_recommended": {
        "LVWesternMixWC.safetensors": {"sampler": "euler_ancestral", "scheduler": "simple", "cfg": "4-4.5",
                                       "steps": "30-35", "best_for": "Western characters like Lantern-Woman",
                                       "good_loras": ["Masterpiece (civitai.red/models/1) -> likely lora_good.safetensors",
                                                      "Niji Sweet Spot (civitai.red/models/2) -> file not confirmed"]},
        "Fn-Moment-Anima-29B-V5.safetensors": {"sampler": "euler_ancestral", "cfg": 4, "steps": "40-45",
                                               "width": 1280, "height": 1856, "best_for": "godly realism"},
        "anima turbo v1.2": {"cfg": 1, "steps": 8, "sampler": "euler", "scheduler": "normal"},
        "anima-aesthetic-v1.1": {"settings_options": [{"cfg": 3.5, "steps": 29, "sampler": "er_sde", "scheduler": "simple"},
                                                      {"cfg": 5.5, "steps": 25, "sampler": "dpmpp_2m"}]},
    },
    "loras": {"lora_good.safetensors": {"strength": "0.7-1.4"}, "lora_plain.safetensors": {"strength": "unknown"}},
}


def write_sheet(directory, sheet=SHEET):
    folder = Path(directory)/"scene_memory"
    folder.mkdir(parents=True, exist_ok=True)
    (folder/"model_settings.json").write_text(json.dumps(sheet), encoding="utf-8")


class Parsing(unittest.TestCase):
    def test_range_resolves_to_midpoint(self):
        self.assertEqual(model_settings.number("4-4.5"), 4.25)
        self.assertEqual(model_settings.number("4-5"), 4.5)
        self.assertEqual(model_settings.number(5), 5)
        self.assertIsNone(model_settings.number("unknown"))

    def test_steps_midpoint_is_an_int(self):
        self.assertEqual(model_settings.number("30-35", integer=True), 32)
        self.assertEqual(model_settings.number("40-45", integer=True), 42)
        self.assertIs(type(model_settings.number("30-40", integer=True)), int)

    def test_sampler_list_uses_first_entry_and_names_are_normalized(self):
        self.assertEqual(model_settings.sampler(["euler_a", "euler"]), "euler_ancestral")
        self.assertEqual(model_settings.sampler("euler_a"), "euler_ancestral")
        self.assertEqual(model_settings.sampler("dpmpp_2m"), "dpmpp_2m")
        self.assertIsNone(model_settings.sampler([]))

    def test_parse_strength_explicit_values(self):
        for value, expected in ((1.0, 1.0), ("1", 1.0), ("0.8", 0.8), ("0.8-1", 0.8),
                                (" 0.825 - 1 ", 0.825), ("1-0.8", 0.8), ("8e-1", 0.8), (1.5, 1.5)):
            with self.subTest(value=value):
                self.assertEqual(model_settings.parse_strength(value, "style"), (expected, False))

    def test_parse_strength_defaults_by_role(self):
        defaults = (("character", 0.8), ("pose", 0.7), ("detail", 0.6), ("style", 0.6),
                    ("composition", 0.6), ("unknown", 0.5), (None, 0.5))
        for role, expected in defaults:
            with self.subTest(role=role):
                self.assertEqual(model_settings.parse_strength("unknown", role), (expected, True))
        for value in ("", "varies", "0.8-unknown", None):
            with self.subTest(value=value):
                self.assertEqual(model_settings.parse_strength(value, "pose"), (0.7, True))

    def test_parse_strength_rejects_out_of_range_values(self):
        for value in ("3", 0, "-0.8", "-0.8-1", "1.6-2", float("nan"), "inf"):
            with self.subTest(value=value):
                self.assertEqual(model_settings.parse_strength(value, "style"), (None, False))


class Sheet(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(dir=base.TEMP)
        write_sheet(self.dir)
        self.sheet = model_settings.load(self.dir)

    def test_entry_resolves_settings(self):
        entry = self.sheet.model("anima-base-v1.0.safetensors")
        self.assertEqual((entry["sampler"], entry["scheduler"], entry["cfg"], entry["steps"]),
                         ("dpmpp_2m", "simple", 4.5, 35))

    def test_user_recommended_overlays_and_keys_ignore_extension_and_spaces(self):
        self.assertEqual(self.sheet.model("anima-turbo-v1.2.safetensors")["steps"], 8)
        self.assertEqual(self.sheet.model("Fn-Moment-Anima-29B-V5.safetensors")["height"], 1856)

    def test_settings_options_use_the_first(self):
        self.assertEqual(self.sheet.model("anima-aesthetic-v1.1.safetensors")["sampler"], "er_sde")

    def test_unknown_best_for_is_dropped(self):
        self.assertNotIn("best_for", self.sheet.model("waiANIMA_v10Base10.safetensors"))

    def test_unknown_model_has_no_entry(self):
        self.assertIsNone(self.sheet.model("nothing.safetensors"))

    def test_sheet_keeps_string_strength_loras(self):
        sheet = model_settings.Sheet({"loras": {"x.safetensors": {"strength": "0.8-1", "role": "style"}}})
        self.assertEqual(sheet.lora_strength("x.safetensors"), 0.8)
        self.assertFalse(sheet.lora_default("x.safetensors"))

    def test_sheet_distinguishes_default_and_invalid_strengths(self):
        sheet = model_settings.Sheet({"loras": {
            "sub/Default.safetensors": {"strength": "unknown", "role": "pose"},
            "implicit.safetensors": {},
            "invalid.safetensors": {"strength": "3", "role": "pose"},
        }})
        self.assertEqual(sheet.lora_strength("other/DEFAULT.safetensors"), 0.7)
        self.assertTrue(sheet.lora_default("other/DEFAULT.safetensors"))
        self.assertEqual(sheet.lora_strength("implicit.safetensors"), 0.5)
        self.assertTrue(sheet.lora_default("implicit.safetensors"))
        self.assertIsNone(sheet.lora_strength("invalid.safetensors"))
        self.assertFalse(sheet.lora_default("invalid.safetensors"))
        self.assertIsNone(sheet.lora_strength("missing.safetensors"))
        self.assertFalse(sheet.lora_default("missing.safetensors"))


class Fallback(unittest.TestCase):
    def test_a_corrupt_sheet_logs_a_warning_and_a_missing_one_does_not(self):
        folder = Path(tempfile.mkdtemp(dir=base.TEMP))
        (folder/"scene_memory").mkdir()
        (folder/"scene_memory"/"model_settings.json").write_text("{nope")
        with self.assertLogs(model_settings.log, level="WARNING") as logged:
            self.assertIsNone(model_settings.load(folder).model("x"))
        self.assertIn("model_settings.json", logged.output[0])
        with self.assertNoLogs(model_settings.log, level="WARNING"):
            model_settings.load(tempfile.mkdtemp(dir=base.TEMP))

    def test_missing_file_gives_an_empty_sheet(self):
        sheet = model_settings.load(tempfile.mkdtemp(dir=base.TEMP))
        self.assertIsNone(sheet.model("anima-base-v1.0.safetensors"))
        self.assertEqual(sheet.good_loras("anything", ["a.safetensors"]), set())

    def test_broken_file_gives_an_empty_sheet(self):
        folder = Path(tempfile.mkdtemp(dir=base.TEMP))
        (folder/"scene_memory").mkdir()
        (folder/"scene_memory"/"model_settings.json").write_text("{nope")
        self.assertIsNone(model_settings.load(folder).model("x"))

    def test_default_profile_keeps_hard_coded_settings_without_an_entry(self):
        with mock.patch.object(model_settings, "load", return_value=model_settings.Sheet({})):
            config = writer_profiles.WriterProfiles.default_profile(*asset_and_inventory("unlisted.safetensors"))
        self.assertEqual(config["settings"], {"sampler": "euler", "scheduler": "simple", "steps": 20,
                                              "cfg": 4, "width": 832, "height": 1216})


def asset_and_inventory(name):
    asset = {"id": 7, "name": name, "category": "diffusion_models", "family": "Anima", "installed": True}
    inventory = [asset,
                 {"category": "text_encoders", "name": "te.safetensors", "installed": True, "component": "anima"},
                 {"category": "vae", "name": "vae.safetensors", "installed": True, "component": "wan16"}]
    return asset, inventory


class GraphSettings(unittest.TestCase):
    def test_sheet_settings_reach_the_compiled_graph(self):
        directory = tempfile.mkdtemp(dir=base.TEMP)
        write_sheet(directory)
        with mock.patch.object(writer_profiles.folder_paths, "get_user_directory", return_value=directory):
            config = writer_profiles.WriterProfiles.default_profile(*asset_and_inventory("Fn-Moment-Anima-29B-V5.safetensors"))
        self.assertEqual(config["settings"], {"sampler": "euler_ancestral", "scheduler": "simple", "steps": 42,
                                              "cfg": 4, "width": 1280, "height": 1856})
        recipe = {"components": {"diffusion_models": "m.safetensors", "text_encoders": "te.safetensors", "vae": "vae.safetensors"},
                  "settings": config["settings"], "checkpoint": "m.safetensors", "family": "Anima",
                  "positive": "p", "negative": "n", "seed": 3}
        graph = writer_profiles.compile_graph(recipe)
        self.assertEqual({k: graph["8"]["inputs"][k] for k in ("steps", "cfg", "sampler_name", "scheduler")},
                         {"steps": 42, "cfg": 4, "sampler_name": "euler_ancestral", "scheduler": "simple"})
        self.assertEqual((graph["11"]["inputs"]["width"], graph["11"]["inputs"]["height"]), (1280, 1856))

    def test_missing_fields_fall_back_per_field(self):
        directory = tempfile.mkdtemp(dir=base.TEMP)
        write_sheet(directory)
        with mock.patch.object(writer_profiles.folder_paths, "get_user_directory", return_value=directory):
            config = writer_profiles.WriterProfiles.default_profile(*asset_and_inventory("anima-turbo-v1.2.safetensors"))
        self.assertEqual((config["settings"]["steps"], config["settings"]["width"]), (8, 832))


class Cards(unittest.TestCase):
    def test_best_for_reaches_the_cards(self):
        directory = tempfile.mkdtemp(dir=base.TEMP)
        write_sheet(directory)
        sheet = model_settings.load(directory)
        card = sheet.card_fields("LVWesternMixWC.safetensors")
        self.assertEqual(card, {"best_for": "Western characters like Lantern-Woman"})
        self.assertEqual(sheet.card_fields("waiANIMA_v10Base10.safetensors"), {})

    def test_best_for_words_add_scene_terms(self):
        directory = tempfile.mkdtemp(dir=base.TEMP)
        write_sheet(directory)
        sheet = model_settings.load(directory)
        self.assertIn("western", sheet.best_for_terms("LVWesternMixWC.safetensors"))
        self.assertNotIn("like", sheet.best_for_terms("LVWesternMixWC.safetensors"))

    def test_choose_profile_counts_best_for_terms(self):
        directory = tempfile.mkdtemp(dir=base.TEMP)
        write_sheet(directory)
        rows = [{"id": "a", "enabled": True, "modality": "image", "family": "Anima", "checkpoint": "anima-base-v1.0.safetensors", "scene_terms": []},
                {"id": "b", "enabled": True, "modality": "image", "family": "Anima", "checkpoint": "LVWesternMixWC.safetensors", "scene_terms": []}]
        with mock.patch.object(recipe_planner, "profiles", return_value=rows), \
             mock.patch.object(model_settings.folder_paths, "get_user_directory", return_value=directory):
            for seed in range(1, 6):
                profile, reason = recipe_planner.choose_profile("lantern-woman, a western hero on a roof", seed=seed)
                self.assertEqual(profile["id"], "b")
        self.assertIn("scene terms", reason)


class LoraBoost(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(dir=base.TEMP))
        (self.root/"checkpoint.safetensors").write_bytes((2).to_bytes(8, "little") + b"{}")
        for name, extra in (("lora_good", {}), ("lora_plain", {"description": "dusk"})):
            (self.root/f"{name}.safetensors").write_bytes((2).to_bytes(8, "little") + b"{}")
            (self.root/f"{name}.metadata.json").write_text(json.dumps(
                {"base_model": "Anima", "model_name": "lighthouse", "civitai": {"trainedWords": [name.split("_")[1] + "tag"], **extra}}))
        for name, value in (("get_full_path", lambda category, name: str(self.root/name)),
                            ("get_filename_list", lambda category: [p.name for p in self.root.glob("lora_*.safetensors")])):
            patch = mock.patch.object(routing.folder_paths, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.user = tempfile.mkdtemp(dir=base.TEMP)
        patch = mock.patch.object(routing.folder_paths, "get_user_directory", return_value=self.user)
        patch.start()
        self.addCleanup(patch.stop)
        digest = routing.file_hash(self.root/"checkpoint.safetensors", None)
        self.profile = {"id": "writer-x", "checkpoint_id": 1, "enabled": True, "modality": "image", "family": "Anima",
                        "stage": "", "checkpoint": "LVWesternMixWC.safetensors", "components": {"checkpoints": "checkpoint.safetensors"},
                        "component_hashes": {"checkpoints": digest}, "template_sha256": "t", "negative": "", "settings": {}}

    def plan(self):
        with mock.patch.object(writer_profiles.WriterProfiles, "get", return_value=self.profile), \
             mock.patch.object(writer_profiles.WriterProfiles, "__init__", return_value=None):
            return recipe_planner.plan_recipe("a lighthouse at dusk", writer_profile="writer-x", max_loras=1)

    def test_without_a_sheet_the_closer_match_wins(self):
        self.assertEqual([row["file"] for row in self.plan()["stack"]], ["lora_plain.safetensors"])

    def test_recommended_lora_wins_and_uses_sheet_strength(self):
        write_sheet(self.user)
        stack = self.plan()["stack"]
        self.assertEqual([row["file"] for row in stack], ["lora_good.safetensors"])
        self.assertEqual((stack[0]["model_strength"], stack[0]["clip_strength"]), (0.7, 0.7))

    def test_a_corrupt_sheet_shows_its_parse_error_in_the_recipe(self):
        Path(self.user, "scene_memory").mkdir(parents=True, exist_ok=True)
        Path(self.user, "scene_memory", "model_settings.json").write_text("{nope")
        excluded = self.plan()["excluded"]
        self.assertTrue(any(row.get("file") == "model_settings.json" and "Expecting" in row["reason"] for row in excluded), excluded)

    def test_good_lora_names_map_to_installed_files(self):
        write_sheet(self.user)
        sheet = model_settings.load(self.user)
        self.assertEqual(sheet.good_loras("LVWesternMixWC.safetensors", ["sub/lora_good.safetensors", "other.safetensors"]),
                         {"sub/lora_good.safetensors"})


class ModelBPolicy(unittest.TestCase):
    def sheet(self, block):
        data = {**SHEET, **({"model_b_policy": block} if block is not None else {})}
        return model_settings.Sheet(data)

    def test_model_b_policy_default_returned(self):
        policy = self.sheet({"default": {"mode": "writer", "start_fraction": 0.63}}).model_b_policy("anima-base-v1.0.safetensors")
        self.assertEqual(policy, {"mode": "writer", "model": None, "start_fraction": 0.63})

    def test_model_b_policy_per_checkpoint_overrides_default(self):
        sheet = self.sheet({"default": {"mode": "writer", "start_fraction": 0.63},
                            "per_checkpoint": {"LVWesternMixWC.safetensors": {"mode": "fixed", "model": "anima-base-v1.0.safetensors",
                                                                              "start_fraction": 0.5}}})
        self.assertEqual(sheet.model_b_policy("lvwesternmixwc"),
                         {"mode": "fixed", "model": "anima-base-v1.0.safetensors", "start_fraction": 0.5})
        self.assertEqual(sheet.model_b_policy("anima-base-v1.0.safetensors")["mode"], "writer")

    def test_model_b_policy_unknown_model_gives_none(self):
        policy = self.sheet({"default": {"mode": "writer", "start_fraction": 0.63}}).model_b_policy("nothing.safetensors")
        self.assertEqual(policy["mode"], "none")
        self.assertIsNone(policy["model"])

    def test_model_b_policy_missing_block_gives_none(self):
        for block in (None, {}, {"default": "writer"}, {"default": {"mode": "random"}}):
            self.assertEqual(self.sheet(block).model_b_policy("anima-base-v1.0.safetensors")["mode"], "none", msg=str(block))


class LoraRoles(unittest.TestCase):
    def test_lora_role_and_family_lookup_ignores_folder_and_case(self):
        sheet = model_settings.Sheet({"loras": {"sub/Real.safetensors": {"strength": 0.8, "role": "style", "style_family": "realism"},
                                                "odd.safetensors": {"strength": 0.8, "role": "banana"}}})
        self.assertEqual((sheet.lora_role("x/real.safetensors"), sheet.lora_style_family("REAL.safetensors")), ("style", "realism"))
        self.assertEqual(sheet.lora_role("odd.safetensors"), "unknown")  # not a known role
        self.assertEqual((sheet.lora_role("missing.safetensors"), sheet.lora_style_family("missing.safetensors")), ("unknown", ""))


if __name__ == "__main__":
    unittest.main()

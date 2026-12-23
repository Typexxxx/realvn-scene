"""Planning on an anima-full profile keeps the full-workflow controls in the recipe, validated.

    python_embeded/python.exe -B ComfyUI/custom_nodes/comfyui_scene_memory/tests/test_chat_full_plan.py
"""
import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base  # noqa: F401  (sets up the stubs)
import test_chat_render as chat
import test_model_settings as sheets

from smcards import chat_render, recipe_planner, render_profiles

SECOND = {"model": "b.safetensors", "loras": [["x.safetensors", 0.5]], "start_fraction": 0.5}


class PlanOnFullProfile(sheets.LoraBoost):
    def setUp(self):
        super().setUp()
        self.full = {**self.profile, "id": "anima-full-x", "bindings": {"stages": {}}, "workflow_profile": "anima-full", "family_key": "anima"}
        del self.full["settings"], self.full["checkpoint_id"]
        for module in (recipe_planner, render_profiles):
            patch = mock.patch.object(module, "profiles", return_value=[self.full])
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.object(recipe_planner, "with_component_hashes", side_effect=lambda row: row)
        patch.start()
        self.addCleanup(patch.stop)

    def plan(self, **options):
        return recipe_planner.plan_recipe("a lighthouse at dusk", locked="anima-full-x", max_loras=1, **options)

    def test_second_model_settings_and_stages_are_kept_in_the_recipe(self):
        recipe = self.plan(render_options={"second_model": SECOND, "render_settings": {"steps": 9}, "stages": {"seedvr2": "off"}})
        self.assertEqual((recipe["second_model"], recipe["render_settings"], recipe["stages"]),
                         (SECOND, {"steps": 9}, {"seedvr2": "off"}))
        self.assertEqual(recipe["profile_id"], "anima-full-x")
        self.assertTrue(recipe["stack"])  # planned LoRAs stay in the recipe; the template's router applies them on stage 1

    def test_no_options_leave_the_recipe_as_before(self):
        recipe = self.plan()
        for key in ("second_model", "render_settings", "stages"):
            self.assertNotIn(key, recipe)

    def test_bad_options_are_refused(self):
        for bad in ({"second_model": {"model": 3}}, {"stages": {"warp": True}}, {"render_settings": {"steps": "x"}}):
            with self.assertRaises(ValueError, msg=str(bad)):
                self.plan(render_options=bad)

    def use_profiles(self, *extra):
        for module in (recipe_planner, render_profiles):
            patch = mock.patch.object(module, "profiles", return_value=[self.full, *extra])
            patch.start()
            self.addCleanup(patch.stop)

    def other(self, name, family_key="anima", enabled=True):
        return {**self.full, "id": "p-" + name, "checkpoint": name + ".safetensors", "family_key": family_key, "enabled": enabled}

    B_SHEET = {"diffusion_models": {"LVWesternMixWC.safetensors": {"best_for": "western"},
                                    **{f"{n}.safetensors": {"best_for": "lighthouse scenes"} for n in ("b-model", "d-model", "off-model")}},
               "model_b_policy": {"default": {"mode": "writer"}}, "loras": {}}

    def b_for(self, *profiles, **options):
        self.use_profiles(*profiles)
        sheets.write_sheet(self.user, self.B_SHEET)
        listing = recipe_planner.folder_paths.get_filename_list
        patch = mock.patch.object(recipe_planner.folder_paths, "get_filename_list",
                                  lambda category: [f"{n}.safetensors" for n in ("b-model", "d-model", "off-model")] if category == "diffusion_models" else listing(category))
        patch.start()
        self.addCleanup(patch.stop)
        recipe = recipe_planner.plan_recipe("a lighthouse at dusk", locked="anima-full-x", max_loras=5,
                                            render_options={"stage_loras": True, **options})
        return recipe.get("second_model", {}).get("model"), recipe

    def test_model_b_same_family_only(self):
        chosen, _ = self.b_for(self.other("d-model", "moss"), self.other("b-model", "anima"))
        self.assertEqual(chosen, "b-model.safetensors")
        self.assertIsNone(self.b_for(self.other("d-model", "moss"))[0])

    def test_model_b_never_disabled_profile(self):
        self.assertIsNone(self.b_for(self.other("off-model", "anima", enabled=False))[0])
        self.assertEqual(self.b_for(self.other("off-model", "anima", enabled=False), self.other("b-model"))[0], "b-model.safetensors")

    def test_model_b_candidates_are_empty_for_families_without_a_shift_node(self):
        self.use_profiles(self.other("b-model", "krea"))
        krea = {**self.full, "family_key": "krea", "family": "Krea 2"}
        self.assertEqual(recipe_planner.model_b_candidates(krea), set())
        self.assertEqual(recipe_planner.model_b_candidates({**self.full, "family_key": "anima"}), set())

    def test_stage_plan_matches_what_was_applied_with_a_caller_second_model(self):
        _, recipe = self.b_for(self.other("b-model"), second_model=SECOND)
        self.assertEqual(recipe["second_model"], SECOND)
        self.assertEqual(recipe["stage_plan"]["stage2"], [])
        self.assertEqual(recipe["stage_plan"]["model_b"], SECOND["model"])

    def test_stage_plan_matches_what_was_applied_with_caller_adapters(self):
        self.use_profiles()
        sheets.write_sheet(self.user, {"diffusion_models": {"LVWesternMixWC.safetensors": {"best_for": "x"}},
                                       "loras": {"lora_good.safetensors": {"strength": 0.9, "role": "pose", "triggers": ["lighthouse"], "style_family": "a", "description": "lighthouse"}}})
        recipe = recipe_planner.plan_recipe("a lighthouse at dusk", locked="anima-full-x", max_loras=5,
                                            adapter_selection=[{"file": "lora_plain.safetensors"}], render_options={"stage_loras": True})
        self.assertEqual([row["file"] for row in recipe["stack"]], ["lora_plain.safetensors"])
        self.assertEqual(recipe["stage_plan"]["stage1"], [])
        self.assertIn({"name": "lora_good.safetensors", "reason": "adapters given"}, recipe["stage_plan"]["excluded"])

    def test_caller_adapter_strength_replaces_the_files_own_when_it_is_valid(self):
        self.use_profiles()

        def strength(**choice):
            recipe = recipe_planner.plan_recipe("a lighthouse at dusk", locked="anima-full-x", max_loras=5,
                                                adapter_selection=[{"file": "lora_plain.safetensors", **choice}])
            return recipe["stack"][0]["model_strength"], recipe["stack"][0]["clip_strength"]
        own = strength()
        self.assertEqual(strength(strength=0.45), (0.45, 0.45))
        for bad in (True, "0.5", 0, -1, 9):
            self.assertEqual(strength(strength=bad), own, bad)

    def test_model_b_false_means_no_second_model_and_no_stage_2(self):
        chosen, recipe = self.b_for(self.other("b-model"), model_b=False)
        self.assertIsNone(chosen)
        self.assertEqual(recipe["stage_plan"]["stage2"], [])

    def test_stage_plan_puts_stage1_on_model_a_and_stage2_on_model_b(self):
        self.use_profiles({**self.full, "id": "p-b", "checkpoint": "b-model.safetensors"})
        (self.root/"lora_style.safetensors").write_bytes((2).to_bytes(8, "little") + b"{}")
        sheets.write_sheet(self.user, {
            "diffusion_models": {"LVWesternMixWC.safetensors": {"best_for": "western"},
                                 "b-model.safetensors": {"best_for": "lighthouse scenes"}},
            "model_b_policy": {"default": {"mode": "writer", "start_fraction": 0.63}},
            "loras": {"lora_good.safetensors": {"strength": 0.9, "role": "pose", "triggers": ["lighthouse"], "style_family": "pose-a", "description": "lighthouse"},
                      "lora_style.safetensors": {"strength": 0.7, "role": "style", "style_family": "dusk", "description": "dusk glow"}}})
        listing = recipe_planner.folder_paths.get_filename_list
        patch = mock.patch.object(recipe_planner.folder_paths, "get_filename_list",
                                  lambda category: ["sub/b-model.safetensors"] if category == "diffusion_models" else listing(category))
        patch.start()
        self.addCleanup(patch.stop)
        recipe = recipe_planner.plan_recipe("a lighthouse at dusk, soft glow", locked="anima-full-x", max_loras=5,
                                            render_options={"stage_loras": True})
        self.assertEqual([(row["file"], row["model_strength"], row["clip_strength"]) for row in recipe["stack"]],
                         [("lora_good.safetensors", 0.9, 0.9)])
        self.assertEqual(recipe["second_model"], {"model": "sub/b-model.safetensors", "loras": [["lora_style.safetensors", 0.7]],
                                                  "start_fraction": 0.63})
        self.assertEqual(recipe["stage_plan"]["stage2"], [{"name": "lora_style.safetensors", "strength": 0.7, "role": "style"}])

    def test_incompatible_lora_excluded_not_fatal(self):
        (self.root/"lora_bad.safetensors").write_bytes((2).to_bytes(8, "little") + b"{}")
        (self.root/"lora_bad.metadata.json").write_text(json.dumps({"base_model": "SDXL 1.0", "model_name": "x", "civitai": {"trainedWords": ["badtag"]}}))
        sheets.write_sheet(self.user, {
            "diffusion_models": {"LVWesternMixWC.safetensors": {"best_for": "western"}},
            "loras": {"lora_bad.safetensors": {"strength": 0.5, "role": "pose", "triggers": ["lighthouse"], "style_family": "a", "description": "lighthouse"},
                      "lora_good.safetensors": {"strength": 0.9, "role": "pose", "triggers": ["lighthouse"], "style_family": "b", "description": "lighthouse"}}})
        recipe = recipe_planner.plan_recipe("a lighthouse at dusk", locked="anima-full-x", max_loras=5,
                                            render_options={"stage_loras": True})
        self.assertEqual([row["file"] for row in recipe["stack"]], ["lora_good.safetensors"])
        self.assertEqual([row["name"] for row in recipe["stage_plan"]["stage1"]], ["lora_good.safetensors"])
        self.assertIn({"name": "lora_bad.safetensors", "reason": "incompatible"}, recipe["stage_plan"]["excluded"])

    def test_an_explicit_second_model_wins_over_the_plan(self):
        sheets.write_sheet(self.user, {"diffusion_models": {"LVWesternMixWC.safetensors": {"best_for": "x"}, "b-model.safetensors": {"best_for": "lighthouse"}},
                                       "model_b_policy": {"default": {"mode": "writer"}}, "loras": {}})
        recipe = recipe_planner.plan_recipe("a lighthouse at dusk", locked="anima-full-x", max_loras=5,
                                            render_options={"stage_loras": True, "second_model": SECOND})
        self.assertEqual(recipe["second_model"], SECOND)

    def test_stage_loras_must_be_a_bool(self):
        with self.assertRaises(ValueError):
            self.plan(render_options={"stage_loras": "yes"})


class ChatMakeUsesStagePlan(chat.MakeImage):
    PLAN = {"model_b": "b.safetensors", "excluded": [],
            "stage1": [{"name": "pose.safetensors", "strength": 0.9, "role": "pose"}],
            "stage2": [{"name": "style.safetensors", "strength": 0.7, "role": "style"}]}

    def test_chat_make_uses_stage_plan(self):
        writer = chat.Writer()
        original = writer.__call__

        async def call(path, payload):
            reply = await original(path, payload)
            return {**reply, "stage_plan": self.PLAN, "second_model": {"model": "b.safetensors", "loras": [["style.safetensors", 0.7]], "start_fraction": 0.63}}                 if path == "plan-recipe" else reply
        with mock.patch.object(chat_render, "full_profile_for", return_value=chat.FULL):
            result = asyncio.run(chat_render.make_image(call, self.folder, {"idea": "a woman on a boat"}))
        self.assertIs(writer.calls[1][1]["stage_loras"], True)
        self.assertEqual(result["stage_loras"], {"stage1": ["pose.safetensors"], "stage2": ["style.safetensors"]})
        self.assertEqual(result["second_model"], "b.safetensors")
        self.assertEqual(result["stage_plan"], self.PLAN)  # strengths and roles, for manifests
        self.assertEqual(result["second_model_detail"]["start_fraction"], 0.63)
        for name in ("pose.safetensors", "style.safetensors", "b.safetensors"):
            self.assertIn(name, result["checkpoint"])

    def test_a_caller_can_switch_the_plan_off(self):
        writer = chat.Writer()
        with mock.patch.object(chat_render, "full_profile_for", return_value=chat.FULL):
            asyncio.run(chat_render.make_image(writer, self.folder, {"idea": "x", "render_selection": {"writer_auto": True, "stage_loras": False}}))
        self.assertNotIn("stage_loras", writer.calls[1][1])


if __name__ == "__main__":
    unittest.main()

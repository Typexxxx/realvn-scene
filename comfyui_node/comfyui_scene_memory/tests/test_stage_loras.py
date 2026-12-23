"""The writer's per-stage LoRA plan and model B pick: deterministic, sheet strengths only, budgeted. No renders.

    python_embeded\\python.exe -B ComfyUI\\custom_nodes\\comfyui_scene_memory\\tests\\test_stage_loras.py
"""
import json
import random
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base  # noqa: F401  (sets up the stubs)
import test_model_settings as sheets

from smcards import model_settings, recipe_planner
from smcards.style_hints import style_terms

CHECKPOINT = "anima-base-v1.0.safetensors"
SCENE = "an adult woman in wool coat on a velvet couch, posetag"


def lora(role, family, strength=0.6, liked=False, description="", **extra):
    entry = {"strength": strength, "role": role, "style_family": family, "description": description, "triggers": []}
    if liked:
        entry["liked"] = True
    return {**entry, **extra}


def sheet(loras, policy=None, models=None):
    data = {"diffusion_models": {CHECKPOINT: {"best_for": "the most versatile"}, **(models or {})}, "loras": loras}
    if policy is not None:
        data["model_b_policy"] = policy
    return model_settings.Sheet(data)


def plan(loras, scene=SCENE, policy=None, models=None, **kwargs):
    found = sheet(loras, policy, models)
    return recipe_planner.plan_stage_loras(scene, found, CHECKPOINT, set(loras), **kwargs)


MIXED = {
    "char_a.safetensors": lora("character", "char-a", liked=True),
    "pose_a.safetensors": lora("pose", "pose-a", liked=True, triggers=["posetag"]),
    "comp_a.safetensors": lora("composition", "pov", liked=True),
    "style_a.safetensors": lora("style", "realism", liked=True),
    "style_b.safetensors": lora("style", "quality", liked=True),
    "detail_a.safetensors": lora("detail", "eyes", liked=True),
}


def names(stage):
    return [row["name"] for row in stage]


class PoseNeedsItsPhrase(sheets.LoraBoost):
    """A pose LoRA is picked only when its trigger phrase or title is in the scene, not on loose words."""

    def pick(self, scene):
        sheets.write_sheet(self.user, {**sheets.SHEET, "loras": {
            "lora_plain.safetensors": lora("pose", "pose-plain", liked=True)}})
        with mock.patch.object(sheets.writer_profiles.WriterProfiles, "get", return_value=self.profile), \
             mock.patch.object(sheets.writer_profiles.WriterProfiles, "__init__", return_value=None):
            return recipe_planner.plan_recipe(scene, writer_profile="writer-x", max_loras=1)

    def test_simple_path_ignores_loose_words(self):
        recipe = self.pick("a plain field at noon")
        self.assertEqual(recipe["stack"], [])

    def test_simple_path_picks_on_trigger_phrase(self):
        self.assertEqual([row["file"] for row in self.pick("a plain field with plaintag")["stack"]],
                         ["lora_plain.safetensors"])

    def test_stage_plan_ignores_loose_words_even_when_liked(self):
        loras = {"extpose_x.safetensors": lora("pose", "p", description="dynamic body twist viewer", triggers=["extpose"])}
        self.assertEqual(names(plan(loras, scene="the viewer sees a dynamic twist")["stage1"]), [])

    def test_stage_plan_picks_on_trigger_phrase(self):
        loras = {"extpose_x.safetensors": lora("pose", "p", description="dynamic body twist viewer", triggers=["extpose"])}
        self.assertEqual(names(plan(loras, scene="a woman, extpose, in a street")["stage1"]), ["extpose_x.safetensors"])


class ToSecondModel(unittest.TestCase):
    def test_to_second_model_shape(self):
        stage2 = [{"name": f"l{i}.safetensors", "strength": 0.5, "role": "style"} for i in range(4)]
        out = recipe_planner.to_second_model(stage2, "b.safetensors", 0.63)
        self.assertEqual(set(out), {"model", "loras", "start_fraction"})
        self.assertEqual((out["model"], out["start_fraction"]), ("b.safetensors", 0.63))
        self.assertEqual(out["loras"], [[f"l{i}.safetensors", 0.5] for i in range(3)])
        self.assertEqual(recipe_planner.to_second_model([], "b.safetensors", None)["loras"], [])
        self.assertIsNone(recipe_planner.to_second_model([], "b.safetensors", None)["start_fraction"])


class Planning(unittest.TestCase):
    def test_no_random_choice(self):
        def refuse(*args, **kwargs):
            raise AssertionError("random was used")
        with mock.patch.object(random, "random", refuse), mock.patch.object(random, "choice", refuse), \
             mock.patch.object(random, "shuffle", refuse):
            first, second = plan(MIXED), plan(MIXED)
        self.assertEqual(first, second)
        self.assertTrue(first["stage1"])

    def test_stage_counts(self):
        out = plan(MIXED)
        self.assertTrue(1 <= len(out["stage1"]) <= 3)
        self.assertTrue(1 <= len(out["stage2"]) <= 3)
        only_stage1 = plan({k: v for k, v in MIXED.items() if v["role"] in ("character", "pose")})
        self.assertEqual(only_stage1["stage2"], [])
        self.assertTrue(only_stage1["stage1"])

    def test_roles_split_by_stage(self):
        out = plan(MIXED)
        self.assertLessEqual({row["role"] for row in out["stage1"]}, {"character", "pose", "composition"})
        self.assertLessEqual({row["role"] for row in out["stage2"]}, {"style", "detail"})

    def test_budget_respected(self):
        loras = {f"s{i}.safetensors": lora("style", f"fam{i}", strength=s, liked=True) for i, s in enumerate((1.0, 1.0, 0.9))}
        out = plan(loras)
        self.assertLessEqual(sum(row["strength"] for row in out["stage2"]), 2.4)
        self.assertEqual(names(out["stage2"]), ["s0.safetensors", "s1.safetensors"])
        self.assertIn({"name": "s2.safetensors", "reason": "budget"}, out["excluded"])

    def test_sheet_strength_used_and_role_default_marked(self):
        loras = {"known.safetensors": lora("pose", "a", strength=0.55, liked=True, triggers=["posetag"]),
                 "mystery.safetensors": lora("pose", "b", strength="unknown", liked=True, triggers=["posetag"])}
        out = plan(loras)
        self.assertEqual(out["stage1"], [{"name": "known.safetensors", "strength": 0.55, "role": "pose"},
                                         {"name": "mystery.safetensors", "strength": 0.7, "role": "pose", "default": True}])

    def test_unparseable_strength_is_still_excluded(self):
        loras = {"bad.safetensors": lora("pose", "a", strength="5", liked=True, triggers=["posetag"])}
        self.assertIn({"name": "bad.safetensors", "reason": "no known strength"}, plan(loras)["excluded"])

    def test_known_strength_outranks_default_on_equal_overlap(self):
        loras = {"a_default.safetensors": lora("pose", "a", strength="unknown", liked=True, triggers=["posetag"]),
                 "z_known.safetensors": lora("pose", "b", strength=0.6, liked=True, triggers=["posetag"])}
        out = plan(loras, per_stage=(2, 1))
        self.assertEqual(names(out["stage1"]), ["z_known.safetensors"])

    def test_one_lora_per_style_family(self):
        loras = {"a.safetensors": lora("style", "realism", liked=True), "b.safetensors": lora("style", "realism", liked=True),
                 "c.safetensors": lora("detail", "eyes", liked=True)}
        out = plan(loras)
        self.assertEqual(names(out["stage2"]), ["a.safetensors", "c.safetensors"])
        self.assertIn({"name": "b.safetensors", "reason": "style family"}, out["excluded"])

    def test_scene_overlap_outranks_the_liked_flag(self):
        loras = {"liked.safetensors": lora("style", "a", liked=True),
                 "match.safetensors": lora("style", "b", description="velvet couch interiors"),
                 "other.safetensors": lora("style", "c", description="forests")}
        out = plan(loras)
        self.assertEqual(names(out["stage2"]), ["match.safetensors", "liked.safetensors"])  # unrelated, unliked LoRAs are never added

    def test_liked_combo_is_candidate(self):
        loras = {"jima-000007.safetensors": lora("style", "artist-jima", 0.3, liked=True),
                 "anima-base-1-masterpiece-v51.safetensors": lora("style", "quality", 0.7, liked=True),
                 "Anima_in_real_update_v2_epoch_20.safetensors": lora("style", "realism", 0.8, liked=True),
                 "pose_x.safetensors": lora("pose", "pose-x", 0.6)}
        out = plan(loras)
        self.assertEqual({row["name"]: row["strength"] for row in out["stage2"]},
                         {"jima-000007.safetensors": 0.3, "anima-base-1-masterpiece-v51.safetensors": 0.7,
                          "Anima_in_real_update_v2_epoch_20.safetensors": 0.8})
        self.assertEqual(out["stage1"], [])

    def test_installed_subfolder_names_are_kept(self):
        found = sheet({"jima.safetensors": lora("style", "a", liked=True)})
        out = recipe_planner.plan_stage_loras(SCENE, found, CHECKPOINT, {"rand_style/jima.safetensors", "other/none.safetensors"})
        self.assertEqual(names(out["stage2"]), ["rand_style/jima.safetensors"])

    def test_style_hint_picks_matching_style_lora(self):
        loras = {
            "a-watercolor.safetensors": lora("style", "art", description="watercolor painterly soft"),
            "b-webcomic.safetensors": lora("style", "art", description="thick lines flat color webcomic"),
        }
        for rendering, name in (("painterly", "a-watercolor.safetensors"), ("flat cel", "b-webcomic.safetensors")):
            with self.subTest(rendering=rendering):
                out = plan(loras, style_hint=style_terms({"rendering": rendering}))
                self.assertEqual(names(out["stage2"]), [name])

    def test_labelled_lora_beats_word_overlap(self):
        loras = {
            "a-ink.safetensors": lora("style", "art", description="watercolor"),
            "b-pigment.safetensors": lora("style", "art"),
            "c-mismatch.safetensors": lora("style", "other", description="watercolor ferry"),
        }
        labels = {"version": 1, "rows": {
            "B-Pigment.safetensors": {"kind": "lora", "style_family": "watercolor"},
            "c-mismatch.safetensors": {"kind": "lora", "style_family": "ink wash"},
        }}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "scene_memory" / "model_style_labels.json"
            path.parent.mkdir()
            path.write_text(json.dumps(labels), encoding="utf-8")
            hint = {"style": {"style_family": "watercolor", "palette": "unknown"}}
            with mock.patch.object(recipe_planner.folder_paths, "get_user_directory", return_value=directory):
                self.assertEqual(names(plan(loras, scene="A ferry", style_hint=hint)["stage2"]),
                                 ["b-pigment.safetensors"])
                self.assertEqual(names(plan(loras, scene="Watercolor ferry", style_hint=hint)["stage2"]),
                                 ["b-pigment.safetensors", "c-mismatch.safetensors"])

    def test_unlabelled_rows_keep_word_overlap(self):
        loras = {
            "a-ink.safetensors": lora("style", "art"),
            "b-pigment.safetensors": lora("style", "art", description="thin lines limited palette"),
        }
        hint = {"style": {"line_weight": "fine"}, "style_tags": ["limited palette"]}
        with tempfile.TemporaryDirectory() as directory, \
             mock.patch.object(recipe_planner.folder_paths, "get_user_directory", return_value=directory):
            result = plan(loras, scene="A ferry", style_hint=hint)
        self.assertEqual(names(result["stage2"]), ["b-pigment.safetensors"])

    def test_labelled_checkpoints_rank_profiles_and_model_b(self):
        common = {"enabled": True, "modality": "image", "family": "Anima"}
        rows = [{**common, "id": "a", "checkpoint": "watercolor.safetensors", "description": "watercolor"},
                {**common, "id": "b", "checkpoint": "pigment.safetensors"}]
        found = sheet({}, policy={"default": {"mode": "writer"}}, models={
            "watercolor.safetensors": {"description": "watercolor"}, "pigment.safetensors": {},
        })
        labels = {"version": 1, "rows": {
            "pigment": {"kind": "checkpoint", "style_family": "watercolor"},
        }}
        hint = {"style": {"style_family": "watercolor"}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "scene_memory" / "model_style_labels.json"
            path.parent.mkdir()
            path.write_text(json.dumps(labels), encoding="utf-8")
            with mock.patch.object(recipe_planner, "profiles", return_value=rows), \
                 mock.patch.object(model_settings, "load", return_value=found), \
                 mock.patch.object(recipe_planner.folder_paths, "get_user_directory", return_value=directory):
                self.assertEqual(recipe_planner.choose_profile("A ferry", style_hint=hint)[0]["id"], "b")
                self.assertEqual(recipe_planner.pick_model_b("A ferry", found, CHECKPOINT, style_hint=hint),
                                 "pigment.safetensors")

    def test_checkpoint_labels_keep_same_basename_in_different_folders_distinct(self):
        common = {"enabled": True, "modality": "image", "family": "Anima"}
        profiles = [{**common, "id": "a", "checkpoint": "variants_a/shared.safetensors"},
                    {**common, "id": "b", "checkpoint": "variants-a/shared.safetensors"}]
        rows = {"variants_a/shared.safetensors": {"kind": "checkpoint", "style_family": "ink wash"},
                "variants-a\\shared.safetensors": {"kind": "checkpoint", "style_family": "watercolor"}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "scene_memory" / "model_style_labels.json"
            path.parent.mkdir()
            path.write_text(json.dumps({"version": 1, "rows": rows}), encoding="utf-8")
            with mock.patch.object(recipe_planner, "profiles", return_value=profiles), \
                 mock.patch.object(recipe_planner.folder_paths, "get_user_directory", return_value=directory):
                for family, winner in (("watercolor", "b"), ("ink wash", "a")):
                    with self.subTest(family=family):
                        profile, _ = recipe_planner.choose_profile("A ferry", style_hint={"style": {"style_family": family}})
                        self.assertEqual(profile["id"], winner)

    def test_tag_overlap_only_applies_to_unlabelled_rows_in_structured_hints(self):
        loras = {
            "labelled.safetensors": lora("style", "art", description="watercolor"),
            "unlabelled.safetensors": lora("style", "other", description="watercolor"),
        }
        rows = {"labelled.safetensors": {"kind": "lora", "style_family": "oil painting"}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "scene_memory" / "model_style_labels.json"
            path.parent.mkdir()
            path.write_text(json.dumps({"version": 1, "rows": rows}), encoding="utf-8")
            with mock.patch.object(recipe_planner.folder_paths, "get_user_directory", return_value=directory):
                hint = {"style": {"palette": "unknown"}, "style_tags": ["watercolor"]}
                self.assertEqual(names(plan(loras, scene="A ferry", style_hint=hint)["stage2"]),
                                 ["unlabelled.safetensors"])
                self.assertEqual(names(plan(loras, scene="A ferry", style_hint={"watercolor"})["stage2"]),
                                 ["labelled.safetensors", "unlabelled.safetensors"])

    def test_style_hint_only_boosts_style_role(self):
        loras = {
            "unrelated-pose.safetensors": lora("pose", "action", description="painterly"),
            "unrelated-detail.safetensors": lora("detail", "hands", description="painterly"),
            "matching-style.safetensors": lora("style", "art", description="painterly"),
        }
        out = plan(loras, style_hint={"painterly"})
        self.assertEqual(out["stage1"], [])
        self.assertEqual(names(out["stage2"]), ["matching-style.safetensors"])

    def test_style_hint_respects_budget(self):
        loras = {f"a{i}.safetensors": lora("style", f"f{i}", strength=1.0, description="cel shading")
                 for i in range(3)}
        loras.update({f"p{i}.safetensors": lora("pose", f"p{i}", strength=1.0, liked=True)
                      for i in range(3)})
        out = plan(loras, style_hint={"cel shading"})
        self.assertEqual(names(out["stage2"]), ["a0.safetensors", "a1.safetensors"])
        for stage in ("stage1", "stage2"):
            self.assertLessEqual(sum(row["strength"] for row in out[stage]), 2.4)
        self.assertIn({"name": "a2.safetensors", "reason": "budget"}, out["excluded"])

    def test_no_style_hint_unchanged(self):
        expected = {
            "stage1": [{"name": name, "strength": 0.6, "role": MIXED[name]["role"]} for name in
                       ("char_a.safetensors", "comp_a.safetensors", "pose_a.safetensors")],
            "stage2": [{"name": name, "strength": 0.6, "role": MIXED[name]["role"]} for name in
                       ("detail_a.safetensors", "style_a.safetensors", "style_b.safetensors")],
            "model_b": None,
            "excluded": [],
        }
        self.assertEqual(plan(MIXED), expected)
        self.assertEqual(plan(MIXED, style_hint=set()), expected)

    def test_checkpoint_follows_style_hint(self):
        common = {"enabled": True, "modality": "image", "family": "Anima"}
        rows = [
            {**common, "id": "a", "checkpoint": "watercolor.safetensors"},
            {**common, "id": "b", "checkpoint": "webcomic.safetensors"},
            {**common, "id": "c", "checkpoint": "ink.safetensors", "description": "3D render"},
        ]
        models = {"watercolor.safetensors": {"best_for": "painterly subjects"},
                  "webcomic.safetensors": {"best_for": "flat color and expressive figures"}}
        found = sheet({}, policy={"default": {"mode": "writer"}}, models=models)
        with mock.patch.object(recipe_planner, "profiles", return_value=rows), \
             mock.patch.object(model_settings, "load", return_value=found):
            self.assertEqual(recipe_planner.choose_profile("a ferry")[0]["id"], "a")
            self.assertEqual(recipe_planner.choose_profile("a ferry", style_hint={"flat color"})[0]["id"], "b")
            self.assertEqual(recipe_planner.choose_profile("a ferry", style_hint={"3d"})[0]["id"], "c")
            self.assertEqual(recipe_planner.choose_profile("a ferry", locked="a", style_hint={"flat color"})[0]["id"], "a")
        self.assertEqual(
            plan({}, scene="a ferry", policy={"default": {"mode": "writer"}}, models=models,
                 style_hint={"flat color"})["model_b"], "webcomic.safetensors"
        )


class ModelB(unittest.TestCase):
    MODELS = {"b-model.safetensors": {"best_for": "wool coat interiors"},
              "far.safetensors": {"best_for": "mountain landscapes"}}

    def test_model_b_follows_policy(self):
        off = plan(MIXED, policy={"default": {"mode": "none"}}, models=self.MODELS)
        self.assertIsNone(off["model_b"])
        fixed = plan(MIXED, models=self.MODELS, policy={"default": {"mode": "fixed", "model": "far.safetensors"}})
        self.assertEqual(fixed["model_b"], "far.safetensors")
        writer = plan(MIXED, models=self.MODELS, policy={"default": {"mode": "writer", "start_fraction": 0.63}})
        self.assertEqual(writer["model_b"], "b-model.safetensors")
        unrelated = plan(MIXED, scene="a quiet street", models=self.MODELS, policy={"default": {"mode": "writer"}})
        self.assertIsNone(unrelated["model_b"])  # no model's best_for overlaps the scene

    def test_model_b_must_be_installed_when_the_caller_says_so(self):
        found = sheet(MIXED, {"default": {"mode": "writer"}}, self.MODELS)
        out = recipe_planner.plan_stage_loras(SCENE, found, CHECKPOINT, set(MIXED), models_installed={"far.safetensors"})
        self.assertIsNone(out["model_b"])

    def test_model_b_returns_eligible_checkpoint_when_installed_basenames_collide(self):
        paint = "paint/shared.safetensors"
        ink = "ink/shared.safetensors"
        found = sheet({}, {"default": {"mode": "writer"}}, {paint: {"best_for": "watercolor"},
                                                            ink: {"best_for": "ink wash"}})
        for order in ([paint, ink], [ink, paint]):
            with self.subTest(installed=order):
                self.assertEqual(recipe_planner.pick_model_b("a watercolor ferry", found, CHECKPOINT,
                                                             models_installed=order, allowed={paint}), paint)
        self.assertIsNone(recipe_planner.pick_model_b("a watercolor ferry", found, CHECKPOINT,
                                                      models_installed=[ink], allowed={paint}))

    def test_model_b_resolves_a_bare_sheet_name_to_an_eligible_file(self):
        bare = "shared.safetensors"
        paint = "paint/shared.safetensors"
        ink = "ink/shared.safetensors"
        found = sheet({}, {"default": {"mode": "writer"}}, {bare: {"best_for": "watercolor"}})
        self.assertEqual(recipe_planner.pick_model_b("a watercolor ferry", found, CHECKPOINT,
                                                     models_installed=[paint, ink], allowed={paint}), paint)
        self.assertIsNone(recipe_planner.pick_model_b("a watercolor ferry", found, CHECKPOINT,
                                                      models_installed=[paint, ink]))

    def test_model_b_keeps_directory_punctuation_in_checkpoint_identity(self):
        ink = "variants_a/shared.safetensors"
        paint = "variants-a/shared.safetensors"
        found = sheet({}, {"default": {"mode": "writer"}}, {ink: {"best_for": "ink sketch"},
                                                            paint: {"best_for": "watercolor"}})
        self.assertEqual(recipe_planner.pick_model_b("an ink sketch", found, CHECKPOINT,
                                                     models_installed=[ink, paint], allowed={ink}), ink)
        self.assertEqual(recipe_planner.pick_model_b("a watercolor ferry", found, ink,
                                                     models_installed=[ink, paint], allowed={paint}), paint)

    def test_model_b_never_disabled_profile(self):
        models = {**self.MODELS, "moss-image.safetensors": {"best_for": "wool coat velvet couch"}}
        found = sheet(MIXED, {"default": {"mode": "writer"}}, models)
        allowed = {"b-model.safetensors", "far.safetensors"}  # the checkpoints of enabled same-family profiles
        out = recipe_planner.plan_stage_loras(SCENE, found, CHECKPOINT, set(MIXED), model_b_allowed=allowed)
        self.assertEqual(out["model_b"], "b-model.safetensors")
        none = recipe_planner.plan_stage_loras(SCENE, found, CHECKPOINT, set(MIXED), model_b_allowed=set())
        self.assertIsNone(none["model_b"])
        fixed = sheet(MIXED, {"default": {"mode": "fixed", "model": "moss-image.safetensors"}}, models)
        self.assertIsNone(recipe_planner.plan_stage_loras(SCENE, fixed, CHECKPOINT, set(MIXED), model_b_allowed=allowed)["model_b"])

    def test_no_policy_means_no_model_b(self):
        self.assertIsNone(plan(MIXED, models=self.MODELS)["model_b"])


if __name__ == "__main__":
    unittest.main()

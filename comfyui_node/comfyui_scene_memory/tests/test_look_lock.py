"""One art style per chat: look_lock keeps the render model and the style LoRAs, and every result says its look.
Fake writer routes, nothing rendered.

    python_embeded\\python.exe -B ComfyUI\\custom_nodes\\comfyui_scene_memory\\tests\\test_look_lock.py
"""
import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base
import test_model_settings as sheets
from test_chat_render import Writer
from test_stage_loras import lora, names, plan, sheet

from smcards import chat_render, model_settings, recipe_planner

LOCKED = {"id": "anima-full-locked", "checkpoint": "locked.safetensors", "enabled": True, "family_key": "anima",
          "workflow_profile": "anima-full"}
OTHER = {**LOCKED, "id": "anima-full-other", "checkpoint": "model.safetensors"}
LORAS = {"ink.safetensors": lora("style", "ink"), "wash.safetensors": lora("style", "wash"),
         "hero.safetensors": lora("character", "hero")}
LOCK = {"profile": LOCKED["id"], "loras": ["ink.safetensors"]}


class Planned(Writer):
    """The planner's reply carries the LoRAs that were really used; `refuse` turns down every locked plan."""

    def __init__(self, stack=(), refuse=False, **kw):
        super().__init__(**kw)
        self.stack, self.refuse = list(stack), refuse

    async def __call__(self, path, payload):
        reply = await super().__call__(path, payload)
        if path == "preview" and payload["render_selection"].get("locked") == LOCKED["id"]:
            reply["checkpoint"] = LOCKED["checkpoint"]
        if path == "plan-recipe":
            if self.refuse and "style_loras" in payload:
                raise chat_render.Refused(400, "incompatible")
            reply["stack"] = [{"file": name, "model_strength": 0.6} for name in self.stack]
        return reply

    def sent(self, step):
        return [payload for path, payload in self.calls if path == step]


class ChatLock(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(dir=base.TEMP))
        for name in LORAS:
            (base.LORAS / name).write_bytes(b"x")
            self.addCleanup((base.LORAS / name).unlink, missing_ok=True)
        self.patch(chat_render.render_profiles, "profiles", return_value=[LOCKED, OTHER])
        self.patch(model_settings, "load", return_value=sheet(LORAS))

    def patch(self, target, name, **kw):
        patcher = mock.patch.object(target, name, **kw)
        patcher.start()
        self.addCleanup(patcher.stop)

    def make(self, writer, **body):
        return asyncio.run(chat_render.make_image(writer, self.folder, {"idea": "a woman on a boat", **body}))

    def test_the_result_names_the_model_and_only_the_style_loras(self):
        result = self.make(Planned(stack=["hero.safetensors", "wash.safetensors"]))
        self.assertEqual(result["look"], {"profile": OTHER["id"], "loras": ["wash.safetensors"], "words": ""})

    def test_a_lock_sets_the_model_and_the_style_loras(self):
        writer = Planned(stack=["ink.safetensors"])
        result = self.make(writer, look_lock=LOCK)
        self.assertEqual(writer.sent("preview")[0]["render_selection"], {"locked": LOCKED["id"]})
        self.assertEqual(writer.sent("plan-recipe")[0]["style_loras"], ["ink.safetensors"])
        self.assertEqual(result["look"], {**LOCK, "words": ""})
        self.assertNotIn("look_dropped", result)

    def test_only_style_words_of_the_prompt_are_reported(self):
        prompt = ("score_8, safe, 1girl, @quillo, cel shading, watercolor (medium), red dress, night, sunlight, "
                  "close-up, sitting, pastel_colors, kitchen")
        self.assertEqual(chat_render.style_words(prompt), "@quillo, cel shading, watercolor (medium), pastel colors")
        self.assertLessEqual(len(chat_render.style_words(", ".join(f"@artist{n:03}" for n in range(60)))), 200)

    def test_locked_words_reach_the_writer_and_only_style_ones(self):
        writer = Planned()
        self.make(writer, look_lock={**LOCK, "words": "flat color, red dress, @ink"})
        self.assertEqual(writer.sent("preview")[0]["look"], "<<LOOK>>\nstyle: flat color, @ink\n<</LOOK>>")

    def test_a_reference_picture_beats_the_locked_words(self):
        style = {"family": "anima", "model": None, "block": "<<LOOK>>\nlook: red hair\n<</LOOK>>",
                 "ref": {"sha256": "r", "path": "p"}, "adapters": []}
        self.patch(chat_render.style_wire, "plan_style", return_value=style)
        self.patch(chat_render.style_wire, "save_pending")
        writer = Planned()
        self.make(writer, look_lock={**LOCK, "words": "flat color"})
        self.assertEqual(writer.sent("preview")[0]["look"], style["block"])

    def test_the_users_model_choice_and_pins_win(self):
        writer = Planned()
        with mock.patch.object(model_settings.Sheet, "resolve_lora", return_value="wash.safetensors"):
            self.make(writer, look_lock=LOCK, render_selection={"locked": OTHER["id"]}, pinned_loras=["wash"])
        self.assertEqual(writer.sent("preview")[0]["render_selection"], {"locked": OTHER["id"]})
        self.assertNotIn("style_loras", writer.sent("plan-recipe")[0])

    def test_the_lock_beats_the_reference_picture_but_keeps_its_character_lora(self):
        style = {"family": "anima", "model": "model.safetensors", "block": "", "ref": {"sha256": "r", "path": "p"},
                 "adapters": [{"file": "wash.safetensors", "strength": 0.7}, {"file": "hero.safetensors", "strength": 0.8}]}
        self.patch(chat_render.style_wire, "plan_style", return_value=style)
        self.patch(chat_render.style_wire, "save_pending")
        writer = Planned()
        self.make(writer, look_lock=LOCK)
        self.assertEqual(writer.sent("preview")[0]["render_selection"], {"locked": LOCKED["id"]})
        self.assertEqual([row["file"] for row in writer.sent("plan-recipe")[0]["adapters"]],
                         ["hero.safetensors", "ink.safetensors"])

    def test_the_quick_tier_keeps_its_model_and_locks_the_loras(self):
        writer = Planned()
        self.make(writer, look_lock=LOCK, tier="quick")
        self.assertNotEqual(writer.sent("preview")[0]["render_selection"], {"locked": LOCKED["id"]})
        self.assertEqual(writer.sent("plan-recipe")[0]["style_loras"], ["ink.safetensors"])

    def test_a_gone_model_or_lora_drops_the_whole_lock_with_one_log_line(self):
        for lock in ({"profile": "anima-full-gone", "loras": []}, {"profile": LOCKED["id"], "loras": ["gone.safetensors"]}):
            with self.subTest(lock=lock), self.assertLogs(chat_render.log, "WARNING") as logs:
                writer = Planned()
                result = self.make(writer, look_lock=lock)
                self.assertEqual(len(logs.output), 1)
                self.assertEqual(writer.sent("preview")[0]["render_selection"], {"writer_auto": True})
                self.assertNotIn("style_loras", writer.sent("plan-recipe")[0])
                self.assertEqual(result["look"]["profile"], OTHER["id"])
                self.assertIs(result["look_dropped"], True)

    def test_loras_the_planner_refuses_are_left_out(self):
        writer = Planned(refuse=True)
        with self.assertLogs(chat_render.log, "WARNING"):
            result = self.make(writer, look_lock=LOCK)
        self.assertEqual(len(writer.sent("plan-recipe")), 2)
        self.assertEqual(result["look"]["loras"], [])

    def test_a_wrong_shape_is_refused_before_anything_runs(self):
        for lock in ("x", {}, {"profile": 3, "loras": []}, {"profile": "a"}, {"profile": "a", "loras": "b"},
                     {"profile": "a", "loras": [1]}, {"profile": "a", "loras": ["b"] * 6},
                     {"profile": "a", "loras": [], "words": 3}, {"profile": "a", "loras": [], "words": "x" * 201}):
            with self.subTest(lock=lock):
                writer = Planned()
                with self.assertRaises(chat_render.Refused) as caught:
                    self.make(writer, look_lock=lock)
                self.assertEqual((caught.exception.status, writer.calls), (400, []))


class StagePlanLock(unittest.TestCase):
    FOUND = {"a.safetensors": lora("style", "a", liked=True), "b.safetensors": lora("style", "b"),
             "d.safetensors": lora("detail", "eyes", liked=True), "c.safetensors": lora("character", "c", liked=True)}

    def locked(self, stage_plan, **kw):
        recipe_planner.lock_stage_styles(stage_plan, sheet(self.FOUND), ["b.safetensors"], **kw)
        return names(stage_plan["stage1"]), names(stage_plan["stage2"])

    def test_locked_styles_replace_the_picked_ones_on_model_b(self):
        found = {**plan(self.FOUND), "model_b": "b-model.safetensors"}
        self.assertEqual(self.locked(found), (["c.safetensors"], ["b.safetensors", "d.safetensors"]))

    def test_without_model_b_they_ride_on_model_a(self):
        found = {**plan(self.FOUND), "model_b": None}
        self.assertEqual(self.locked(found), (["c.safetensors", "b.safetensors"], ["d.safetensors"]))


class PlannerLock(sheets.LoraBoost):
    """The simple graph: the locked style LoRAs are stacked and no other style LoRA joins."""

    def recipe(self, loras):
        sheets.write_sheet(self.user, {**sheets.SHEET, "loras": {
            "lora_plain.safetensors": lora("style", "plain", liked=True)}})
        with mock.patch.object(sheets.writer_profiles.WriterProfiles, "get", return_value=self.profile), \
             mock.patch.object(sheets.writer_profiles.WriterProfiles, "__init__", return_value=None):
            return recipe_planner.plan_recipe("a plain field with plaintag", writer_profile="writer-x",
                                              render_options={"style_loras": loras})

    def test_locked_loras_are_the_only_style_loras(self):
        self.assertEqual([row["file"] for row in self.recipe(["lora_plain.safetensors"])["stack"]], ["lora_plain.safetensors"])
        self.assertEqual(self.recipe([])["stack"], [])

    def test_a_missing_locked_lora_is_refused(self):
        with self.assertRaises(ValueError):
            self.recipe(["nope.safetensors"])


if __name__ == "__main__":
    unittest.main()

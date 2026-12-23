"""make_image with a style plan: the reference picture picks the model and LoRAs, the <<LOOK>> slot reaches the writer,
the render is noted for scoring. Fake writer routes, fake looks, nothing rendered.

    python_embeded\\python.exe -B ComfyUI\\custom_nodes\\comfyui_scene_memory\\tests\\test_chat_style.py
"""
import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base
from test_chat_render import Writer

from smcards import chat_render, style_library, style_wire

USER = base.TEMP / "user" / "scene_memory"
PICKED = "Fn-Moment-Anima-29B-V5.safetensors"
X = [1.0, 0.0]


def look(sha, vec):
    return {"sha256": sha, "style_vec": vec, "describer": "a girl with long white hair",
            "tags": {"character": ["odile"], "copyright": [], "artist": [], "rating": [],
                     "general": ["long hair", "white hair", "smile"]}}


def fake_analyze(path):
    return look(Path(path).stem, X)


class StyleMakeImage(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(dir=base.TEMP))
        (USER / "assets").mkdir(parents=True, exist_ok=True)
        (USER / "assets" / "refsha.png").write_bytes(b"png")
        (USER / "characters.json").write_text(json.dumps([{"name": "Odile", "reference": {"sha256": "refsha"}}]), encoding="utf-8")
        (base.LORAS / "near.safetensors").write_bytes(b"x")
        entries = [{"name": name, "kind": kind, "family": "anima", "style_family": "", "role": "style", "strength": 0.7,
                    "triggers": ["@near"] if name == "near.safetensors" else [], "preview": name, "mtime": 1.0}
                   for name, kind in ((PICKED, "checkpoint"), ("near.safetensors", "lora"))]
        style_library.build(USER / "style_index.json", entries, lambda path: look(path, X))
        self.addCleanup(self.clean)
        self.patch(style_wire, "default_analyze", return_value=fake_analyze)
        self.patch(chat_render, "full_profile_for",
                   side_effect=lambda checkpoint: {"id": "anima-full-x", "checkpoint": checkpoint} if checkpoint == PICKED else None)

    def patch(self, target, name, **kw):
        patcher = mock.patch.object(target, name, **kw)
        patched = patcher.start()
        self.addCleanup(patcher.stop)
        return patched

    def clean(self):
        for path in (USER / "characters.json", USER / "style_index.json", base.LORAS / "near.safetensors"):
            path.unlink(missing_ok=True)
        for path in (USER / "style_pending").glob("*") if (USER / "style_pending").is_dir() else ():
            path.unlink()

    def make(self, writer, idea="Odile reads on a boat", **body):
        return asyncio.run(chat_render.make_image(writer, self.folder, {"idea": idea, **body}))

    def test_a_reference_character_sets_model_adapters_and_the_look_slot(self):
        writer = Writer()
        self.make(writer, seed=3)
        preview, plan, _ = [payload for _, payload in writer.calls]
        self.assertEqual(preview["render_selection"], {"locked": "anima-full-x"})
        self.assertIn("<<LOOK>>\ncharacter: odile\nlook: long hair, white hair\n", preview["look"])
        self.assertIn("triggers: @near", preview["look"])
        self.assertEqual(plan["adapters"], [{"file": "near.safetensors", "strength": 0.7}])

    def test_the_render_is_noted_for_scoring_under_its_recipe(self):
        writer = Writer()
        result = self.make(writer, seed=3)
        note = json.loads((USER / "style_pending" / f"{result['recipe_id']}.json").read_text(encoding="utf-8"))
        self.assertEqual((note["ref_sha"], note["model"], note["prompt"]), ("refsha", "model.safetensors", "score_8, safe, 1girl, boat"))
        self.assertTrue(note["ref_path"].endswith("refsha.png"))

    def test_no_reference_character_leaves_everything_to_the_planner(self):
        writer = Writer()
        self.make(writer, idea="a woman on a boat")
        preview, plan, _ = [payload for _, payload in writer.calls]
        self.assertEqual(preview["render_selection"], {"writer_auto": True})
        self.assertNotIn("look", preview)
        self.assertNotIn("adapters", plan)
        self.assertFalse((USER / "style_pending").is_dir() and list((USER / "style_pending").glob("*.json")))

    def test_an_explicit_model_choice_wins_over_the_picked_model(self):
        for selection in ({"locked": "other-profile"}, {"writer_profile": "writer-abc"}):
            with self.subTest(selection=selection):
                writer = Writer()
                self.make(writer, render_selection=selection)
                self.assertEqual(writer.calls[0][1]["render_selection"], selection)
                self.assertIn("adapters", writer.calls[1][1])  # the LoRAs and the look still follow the reference

    def test_the_quick_tier_keeps_its_turbo_model(self):
        writer = Writer()
        with mock.patch.object(chat_render, "full_profile_for", return_value=None):
            self.make(writer, tier="quick")
        self.assertEqual(writer.calls[0][1]["render_selection"], {"writer_auto": True})

    def test_pinned_loras_win_over_the_picked_ones(self):
        writer = Writer()
        sheet = mock.Mock()
        sheet.resolve_lora.return_value = "pinned.safetensors"
        with mock.patch.object(chat_render.model_settings, "load", return_value=sheet):
            self.make(writer, pinned_loras=["pinned"])
        self.assertEqual(writer.calls[1][1]["adapters"], [{"file": "pinned.safetensors"}])

    def test_a_refused_style_adapter_set_falls_back_to_the_planner(self):
        writer = Writer(fail={"plan-recipe": chat_render.Refused(400, "incompatible")})
        self.make(writer)
        plans = [payload for path, payload in writer.calls if path == "plan-recipe"]
        self.assertEqual(["adapters" in plan for plan in plans], [True, False])

    def test_a_broken_reference_picture_is_only_a_warning(self):
        def broken(path):
            raise OSError("cannot identify image file")
        self.patch(style_wire, "default_analyze", return_value=broken)
        writer = Writer()
        with self.assertLogs(style_wire.log, "WARNING"):
            self.make(writer)
        self.assertEqual(writer.steps(), ["preview", "plan-recipe", "render"])
        self.assertNotIn("look", writer.calls[0][1])


class FamilyMakeImage(unittest.TestCase):
    """The reference picture also decides the family (Anima, Krea 2) when nothing fixes it; MOSS is ranked but never chosen."""
    LORAS = {"near.safetensors": ("anima", [1.0, 0.5]), "krea.safetensors": ("krea", [1.0, 0.1]),
             "moss.safetensors": ("moss", [1.0, 0.0])}

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(dir=base.TEMP))
        (USER / "assets").mkdir(parents=True, exist_ok=True)
        (USER / "assets" / "refsha.png").write_bytes(b"png")
        (USER / "characters.json").write_text(json.dumps([{"name": "Odile", "reference": {"sha256": "refsha"}}]), encoding="utf-8")
        for name in self.LORAS:
            (base.LORAS / name).write_bytes(b"x")
        entries = [{"name": name, "kind": "lora", "family": family, "style_family": "", "role": "style", "strength": 0.7,
                    "triggers": [name[:4]], "preview": name, "mtime": 1.0} for name, (family, _) in self.LORAS.items()]
        style_library.build(USER / "style_index.json", entries, lambda path: look(path, self.LORAS[path][1]))
        self.addCleanup(self.clean)
        self.patch(style_wire, "default_analyze", return_value=fake_analyze)
        self.patch(style_wire, "default_describe", return_value=lambda path: "never asked")
        self.patch(chat_render, "full_profile_for", return_value=None)
        self.families = self.patch(chat_render, "available_families", return_value={"anima", "krea"})

    patch, make = StyleMakeImage.patch, StyleMakeImage.make

    def patch_profiles(self, rows):
        return self.patch(chat_render.render_profiles, "profiles", return_value=rows)

    def clean(self):
        for path in (USER / "characters.json", USER / "style_index.json", *(base.LORAS / name for name in self.LORAS)):
            path.unlink(missing_ok=True)

    def sent(self, **body):
        writer = Writer()
        self.make(writer, **body)
        preview, plan, _ = [payload for _, payload in writer.calls]
        return preview, plan

    def test_the_reference_picks_krea_and_the_writer_writes_for_krea(self):
        preview, plan = self.sent()
        self.assertEqual((preview["profile"], preview["render_selection"]), ("Krea 2", {"writer_auto": True}))
        self.assertEqual(plan["adapters"], [{"file": "krea.safetensors", "strength": 0.7}])
        self.assertIn("triggers: krea", preview["look"])

    def test_a_family_the_chat_cannot_render_is_never_chosen(self):
        self.families.return_value = {"anima"}
        preview, plan = self.sent()
        self.assertEqual((preview["profile"], plan["adapters"]), ("Anima", [{"file": "near.safetensors", "strength": 0.7}]))

    def test_the_users_own_choices_keep_the_family_anima_as_before(self):
        sheet = mock.Mock()
        sheet.resolve_lora.return_value = "pinned.safetensors"
        for name, body in (("pinned loras", {"pinned_loras": ["p"]}), ("quick tier", {"tier": "quick"}),
                           ("visual novel", {"vn": {"room": "room.png"}})):
            with self.subTest(name), mock.patch.object(chat_render.model_settings, "load", return_value=sheet):
                preview, _ = self.sent(**body)
                self.assertEqual(preview["profile"], "Anima")

    def test_a_chosen_profile_fixes_the_family_and_the_pick_stays_inside_it(self):
        self.patch_profiles([{"id": "anima-full-y", "family_key": "anima"}, {"id": "krea-full", "family_key": "krea"}])
        preview, plan = self.sent(render_selection={"locked": "anima-full-y"})
        self.assertEqual((preview["profile"], plan["adapters"][0]["file"]), ("Anima", "near.safetensors"))
        preview, plan = self.sent(render_selection={"locked": "krea-full"})
        self.assertEqual((preview["profile"], preview["render_selection"], plan["adapters"][0]["file"]),
                         ("Krea 2", {"locked": "krea-full"}, "krea.safetensors"))

    def test_a_profile_of_an_unknown_or_unsupported_family_is_treated_as_before(self):
        self.patch_profiles([{"id": "wan-full", "family_key": "wan"}])
        for selection in ({"locked": "wan-full"}, {"locked": "nobody"}):
            with self.subTest(selection):
                preview, _ = self.sent(render_selection=selection)
                self.assertEqual(preview["profile"], "Anima")

    def test_moss_is_offered_when_it_has_an_enabled_render_profile_and_is_planned_by_lock(self):
        self.families.return_value = {"anima", "krea", "moss"}
        self.patch_profiles([{"id": "moss-full", "family_key": "moss", "enabled": True, "checkpoint": "model.safetensors"}])
        self.patch(chat_render, "family_full_profile",
                   side_effect=lambda checkpoint, family: {"id": "moss-full", "checkpoint": checkpoint} if family == "moss" else None)
        preview, plan = self.sent()
        self.assertEqual((preview["profile"], preview["render_selection"]), ("MOSS-Image", {"locked": "moss-full"}))
        self.assertEqual((plan["locked"], plan["adapters"][0]["file"]), ("moss-full", "moss.safetensors"))
        self.assertNotIn("writer_profile", plan)
        self.assertNotIn("stage_loras", plan)  # Anima's stage router does not apply

    def test_a_locked_moss_profile_fixes_the_family(self):
        self.patch_profiles([{"id": "moss-full", "family_key": "moss", "enabled": True, "checkpoint": "m.safetensors"}])
        preview, _ = self.sent(render_selection={"locked": "moss-full"})
        self.assertEqual((preview["profile"], preview["render_selection"]), ("MOSS-Image", {"locked": "moss-full"}))


class AvailableFamilies(unittest.TestCase):
    def test_moss_and_krea_are_offered_only_with_an_enabled_render_profile(self):
        rows = [{"family_key": "moss", "enabled": True}, {"family_key": "krea", "enabled": False}]
        with mock.patch.object(chat_render.render_profiles, "profiles", return_value=rows):
            self.assertEqual(chat_render.available_families(), {"anima", "moss"})


if __name__ == "__main__":
    unittest.main()

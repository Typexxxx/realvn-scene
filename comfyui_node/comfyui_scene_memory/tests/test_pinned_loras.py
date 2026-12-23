"""Pinned LoRA by alias (Janitor #lora tag): exact-match resolver and make_image's pinned_loras. No ComfyUI.

    python_embeded\\python.exe -B ComfyUI\\custom_nodes\\comfyui_scene_memory\\tests\\test_pinned_loras.py
"""
import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base
from test_chat_render import DRAFT, Writer

from smcards import chat_render, model_settings

SHEET = model_settings.Sheet({"loras": {
    "Anima/Summer_Dress-v1.safetensors": {"strength": 0.8, "description": "sundress"},
    "Anima/Neon Glow.safetensors": {"strength": 0.6, "alias": "Cyber Lights"},
    "a/Twin.safetensors": {"strength": 0.7},
    "b/twin.safetensors": {"strength": 0.7},
}})


class ResolveAlias(unittest.TestCase):
    def test_alias_resolves_to_file(self):
        self.assertEqual(SHEET.resolve_lora("summer dress v1"), "Anima/Summer_Dress-v1.safetensors")
        self.assertEqual(SHEET.resolve_lora("  NEON-glow "), "Anima/Neon Glow.safetensors")
        self.assertEqual(SHEET.resolve_lora("cyberlights"), "Anima/Neon Glow.safetensors")

    def test_unknown_alias_returns_none(self):
        for alias in ("beach", "summer", "", "!!!", None, 5):
            self.assertIsNone(SHEET.resolve_lora(alias), alias)

    def test_ambiguous_alias_returns_none(self):
        self.assertIsNone(SHEET.resolve_lora("twin"))


class PinnedInStack(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(dir=base.TEMP))

    def make(self, writer, **body):
        with mock.patch.object(chat_render.model_settings, "load", lambda *a: SHEET):
            return asyncio.run(chat_render.make_image(writer, self.folder, {"idea": "a woman on a boat", **body}))

    def plan_body(self, writer):
        return next(p for path, p in writer.calls if path == "plan-recipe")

    def test_pinned_lora_kept_in_stack(self):
        writer = Writer()
        self.make(writer, pinned_loras=["summer dress v1"])
        self.assertEqual(self.plan_body(writer)["adapters"], [{"file": "Anima/Summer_Dress-v1.safetensors"}])

    def test_unknown_alias_renders_without_lock(self):
        writer = Writer()
        self.make(writer, pinned_loras=["nothing"])
        self.assertNotIn("adapters", self.plan_body(writer))
        self.assertEqual(writer.steps(), ["preview", "plan-recipe", "render"])

    def test_rejected_pinned_lora_renders_without_lock(self):
        writer = Writer(fail={"plan-recipe": chat_render.Refused(400, "incompatible")})
        with self.assertLogs(chat_render.log, "WARNING") as logged:
            self.make(writer, pinned_loras=["summer dress v1"])
        self.assertIn("pinned", logged.output[0])
        self.assertNotIn("boat", logged.output[0])
        plans = [p for path, p in writer.calls if path == "plan-recipe"]
        self.assertEqual(["adapters" in p for p in plans], [True, False])
        self.assertEqual([p.get("draft_id") for p in plans], [DRAFT, DRAFT])
        self.assertEqual(writer.steps()[-1], "render")

    def test_sheet_not_loaded_without_pinned_loras(self):
        loader = mock.Mock(return_value=SHEET)
        with mock.patch.object(chat_render.model_settings, "load", loader):
            asyncio.run(chat_render.make_image(Writer(), self.folder, {"idea": "a boat"}))
            asyncio.run(chat_render.make_image(Writer(), self.folder, {"idea": "a boat", "pinned_loras": []}))
        loader.assert_not_called()

    def test_bad_pinned_loras_is_a_400(self):
        for bad in ("sundress", [5], ["x" * 61], ["a"] * 6):
            with self.assertRaises(chat_render.Refused) as caught:
                self.make(Writer(), pinned_loras=bad)
            self.assertEqual(caught.exception.status, 400)


if __name__ == "__main__":
    unittest.main()

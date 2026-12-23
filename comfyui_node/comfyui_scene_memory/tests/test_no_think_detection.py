"""installed_models: supports_no_thinking for qwen3* models whose /api/show has no thinking values.

    python_embeded/python.exe -B ComfyUI/custom_nodes/comfyui_scene_memory/tests/test_no_think_detection.py
"""
import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes  # noqa: F401  (installs the stubs)
from smcards import writer_runtime


class FakeOllama:
    def __init__(self, show):
        self.show = show

    async def request(self, path, body=None):
        return {"models": [{"name": "m:q", "digest": "d"}]} if path == "/api/tags" else self.show


def supports(template, **extra):
    show = {"capabilities": ["completion", "thinking"], "details": {"family": "qwen35"}, "template": template, **extra}
    return asyncio.run(writer_runtime.installed_models(FakeOllama(show)))[0]["supports_no_thinking"]


class NoThinkDetection(unittest.TestCase):
    def test_gguf_template_with_enable_thinking_can_disable(self):
        self.assertTrue(supports("{%- if enable_thinking is defined and enable_thinking is false %}<think></think>{%- endif %}"))

    def test_template_without_any_marker_cannot(self):
        self.assertFalse(supports("{{ .Prompt }}"))

    def test_go_template_marker_still_works(self):
        self.assertTrue(supports("{{ if .IsThinkSet }}x{{ end }}"))


if __name__ == "__main__":
    unittest.main()

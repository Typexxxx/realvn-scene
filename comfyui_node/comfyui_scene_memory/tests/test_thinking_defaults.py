"""Verify thinking mode is enabled and context is raised to 16384 by default.

    python_embeded/python.exe -B ComfyUI/custom_nodes/comfyui_scene_memory/tests/test_thinking_defaults.py
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes  # noqa: F401  (installs ComfyUI stubs)

from smcards.feedback import DEFAULTS


class TestThinkingDefaults(unittest.TestCase):
    def test_no_thinking_is_off_by_default(self):
        self.assertIs(DEFAULTS['no_thinking'], False)

    def test_context_tokens_is_16384(self):
        self.assertEqual(DEFAULTS['context_tokens'], 16384)

    def test_output_tokens_fits_in_context(self):
        # output_tokens must be < context_tokens - 2048 (save_settings rule)
        self.assertLess(DEFAULTS['output_tokens'], DEFAULTS['context_tokens'] - 2048)


if __name__ == "__main__":
    unittest.main()

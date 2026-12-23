"""Batch page idea cap: 4,000 characters accepted, 4,001 refused. No ComfyUI, GPU or queue.

    python_embeded/python.exe -B ComfyUI/custom_nodes/comfyui_scene_memory/tests/test_batch_cap.py
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base

from smcards import batch_routes, limits

ROOT = Path(__file__).resolve().parent.parent


class BatchIdeaCap(unittest.TestCase):
    def config(self, idea):
        return batch_routes.batch_config({'mode': 'Jinja2', 'family': 'Anima', 'idea': idea})

    def test_limit_is_shared_constant(self):
        self.assertEqual(limits.IDEA_MAX_CHARS, 4000)

    def test_four_thousand_characters_accepted(self):
        self.assertEqual(len(self.config('a' * 4000)['idea']), 4000)

    def test_four_thousand_one_characters_refused(self):
        with self.assertRaises(ValueError):
            self.config('a' * 4001)

    def test_batch_page_maxlength_is_4000(self):
        html = (ROOT / 'batch.html').read_text(encoding='utf-8')
        self.assertRegex(html, r'id="idea"[^>]*maxlength="4000"')


if __name__ == '__main__':
    unittest.main()

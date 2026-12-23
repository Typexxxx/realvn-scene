"""A/B comparison question and verdict. Reuses the stubbed imports of test_card_fixes.

    python_embeded\\python.exe -B ComfyUI\\custom_nodes\\comfyui_scene_memory\\tests\\test_card_compare.py
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes
card_pipeline = test_card_fixes.card_pipeline


class CardCompareTests(unittest.TestCase):
    def test_diff_prompt_does_not_presuppose_change(self):
        text = card_pipeline.diff_prompt().lower()
        self.assertIn("no visible change", text)
        self.assertIn("never write a question", text)

    def test_high_uncertainty_flagged_review_needed(self):
        result = {"difference": "B has a darker sky.", "uncertainty": "High uncertainty, cannot tell"}
        self.assertEqual(card_pipeline.compare_verdict(result)["verdict"], "unclear")

    def test_verdict_read_from_difference_and_uncertainty_fields(self):
        verdict = card_pipeline.compare_verdict
        changed = verdict({"difference": "B adds a bookshelf.", "uncertainty": "Uncertain about the lamp"})
        self.assertEqual(changed, {"verdict": "changed", "what": "B adds a bookshelf."})
        self.assertEqual(verdict({"difference": "B shows no visible change from A.", "uncertainty": ""})["verdict"],
                         "unchanged")
        self.assertEqual(verdict({"difference": "", "uncertainty": ""})["verdict"], "unclear")
        # A free-text word in an unrelated key must not decide the verdict.
        self.assertEqual(verdict({"difference": "B adds fog.", "uncertainty": "", "note": "no visible change"})["verdict"],
                         "changed")


if __name__ == "__main__":
    unittest.main()

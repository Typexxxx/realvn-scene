"""Checkpoint and LoRA choice must never be random. Noise seeds may stay random.

    python_embeded/python.exe -B ComfyUI/custom_nodes/comfyui_scene_memory/tests/test_ai_choice_not_random.py
"""
import contextlib
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base  # noqa: F401  (sets up the stubs)
import test_model_settings as sheets

from smcards import recipe_planner, routing


class CheckpointChoice(unittest.TestCase):
    def test_equal_evidence_gives_the_same_checkpoint_for_every_seed(self):
        rows = [{"id": name, "enabled": True, "modality": "image", "family": "Anima",
                 "checkpoint": name + ".safetensors", "scene_terms": []} for name in ("a", "b", "c")]
        with mock.patch.object(recipe_planner, "profiles", return_value=rows):
            picks = {recipe_planner.choose_profile("a quiet harbor", seed=seed)[0]["id"] for seed in range(1, 30)}
            reason = recipe_planner.choose_profile("a quiet harbor", seed=1)[1]
        self.assertEqual(len(picks), 1)
        self.assertNotIn("Seeded", reason)


class LoraChoice(sheets.LoraBoost):
    def test_ranking_score_does_not_depend_on_the_seed(self):
        def scores(seed):
            with mock.patch.object(sheets.writer_profiles.WriterProfiles, "get", return_value=self.profile), \
                 mock.patch.object(sheets.writer_profiles.WriterProfiles, "__init__", return_value=None):
                recipe = recipe_planner.plan_recipe("a lighthouse at dusk", writer_profile="writer-x", max_loras=1, seed=seed)
            return [row["selection_score"] for row in recipe["stack"]]
        self.assertEqual(len({tuple(scores(seed)) for seed in range(1, 8)}), 1)

    def test_route_without_recipe_uses_no_random_tiebreak(self):
        ranked = [(3.0, "lora_a.safetensors", Path("a"), None, {"strengths": (1, 1), "triggers": []}, {"x"})]
        db = mock.MagicMock()
        with mock.patch.object(routing, "rank_candidates", return_value=ranked), \
             mock.patch.object(routing, "database", return_value=contextlib.nullcontext(db)), \
             mock.patch.object(routing, "history", return_value=({}, {})), \
             mock.patch.object(routing, "validate_scene"), \
             mock.patch.object(routing, "candidate_preference", return_value=0), \
             mock.patch.object(routing, "file_hash", return_value="h"), \
             mock.patch.object(routing, "stamp", return_value=(1, 1)), \
             mock.patch.object(routing, "apply", return_value=("m", "c")), \
             mock.patch.object(routing.random, "Random", side_effect=AssertionError("random used")):
            result = routing.Route().route("m", "c", "a lighthouse", "Anima", "ck.safetensors", "", 1, 1, "")
        self.assertEqual(result[4].count("lora_a.safetensors"), 1)


if __name__ == "__main__":
    unittest.main()

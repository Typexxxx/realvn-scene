"""A single throwaway word (stop word, colour, body part, "solo") must not pick a LoRA. No renders."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base
import test_stage_loras as stage

from smcards import recipe_planner, routing

SCENE = "1girl, solo, odette, long dark purple hair, violet eyes, maid, pours tea, the kettle"


class ChatPathEvidence(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(dir=base.TEMP))
        for name, patch in (("get_full_path", lambda c, n: str(self.root / n)),
                            ("get_filename_list", lambda c: [p.name for p in self.root.glob("*.safetensors")])):
            p = mock.patch.object(routing.folder_paths, name, patch)
            p.start()
            self.addCleanup(p.stop)

    def add(self, stem, tags="", triggers=(), description=""):
        content = b"{}"
        (self.root / f"{stem}.safetensors").write_bytes(len(content).to_bytes(8, "little") + content + stem.encode())
        (self.root / f"{stem}.metadata.json").write_text(json.dumps(
            {"base_model": "Anima", "model_name": stem, "tags": tags,
             "civitai": {"trainedWords": list(triggers), "description": description}}))

    def picked(self, scene=SCENE):
        return sorted(row[1] for row in routing.rank_candidates(scene, "Anima", ""))

    def test_throwaway_words_pick_nothing(self):
        self.add("ANIOD_V1.2_Pb", tags="the")
        self.add("Anima_in_real_update_v2_epoch_20", tags="solo")
        self.add("ArcaneViolet_mpt_64", tags="grimdark fantasy")
        self.add("Dark_Slider", description="dark moody lighting slider")
        self.assertEqual(self.picked(), [])

    def test_trigger_phrase_still_picks_style(self):
        self.add("grimstyle", triggers=["grim ink"])
        self.assertEqual(self.picked(SCENE + ", grim ink"), ["grimstyle.safetensors"])

    def test_two_distinct_term_words_pick(self):
        self.add("glassy_paint", tags="glassy watercolor")
        self.assertEqual(self.picked(SCENE + ", glassy watercolor wash"), ["glassy_paint.safetensors"])

    def test_detail_picked_by_two_description_words(self):
        self.add("handfix", description="fixes fingers and knuckles on hands")
        self.assertEqual(self.picked(SCENE + ", fingers, knuckles"), ["handfix.safetensors"])

    def test_one_description_word_is_not_enough(self):
        self.add("handfix", description="fixes fingers and knuckles on hands")
        self.assertEqual(self.picked(SCENE + ", fingers"), [])


class StagePathEvidence(unittest.TestCase):
    def test_colour_and_body_words_do_not_pick(self):
        loras = {"arc.safetensors": stage.lora("style", "arc", description="violet grimdark fantasy eyes"),
                 "dk.safetensors": stage.lora("detail", "dk", description="dark lighting slider")}
        plan = stage.plan(loras, scene=SCENE)
        self.assertEqual(stage.names(plan["stage2"]), [])

    def test_two_description_words_pick(self):
        loras = {"hf.safetensors": stage.lora("detail", "hf", description="fixes fingers and knuckles")}
        plan = stage.plan(loras, scene=SCENE + ", fingers, knuckles")
        self.assertEqual(stage.names(plan["stage2"]), ["hf.safetensors"])

    def test_one_description_word_does_not_pick(self):
        loras = {"hf.safetensors": stage.lora("detail", "hf", description="fixes fingers and knuckles")}
        self.assertEqual(stage.names(stage.plan(loras, scene=SCENE + ", fingers")["stage2"]), [])


if __name__ == "__main__":
    unittest.main()

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import scene


HARBOR = ("The last ferry eases away from the pier as the harbor lamps come on. "
          "Across the water, the lighthouse beam sweeps over the empty loading dock.")


class TestSceneStream(unittest.TestCase):
    def test_one_character_deltas_wait_for_the_second_newline(self):
        trigger = scene.SceneTrigger()
        for offset, char in enumerate(HARBOR + "\n"):
            self.assertIsNone(trigger.feed(char), f"Fired early at character {offset}")
        self.assertEqual(trigger.feed("\n"), scene.SceneReady(HARBOR))

    def test_first_scene_wins_among_multiple_paragraphs_in_one_delta(self):
        trigger = scene.SceneTrigger()
        second_scene = HARBOR.replace("ferry", "tugboat")
        ready = trigger.feed(f"All aboard!\n\n{HARBOR}\n\n{second_scene}\n\n")
        self.assertEqual(ready, scene.SceneReady(HARBOR))

    def test_no_scene_in_reply_with_only_brief_announcements(self):
        trigger = scene.SceneTrigger()
        announcements = "Stand by. Next stop. Doors open. " * 5
        for delta in ("All aboard!\n\n", announcements, "\n\nLast call!\n\n"):
            self.assertIsNone(trigger.feed(delta))


class TestLoraTagPosition(unittest.TestCase):
    def test_tag_at_start_preserves_following_newline(self):
        self.assertEqual(scene.extract_lora_tag("#lora Harbor\nFog rolls in."), ("\nFog rolls in.", "Harbor"))

    def test_tag_at_end_consumes_preceding_tabs(self):
        self.assertEqual(scene.extract_lora_tag("Fog rolls in.\t\t#lora Harbor"), ("Fog rolls in.", "Harbor"))

    def test_tag_in_middle_preserves_sentence_punctuation(self):
        self.assertEqual(scene.extract_lora_tag("At the pier #LORA Harbor: fog rolls in."),
                         ("At the pier: fog rolls in.", "Harbor"))

    def test_two_tags_remove_only_the_first(self):
        self.assertEqual(scene.extract_lora_tag("The ferry #lora Harbor passes #lora Dusk."),
                         ("The ferry passes #lora Dusk.", "Harbor"))


if __name__ == "__main__":
    unittest.main()

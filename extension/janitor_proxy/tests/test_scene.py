import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import scene

ACTION = ("*She leans against the doorframe and smiles at you slowly.* The rain taps on the "
          "window while she steps closer, her wet hair clinging to her shoulders.")
PLAIN = ("She walks across the quiet room and sits down beside you on the old couch, smiling "
         "warmly while the fire crackles softly in the hearth behind the two of you.")
GREETING_LONG = ("Hello there, traveler, welcome to my little shop on the corner of the street, "
                 "we sell many things and I am happy to show you around, what do you need today?")


class TestSceneTrigger(unittest.TestCase):
    def test_fires_once_when_scene_set(self):
        t = scene.SceneTrigger()
        self.assertIsNone(t.feed(ACTION))
        ready = t.feed("\n\nMore text")
        self.assertEqual(ready.idea, ACTION)

    def test_no_fire_on_greeting_only(self):
        t = scene.SceneTrigger()
        self.assertIsNone(t.feed("Hello there! How are you today?\n\n"))
        self.assertIsNone(t.feed(GREETING_LONG + "\n\n"))

    def test_fires_from_plain_text_when_no_reasoning(self):
        t = scene.SceneTrigger()
        self.assertEqual(t.feed(PLAIN + "\n\n").idea, PLAIN)

    def test_second_scene_in_same_reply_ignored(self):
        t = scene.SceneTrigger()
        self.assertIsNotNone(t.feed(ACTION + "\n\n"))
        self.assertIsNone(t.feed(PLAIN + "\n\n"))

    def test_fires_across_chunk_boundaries(self):
        t = scene.SceneTrigger()
        text = ACTION + "\n\n"
        cut = text.index("doorframe") + 4
        self.assertIsNone(t.feed(text[:cut]))
        self.assertEqual(t.feed(text[cut:]).idea, ACTION)


class TestLoraTag(unittest.TestCase):
    def test_extract_lora_tag_removes_tag_and_returns_alias(self):
        self.assertEqual(scene.extract_lora_tag("Kiss her #lora mai and she smiles"),
                         ("Kiss her and she smiles", "mai"))
        self.assertEqual(scene.extract_lora_tag("Go #lora mai, then rest"), ("Go, then rest", "mai"))
        self.assertEqual(scene.extract_lora_tag("Beach scene #lora Summer-Dress.v2."),
                         ("Beach scene.", "Summer-Dress.v2"))

    def test_alias_is_a_single_token(self):
        text, alias = scene.extract_lora_tag("#lora two words")
        self.assertEqual((text, alias), (" words", "two"))

    def test_no_tag_returns_none(self):
        self.assertEqual(scene.extract_lora_tag("just text"), ("just text", None))


if __name__ == "__main__":
    unittest.main()

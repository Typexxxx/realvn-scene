"""The chat model writes the answer labels of the story tag in double brackets now and then (seen live):
"next=[[kind]] Warm up | [[bold]] Go back". The whole tag stays hidden and the labels are read."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import story

TAG = ("[[story: title=The Crane Arm; next=[[kind]] Warm up indoors | [[bold]] Go back up | [sly] Slip away; "
       "beat=off; chapter=First Days]]")
REPLY = 'She coils it. "Not much longer."\n\n' + TAG


class DoubleBracketLabels(unittest.TestCase):
    def check(self, visible, items):
        self.assertEqual(visible.strip(), 'She coils it. "Not much longer."')
        self.assertEqual(items["next"], ["[kind] Warm up indoors", "[bold] Go back up", "[sly] Slip away"])
        self.assertEqual(items["chapter"], "First Days")

    def test_whole_reply(self):
        self.check(*story.parse_story(REPLY))

    def test_streamed_in_every_piece_size(self):
        for size in (1, 2, 3, 5, 7, 40, len(REPLY)):
            with self.subTest(size=size):
                strip = story.StoryStripper()
                shown = "".join(strip.feed(REPLY[i:i + size]) for i in range(0, len(REPLY), size)) + strip.flush()
                self.check(shown, strip.items)

    def test_double_brackets_outside_the_tag_stay(self):
        self.assertEqual(story.parse_story("A sign says [[closed]] today.")[0], "A sign says [[closed]] today.")

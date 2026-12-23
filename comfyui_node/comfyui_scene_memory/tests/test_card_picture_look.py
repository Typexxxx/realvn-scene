"""Her look comes from the card's picture; a scene picture is not drawn on the room picture.

    python_embeded/python.exe -B ComfyUI/custom_nodes/comfyui_scene_memory/tests/test_card_picture_look.py
"""
import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base
import test_chat_render as chat
from test_vn_moment import MomentWriter, ROOM, WIDE, brief

from smcards import characters, chat_render

CARD_TEXT = "golden eyes, long messy light red hair"
PICTURE = {"appearance": ["long black hair", "blunt bangs", "green eyes", "dark lipstick", "spiked choker"],
           "clothing": ["black corset"]}


def row(source, name="Heather", look=CARD_TEXT, picture=PICTURE):
    ref = {"sha256": "ab" * 32, "source": source, "source_url": "", "model": "m", "description": "",
           "art_style": "", "look": picture}
    return {"name": name, "aliases": [], "tags": "", "look": look, "outfits": {}, "role": "main", "reference": ref}


class PictureWins(unittest.TestCase):
    def test_sheet_uses_the_picture_look_not_the_card_text_for_every_source(self):
        for source in ("janitor", "sillytavern", "chub", "manual"):
            with self.subTest(source):
                sheet = characters.sheet_for("Heather sits on the couch", [row(source)])
                self.assertIn("long black hair", sheet)
                self.assertIn("green eyes", sheet)
                self.assertNotIn("golden eyes", sheet)
                self.assertNotIn("light red hair", sheet)

    def test_card_text_stays_without_a_picture_look(self):
        for picture in ({"appearance": [], "clothing": []}, {}):
            with self.subTest(picture):
                sheet = characters.sheet_for("Heather sits", [row("janitor", picture=picture)])
                self.assertIn("golden eyes", sheet)

    def test_sheet_says_the_picture_look_decides(self):
        sheet = characters.sheet_for("Heather sits", [row("janitor")])
        self.assertIn("reference look (taken from the character", sheet)

    def test_drop_card_looks_replaces_only_a_line_of_a_person_with_a_picture(self):
        line = f"Heather: {CARD_TEXT}; outfit: robe"
        other = "Sadie: short blonde hair"
        idea = f"{line}\n{other}\n\nCurrently: Heather wears a t-shirt"
        out = characters.drop_card_looks(idea, {"Heather": line, "Sadie": other}, [row("janitor")])
        self.assertNotIn("golden eyes", out)
        self.assertIn("Heather\n", out)
        self.assertIn(other, out)  # no picture for Sadie: her own text stays
        self.assertIn("Currently: Heather wears a t-shirt", out)


class LongLine(unittest.TestCase):
    def test_a_600_character_card_line_ends_up_without_the_text_look(self):
        line = "Heather: " + CARD_TEXT + ", " + "pale skin, " * 50 + "; outfit: robe"
        idea = f"{line}\n\nCurrently: Heather wears a t-shirt\n\nThe film plays."
        out = characters.drop_card_looks(idea, {"Heather": line}, [row("janitor")])
        self.assertEqual(out, "Heather\n\nCurrently: Heather wears a t-shirt\n\nThe film plays.")


class MakeScene(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(dir=base.TEMP))

    def make(self, writer, full=None, idea="they kiss in a tavern", **body):
        with mock.patch.object(chat_render, "full_profile_for", return_value=full):
            return asyncio.run(chat_render.make_image(writer, self.folder, {"idea": idea, **body}))

    def test_event_is_one_wide_picture_not_drawn_on_the_room(self):
        for label, full in (("simple", None), ("full", chat.FULL)):
            with self.subTest(label):
                writer = MomentWriter("talk")
                self.make(writer, full, vn={"room": ROOM})
                plan = writer.calls[1][1]
                self.assertNotIn("init_image", plan)
                self.assertEqual({k: plan["render_settings"][k] for k in ("width", "height")}, WIDE)

    def test_forced_event_moment_is_the_same_picture(self):
        writer = MomentWriter("talk")
        result = self.make(writer, idea="Heather is sitting on the couch", vn={"room": ROOM, "moment": "event"})
        self.assertEqual((result["moment"], "init_image" in writer.calls[1][1]), ("event", False))

    def test_card_looks_are_dropped_for_a_character_with_a_picture(self):
        line = f"Heather: {CARD_TEXT}"
        writer = MomentWriter("talk")
        with mock.patch.object(characters, "load_characters", return_value=[row("sillytavern")]):
            self.make(writer, idea=f"{line}\n\nHeather sits on the couch", vn={"room": ROOM}, card_looks={"Heather": line})
        self.assertNotIn("golden eyes", writer.calls[0][1]["idea"])
        self.assertIn("Heather sits on the couch", writer.calls[0][1]["idea"])

    def test_bad_card_looks_are_refused(self):
        for bad in ("x", ["a"], {"a": 1}, {str(i): "x" for i in range(6)}):
            with self.subTest(bad=bad):
                writer = MomentWriter("talk")
                with self.assertRaises(chat_render.Refused) as caught:
                    self.make(writer, card_looks=bad)
                self.assertEqual((caught.exception.status, writer.calls), (400, []))


class WriterRules(unittest.TestCase):
    def test_event_brief_keeps_the_given_pose_and_fills_the_frame(self):
        node, asked = brief(moment="event")
        self.assertIn(node.EVENT_RULE, asked)
        self.assertNotIn(node.EVENT_RULE, brief(moment="talk")[1])


if __name__ == "__main__":
    unittest.main()

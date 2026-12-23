"""What the picture writer is sent: the room as plain words, each person's clothes apart, the scene before the looks."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import proxy  # noqa: E402
import state  # noqa: E402
from test_labels import STORY, Base, block  # noqa: E402

ROOM = ("masterpiece, best quality, score_9, safe, living room, penthouse, wide shot, night, 10:39 pm, "
        "visual novel background, interior, furniture, sofa, coffee table, lamp, dim lighting, cozy atmosphere, "
        "high ceiling, large windows, city lights outside, ocean view, modern design, spacious, clean, quiet, "
        "viewed from visitor perspective, standing height, eye level, static composition. The scene shows an empty "
        "living room within the penthouse at 10:39 PM. The view is wide, resembling a visual-novel background.")


def parsed(body, known=()):
    return state.parse_states(f"[[state:\n{body}\n]]", known)[1]


class TestRoomWords(unittest.TestCase):
    def test_only_the_contents_and_mood_of_the_room_are_sent(self):
        words = proxy._room_words(ROOM).split(", ")
        for kept in ("living room", "penthouse", "night", "sofa", "coffee table", "lamp", "dim lighting",
                     "cozy atmosphere", "large windows", "city lights outside", "ocean view", "quiet"):
            self.assertIn(kept, words)
        text = ", ".join(words)
        for gone in ("masterpiece", "best quality", "score_9", "safe", "wide shot", "10:39", "visual novel",
                     "viewed from", "standing height", "eye level", "composition", "The scene shows", "The view is"):
            self.assertNotIn(gone, text)

    def test_a_room_written_only_as_sentences_is_kept(self):
        self.assertIn("warm little kitchen", proxy._room_words("A warm little kitchen. A kettle sits on the stove."))


class TestEachPersonsClothes(unittest.TestCase):
    HEATHER, MADELINE = "white t-shirt, slipping off one shoulder", "black tank top, jeans, heels"

    def test_a_second_name_on_a_wearing_outfit_or_pose_line_is_the_next_person(self):
        got = parsed(f"visible=Heather, Madeline\nwearing Heather={self.HEATHER}; Madeline={self.MADELINE}\n"
                     "outfit Heather=white t-shirt; Madeline: black tank top\npose Heather=sitting; Madeline=leaning")
        self.assertEqual(got["picture"]["wearing"], {"Heather": self.HEATHER, "Madeline": self.MADELINE})
        self.assertEqual(got["outfits"], {"Heather": "white t-shirt", "Madeline": "black tank top"})
        self.assertEqual(got["poses"], {"Heather": "sitting", "Madeline": "leaning"})

    def test_a_person_only_the_remembered_state_knows(self):
        line = f"wearing Heather={self.HEATHER}; Madeline={self.MADELINE}"
        self.assertEqual(parsed(line, ["Madeline"])["picture"]["wearing"]["Madeline"], self.MADELINE)
        self.assertNotIn("Madeline", parsed(line)["picture"]["wearing"])  # nobody knows the name: one person's words

    def test_a_real_semicolon_stays_in_the_value(self):
        got = parsed("visible=Heather\nwearing Heather=white t-shirt; sleeves rolled up\n"
                     "outfit Heather=white t-shirt; sleeves rolled up")
        self.assertEqual(got["picture"]["wearing"], {"Heather": "white t-shirt; sleeves rolled up"})
        self.assertEqual(got["outfits"], {"Heather": "white t-shirt; sleeves rolled up"})

    def test_two_names_before_one_value_both_wear_it(self):
        got = parsed("wearing Heather, Madeline=matching grey pajamas\noutfit Heather and Madeline=grey pajamas")
        self.assertEqual(got["picture"]["wearing"], dict.fromkeys(("Heather", "Madeline"), "matching grey pajamas"))
        self.assertEqual(got["outfits"], dict.fromkeys(("Heather", "Madeline"), "grey pajamas"))

    def test_the_same_when_the_reply_comes_in_pieces(self):
        stripper = state.StateStripper(["Madeline"])
        text = f"Hi.\n\n[[state:\nwearing Heather={self.HEATHER}; Madeline={self.MADELINE}\n]]"
        for i in range(0, len(text), 7):
            stripper.feed(text[i:i + 7])
        stripper.flush()
        self.assertEqual(stripper.state["picture"]["wearing"]["Madeline"], self.MADELINE)


class TestCardClothes(unittest.TestCase):
    """A dressed person's card look keeps no clothing sentence (the state or Wearing line says what she wears)."""
    MADELINE = ("5'8\", voluptuous mature body, narrow waist. Half lidded blue eyes. Light blonde long hair swept over one "
                "shoulder. Tight tank tops and shorts at home.")

    def lines(self, appearance=MADELINE, **extra):
        card = proxy.CharacterCard(name="Madeline", appearance=appearance, outfit="black dress", traits="")
        return proxy._card_lines(card, None, **extra)["Madeline"]

    def test_a_dressed_person_keeps_no_clothing_sentence_of_the_card_look(self):
        line = self.lines(worn=["Madeline"])
        for gone in ("tank", "shorts", "outfit:"):
            self.assertNotIn(gone, line)
        for kept in ("blue eyes", "blonde long hair", "narrow waist"):
            self.assertIn(kept, line)

    def test_only_the_clothing_clause_goes_when_a_line_mixes_both(self):
        line = self.lines("Green eyes; wears red heels; long hair\nWearing a hoodie.", worn=["Madeline"])
        self.assertIn("Green eyes", line)
        self.assertIn("long hair", line)
        for gone in ("heels", "hoodie"):
            self.assertNotIn(gone, line)

    def test_a_comma_look_loses_only_the_clothing_part(self):
        line = self.lines("long red hair, green eyes, wearing a white dress, tall", worn=["Madeline"])
        for kept in ("long red hair", "green eyes", "tall"):
            self.assertIn(kept, line)
        self.assertNotIn("dress", line)
        self.assertNotIn("wearing", line)

    def test_words_that_only_look_like_clothes_stay(self):
        for part in ("top-heavy figure", "hair in a top knot", "head over heels", "well dressed", "thick coat of fur"):
            self.assertIn(part, self.lines(f"green eyes, {part}, tall", worn=["Madeline"]), part)

    def test_a_person_who_is_not_dressed_by_the_scene_keeps_the_whole_look(self):
        line = self.lines()
        self.assertIn("Tight tank tops and shorts at home.", line)
        self.assertIn("outfit: black dress", line)


class TestInTheRequest(Base):
    async def test_the_remembered_names_split_the_line_and_the_scene_comes_before_the_looks(self):
        await self.vn()
        await self.send(STORY + block(extra="\noutfit Madeline=black tank top"))
        both = "white t-shirt; Madeline=black tank top, jeans"
        await self.send(STORY + block(visible="Heather, Madeline", wearing=both))
        idea = self.pictures()[-1]["idea"]
        self.assertIn("Wearing: Heather: white t-shirt\n", idea)
        self.assertIn("Wearing: Madeline: black tank top, jeans", idea)
        self.assertLess(idea.index("The final moment"), idea.index("Heather: Long black hair"))
        self.assertLess(idea.index("Heather: Long black hair"), idea.index("Room:"))


if __name__ == "__main__":
    unittest.main()

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cards


def read_persona(body):
    text = f"<Mara's Persona>{body}</Mara's Persona>"
    return cards.read_card([{"role": "system", "content": text}])


class TestCardLayouts(unittest.TestCase):
    def test_persona_without_appearance_keeps_other_fields(self):
        card = read_persona("Backstory:\nA retired pilot.\nClothes: canvas coat\nTags: patient")
        self.assertEqual(card, cards.CharacterCard("Mara", "", "canvas coat", "patient"))

    def test_blank_lines_inside_sections_preserve_field_order(self):
        card = read_persona(
            "Appearance:\n\n  Gray hair  \n \t\nLined face\n\n\n"
            "Personality:\n\nCurious\n  \nPatient\n\nLikes:\nFlying"
        )
        self.assertEqual(card.appearance, "Gray hair; Lined face")
        self.assertEqual(card.traits, "Curious; Patient")

    def test_windows_line_endings_in_labelled_card(self):
        text = "Name: Mara\r\nAppearance: gray hair\r\nOutfit: flight suit\r\nTraits: patient\r\n"
        card = cards.read_card([{"role": "system", "content": text}])
        self.assertEqual(card, cards.CharacterCard("Mara", "gray hair", "flight suit", "patient"))

    def test_windows_line_endings_in_persona_sections(self):
        card = read_persona("Appearance:\r\nGray hair\r\nOutfit: flight suit\r\nPersonality:\r\nPatient\r\n")
        self.assertEqual(card, cards.CharacterCard("Mara", "Gray hair", "flight suit", "Patient"))

    def test_long_persona_fields_each_keep_their_first_1500_characters(self):
        appearance = "silver hair " * 140
        outfit = "canvas coat " * 140
        traits = "resourceful " * 140
        card = read_persona(f"Appearance:\n{appearance}\nOutfit: {outfit}\nPersonality:\nTags: {traits}")
        self.assertEqual(card.appearance, appearance[:1500])
        self.assertEqual(card.outfit, outfit[:1500])
        self.assertEqual(card.traits, traits[:1500])

    def test_both_clothing_labels_are_excluded_from_persona_appearance(self):
        for label in ("Outfit", "Clothes"):
            with self.subTest(label=label):
                card = read_persona(f"Appearance:\nGray hair\n{label}: canvas coat\nLined face")
                self.assertEqual((card.appearance, card.outfit), ("Gray hair; Lined face", "canvas coat"))

    def test_inline_appearance_label_inside_persona(self):
        card = read_persona("Appearance: long dark purple hair, violet eyes\nBackstory:\nA maid.")
        self.assertEqual(card.appearance, "long dark purple hair, violet eyes")

    def test_unknown_persona_layout_keeps_whole_block_as_look(self):
        # Seen live: Odette's card matched the persona block but no layout, so the look was lost.
        body = "\n[Odette is a tall maid with long dark purple hair and violet eyes.]\n"
        self.assertEqual(read_persona(body).appearance, body.strip())

    def test_tags_before_personality_still_supply_traits(self):
        card = read_persona("Tags: patient, observant\nPersonality:\nQuiet under pressure")
        self.assertEqual(card.traits, "patient, observant")


if __name__ == "__main__":
    unittest.main()

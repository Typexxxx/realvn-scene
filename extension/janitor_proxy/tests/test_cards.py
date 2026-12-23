import asyncio
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cards

LABELLED = "Name: Lyra\nAppearance: silver hair, green eyes\nClothes: black dress\nPersonality: shy and kind"
UNLABELLED = ("Lyra is a quiet elf with silver hair and green eyes. Lyra wears a black dress. "
              "She likes tea, and Lyra never speaks loudly.")


def sysmsg(text):
    return [{"role": "system", "content": text}, {"role": "user", "content": "hi"}]


class TestReadCard(unittest.TestCase):
    def test_read_card_extracts_name_and_look(self):
        card = cards.read_card(sysmsg(LABELLED))
        self.assertEqual((card.name, card.appearance, card.outfit, card.traits),
                         ("Lyra", "silver hair, green eyes", "black dress", "shy and kind"))

    def test_no_labelled_name_returns_none(self):
        self.assertIsNone(cards.read_card(sysmsg(UNLABELLED)))
        self.assertIsNone(cards.read_card(sysmsg("Appearance: silver hair\nClothes: dress")))

    def test_labelled_name_without_look_uses_whole_text(self):
        text = "Name: Lyra\nShe is a quiet elf."
        card = cards.read_card(sysmsg(text))
        self.assertEqual((card.name, card.appearance), ("Lyra", text))

    def test_no_system_message_returns_none(self):
        self.assertIsNone(cards.read_card([{"role": "user", "content": LABELLED}]))
        self.assertIsNone(cards.read_card([]))

    def test_malformed_card_returns_none_not_crash(self):
        for bad in (None, ["a", "b"], 5, "", "no name here at all", "x" * 1_000_000):
            self.assertIsNone(cards.read_card(sysmsg(bad)), repr(bad)[:20])
        self.assertIsNone(cards.read_card("not a list"))
        self.assertIsNone(cards.read_card([None, 3]))

    def test_fields_are_trimmed(self):
        card = cards.read_card(sysmsg("Name: Lyra\nAppearance: " + "a" * 5000))
        self.assertEqual(len(card.appearance), 1500)


PERSONA = (
    "<Lyra's Persona>Backstory:\nShe is a thief.\n<Lyra>\nLyra name: Lyra\n\nAppearance:\n\n"
    "Hair: Silver, long\n\nEyes: Green\n\nOutfit: Black cloak\n\nExtra Details: Smells of rain\n\n"
    "Personality:\n\nBold: acts first\n\nTags: bold, sly\n\nLikes:\n\nTea\n</Lyra></Lyra's Persona>\n"
    "<Scenario>Scenario: Lyra meets Tom in a bar.</Scenario>\n<UserPersona>Tom is tall.\nHair: Red\n</UserPersona>"
)


class TestPersonaLayout(unittest.TestCase):
    def test_persona_block_fields(self):
        card = cards.read_card(sysmsg(PERSONA))
        self.assertEqual(card.name, "Lyra")
        self.assertEqual(card.appearance, "Hair: Silver, long; Eyes: Green; Extra Details: Smells of rain")
        self.assertEqual(card.outfit, "Black cloak")
        self.assertEqual(card.traits, "bold, sly")

    def test_traits_fall_back_to_personality_block(self):
        card = cards.read_card(sysmsg(PERSONA.replace("Tags: bold, sly\n\n", "")))
        self.assertEqual(card.traits, "Bold: acts first")

    def test_nothing_read_from_user_persona_or_scenario(self):
        card = cards.read_card(sysmsg(PERSONA))
        for field in (card.appearance, card.outfit, card.traits):
            self.assertNotIn("Tom", field)
            self.assertNotIn("Red", field)

    def test_persona_tag_wins_over_name_label(self):
        card = cards.read_card(sysmsg("Name: Wrong\n" + PERSONA))
        self.assertEqual(card.name, "Lyra")

    def test_read_card_from_a_janitor_request_body(self):
        path = Path(__file__).resolve().parent / "fixtures" / "janitor_1.json"
        body = json.loads(path.read_text(encoding="utf-8"))
        card = cards.read_card(body["messages"])
        self.assertEqual(card.name, "Maya")
        self.assertIn("Pink", card.appearance)
        self.assertIn("hoodie", card.outfit)
        self.assertNotIn("Outfit", card.appearance)
        for field in (card.appearance, card.outfit, card.traits):
            self.assertNotIn("Kai stands", field)
            self.assertNotIn("Scenario", field)
            self.assertLessEqual(len(field), 1500)


PROLOGUE = "> prologue *Sunlight filters through the maid uniform on the bed.*\nShe stirs.\n\n"
LOOK = "Silver hair, green eyes\nOutfit: black cloak\nTall"


def persona(body):
    return sysmsg("<Ode's Persona>" + body + "</Ode's Persona>")


class TestAppearanceHeadings(unittest.TestCase):
    def test_heading_forms_found_after_prologue(self):
        for head in ("APPEARANCE", "Appearance:", "> appearance", "## Appearance", "[Appearance]",
                     "**Appearance**", "Looks:", "Physical appearance:", "Physical Description"):
            with self.subTest(head=head):
                card = cards.read_card(persona(PROLOGUE + head + "\n" + LOOK + "\n\nPERSONALITY\nShy"))
                self.assertEqual(card.appearance, "Silver hair, green eyes; Tall")
                self.assertEqual(card.outfit, "black cloak")

    def test_no_section_skips_prologue_in_fallback(self):
        card = cards.read_card(persona(PROLOGUE + "\n> scenario\nA bar.\n\nSilver hair, green eyes"))
        self.assertEqual(card.appearance, "Silver hair, green eyes")
        self.assertNotIn("maid", card.appearance)


class TestSync(unittest.TestCase):
    def test_sync_posts_to_loopback_only(self):
        calls = []

        async def comfy(method, path, body):
            calls.append((method, path, body))
            return {"id": "Lyra"}

        card = cards.CharacterCard("Lyra", "silver hair", "dress", "shy")
        self.assertEqual(asyncio.run(cards.sync_character(comfy, card)), "Lyra")
        self.assertEqual(calls, [("POST", "/scene-memory/characters/import",
                                  {"name": "Lyra", "appearance": "silver hair", "outfit": "dress", "traits": "shy"})])


if __name__ == "__main__":
    unittest.main()

"""Bridge: the right person's look from a card with several people, the shot item of the hidden
tag, the view line, and one full picture whose room is words only. Fake scene memory node only; neutral texts."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cards
import proxy
import state
from test_proxy_regen import FWD
from test_proxy_vn_layers import BODY, LayerBase
from test_scene_poses import PoseBase, SANA

PERSONA = (
    "<Heather 's Persona><Others>\nKenzie: age=(19); a friend\n</Others>\n"
    "<Sadie>\nGeneral Info:\nAge: 20\n\nAppearance:\n\nShort blonde hair, blue eyes, freckles\n\nPersonality:\n\nShy\n</Sadie>\n"
    "<Heather>\nGeneral Info:\nAge: 21\n\nAppearance:\n\nLong black hair, green eyes, spiked choker\n\n"
    "Outfit: plain white t-shirt\n\nPersonality:\n\nBold\n</Heather></Heather 's Persona>")


def sysmsg(text):
    return [{"role": "system", "content": text}, {"role": "user", "content": "hi"}]


class TestPeopleOfACard(unittest.TestCase):
    def test_the_cards_own_block_gives_the_look_not_the_first_one(self):
        card = cards.read_card(sysmsg(PERSONA))
        self.assertIn("black hair", card.appearance)
        self.assertNotIn("blonde", card.appearance)
        self.assertEqual(card.outfit, "plain white t-shirt")
        self.assertIn("blonde", card.people["Sadie"][0])

    def test_no_block_for_the_card_name_gives_no_look_not_a_wrong_one(self):
        card = cards.read_card(sysmsg(PERSONA.replace("Heather 's Persona", "Mallory's Persona")))
        self.assertEqual((card.name, card.appearance, card.outfit), ("Mallory", "", ""))
        self.assertIn("Sadie", card.people)

    def test_a_short_name_matches_its_longer_block(self):
        card = cards.read_card(sysmsg("<Ode's Persona><Odette>\nAppearance:\n\nRed cloak\n</Odette></Ode's Persona>"))
        self.assertEqual(card.appearance, "Red cloak")

    def test_single_block_card_reads_as_before(self):
        card = cards.read_card(sysmsg("<Lyra's Persona><Lyra>\nAppearance:\n\nHair: Silver\n</Lyra></Lyra's Persona>"))
        self.assertEqual((card.appearance, card.people), ("Hair: Silver", {"Lyra": ("Hair: Silver", "", "")}))

    def test_sillytavern_and_chub_text_split_the_same_way(self):
        for source, text in (("sillytavern", PERSONA.split("<Others>")[1].split("</Others>")[1].replace("</Heather 's Persona>", "")),
                             ("chub", "<Sadie>\nAppearance: Short blonde hair\n</Sadie>\n<Heather>\nAppearance: Long black hair\n</Heather>")):
            with self.subTest(source):
                card = cards.card_from_text("Heather", text, "bold")
                self.assertIn("black hair", card.appearance)
                self.assertNotIn("blonde", card.appearance)
                self.assertEqual(card.traits, "bold")

    def test_plain_description_is_the_look_as_before(self):
        self.assertEqual(cards.card_from_text("Sana", "tall, silver hair", "p").appearance, "tall, silver hair")


class TestIdeaPeople(unittest.TestCase):
    def setUp(self):
        self.card = cards.read_card(sysmsg(PERSONA))

    def test_each_person_in_the_state_gets_their_own_look(self):
        cur = {"outfits": {"Heather": "t-shirt", "Sadie": "hoodie"}, "place": "Den"}
        idea = proxy._idea("They talk.", "hi", self.card, cur)
        lines = idea.split("\n\n")[0].split("\n")
        self.assertTrue(lines[0].startswith("Heather: Long black hair"), lines)
        sadie = next(line for line in lines if line.startswith("Sadie:"))
        self.assertIn("blonde", sadie)
        self.assertNotIn("black hair", sadie)
        self.assertEqual(sum("blonde" in line for line in lines), 1)

    def test_a_person_without_a_look_is_not_given_anothers(self):
        idea = proxy._idea("They talk.", "hi", self.card, {"outfits": {"Heather": "t", "Tom": "coat"}})
        self.assertNotIn("Tom:", idea)
        self.assertNotIn("blonde", idea)

    def test_a_speaker_line_names_a_person_too(self):
        idea = proxy._idea("Sadie: hello there.", "hi", self.card, None)
        self.assertIn("Sadie: Short blonde hair", idea)

    def test_a_card_without_a_look_sends_the_name_only(self):
        card = cards.read_card(sysmsg(PERSONA.replace("Heather 's Persona", "Mallory's Persona")))
        self.assertTrue(proxy._idea("s", "u", card, None).startswith("Mallory\n\n"))

    def test_card_look_lines_are_listed_for_the_node(self):
        got = proxy._card_looks(self.card, {"outfits": {"Sadie": "x"}}, "")
        self.assertEqual(set(got), {"Heather", "Sadie"})
        self.assertTrue(got["Heather"].startswith("Heather: Long black hair"))
        self.assertIn(got["Sadie"], proxy._idea("s", "u", self.card, {"outfits": {"Sadie": "x"}}))


class TestShotItem(unittest.TestCase):
    def test_shot_is_read_and_capped_at_25_words(self):
        long = " ".join(f"w{i}" for i in range(40))
        got = state.parse_states(f"[[state: pose Sana=lying; shot={long}; place=Den]]")[1]
        self.assertEqual((got["poses"], got["place"]), ({"Sana": "lying"}, "Den"))
        self.assertEqual(got["shot"].split(), long.split()[:25])

    def test_the_instruction_asks_for_position_and_view_not_the_old_shot(self):
        for poses in (True, False):
            asked = state.instruction({}, poses=poses)
            self.assertNotIn("shot=", asked)
            self.assertIn("position=", asked)
            self.assertIn("view=", asked)

    def test_the_view_line_uses_the_shot_in_first_person(self):
        line = state.view_line({"shot": "on the couch, she sits in my lap, dim lamp"}, "Sana", "go on")
        self.assertIn("on the couch, she sits in my lap, dim lamp", line)
        self.assertRegex(line, r"(?i)first.person")
        self.assertRegex(line, r"(?i)face is never shown")

    def test_without_a_shot_it_is_built_from_pose_and_place_close(self):
        line = state.view_line({"poses": {"Sana": "lying"}, "place": "Den"}, "Sana", "go on")
        self.assertRegex(line, r"Sana is lying in the Den")
        self.assertRegex(line, r"(?i)close")

    def test_a_view_the_player_asks_for_wins(self):
        line = state.view_line({"shot": "x"}, "Sana", "Show it over the shoulder, please")
        self.assertNotRegex(line, r"(?i)first.person")
        self.assertRegex(line, r"(?i)asks for")

    def test_room_words_drop_the_empty_room_tags(self):
        self.assertEqual(proxy._room_words("no humans, scenery, cozy den, couch, solo"), "cozy den, couch")


class TestFlow(PoseBase):
    async def test_a_pose_picture_has_the_shot_the_room_words_and_the_card_looks(self):
        await self.turn("[[state: outfit Sana=white t-shirt; pose Sana=sitting; shot=lap view, she sits facing me; "
                        "place=Living room; time=evening]]\n" + BODY)
        body = self.comfy.makes()[2][2]
        self.assertEqual(body["vn"], {"room": "wide_1.png", "moment": "event"})
        self.assertIn("lap view, she sits facing me", body["idea"])
        self.assertIn("Sana is sitting in the Living room", body["idea"])
        self.assertIn("Room: prompt of make 1", body["idea"])
        self.assertLessEqual(len(body["idea"]), 1500)

    async def test_a_pose_picture_without_a_shot_gets_a_close_built_one(self):
        await self.turn("[[state: outfit Sana=white t-shirt; pose Sana=lying; place=Living room; time=evening]]\n" + BODY)
        self.assertRegex(self.comfy.makes()[2][2]["idea"], r"View: .*Sana is lying in the Living room.*close")

    async def test_an_old_shot_is_not_reused_by_a_reply_without_one(self):
        await self.turn("[[state: pose Sana=sitting; shot=old view of the lamp; place=Living room]]\n" + BODY)
        await self.turn("[[state: pose Sana=lying; place=Living room]]\n" + BODY, n=2)
        self.assertNotIn("old view of the lamp", self.comfy.makes()[-1][2]["idea"])

    async def test_a_word_rule_event_is_the_same_picture(self):
        self.comfy.moment = "event"
        await self.turn("[[state: outfit Sana=white t-shirt; pose Sana=standing; shot=we hug at the door; place=Living room]]\n" + BODY)
        body = next(m[2] for m in self.comfy.makes() if m[2].get("vn", {}).get("skip_talk"))
        self.assertIn("View:", body["idea"])
        self.assertIn("we hug at the door", body["idea"])
        self.assertIn("Room:", body["idea"])

    async def test_the_node_is_told_the_card_look_lines(self):
        await self.turn("[[state: outfit Sana=white t-shirt; pose Sana=sitting; place=Living room]]\n" + BODY)
        self.assertEqual(self.comfy.makes()[2][2]["card_looks"], {"Sana": "Sana: d"})


CARD = PERSONA.replace("Short blonde hair, blue eyes, freckles", "Long messy light red hair, golden eyes")


class TestRealScene(LayerBase):
    """The user's failed scene in neutral words: a card with several people, only Heather and the player here."""

    async def ask(self, pose, shot, user):
        await self.vn()
        tag = (f"[[state: outfit Heather=plain white t-shirt, one side off her shoulder; pose Heather={pose}; shot={shot}; "
               "place=Living room; time=night]]\n")
        self.reply = tag + BODY
        msgs = [{"role": "system", "content": CARD}, {"role": "user", "content": user}]
        r = await self.client.post("/v1/chat/completions", headers=FWD, json={"messages": msgs})
        self.assertEqual(r.status, 200)
        return self.comfy.makes()[2][2]  # room, talk check, the one full picture

    def check_person(self, idea):
        self.assertIn("Heather: Long black hair, green eyes, spiked choker", idea)
        self.assertNotIn("golden", idea)
        self.assertNotIn("light red", idea)
        self.assertIn("plain white t-shirt", idea)
        self.assertNotRegex(idea, r"(?i)kneel|on the floor")

    async def test_on_the_players_lap_survives_to_the_prompt(self):
        body = await self.ask("sitting", "I sit on the couch, film light only; she sits on my lap, back to my chest, "
                              "head leaning back on my shoulder, face turned to me", "Show it over her shoulder, close")
        idea = body["idea"]
        self.check_person(idea)
        self.assertIn("Heather is sitting in the Living room", idea)
        for part in ("she sits on my lap", "head leaning back on my shoulder", "one side off her shoulder", "film light"):
            self.assertIn(part, idea)
        self.assertRegex(idea, r"(?i)asks for: over her shoulder")
        self.assertNotRegex(idea, r"(?i)beside|next to")
        self.assertEqual(body["vn"]["moment"], "event")

    async def test_lying_on_the_couch_second_case(self):
        body = await self.ask("lying", "we lie on our sides on the couch, her back to me, she looks back over her shoulder, "
                              "TV light in the dark", "Show it over her shoulder, please")
        idea = body["idea"]
        self.check_person(idea)
        self.assertIn("Heather is lying in the Living room", idea)
        self.assertIn("her back to me", idea)
        self.assertRegex(idea, r"(?i)asks for")  # the player's own view wins
        self.assertEqual(body["vn"]["moment"], "event")
        self.assertEqual(body["card_looks"], {"Heather": idea.split("\n")[0]})



class TestLongIdea(LayerBase):
    async def test_card_line_outfit_shot_and_scene_start_all_arrive_in_a_long_request(self):
        long_look = "Long black hair, green eyes, spiked choker, " + "pale skin, " * 50  # a 600-character card line
        card = CARD.replace("Long black hair, green eyes, spiked choker", long_look)
        await self.vn()
        scene = "The film plays on the TV in the dark living room. " + "Slow words follow. " * 150
        self.reply = ("[[state: outfit Heather=plain white t-shirt; pose Heather=sitting; shot=she sits on my lap, head back on my "
                      "shoulder; place=Living room; time=night]]\n" + scene)
        msgs = [{"role": "system", "content": card}, {"role": "user", "content": "Show it over her shoulder " * 20}]
        r = await self.client.post("/v1/chat/completions", headers=FWD, json={"messages": msgs})
        self.assertEqual(r.status, 200)
        body = self.comfy.makes()[2][2]
        idea, line = body["idea"], body["card_looks"]["Heather"]
        self.assertGreater(len(line), 500)
        self.assertIn(line, idea)  # the whole line, so the node can find it and swap in the picture's look
        self.assertIn("Currently: Heather wears plain white t-shirt", idea)
        self.assertIn("she sits on my lap, head back on my shoulder", idea)
        self.assertIn("The film plays on the TV", idea)
        self.assertLessEqual(len(idea), 4000)  # the node's limit


if __name__ == "__main__":
    unittest.main()

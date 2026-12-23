"""Labelled parts: the bridge labels what goes out with the player's message, the chat model ends its reply
with one hidden labelled block, and the picture part of that block is the one source for the picture writer.
Fake scene memory node only; neutral texts."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import face
import proxy
import state
from test_proxy_regen import FWD
from test_proxy_vn_layers import LayerBase
from test_card_looks_and_shot import CARD

USER = "Put the film on and stay with me."
EARLY = ("*Heather stands in the kitchen, stirring a mug of cocoa while she tells you that Sadie phoned earlier about "
         "the weekend and will not come over tonight after all.*")
LATE = "*Later she settles onto your lap and leans back while the film plays.*"
STORY = EARLY + "\n\n" + LATE
LAP = ("Heather sits on the viewer's lap, leaning back with her head on the viewer's shoulder")


def block(picture="scene", visible="Heather", position=LAP, wearing="white t-shirt slipping off one shoulder",
          face_name="love", extra="", scene="same", view="from the user's eyes", pose="sitting", outfit="white t-shirt",
          close=True):
    lines = [f"scene={scene}", f"picture={picture}", f"visible={visible}", f"position={position}",
             f"wearing Heather={wearing}", "setting=on the couch in front of the television", "light=only the TV's light",
             f"view={view}", f"face={face_name}", f"outfit Heather={outfit}", f"pose Heather={pose}",
             "place=living room", "time=night", "present=Heather"]
    return "\n\n[[state:\n" + "\n".join(lines) + extra + ("\n]]" if close else "\n")


HIDDEN = ("[[", "]]", "state:", "picture=", "position=", "wearing ", "visible=", "face=", "present=", "setting=")


def stripped(pieces):
    s = state.StateStripper()
    out = "".join(s.feed(p) for p in pieces) + s.flush()
    return out, s.state


def every_split(text, size):
    return [text[i:i + size] for i in range(0, len(text), size)]


class TestBlock(unittest.TestCase):
    def test_the_block_gives_picture_face_scene_and_state(self):
        text, got = state.parse_states("Hi." + block())
        self.assertEqual(text.strip(), "Hi.")
        self.assertEqual(got["picture"], {
            "kind": "scene", "visible": ["Heather"], "position": LAP,
            "wearing": {"Heather": "white t-shirt slipping off one shoulder"},
            "setting": "on the couch in front of the television", "light": "only the TV's light",
            "view": "from the user's eyes"})
        self.assertEqual((got["face"], got["scene"], got["present"]), ("love", "same", "Heather"))
        self.assertEqual((got["outfits"], got["poses"], got["place"], got["time"]),
                         ({"Heather": "white t-shirt"}, {"Heather": "sitting"}, "living room", "night"))

    def test_kind_and_visible_are_read_in_plain_forms(self):
        for said, kind in (("talk", "talk"), ("just talking", "talk"), ("full scene", "scene"), ("Scene", "scene")):
            self.assertEqual(state.parse_states(f"[[state: picture={said}]]")[1]["picture"]["kind"], kind, said)
        got = state.parse_states("[[state: picture=scene; visible=Heather, Sadie and Kenzie]]")[1]
        self.assertEqual(got["picture"]["visible"], ["Heather", "Sadie", "Kenzie"])
        for nobody in ("none", "nobody", "no one"):
            self.assertEqual(state.parse_states(f"[[state: visible={nobody}]]")[1]["picture"]["visible"], [], nobody)

    def test_a_copied_template_is_not_taken_as_a_fact(self):
        _, got = state.parse_states("[[state:\nscene=<new or same>\npicture=<talk or scene>\nposition=<pose and place>\n"
                                    "wearing <name>=<clothes>\noutfit <name>=<clothes>\nplace=hall\n]]")
        self.assertEqual(got, {"place": "hall"})

    def test_a_semicolon_or_a_wrapped_line_stays_with_its_item(self):
        _, got = state.parse_states("[[state:\nposition=she sits on the couch; knees drawn up\nand leans on the arm\n]]")
        self.assertEqual(got["picture"]["position"], "she sits on the couch; knees drawn up; and leans on the arm")

    def test_old_tags_still_read_and_give_no_picture_part(self):
        _, got = state.parse_states("[[state: outfit Sana=coat; pose Sana=sitting; shot=by the lamp; place=den]]")
        self.assertEqual(got, {"outfits": {"Sana": "coat"}, "poses": {"Sana": "sitting"}, "shot": "by the lamp",
                               "place": "den"})

    def test_only_a_picture_part_with_kind_and_position_counts(self):
        good = state.parse_states(block())[1]
        self.assertEqual(state.good_picture(good), good["picture"])
        self.assertIsNone(state.good_picture(None))
        self.assertIsNone(state.good_picture({"place": "den"}))
        self.assertIsNone(state.good_picture(state.parse_states("[[state: picture=scene; visible=Heather]]")[1]))
        self.assertIsNone(state.good_picture(state.parse_states("[[state: position=she sits]]")[1]))
        self.assertIsNotNone(state.good_picture(state.parse_states("[[state: picture=scene; visible=none]]")[1]))

    def test_picture_parts_are_never_saved_as_state(self):
        states = state.ChatStates("")
        states.update("k", state.parse_states(block())[1])
        self.assertEqual(set(states.get("k")), {"outfits", "poses", "place", "time", "present"})


class TestNothingReachesTheScreen(unittest.TestCase):
    def check(self, reply, story_text, position=LAP):
        for size in (1, 2, 3, 5, 7, 11, 40, len(reply)):
            out, got = stripped(every_split(reply, size))
            self.assertEqual(out.strip(), story_text.strip(), f"size {size}")
            self.assertEqual((got or {}).get("picture", {}).get("position"), position, f"size {size}")
        out, got = state.parse_states(reply)
        self.assertEqual(out.strip(), story_text.strip())
        self.assertEqual((got or {}).get("picture", {}).get("position"), position)

    def test_a_closed_block(self):
        self.check(STORY + block(), STORY)

    def test_a_block_the_model_never_closed(self):
        self.check(STORY + block(close=False), STORY)

    def test_a_block_with_a_single_bracket_closer(self):
        self.check(STORY + block(close=False) + "]", STORY)

    def test_a_block_in_a_code_fence(self):
        self.check(STORY + "\n\n```\n" + block().strip() + "\n```", STORY)

    def test_a_block_without_its_brackets(self):
        bare = block().replace("[[state:\n", "").replace("\n]]", "")
        self.check(STORY + bare, STORY)
        self.check(STORY + "\n\nstate:\n" + bare.strip(), STORY)

    def test_an_unclosed_block_at_the_start_keeps_the_story(self):
        self.check(block(close=False).strip() + "\n\n" + STORY, STORY)

    def test_a_block_before_the_story_tag_leaves_the_story_tag_to_its_stripper(self):
        out, got = stripped([STORY + block(close=False) + "[[story: title=Home]]"])
        self.assertEqual(out.strip(), STORY + "\n\n[[story: title=Home]]")

    def test_a_half_written_block_shows_nothing_and_gives_no_picture(self):
        for cut in ("\n\n[[", "\n\n[[sta", "\n\n[[state:\nscene=same\npicture=scene\nvisible=Heather\nposition=Heather si"):
            out, got = stripped(every_split(STORY + cut, 4))
            self.assertNotIn("picture", out, cut)
            self.assertIsNone(state.good_picture(got), cut)
            self.assertTrue(out.startswith(STORY), cut)

    def test_a_status_panel_of_the_story_before_the_block_stays_whole(self):
        panel = "She waves.\n\n```\nMood: calm\n```"
        self.check(panel + block(), panel)

    def test_ordinary_story_text_is_not_held_or_eaten(self):
        for text in ("Picture this: a quiet room.\nScene after scene rolls past.\n\nState your name. [laughs]",
                     "```\ncode\n```\nand on.", "She points at [the door] and waits."):
            for size in (1, 4, 100):
                self.assertEqual(stripped(every_split(text, size))[0], text, (size, text))
            self.assertEqual(state.parse_states(text), (text, None))


class TestInstruction(unittest.TestCase):
    def test_it_labels_the_scene_now_and_the_block_to_fill_in(self):
        first = state.instruction({})
        self.assertNotIn("[Scene now]", first)
        for part in ("[How to answer]", "[[state:", "picture=", "visible=", "position=", "wearing ", "setting=",
                     "light=", "view=", "face=", "scene=", "present=", "]]", "FINAL moment", "end of your reply"):
            self.assertIn(part, first)
        later = state.instruction({"outfits": {"Heather": "coat"}, "poses": {"Heather": "sitting"}, "place": "den",
                                   "time": "night", "present": "Heather, Sadie"}, poses=True)
        now = later.split("[How to answer]")[0]
        for part in ("[Scene now]", "outfit Heather=coat", "pose Heather=sitting", "place=den", "time=night",
                     "present=Heather, Sadie"):
            self.assertIn(part, now)

    def test_without_faces_no_face_is_asked(self):
        self.assertNotIn("face=", state.instruction({}, faces=False))


class Base(LayerBase):
    """One chat on a card with several people."""

    async def send(self, reply=None, user=USER, history=(), stream=False, size=9):
        self.reply = reply if reply is not None else STORY + block()
        self.stream_pieces = every_split(self.reply, size) if stream else None
        msgs = [{"role": "system", "content": CARD}, {"role": "user", "content": "hi"}, *history,
                {"role": "assistant", "content": "a"}, {"role": "user", "content": user}]
        r = await self.client.post("/v1/chat/completions", headers=FWD, json={"messages": msgs, "stream": stream})
        self.assertEqual(r.status, 200)
        if not stream:
            return self.content(await r.json()).split("\n\n![scene]")[0]  # without the picture link
        raw = (await r.read()).decode()
        return "".join(json.loads(line[5:])["choices"][0]["delta"].get("content", "")
                       for line in raw.splitlines() if line.startswith("data:") and "[DONE]" not in line)

    def bodies(self):
        return [m[2] for m in self.comfy.makes()]

    def pictures(self):
        """The writer requests that draw this turn (not the saved room)."""
        return [b for b in self.bodies() if not b["idea"].startswith("An empty ")]

    def asked(self):
        return self.payloads[-1]["messages"][-1]["content"]


class TestMainCase(Base):
    def check_lap_picture(self, idea):
        for part in ("sits on the viewer's lap", "head on the viewer's shoulder",
                     "white t-shirt slipping off one shoulder", "couch", "only the TV's light", "from the user's eyes",
                     "First-person view", "Heather: Long black hair, green eyes, spiked choker"):
            self.assertIn(part, idea)
        for part in ("kitchen", "Sadie", "cocoa", "blonde", "golden", USER, "Currently:", "Heather is sitting in",
                     "film plays"):
            self.assertNotIn(part, idea)

    async def test_in_visual_novel_mode_the_writer_gets_only_the_final_moment(self):
        await self.vn()
        shown = await self.send()
        self.assertEqual(shown.strip(), STORY)
        (body,) = self.pictures()  # one full picture, no sprite
        self.assertEqual(body["vn"]["moment"], "event")
        self.check_lap_picture(body["idea"])
        self.assertIn("Room: prompt of make 1", body["idea"])
        self.assertNotIn("Heather: Long black hair, green eyes, spiked choker; outfit", body["idea"])
        self.assertEqual(body["card_looks"], {"Heather": "Heather: Long black hair, green eyes, spiked choker"})
        self.assertIn(body["card_looks"]["Heather"], body["idea"])  # the node can swap the line for the picture's look
        self.assertEqual((await self.last())["layer"], "full")

    async def test_in_chat_mode_too(self):
        await self.send()
        (body,) = self.bodies()
        self.assertNotIn("vn", body)
        self.check_lap_picture(body["idea"])

    async def test_streamed_in_small_pieces_nothing_hidden_is_shown(self):
        await self.vn()
        for size in (1, 7):
            shown = await self.send(STORY + block(extra=f"\nnote{size}=x"), stream=True, size=size,
                                    history=[{"role": "user", "content": f"size {size}"}])
            self.assertEqual(shown.strip().split("![")[0].strip(), STORY)
            for part in HIDDEN:
                self.assertNotIn(part, shown)
        self.check_lap_picture(self.pictures()[0]["idea"])


class TestKinds(Base):
    async def test_just_talking_keeps_the_sprite(self):
        await self.vn()
        stands = block("talk", position="Heather stands by the couch facing the viewer", pose="standing",
                       wearing="white t-shirt", face_name="joy")
        await self.send(STORY + stands)
        makes = self.bodies()  # room, talk check, base sprite
        self.assertEqual(len(makes), 3)
        self.assertEqual(makes[1]["vn"], {"room": "wide_1.png", "moment": "talk", "skip_talk": True})
        sprite = makes[2]["idea"]
        self.assertIn(proxy.SPRITE_SCENE.format(who="Heather"), sprite)
        self.assertIn("Wearing: Heather: white t-shirt", sprite)
        for part in ("kitchen", "Sadie", "Currently:", "cocoa"):
            self.assertNotIn(part, sprite)
        self.assertEqual([c[2] for c in self.comfy.faces()], [{"expression": "joy"}])
        self.assertEqual((await self.last())["layer"], "sprite")

    async def test_talking_again_with_the_same_look_paints_nothing_new(self):
        stands = block("talk", position="Heather stands by the couch", pose="standing", wearing="white t-shirt")
        await self.send(STORY + stands)
        await self.send(STORY + stands.replace("by the couch", "near the sofa"), history=[{"role": "user", "content": "x"}])
        self.assertEqual(len(self.bodies()), 1)
        self.assertEqual((await self.last())["state"], "kept")

    async def test_two_people_in_the_picture_both_get_their_look_and_no_one_else(self):
        await self.send(STORY + block(visible="Heather, Sadie",
                                      extra="\nwearing Sadie=green hoodie"))
        (body,) = self.bodies()
        self.assertIn("Heather: Long black hair", body["idea"])
        self.assertIn("Sadie: Long messy light red hair", body["idea"])
        self.assertIn("Expression (Heather): ", body["idea"])
        self.assertIn("Sadie: green hoodie", body["idea"])
        self.assertEqual(set(body["card_looks"]), {"Heather", "Sadie"})

    async def test_the_viewer_is_not_counted_as_a_second_person_from_their_own_eyes(self):
        await self.send(STORY + block(visible="Heather, the viewer"))
        self.assertIn("Visible: Heather\n", self.bodies()[0]["idea"])
        await self.send(STORY + block(visible="Heather, the viewer"), user="Show it from the side view")
        self.assertIn("Visible: Heather, the viewer\n", self.bodies()[-1]["idea"])

    async def test_only_the_named_person_is_drawn_when_it_is_not_the_cards_own(self):
        await self.vn()
        await self.send(STORY + block("talk", visible="Sadie", position="Sadie stands by the door", pose="standing",
                                      outfit="t", wearing="t", extra="\noutfit Sadie=green hoodie"))
        sprite = self.bodies()[2]["idea"]
        self.assertIn(proxy.SPRITE_SCENE.format(who="Sadie"), sprite)
        self.assertNotIn("Heather", sprite)
        self.assertNotIn("black hair", sprite)

    async def test_with_nobody_in_it_the_room_is_shown(self):
        await self.vn()
        await self.send(STORY + block(visible="none", position="an empty couch"))
        self.assertEqual(self.pictures(), [])
        got = await self.last()
        self.assertEqual((got["state"], got["layer"], await self.fetch(got["url"])), ("ok", "full", b"wide_1.png"))


    async def test_without_a_card_or_a_visible_line_the_picture_is_still_drawn(self):
        await self.vn()
        self.reply = STORY + block(wearing="coat").replace("visible=Heather\n", "")
        r = await self.client.post("/v1/chat/completions", headers=FWD,
                                   json={"messages": [{"role": "user", "content": "hi"}]})
        self.assertEqual(r.status, 200)
        (body,) = self.pictures()
        self.assertIn("sits on the viewer's lap", body["idea"])
        self.assertNotIn("nobody", body["idea"])

    async def test_a_sprite_drawn_from_the_picture_clothes_is_kept_under_them(self):
        await self.vn()
        talk = block("talk", position="Heather stands by the door", pose="standing", wearing="raincoat")
        await self.send(STORY + talk.replace("outfit Heather=white t-shirt\n", ""))
        self.assertIn("Wearing: Heather: raincoat", self.bodies()[2]["idea"])
        (name,) = self.saved_by_card()["sprites"]
        self.assertEqual(name, "heather|raincoat")

    def saved_by_card(self):
        data = json.loads(Path(self.state_file).read_text(encoding="utf-8"))
        return next(v for k, v in data.items() if k != "_view")


class TestFallback(Base):
    def check_todays_path(self, idea):
        self.assertIn("stirring a mug of cocoa", idea)
        self.assertIn(USER, idea)

    async def test_no_labels_at_all(self):
        shown = await self.send(STORY)
        self.assertEqual(shown.strip(), STORY)
        (body,) = self.bodies()
        self.check_todays_path(body["idea"])

    async def test_a_partial_block_shows_the_story_and_takes_todays_path_with_the_state(self):
        cut = "\n\n[[state:\nscene=same\npicture=scene\nvisible=Heather\nplace=living room\ntime=night\n]]"
        shown = await self.send(STORY + cut)
        self.assertEqual(shown.strip(), STORY)
        (body,) = self.bodies()
        self.check_todays_path(body["idea"])
        self.assertIn("Currently: place living room; time night", body["idea"])

    async def test_a_cut_off_block_streamed(self):
        shown = await self.send(STORY + "\n\n[[state:\nscene=same\npicture=scene\nvisible=Heather\nposition=Hea",
                                stream=True, size=3)
        self.assertEqual(shown.strip().split("![")[0].strip(), STORY)
        self.check_todays_path(self.bodies()[0]["idea"])

    async def test_old_tags_work_as_before(self):
        old = "[scene: new; face: joy]\n[[state: outfit Heather=coat; place=den]]\n"
        shown = await self.send(old + STORY)
        self.assertEqual(shown.strip(), STORY)
        (body,) = self.bodies()
        self.check_todays_path(body["idea"])
        self.assertIn("Currently: Heather wears coat; place den", body["idea"])
        self.assertIn("Expression: " + face.PHRASES["joy"], body["idea"])


class TestAcrossTurns(Base):
    async def test_the_next_message_carries_the_labelled_scene_now(self):
        await self.send()
        await self.send(history=[{"role": "user", "content": "x"}], user="And now?")
        sent = self.asked()
        self.assertTrue(sent.startswith("[Player message]\nAnd now?\n\n[Scene now]\n"), sent)
        now = sent.split("[How to answer]")[0]
        for part in ("outfit Heather=white t-shirt", "pose Heather=sitting", "place=living room", "time=night",
                     "present=Heather"):
            self.assertIn(part, now)
        self.assertNotIn("TV", now)  # picture facts are this reply's only

    async def test_a_regenerate_button_paints_the_same_facts_again(self):
        await self.vn()
        await self.send()
        status, got = await self.regen()
        self.assertEqual((status, got["layer"]), (200, "full"))
        first, second = self.pictures()
        self.assertEqual(second["idea"], first["idea"])
        self.assertEqual(second["vn"], first["vn"])
        self.assertNotEqual(second["request_id"], first["request_id"])

    async def test_another_answer_to_the_same_message_gets_its_own_picture(self):
        await self.send()
        await self.send(STORY + block(position="Heather kneels beside the couch", pose="kneeling"))
        first, second = self.bodies()
        self.assertIn("kneels beside the couch", second["idea"])
        self.assertNotEqual(second["request_id"], first["request_id"])
        await self.send(STORY + block(position="Heather kneels beside the couch", pose="kneeling"))
        self.assertEqual(len(self.bodies()), 2)  # the same facts are not painted twice

    async def test_a_view_the_player_asks_for_wins(self):
        await self.send(user="Show it from behind, please")
        idea = self.bodies()[0]["idea"]
        self.assertIn("Use the view the player's message asks for: from behind", idea)
        self.assertNotIn("from the user's eyes", idea)
        self.assertNotIn("First-person", idea)
        self.assertNotIn("Show it", idea)


class TestViewWordsInTheStory(unittest.TestCase):
    """Words like "from behind" in what the player does are not a request for another view."""
    OWN = "from the user's eyes"

    def test_story_words_keep_the_replys_own_view(self):
        for said in ("I hug her from behind.", "She looks back over her shoulder at me.", "Smile for the camera.",
                     "POV, stay close.", "Show me a close-up."):
            with self.subTest(said):
                self.assertEqual(state.asked_view(said, self.OWN), "")
                line = state.picture_view(self.OWN, said)
                self.assertIn(self.OWN, line)
                self.assertIn(state.FIRST_PERSON, line)

    def test_a_request_for_a_view_still_wins(self):
        for said, view in (("Show it from behind, please", "from behind"), ("third person", "third person"),
                           ("A side view now", "side view"), ("Draw it over her shoulder", "over her shoulder")):
            with self.subTest(said):
                self.assertEqual(state.asked_view(said, self.OWN), view)
                self.assertNotIn(state.FIRST_PERSON, state.picture_view(self.OWN, said))

    def test_without_a_view_in_the_reply(self):
        self.assertEqual(state.picture_view("", "POV please"), f"View: {state.FIRST_PERSON}")
        self.assertIn("from behind", state.picture_view("", "I hug her from behind."))

    def test_the_player_is_not_drawn_for_a_story_word(self):
        pic = {"kind": "scene", "visible": ["Heather", "the viewer"], "position": LAP, "view": self.OWN}
        self.assertEqual(proxy._seen(pic, "Heather", state.asked_view("I hug her from behind.", self.OWN)), (["Heather"], "Heather"))


if __name__ == "__main__":
    unittest.main()

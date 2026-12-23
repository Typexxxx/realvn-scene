import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import face
import proxy
import state
from test_proxy import CFG, FWD, MSGS, SCENE, sse
from test_proxy_faces import TAG_NEW, FaceBase

TAG = "[[state: outfit Odette=borrowed oversized white shirt, grey jeans; outfit Kai=t-shirt, jeans; place=guest bedroom; time=night]]"


class TestParse(unittest.TestCase):
    def test_full_tag(self):
        text, got = state.parse_states("Hi.\n" + TAG)
        self.assertEqual(text, "Hi.\n")
        self.assertEqual(got, {"outfits": {"Odette": "borrowed oversized white shirt, grey jeans",
                                           "Kai": "t-shirt, jeans"},
                               "place": "guest bedroom", "time": "night"})

    def test_lenient_and_partial(self):
        _, got = state.parse_states("x [[ STATE : Outfit Odette : red dress\nplace = kitchen ]]")
        self.assertEqual(got, {"outfits": {"Odette": "red dress"}, "place": "kitchen"})

    def test_no_tag_and_empty_tag(self):
        self.assertEqual(state.parse_states("plain"), ("plain", None))
        self.assertEqual(state.parse_states("a[[state: ]]b"), ("ab", None))


class TestStripper(unittest.TestCase):
    def run_pieces(self, pieces):
        s, out = state.StateStripper(), ""
        for p in pieces:
            out += s.feed(p)
        return out + s.flush(), s.state

    def test_tag_split_across_chunks(self):
        whole = "She smiles.\n" + TAG
        for cut in range(1, len(whole)):
            out, got = self.run_pieces([whole[:cut], whole[cut:]])
            self.assertEqual(out, "She smiles.\n", cut)
            self.assertEqual(got["place"], "guest bedroom", cut)

    def test_single_bracket_text_survives(self):
        out, got = self.run_pieces(["a [b] c ", "[", "[x] d"])
        self.assertEqual(out, "a [b] c [[x] d")
        self.assertIsNone(got)

    def test_unfinished_tag_is_dropped_but_read(self):
        out, got = self.run_pieces(["Hi\n[[state: place=hall"])
        self.assertEqual(out, "Hi\n")
        self.assertEqual(got, {"place": "hall"})


class TestMerge(unittest.TestCase):
    def test_only_given_items_replace(self):
        old = {"outfits": {"Odette": "maid", "Kai": "suit"}, "place": "hall", "time": "day"}
        new = {"outfits": {"Odette": "shirt"}, "time": "night"}
        self.assertEqual(state.merge(old, new),
                         {"outfits": {"Odette": "shirt", "Kai": "suit"}, "place": "hall", "time": "night"})
        self.assertEqual(state.merge(old, None), old)


class TestSpriteCache(unittest.TestCase):
    def test_key_ignores_case_spaces_and_none_outfit(self):
        self.assertEqual(state.sprite_key(" Sana ", None), state.sprite_key("sana", ""))
        self.assertEqual(state.sprite_key("Sana", "Red  Dress"), "sana|red dress")

    def test_round_trip_through_file(self):
        path = Path(tempfile.mkdtemp()) / "s.json"
        s = state.ChatStates(path)
        s.set_sprite("k", "Sana", "red dress", "r1", "a_cut.png")
        s.set_face("k", "sana", "Red Dress", "joy", "j_cut.png")
        got = state.ChatStates(path).sprite("k", " SANA ", "red dress")
        self.assertEqual(got, {"recipe": "r1", "file": "a_cut.png", "faces": {"joy": "j_cut.png"}})

    def test_set_sprite_again_clears_faces(self):
        s = state.ChatStates("")
        s.set_sprite("k", "Sana", None, "r1", "a.png")
        s.set_face("k", "Sana", "", "joy", "j.png")
        s.set_sprite("k", "Sana", "", "r2", "b.png")
        self.assertEqual(s.sprite("k", "Sana", None), {"recipe": "r2", "file": "b.png", "faces": {}})

    def test_set_face_without_sprite_is_noop(self):
        s = state.ChatStates("")
        s.set_face("k", "Sana", None, "joy", "j.png")
        self.assertIsNone(s.sprite("k", "Sana", None))
        self.assertEqual(s.get("k"), {})


class TestFuzzyKeys(unittest.TestCase):
    OUT = "white crop top, pleated short skirt, thigh high socks, silver choker, black belt, red ribbon, gold anklet, small backpack, "  # the live pair shared most of a long outfit
    OUT_A = OUT + "sunglasses on her bangs"
    OUT_B = OUT + "sunglasses folded on the counter"

    def test_room_ignores_time_of_day_words(self):
        s = state.ChatStates("")
        s.set_room("k", "quiet rooftop lounge at night", "a.png", "t")
        for place in ("quiet rooftop lounge", "Quiet rooftop lounge in the evening", "quiet rooftop lounge tonight"):
            self.assertEqual(s.room("k", place)["file"], "a.png", place)

    def test_room_unrelated_or_below_threshold_is_none(self):
        s = state.ChatStates("")
        s.set_room("k", "tavern", "a.png", "t")
        self.assertIsNone(s.room("k", "tavern cellar"))
        self.assertIsNone(s.room("k", "garden"))

    def test_room_exact_key_wins_over_fuzzy(self):
        s = state.ChatStates("")
        s.set_room("k", "quiet rooftop lounge", "a.png", "t")
        s.set_room("k", "quiet rooftop lounge at night", "b.png", "t")  # a time phrase is not an exact match: fuzzy -> a
        self.assertEqual(list(s.get("k")["rooms"]), ["quiet rooftop lounge"])
        s2 = state.ChatStates("")
        s2.data = {"k": {"rooms": {"big old tavern bar": {"file": "x.png", "text": ""},
                                   "old tavern bar": {"file": "y.png", "text": ""}}}}
        self.assertEqual(s2.room("k", "old tavern bar")["file"], "y.png")

    def test_set_room_writes_the_matched_entry(self):
        s = state.ChatStates("")
        s.set_room("k", "quiet rooftop lounge at night", "a.png", "t")
        s.set_room("k", "quiet rooftop lounge", "b.png", "t2")
        self.assertEqual(s.get("k")["rooms"], {"quiet rooftop lounge at night": {"file": "b.png", "text": "t2"}})

    def test_sprite_matches_reworded_outfit_and_set_face_follows(self):
        s = state.ChatStates("")
        s.set_sprite("k", "Sana", self.OUT_A, "r1", "a.png")
        self.assertEqual(s.sprite("k", "Sana", self.OUT_B)["recipe"], "r1")
        s.set_face("k", "Sana", self.OUT_B, "joy", "j.png")
        self.assertEqual(s.sprite("k", "Sana", self.OUT_A)["faces"], {"joy": "j.png"})
        self.assertEqual(len(s.get("k")["sprites"]), 1)

    def test_sprite_different_outfit_or_character_is_none(self):
        s = state.ChatStates("")
        s.set_sprite("k", "Sana", "black leather coat over a bodysuit, micro-shorts, fishnets, boots", "r1", "a.png")
        self.assertIsNone(s.sprite("k", "Sana", "a yellow raincoat over ripped jeans"))
        self.assertIsNone(s.sprite("k", "Mai", "black leather coat over a bodysuit, micro-shorts, fishnets, boots"))
        self.assertIsNone(s.sprite("k", "Sana", None))


class TestPersistence(unittest.TestCase):
    def test_saved_and_reloaded(self):
        path = Path(tempfile.mkdtemp()) / "s.json"
        state.ChatStates(path).update("k", {"place": "hall"})
        self.assertEqual(state.ChatStates(path).get("k"), {"place": "hall"})

    def test_broken_file_logs_and_starts_empty(self):
        path = Path(tempfile.mkdtemp()) / "s.json"
        path.write_text("{nope", encoding="utf-8")
        with self.assertLogs("state", level="WARNING"):
            self.assertEqual(state.ChatStates(path).get("k"), {})

    def test_no_path_is_memory_only(self):
        s = state.ChatStates("")
        s.update("k", {"time": "day"})
        self.assertEqual(s.get("k"), {"time": "day"})


class TestIdea(unittest.TestCase):
    CARD = SimpleNamespace(name="Odette", appearance="Hair: silver", outfit="maid uniform")

    def test_current_outfit_wins_over_card_outfit(self):
        cur = {"outfits": {"Odette": "borrowed white shirt"}, "place": "bedroom", "time": "night"}
        idea = proxy._idea("scene", "user", self.CARD, cur)
        first, second = idea.split("\n\n")[:2]
        self.assertEqual(first, "Odette: Hair: silver")
        self.assertEqual(second, "Currently: Odette wears borrowed white shirt; place bedroom; time night")
        self.assertNotIn("maid", idea)

    def test_card_outfit_kept_without_current_outfit(self):
        idea = proxy._idea("scene", "user", self.CARD, {"place": "bedroom"})
        self.assertIn("outfit: maid uniform", idea.split("\n\n")[0])
        self.assertIn("Currently: place bedroom", idea)

    def test_state_line_survives_trimming(self):
        cur = {"outfits": {"Odette": "shirt"}, "place": "p" * 5000}
        idea = proxy._idea("x" * 5000, "y", self.CARD, cur)
        self.assertEqual(len(idea), proxy.IDEA_MAX)
        self.assertIn("Currently: Odette wears shirt", idea)

    def test_no_state_is_old_idea(self):
        self.assertEqual(proxy._idea("s", "u", self.CARD, None), proxy._idea("s", "u", self.CARD))


class StateBase(FaceBase):
    def extra_cfg(self, out):
        self.state_file = str(Path(out) / "chat_state.json")
        return {"state_file": self.state_file}

    def last_instruction(self):
        return self.seen[-1]["messages"][-1]["content"]


class TestProxyState(StateBase):
    async def test_tag_stripped_stored_and_sent_next_turn(self):
        _, data = await self.turn("Hello there.\n" + TAG)
        self.assertEqual(self.content(data).strip(), "Hello there.")
        self.assertNotIn("[[state", self.content(data))
        self.assertTrue(self.last_instruction().startswith("[Player message]\n" + MSGS[-1]["content"] + "\n\n[How to answer]\n"))
        self.assertNotIn("Current scene state", self.seen[0]["messages"][-1]["content"])
        await self.turn("Next.", n=2)
        line = self.last_instruction()
        self.assertIn("Current scene state:", line)
        self.assertIn("Odette=borrowed oversized white shirt, grey jeans", line)
        self.assertIn("place=guest bedroom", line)

    async def test_request_hash_ignores_state_line(self):
        await self.turn("Hi.\n" + TAG + "\n" + SCENE)
        self.assertEqual(self.comfy.makes()[0][2]["request_id"], proxy.messages_hash(MSGS))

    async def test_state_survives_restart(self):
        await self.turn("Hi.\n" + TAG)
        self.assertEqual(json.loads(Path(self.state_file).read_text(encoding="utf-8")).popitem()[1]["place"],
                         "guest bedroom")
        fresh = state.ChatStates(self.state_file)
        self.assertEqual(next(iter(fresh.data.values()))["time"], "night")

    async def test_stream_tag_split_and_stripped(self):
        self.upstream_fn = self.stream_upstream(["Hello. [[sta", "te: place=hall; ti", "me=dusk]]"])
        _, raw = await self.turn("ignored", stream=True)
        self.assertNotIn(b"[[", raw)
        self.assertNotIn(b"state", raw)
        self.upstream_fn = self.default_upstream
        await self.turn("ignored", n=2)
        self.assertIn("place=hall", self.last_instruction())

    async def test_next_render_idea_carries_current_state(self):
        await self.turn("Hi.\n" + TAG)
        await self.turn(TAG_NEW + SCENE, n=2)
        self.assertIn("Currently: Odette wears borrowed oversized white shirt, grey jeans",
                      self.comfy.makes()[0][2]["idea"])

    async def test_tag_first_same_turn_idea_uses_new_outfit(self):
        await self.turn(TAG_NEW + TAG + "\n" + SCENE)
        self.assertIn("Currently: Odette wears borrowed oversized white shirt, grey jeans",
                      self.comfy.makes()[0][2]["idea"])

    async def test_stream_tag_first_same_turn_idea_uses_new_outfit(self):
        self.upstream_fn = self.stream_upstream(["[scene: new; fa", "ce: joy]\n[[state: outfit Odet", "te=white shirt]]\n",
                                                 SCENE + "\n\n", "Bye"])
        _, raw = await self.turn("ignored", stream=True)
        self.assertNotIn(b"state", raw)
        self.assertIn("Currently: Odette wears white shirt", self.comfy.makes()[0][2]["idea"])

    def stream_upstream(self, pieces):
        async def up(payload, stream):
            async def gen():
                for p in pieces:
                    yield sse(p)
                yield b"data: [DONE]\n\n"
            return gen()
        return up


class TestStateOff(StateBase):
    def extra_cfg(self, out):
        return {**super().extra_cfg(out), "scene_state": False}

    async def test_old_behaviour(self):
        _, data = await self.turn("Hi.\n" + TAG)
        self.assertIn("[[state", self.content(data))  # not touched
        self.assertEqual(self.seen[0]["messages"], [
            {"role": "user", "content": MSGS[-1]["content"] + "\n\n" + face.INSTRUCTION}])
        self.assertFalse(Path(self.state_file).exists())


if __name__ == "__main__":
    unittest.main()

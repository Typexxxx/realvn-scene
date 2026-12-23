"""Review fixes for group scenes and the chat's look: who may be painted, late renders, a gone look, the player's name."""
import tempfile
import unittest
from pathlib import Path

from test_prepaint import Ahead
from test_proxy_queue import QueueBase
from test_proxy_regen import FWD, SCENE_MSG
from test_proxy_stage2 import LOOK, LookComfy

import cards
import proxy
import state

GONE = {"profile": "anima-full-old", "loras": ["old.safetensors"], "words": ""}


class TestCast(unittest.TestCase):
    def test_the_player_is_never_on_stage_by_first_or_full_name(self):
        cur = {"present": "John, Sana, John Smith, the viewer, Tom"}
        for player in ("John Smith", "john smith"):
            self.assertEqual([n for n, _ in state.stage_cast(cur, "Sana", player=player)], ["Sana", "Tom"])

    def test_without_a_present_line_only_the_newest_blocks_people_count(self):
        states = state.ChatStates("")
        states.update("k", {"outfits": {"Tom": "coat"}, "present": "Tom"})
        states.update("k", {"outfits": {"Ann": "hat"}, "poses": {"Bo": "sitting"}})
        states.update("k", {"time": "night"})
        self.assertEqual([n for n, _ in state.stage_cast(states.get("k"))], ["Ann", "Bo"])

    def test_small_words_do_not_make_two_people_one(self):
        self.assertFalse(cards.same_person("The Rabid Dog and the Hyena", "the guard"))
        self.assertFalse(cards.same_person("A Child of Ash", "an old man of the hills"))
        self.assertTrue(cards.same_person("The Rabid Dog", "rabid dog"))

    def test_prefixes_that_are_not_names(self):
        for word in ("OOC", "Note", "me", "Action", "Narrator", "SYSTEM"):
            said = [{"role": "user", "content": f"{word}: hi"}, {"role": "user", "content": f"{word}: again"}]
            self.assertEqual(proxy._player_name(said, "Ann"), "", word)


class TestLookRace(unittest.IsolatedAsyncioTestCase):
    async def render(self, held, reply, during=None, person=True):
        out = Path(tempfile.mkdtemp())
        states = state.ChatStates(out / "s.json")
        if held:
            states.set_look("k", held)

        async def comfy(method, path, body=None):
            if path.endswith("/writer/make"):
                if during:
                    during(states)
                return {"recipe_id": "r1", "prompt": "p", **reply}
            (out / "a.png").write_bytes(b"a")
            return {"state": "complete", "images": ["a.png"]}

        store = proxy.ImageStore(0, root=out)
        await proxy._render({"comfy_output_dir": str(out)}, comfy, "idea", "0" * 32, store, None, "Sana",
                            states=states, key="k", person=person)
        return states.look("k")

    async def test_a_plain_render_stores_the_look(self):
        self.assertEqual(await self.render(None, {"look": LOOK}), LOOK)

    async def test_a_render_sent_before_new_look_stores_nothing(self):
        self.assertIsNone(await self.render(None, {"look": LOOK}, during=lambda s: s.clear_look("k")))

    async def test_a_render_sent_with_a_lock_stores_nothing_after_new_look(self):
        self.assertIsNone(await self.render(GONE, {"look": GONE}, during=lambda s: s.clear_look("k")))
        self.assertIsNone(await self.render(GONE, {"look": LOOK, "look_dropped": True}, during=lambda s: s.clear_look("k")))

    async def test_a_dropped_look_is_replaced(self):
        self.assertEqual(await self.render(GONE, {"look": LOOK, "look_dropped": True}), LOOK)

    async def test_a_room_does_not_give_the_new_look(self):
        self.assertIsNone(await self.render(GONE, {"look": LOOK, "look_dropped": True}, person=False))


class TestPaintOnlyKnownPeople(Ahead, QueueBase):
    comfy_class = LookComfy

    async def test_someone_the_card_gives_no_look_gets_no_sprite(self):
        await self.option(paint_ahead=True)
        card = {"role": "system", "content": "<Sana's Persona><Sana>Appearance: red hair</Sana>\n"
                                             "<Tom>Appearance: black hair</Tom></Sana's Persona>"}
        self.replies["John: hi"] = ("[[state: place=Tavern; outfit Sana=blue dress; present=Sana, Tom, Mira, John]]\n"
                                    + SCENE_MSG + "\n\nWhat do you do?")
        msgs = [card, {"role": "user", "content": "John: hi", "name": "John"}]
        r = await self.client.post("/v1/chat/completions", headers=FWD, json={"messages": msgs})
        self.assertEqual(r.status, 200)
        await self.quiet()
        self.assertEqual(sorted(k.split("|")[0] for k in self.entry().get("sprites", {})), ["sana", "tom"])


if __name__ == "__main__":
    unittest.main()

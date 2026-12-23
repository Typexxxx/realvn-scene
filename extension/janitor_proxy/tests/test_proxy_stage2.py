"""Group scenes (up to three sprites) and one art style per chat. Fake scene memory node only, nothing rendered."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from test_prepaint import CARD, Ahead
from test_proxy_queue import QueueBase
from test_proxy_regen import FWD, SCENE_MSG
from test_proxy_vn_layers import LayerComfy

import state
import story

LOOK = {"profile": "anima-full-x", "loras": ["ink.safetensors"], "words": "flat color"}
GROUP = ("[[state: place=Tavern; outfit Sana=blue dress; outfit Tom=coat; present=viewer, Tom, Sana, Mira]]\n"
         + SCENE_MSG + "\n\nWhat do you do?")


class TestStageCast(unittest.TestCase):
    def test_present_decides_the_main_person_first_never_the_player(self):
        cur = {"outfits": {"Tom": "coat", "Ann": "hat", "Sana": "dress"}, "present": "viewer, Tom, Mira and Sana, you, Bo"}
        self.assertEqual(state.stage_cast(cur, "Sana Ito"), [("Sana Ito", "dress"), ("Tom", "coat"), ("Mira", None)])

    def test_without_a_present_line_the_outfits_are_the_cast(self):
        self.assertEqual(state.stage_cast({"outfits": {"Tom": "coat"}}), [("Tom", "coat")])
        self.assertEqual(state.stage_cast({"outfits": {"Tom": "coat"}, "present": "none"}), [])

    def test_the_map_shows_who_is_present(self):
        data = story.empty()
        data["card"] = "Sana"
        scene = {"id": 1, "title": "t", "summary": "", "chapter": None, "time": "", "place": "", "mark": "m", "turns": 1,
                 "next_at": 0, "next": [], "beat": None,
                 "state_end": {"outfits": {"Tom": "coat", "Sana": "dress"}, "present": "Sana"}}
        data["scenes"], line = [scene], story.line
        story.line = lambda s, c: [scene]
        self.addCleanup(setattr, story, "line", line)
        got = story.view(data, scene, lambda p: None, lambda n, o: f"/{n}")
        self.assertEqual(got["people"], [{"name": "Sana", "outfit": "dress", "sprite": "/Sana"}])


class TestLookState(unittest.TestCase):
    def test_the_look_is_kept_per_chat_and_can_be_forgotten(self):
        path = Path(tempfile.mkdtemp(), "s.json")
        states = state.ChatStates(path)
        self.assertIsNone(states.look("k"))
        self.assertIs(states.view_options()["same_look"], True)
        states.set_look("k", LOOK)
        self.assertEqual(state.ChatStates(path).look("k"), LOOK)
        self.assertIsNone(states.look("other"))
        states.clear_look("k")
        self.assertIsNone(state.ChatStates(path).look("k"))


class LookComfy(LayerComfy):
    async def __call__(self, method, path, body=None):
        reply = await super().__call__(method, path, body)
        if path.endswith("/writer/make") and reply.get("recipe_id"):
            reply["look"] = LOOK
        return reply


class Base(Ahead, QueueBase):
    comfy_class = LookComfy

    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.option(paint_ahead=False)

    def locks(self):
        return [(c[2]["idea"], c[2].get("look_lock")) for c in self.comfy.makes()]


class TestSameLook(Base):
    async def test_a_person_picture_sets_the_look_and_later_pictures_use_it(self):
        await self.say(reply=GROUP.replace("Tom, Sana, Mira", "Sana").replace("; outfit Tom=coat", ""))
        await self.quiet()
        self.assertEqual([lock for _, lock in self.locks()], [None] * len(self.locks()))  # room, then the sprite
        self.assertEqual(self.entry()["look"], LOOK)
        before = len(self.locks())
        await self.say(2, "[[state: place=Harbour]]\n" + SCENE_MSG + "\n\nGo on.")
        await self.quiet()
        self.assertEqual({json.dumps(lock) for _, lock in self.locks()[before:]}, {json.dumps(LOOK)})

    async def test_an_empty_room_alone_sets_no_look(self):
        await self.say(reply="[[state: place=Tavern; picture=talk; visible=none; present=none]]\n" + SCENE_MSG)
        await self.quiet()
        self.assertEqual(len(self.locks()), 1)
        self.assertNotIn("look", self.entry())

    async def test_switched_off_nothing_is_locked(self):
        await self.option(same_look=False)
        await self.say(reply=GROUP)
        await self.quiet()
        await self.say(2, GROUP.replace("Tavern", "Harbour"))
        await self.quiet()
        self.assertEqual({lock for _, lock in self.locks()}, {None})

    async def test_new_look_forgets_the_lock(self):
        await self.say(reply=GROUP)
        await self.quiet()
        self.assertEqual(self.entry()["look"], LOOK)
        r = await self.client.post("/v1/scene/look", headers=FWD, json={"marks": []})
        self.assertEqual((r.status, await r.json()), (200, {"forgotten": True}))
        self.assertNotIn("look", self.entry())


class TestGroup(Base):
    def painted(self):
        return [c[2] for c in self.comfy.makes() if "visual-novel character sprite" in c[2]["idea"]
                and c[2]["idea"].count(" stands alone") == 1]

    async def say(self, n=1, reply=None, stream=False):
        card = {"role": "system", "content": "<Sana's Persona><Sana>Appearance: red hair</Sana>\n<Tom>Appearance: black hair"
                                             "</Tom>\n<Mira>Appearance: white hair</Mira></Sana's Persona>"}
        self.replies["Meet me at the door"] = reply
        msgs = [card, {"role": "user", "content": "Meet me at the door"}]
        r = await self.client.post("/v1/chat/completions", headers=FWD, json={"messages": msgs})
        self.assertEqual(r.status, 200)

    def names(self):
        return sorted(k.split("|")[0] for k in self.entry().get("sprites", {}))

    async def test_the_others_get_their_own_sprites(self):
        await self.option(paint_ahead=True)
        await self.say(reply=GROUP)
        await self.quiet()
        self.assertEqual(self.names(), ["mira", "sana", "tom"])
        tom = next(b for b in self.painted() if "Tom stands alone" in b["idea"])
        self.assertIn("coat", tom["idea"])
        self.assertNotIn("red hair", tom["idea"])
        self.assertEqual(len(self.painted()), 3)

    async def test_painting_ahead_off_paints_no_others(self):
        await self.say(reply=GROUP)
        await self.quiet()
        self.assertEqual(self.names(), ["sana"])


if __name__ == "__main__":
    unittest.main()

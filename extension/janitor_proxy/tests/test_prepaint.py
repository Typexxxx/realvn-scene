"""Painting ahead: the story note's "next place" / "next outfit", what gets painted early, and when it is dropped."""
import asyncio
import json
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import prepaint
import proxy
import state
import story
from test_proxy_queue import FaceGateComfy, GateComfy, QueueBase
from test_proxy_regen import FWD, SCENE_MSG


def yes(_):
    return True


def no(_):
    return False


class TestWanted(unittest.TestCase):
    CUR = {"place": "Tavern", "outfits": {"Sana": "blue dress"}}

    def test_room_then_sprite(self):
        st = {"next_place": "harbour", "next_outfit": "red dress"}
        self.assertEqual(prepaint.wanted(self.CUR, st, no, no), [("room", "harbour"), ("sprite", "red dress")])

    def test_nothing_without_the_words(self):
        self.assertEqual(prepaint.wanted(self.CUR, {"next": ["a"]}, no, no), [])
        self.assertEqual(prepaint.wanted(self.CUR, None, no, no), [])

    def test_what_exists_is_not_painted(self):
        st = {"next_place": "harbour", "next_outfit": "red dress"}
        self.assertEqual(prepaint.wanted(self.CUR, st, yes, no), [("sprite", "red dress")])
        self.assertEqual(prepaint.wanted(self.CUR, st, no, yes), [("room", "harbour")])

    def test_the_current_place_in_any_spelling_paints_nothing(self):
        for name in ("Tavern", "  TAVERN ", "the tavern", "tavern at night"):
            self.assertEqual(prepaint.wanted(self.CUR, {"next_place": name}, no, no), [], name)


class TestNote(unittest.TestCase):
    def items(self, body):
        text, got = story.parse_story(f"Hello.\n[[story: {body}]]")
        self.assertEqual(text, "Hello.\n")
        return got or {}

    def test_both_words_are_read(self):
        got = self.items("title=Plans; next place=the harbour; next outfit=a red dress.")
        self.assertEqual((got["next_place"], got["next_outfit"], got["title"]), ("harbour", "red dress", "Plans"))
        self.assertNotIn("next", got)

    def test_next_ideas_are_untouched(self):
        got = self.items("next=go | stay; next_place=harbour")
        self.assertEqual((got["next"], got["next_place"]), (["go", "stay"], "harbour"))

    def test_junk_is_ignored(self):
        for junk in ("", "none", "N/A", "same", "<short place name>", "{place}", "a | b", "x" * 200, "?", "unknown"):
            got = self.items(f"title=T; next place={junk}; next outfit={junk}")
            self.assertEqual(got, {"title": "T"}, junk)

    def test_the_instruction_asks_only_when_switched_on(self):
        data = story.empty()
        self.assertNotIn("next place", story.instruction(data, None))
        text = story.instruction(data, None, ahead=True)
        self.assertIn("next place=", text)
        self.assertIn("next outfit=", text)
        self.assertTrue(text.endswith("]]"))


class TestSetting(unittest.TestCase):
    def test_paint_ahead_is_on_by_default_and_can_be_switched_off(self):
        states = state.ChatStates("")
        self.assertIs(states.view_options()["paint_ahead"], True)
        states.set_view_options(paint_ahead=False)
        self.assertIs(states.view_options()["paint_ahead"], False)


CARD = {"role": "system", "content": "<Sana's Persona>Appearance: red hair</Sana's Persona>"}
NOW = "[[state: place=Tavern; time=evening; outfit Sana=blue dress]]\n"
WORDS = "\n[[story: title=Plans; next=go | stay; next place=the harbour; next outfit=a red dress]]"
PLAN = NOW + SCENE_MSG + "\n\nWhat do you do?" + WORDS
QUIET = NOW + SCENE_MSG + "\n\nWhat do you do?"


class Ahead:
    """Mixed into QueueBase: one chat with a card, and counts of what the fake node painted."""

    async def say(self, n=1, reply=PLAN, stream=False):
        msgs = [CARD, {"role": "user", "content": "Meet me at the door"}]
        for i in range(1, n):
            msgs += [{"role": "assistant", "content": f"a{i}"}, {"role": "user", "content": f"u{i}"}]
        self.replies[f"u{n - 1}" if n > 1 else "Meet me at the door"] = reply
        r = await self.client.post("/v1/chat/completions", headers=FWD, json={"messages": msgs, "stream": stream})
        self.assertEqual(r.status, 200)
        return (await r.read()).decode() if stream else (await r.json())["choices"][0]["message"]["content"]

    def rooms(self):
        return [c[2]["idea"] for c in self.comfy.makes() if "render_selection" in c[2]]

    def sprites(self):
        return [c[2] for c in self.comfy.makes() if "render_selection" not in c[2] and "vn" not in c[2]]

    def entry(self):
        data = json.loads(Path(self.state_file).read_text(encoding="utf-8"))
        return next(v for k, v in data.items() if k != state.VIEW_KEY)

    async def quiet(self):
        """Wait until the calls to the fake node have stopped."""
        seen = -1
        while seen != len(self.comfy.calls):
            seen = len(self.comfy.calls)
            await asyncio.sleep(0.15)

    async def option(self, **options):
        r = await self.client.post("/v1/scene/view", headers=FWD, json={"mode": "vn", **options})
        self.assertEqual(r.status, 200)


class TestPaintAhead(Ahead, QueueBase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.option()

    async def test_painted_after_the_turn_and_used_by_the_next_without_a_second_render(self):
        shown = await self.say()
        await self.quiet()
        self.assertNotIn("harbour", shown)
        self.assertNotIn("next place", shown)
        self.assertEqual(len(self.rooms()), 2)
        self.assertIn("harbour", self.rooms()[1])
        self.assertEqual(len(self.sprites()), 2)
        self.assertIn("red dress", self.sprites()[1]["idea"])
        order = [c[2]["idea"] for c in self.comfy.makes()]
        self.assertLess(order.index(self.rooms()[1]), order.index(self.sprites()[1]["idea"]))
        self.assertIn("harbour", self.entry()["rooms"])
        self.assertIn("sana|red dress", self.entry()["sprites"])
        await self.say(2, "[[state: place=harbour; outfit Sana=red dress]]\n" + SCENE_MSG)
        await self.quiet()
        self.assertEqual((len(self.rooms()), len(self.sprites())), (2, 2))
        self.assertEqual((await self.last())["layer"], "sprite")

    async def test_the_note_is_hidden_in_a_stream_and_still_painted(self):
        pieces_seen = await self.say(stream=True)
        await self.quiet()
        self.assertNotIn("next place", pieces_seen)
        self.assertEqual((len(self.rooms()), len(self.sprites())), (2, 2))

    async def test_scene_same_with_only_the_words_still_paints(self):
        await self.say(1, QUIET)
        await self.quiet()
        self.assertEqual((len(self.rooms()), len(self.sprites())), (1, 1))
        await self.say(2, "[[state: scene=same; place=Tavern; outfit Sana=blue dress]]\nSure.\n"
                          "[[story: next outfit=red dress]]")
        await self.quiet()
        self.assertEqual((len(self.rooms()), len(self.sprites())), (1, 2))

    async def test_switched_off_asks_and_paints_nothing(self):
        await self.option(paint_ahead=False)
        await self.say()
        await self.quiet()
        self.assertEqual((len(self.rooms()), len(self.sprites())), (1, 1))

    async def test_chat_mode_paints_nothing_ahead(self):
        r = await self.client.post("/v1/scene/view", headers=FWD, json={"mode": "chat"})
        self.assertEqual(r.status, 200)
        await self.say()
        await self.quiet()
        self.assertEqual(len(self.comfy.makes()), 1)

    async def test_a_swipe_drops_the_waiting_job_of_the_old_reply(self):
        release, reached = self.comfy.hold(1)
        first = self.start(self.say())
        await self.started(reached)
        second = self.start(self.say(1, QUIET))  # the same request again, answered without the words
        await asyncio.sleep(0.1)
        release.set()
        await asyncio.gather(first, second)
        await self.quiet()
        self.assertFalse([r for r in self.rooms() if "harbour" in r])
        self.assertFalse([s for s in self.sprites() if "red dress" in s["idea"]])


class TestPaintAheadWaits(Ahead, QueueBase):
    comfy_class = FaceGateComfy

    async def asyncSetUp(self):
        await super().asyncSetUp()
        patcher = unittest.mock.patch.object(proxy, "FILL_FACES", ("joy",))
        patcher.start()
        self.addCleanup(patcher.stop)
        await self.option()

    async def test_it_waits_for_the_faces_and_a_new_turn_drops_it(self):
        await self.say()
        await self.started(self.comfy.face_reached)
        await asyncio.sleep(0.1)
        self.assertEqual(len(self.rooms()), 1)  # nothing ahead while the faces are being painted
        live = self.start(self.say(2, QUIET))
        await asyncio.sleep(0.1)
        self.comfy.face_hold.set()
        await live
        await self.quiet()
        self.assertEqual((len(self.rooms()), len(self.sprites())), (1, 1))


class TestPaintAheadNoBackground(Ahead, QueueBase):
    cfg_extra = {"background_jobs": False}

    async def test_background_jobs_off_paints_nothing_ahead(self):
        await self.option()
        await self.say()
        await self.quiet()
        self.assertEqual((len(self.rooms()), len(self.sprites())), (1, 1))


if __name__ == "__main__":
    unittest.main()

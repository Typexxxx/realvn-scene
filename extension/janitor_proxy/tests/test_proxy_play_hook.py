import asyncio
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import proxy
import story
from test_proxy import FWD
from test_proxy_roam import RoamBase
from test_proxy_story import NEW, StoryBase

EMPTY = {"on": True, "current": None, "scenes": [], "chapters": [], "next": [], "beat": None,
         "fresh": False, "place": "", "time": "", "chapter": None, "people": [], "places": []}
OLD_MSGS = [{"role": "user", "content": "hello"}]
NEW_MSGS = [{"role": "user", "content": "other chat"}]


class TestStoryChatField(StoryBase):
    async def two_chats(self):
        for msgs, title in ((OLD_MSGS, "Old"), (NEW_MSGS, "New")):
            await self.say(msgs, NEW + "Same words.\n[[story: title=" + title + "]]")
        self.mark = story.fingerprint("Same words.")

    async def ask_story(self, body):
        r = await self.client.post("/v1/scene/story", headers=FWD, json=body)
        return r.status, await r.json()

    async def test_story_route_chat_field(self):
        await self.two_chats()
        _, plain = await self.ask_story({"marks": [self.mark]})
        self.assertEqual([s["title"] for s in plain["scenes"]], ["New"])
        status, got = await self.ask_story({"marks": [self.mark], "chat": proxy._chat_key(OLD_MSGS)})
        self.assertEqual(status, 200)
        self.assertEqual([s["title"] for s in got["scenes"]], ["Old"])

    async def test_story_route_unknown_chat(self):
        await self.two_chats()
        status, got = await self.ask_story({"marks": [self.mark], "chat": "play:none"})
        self.assertEqual((status, got), (200, EMPTY))

    async def test_story_route_chat_must_be_text(self):
        await self.two_chats()
        status, got = await self.ask_story({"marks": [self.mark], "chat": 5})
        self.assertEqual(status, 400)
        self.assertEqual(got, {"error": {"message": "chat must be a chat key (text)"}})


class TestRoamChatField(RoamBase):
    async def roam_for(self, chat=None):
        body = {"marks": [self.mark], "here": None}
        if chat is not None:
            body["chat"] = chat
        r = await self.client.post("/v1/scene/roam", headers=FWD, json=body)
        return r.status, await r.json()

    async def roam_areas(self, chat=None, timeout=2.0):
        deadline = time.monotonic() + timeout
        data = {}
        while time.monotonic() < deadline:
            _, data = await self.roam_for(chat)
            if data.get("areas"):
                break
            await asyncio.sleep(0.01)
        return data

    def areas_of(self, key):
        entry = self.state_json().get(key)
        return ((entry or {}).get("roam") or {}).get("areas")

    async def test_roam_route_chat_field(self):
        await self.make_story()  # chat one (MSGS): "Tavern"
        second = proxy._chat_key(NEW_MSGS)
        await self.say(NEW_MSGS, NEW + "[[state: place=Cellar]]\nShe waves.\n[[story: title=Arrival]]")
        _, patch = self.fake_render()
        with patch:
            data = await self.roam_areas(self.chat_key)
            self.assertTrue(data["areas"])
            self.assertTrue(self.areas_of(self.chat_key))
            self.assertFalse(self.areas_of(second))  # no roam work started for the other chat
            data = await self.roam_areas()  # without "chat": today's pick, the newest chat
            self.assertTrue(data["areas"])
            self.assertTrue(await self.wait_for(lambda: bool(self.areas_of(second))))


class TestRoamChatFieldBody(RoamBase):
    async def test_roam_route_chat_must_be_text(self):
        await self.make_story()
        r = await self.client.post("/v1/scene/roam", headers=FWD, json={"marks": [self.mark], "here": None, "chat": 5})
        self.assertEqual(r.status, 400)
        self.assertEqual(await r.json(), {"error": {"message": "chat must be a chat key (text)"}})


if __name__ == "__main__":
    unittest.main()

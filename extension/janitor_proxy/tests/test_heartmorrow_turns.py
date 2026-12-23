"""Keyed Heartmorrow capture and image lookup through the bridge."""
import asyncio
import base64
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from aiohttp.test_utils import TestClient, TestServer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import proxy
from test_proxy import CFG, FWD, MSGS, SCENE, reply, sse
from test_proxy_story import NEW, StoryBase

ROOT = "/v1/scene/heartmorrow/dates"


class TestHeartmorrowTurns(StoryBase):
    def extra_cfg(self, out):
        self.out = Path(out)
        return {**super().extra_cfg(out), "image_ttl_s": 60}

    async def send(self, date, attempt, text, *, player="player", stream=False):
        headers = {**FWD, "X-Heartmorrow-Date-Id": date, "X-Heartmorrow-Player-Message-Id": player,
                   "X-Heartmorrow-Request-Id": attempt}
        if not stream:
            self.reply = text
        response = await self.client.post("/st/v1/chat/completions", headers=headers,
                                          json={"messages": MSGS, "stream": stream})
        await response.read()
        self.assertEqual(response.status, 200)

    async def bind(self, date, attempt, msg, *, headers=FWD):
        response = await self.client.put(f"{ROOT}/{date}/requests/{attempt}/message",
                                         headers=headers, json={"messageId": msg})
        await response.read()
        return response.status

    async def lookup(self, date, msg, *, client=None, headers=FWD):
        response = await (client or self.client).get(f"{ROOT}/{date}/messages/{msg}", headers=headers)
        if response.status != 200:
            await response.read()
            return response.status, None
        return 200, await response.json()

    async def outcome(self, date, msg, state, *, client=None):
        async with asyncio.timeout(5):
            while True:
                status, data = await self.lookup(date, msg, client=client)
                self.assertEqual(status, 200)
                if data["state"] != "pending" or state == "pending":
                    self.assertEqual(data["state"], state)
                    if state != "ready":
                        self.assertTrue({"url", "layer", "room"}.isdisjoint(data))
                    return data
                await asyncio.sleep(0.01)

    async def image(self, data, *, client=None):
        response = await (client or self.client).get("/img/" + data["url"].split("/img/")[1])
        self.assertEqual(response.status, 200)
        return await response.read()

    async def test_interleaved_dates_and_regeneration(self):
        a1_drawing, allow_a1, stream_done = asyncio.Event(), asyncio.Event(), asyncio.Event()
        shots = iter(("A1", "B1", "A2"))
        renders = []

        async def shoot(cfg, comfy, idea, mhash, store, alias, who, **kwargs):
            path = self.out / (next(shots) + ".png")
            renders.append(mhash)
            async with kwargs["gate"]("scene"):
                if path.stem == "A1":
                    a1_drawing.set()
            if path.stem == "A1":
                await allow_a1.wait()
            path.write_bytes(path.stem.encode())
            return proxy.Made(proxy._register(cfg, store, path.name), path.stem, "", path.name)

        async def early(payload, stream):
            async def gen():
                yield sse(NEW + SCENE + "\n\nA1 stays to talk.")
                await stream_done.wait()
                yield b"data: [DONE]\n\n"
            return gen()

        with patch.object(proxy, "_render", shoot):
            self.upstream_fn = early
            a1 = asyncio.create_task(self.send("A", "a1", "", stream=True))
            try:
                stream_done.set()  # the picture starts when the reply has ended
                await asyncio.wait_for(a1_drawing.wait(), 3)
                self.assertEqual(await self.bind("A", "a1", "ma1"), 204)
                await self.outcome("A", "ma1", "pending")
                self.upstream_fn = self.default_upstream
                self.reply = NEW + SCENE + "\n\nB1 orders a drink."
                await self.send("B", "b1", self.reply)
                self.reply = NEW + SCENE + "\n\nA2 opens the menu."
                await self.send("A", "a2", self.reply)
                self.assertEqual(await self.bind("A", "a2", "ma2"), 204)
                a2 = await self.outcome("A", "ma2", "ready")
                await self.outcome("A", "ma1", "pending")
            finally:
                allow_a1.set()
                stream_done.set()
                await a1
            await self.outcome("A", "ma1", "none")
            with closing(sqlite3.connect(self.out / "heartmorrow-turns.sqlite3")) as db:
                captured = db.execute("SELECT request_id, messages, reply, state FROM turns ORDER BY request_id").fetchall()
            self.assertEqual([row[0] for row in captured], ["a1", "a2", "b1"])
            self.assertTrue(all(json.loads(row[1]) == MSGS for row in captured))
            self.assertEqual([row[2].split("\n\n")[-1] for row in captured],
                             ["A1 stays to talk.", "A2 opens the menu.", "B1 orders a drink."])
            self.assertEqual(captured[-1][3], "ready")
            self.assertEqual(await self.bind("B", "b1", "mb1"), 204)
            b1 = await self.outcome("B", "mb1", "ready")

        self.assertEqual(len(set(renders)), 3)
        self.assertEqual(await self.image(a2), b"A2")
        self.assertEqual(await self.image(b1), b"B1")
        reopened = proxy.make_app({**CFG, "comfy_output_dir": self.out, "state_file": self.state_file},
                                  upstream=self.default_upstream, comfy=self.comfy)
        async with TestClient(TestServer(reopened)) as client:
            for date, message, expected in [("A", "ma2", b"A2"), ("B", "mb1", b"B1")]:
                art = await self.outcome(date, message, "ready", client=client)
                self.assertEqual(await self.image(art, client=client), expected)

    async def test_repeated_request_keeps_the_original_render_owner(self):
        first_waiting, release_first, release_render = asyncio.Event(), asyncio.Event(), asyncio.Event()
        calls = 0

        async def upstream(payload, stream):
            nonlocal calls
            calls += 1
            if calls == 1:
                first_waiting.set()
                await release_first.wait()
            return 200, reply(NEW + SCENE + "\n\nShe has a seat.")

        async def shoot(cfg, comfy, idea, mhash, store, alias, who, **kwargs):
            async with kwargs["gate"]("scene"):
                await release_render.wait()
                return proxy.Made(proxy._register(cfg, store, "a.png"), "r1", "")

        self.upstream_fn = upstream
        with patch.object(proxy, "_render", shoot):
            first = asyncio.create_task(self.send("A", "same-attempt", ""))
            try:
                await asyncio.wait_for(first_waiting.wait(), 3)
                await self.send("A", "same-attempt", "")
                self.assertEqual(await self.bind("A", "same-attempt", "same-row"), 204)
                release_first.set()
                await first
                await self.outcome("A", "same-row", "pending")
            finally:
                release_first.set()
                release_render.set()
                await first
            await self.outcome("A", "same-row", "ready")

    async def test_sprite_survives_room_token_expiry_during_render(self):
        async def shoot(cfg, comfy, store, states, key, cur, *_args):
            (self.out / "room.png").write_bytes(b"room")
            states.set_room(key, cur["place"], "room.png", "The foyer.")
            room = proxy._register(cfg, store, "room.png")
            now = store._clock()
            store._clock = lambda: now + 61
            image = proxy._register(cfg, store, "a.png")
            return proxy.Shot(image, "sprite", room), "", "r1"

        response = await self.client.post("/v1/scene/view", headers=FWD, json={"mode": "vn"})
        self.assertEqual(response.status, 200)
        await response.read()
        with patch.object(proxy, "_vn_shot", shoot):
            await self.send("A", "sprite", NEW + "[[state: place=Foyer]]\n" + SCENE + "\n\nShe sits.")
            self.assertEqual(await self.bind("A", "sprite", "sprite-row"), 204)
            result = await self.outcome("A", "sprite-row", "ready")
        self.assertEqual(result["layer"], "sprite")
        self.assertEqual(await self.image(result), b"png")
        self.assertEqual(await self.image({"url": result["room"]}), b"room")


    async def test_dates_never_use_another_chats_character_or_view(self):
        def companion(name, looks):
            raw = json.dumps({"name": name, "appearance": looks, "personality": "calm"}).encode()
            return {"X-Heartmorrow-Companion": base64.b64encode(raw).decode()}

        system = [{"role": "system", "content": "You are out together tonight."}]
        drawn, synced = [], []

        async def shoot(cfg, comfy, idea, mhash, store, alias, who, **kwargs):
            drawn.append((who, kwargs["wide"], "red scarf" in idea))
            return proxy.Made(proxy._register(cfg, store, "a.png"), who, "", "a.png")

        async def sync(comfy, card):
            synced.append((card.name, card.appearance))

        async def talk(headers):
            self.reply = NEW + SCENE + "\n\nShe sits."
            count = len(drawn)
            response = await self.client.post("/st/v1/chat/completions", headers={**FWD, **headers},
                                              json={"messages": system + MSGS, "stream": False})
            await response.read()
            self.assertEqual(response.status, 200)
            async with asyncio.timeout(5):
                while len(drawn) == count:
                    await asyncio.sleep(0.01)

        def date(name, player="p1", **extra):
            return {"X-Heartmorrow-Date-Id": name, "X-Heartmorrow-Player-Message-Id": player,
                    "X-Heartmorrow-Request-Id": f"{name}-{player}", **extra}

        await (await self.client.post("/v1/scene/view", headers=FWD, json={"mode": "chat"})).read()
        card = {"name": "Vesna", "description": "a red scarf", "personality": "loud"}
        await (await self.client.post("/v1/scene/card", headers=FWD, json=card)).read()
        with patch.object(proxy, "_render", shoot), patch.object(proxy, "sync_character", sync):
            await talk(date("A", **companion("Mara", "a blue coat")))
            await talk(date("B", **companion("Vesna", "a green hat")))
            await talk(date("C", **{"X-Heartmorrow-Companion": "not base64!"}))
            await talk(date("D", **companion("Mara", ["not", "text"])))
            await talk({})
            await talk(date("B", "p2", **companion("Vesna", "a green hat")))
        self.assertEqual(drawn[0], ("Mara", True, False))
        self.assertEqual(drawn[1], ("Vesna", True, False))
        self.assertEqual(drawn[2][1:], (True, False))
        self.assertNotEqual(drawn[2][0], "Vesna")
        self.assertNotIn(drawn[3][0], ("Vesna", "Mara"))
        self.assertEqual(drawn[4][:2], ("Vesna", False))
        # Same name in both apps: whoever speaks next is synced again, so neither keeps the other's looks.
        self.assertEqual([looks for name, looks in synced if name == "Vesna"],
                         ["a green hat", "a red scarf", "a green hat"])

    async def test_binding_and_lookup_contract(self):
        for headers in ({}, {**FWD, "Authorization": "Bearer wrong"}):
            self.assertEqual(await self.bind("A", "a1", "m1", headers=headers), 401)
            self.assertEqual((await self.lookup("A", "m1", headers=headers))[0], 401)
        self.assertEqual(await self.bind("A", "missing", "m1"), 404)
        self.assertEqual((await self.lookup("A", "m1"))[0], 404)

        self.reply = "She nods."
        await self.send("A", "short", self.reply)
        self.assertEqual(await self.bind("A", "short", "ms"), 204)
        await self.outcome("A", "ms", "none")
        self.comfy.make_exc = proxy.ComfyError(503)
        self.reply = NEW + SCENE + "\n\nShe asks what's next."
        await self.send("A", "failed", self.reply, player="p2")
        self.assertEqual(await self.bind("A", "failed", "mf"), 204)
        await self.outcome("A", "mf", "failed")

        self.comfy.make_exc = None
        await self.send("A", "a1", self.reply, player="p3")
        self.assertEqual(await self.bind("A", "a1", "m1"), 204)
        self.assertEqual(await self.bind("A", "a1", "m1"), 204)
        self.assertEqual(await self.bind("A", "a1", "change"), 409)
        self.assertEqual(await self.bind("A", "short", "m1"), 409)
        self.assertEqual(await self.bind("B", "a1", "m1"), 404)
        self.assertEqual((await self.lookup("B", "m1"))[0], 404)
        art = await self.outcome("A", "m1", "ready")
        self.assertEqual(art["requestId"], "a1")
        last = await self.client.get("/v1/scene/last", headers=FWD)
        self.assertEqual((await last.json())["url"], art["url"])

        self.reply = "[scene: same; face: anger]\nShe frowns."
        await self.send("A", "face", self.reply, player="p4")
        self.assertEqual(await self.bind("A", "face", "face-row"), 204)
        face = await self.outcome("A", "face-row", "ready")
        self.assertTrue(self.comfy.faces())
        self.assertNotEqual(art["url"], face["url"])
        expected = await self.image(face)
        store = self.app[proxy.IMAGES]
        now = store._clock()
        store._clock = lambda: now + 61
        refreshed = await self.outcome("A", "face-row", "ready")
        self.assertNotEqual(refreshed["url"], face["url"])
        self.assertEqual(await self.image(refreshed), expected)

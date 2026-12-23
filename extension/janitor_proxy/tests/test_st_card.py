import asyncio
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from aiohttp.test_utils import AioHTTPTestCase

import proxy
from test_proxy import AUTH, CFG, FWD, MSGS, RenderBase, FakeComfy, reply, sse

ST = "http://127.0.0.1:8000"
CARD = {"name": "Lyra", "description": "silver hair, green eyes", "personality": "shy"}
SCENE_PATHS = ("/v1/scene/card", "/v1/scene/last", "/v1/scene/regen", "/v1/scene/reference")


def chat_body(system):
    return {"messages": [{"role": "system", "content": system}, {"role": "user", "content": "hi"}]}


class StCardBase(AioHTTPTestCase):
    async def get_application(self):
        self.calls = []

        async def comfy(method, path, body):
            self.calls.append((method, path, body))
            return {"id": body.get("name", "x")}

        async def up(payload, stream):
            return 200, reply("Hello")
        return proxy.make_app({**CFG}, upstream=up, comfy=comfy)

    async def imports(self):
        for _ in range(50):
            found = [c[2] for c in self.calls if c[1] == "/scene-memory/characters/import"]
            if found:
                return found
            await asyncio.sleep(0.02)
        return []

    async def chat(self, system):
        r = await self.client.post("/v1/chat/completions", headers=AUTH, json=chat_body(system))
        self.assertEqual(r.status, 200)


class TestStCard(StCardBase):
    async def test_card_requires_key(self):
        r = await self.client.post("/v1/scene/card", json=CARD)
        self.assertEqual(r.status, 401)

    async def test_card_rejects_bad_bodies(self):
        bodies = [{**CARD, "name": ""}, {**CARD, "description": 5}, {**CARD, "personality": []},
                  {**CARD, "description": "x" * 70_000}, "not json"]
        for b in bodies:
            data = b if isinstance(b, str) else json.dumps(b)
            r = await self.client.post("/v1/scene/card", data=data, headers=AUTH)
            self.assertEqual(r.status, 400, b if isinstance(b, str) else list(b))
        await self.chat("You are a helpful roleplayer.")
        self.assertEqual(await self.imports(), [])

    async def test_card_stored_used_when_prompt_has_none(self):
        r = await self.client.post("/v1/scene/card", json=CARD, headers=AUTH)
        self.assertEqual((r.status, await r.json()), (200, {"ok": True}))
        await self.chat("You are a helpful roleplayer.")
        sent = (await self.imports())[0]
        self.assertEqual((sent["name"], sent["appearance"]), ("Lyra", CARD["description"]))

    async def test_janitor_persona_wins(self):
        await self.client.post("/v1/scene/card", json=CARD, headers=AUTH)
        await self.chat("<Mira's Persona>Appearance: tall\n</Mira's Persona>")
        self.assertEqual((await self.imports())[0]["name"], "Mira")

    async def test_stray_name_line_loses_to_st_card(self):
        await self.client.post("/v1/scene/card", json=CARD, headers=AUTH)
        await self.chat("Lore entry.\nName: Dragon\nMore text")
        self.assertEqual((await self.imports())[0]["name"], "Lyra")

    async def test_cors_st_origin_only_on_scene_paths(self):
        h = {"Origin": ST, "Access-Control-Request-Headers": "authorization"}
        for path in SCENE_PATHS:
            r = await self.client.options(path, headers=h)
            self.assertEqual(r.status, 204, path)
            self.assertEqual(r.headers.get("Access-Control-Allow-Origin"), ST)
            self.assertIn("GET", r.headers["Access-Control-Allow-Methods"])
            self.assertEqual(r.headers["Access-Control-Allow-Headers"], "authorization")
        r = await self.client.get("/v1/scene/last", headers={**AUTH, "Origin": ST})
        self.assertEqual(r.headers.get("Access-Control-Allow-Origin"), ST)
        for path in ("/v1/chat/completions", "/st/v1/chat/completions"):
            r = await self.client.options(path, headers=h)
            self.assertNotIn("Access-Control-Allow-Origin", r.headers)
        r = await self.client.post("/v1/chat/completions", headers={**AUTH, "Origin": ST}, json=chat_body("x"))
        self.assertNotIn("Access-Control-Allow-Origin", r.headers)
        for path in SCENE_PATHS + ("/v1/chat/completions",):
            r = await self.client.options(path, headers={"Origin": "https://evil.example"})
            self.assertNotIn("Access-Control-Allow-Origin", r.headers)

    async def test_janitor_cors_unchanged(self):
        h = {"Origin": "https://janitorai.com"}
        r = await self.client.options("/v1/chat/completions", headers=h)
        self.assertEqual(r.headers["Access-Control-Allow-Origin"], "https://janitorai.com")
        self.assertEqual(r.headers["Access-Control-Allow-Methods"], "POST, OPTIONS")
        r = await self.client.post("/v1/chat/completions", headers={**AUTH, **h}, json=chat_body("x"))
        self.assertEqual(r.headers["Access-Control-Allow-Origin"], "https://janitorai.com")


class GatedComfy(FakeComfy):
    """Render status stays 'rendering' until gate is set."""
    gate = None

    async def __call__(self, method, path, body):
        if method == "GET" and self.gate is not None and not self.gate.is_set():
            self.calls.append((method, path, body))
            return {"state": "rendering"}
        return await super().__call__(method, path, body)


class TestStRoute(RenderBase):
    wait_limit = 5

    async def get_application(self):
        self.gate = asyncio.Event()
        app = await super().get_application()
        self.comfy.__class__ = GatedComfy
        self.comfy.gate = self.gate
        return app

    async def post(self, stream, headers=FWD):
        return await self.client.post("/st/v1/chat/completions", headers=headers,
                                      json={"messages": MSGS, "stream": stream})

    async def assert_no_wait_no_image(self, r, stream):
        start = time.monotonic()
        body = (await r.read()).decode()
        self.assertLess(time.monotonic() - start, 2)
        self.assertEqual(r.status, 200)
        self.assertNotIn("![scene]", body)
        self.assertNotIn("/img/", body)
        if stream:
            self.assertTrue(body.endswith("data: [DONE]\n\n"))
            self.assertIn("What do you do?", body)
        else:
            self.assertEqual(json.loads(body)["choices"][0]["message"]["content"], self.reply)

    async def later_shows_render(self):
        self.gate.set()
        for _ in range(100):
            if (await (await self.client.get("/v1/scene/last", headers=AUTH)).json())["state"] == "ok":
                return
            await asyncio.sleep(0.05)
        self.fail("render never finished")

    async def test_st_route_no_wait_no_image(self):
        await self.assert_no_wait_no_image(await self.post(False), False)
        await self.later_shows_render()

    async def test_st_route_stream_no_wait_no_image(self):
        async def fn(p, s):
            async def gen():
                yield sse(self.reply)
                yield b"data: [DONE]\n\n"
            return gen()
        self.upstream_fn = fn
        await self.assert_no_wait_no_image(await self.post(True), True)
        await self.later_shows_render()

    async def test_st_route_requires_key(self):
        self.assertEqual((await self.post(False, headers={})).status, 401)


if __name__ == "__main__":
    unittest.main()

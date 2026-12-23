"""POST /v1/scene/regen: re-render the last scene with a new seed."""
import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aiohttp.test_utils import AioHTTPTestCase

import proxy

CFG = {
    "game": False, "proxy_key": "PROXYKEY123",
    "openrouter_key": "ORKEY456",
    "model": "primary/model",
    "state_file": "",
    "port": 8790,
    "comfy_url": "http://127.0.0.1:8188",
    "wait_limit_s": 10,
    "image_ttl_s": 3600,
    "poll_s": 0.01,
    "busy_wait_s": 0.3,
    "busy_poll_s": 0.01,
}
FWD = {"Authorization": "Bearer PROXYKEY123",
       "X-Forwarded-Host": "host.example", "X-Forwarded-Proto": "https"}
MSGS = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]
SCENE_MSG = (
    "She stands in the moonlit garden, silver hair cascading over her shoulders as the breeze stirs the rose petals. "
    "The stone path glimmers under the lantern light, and she turns to face you with a serene smile, eyes warm and bright."
)


import tempfile


class RegenBase(AioHTTPTestCase):
    extra_cfg = {}
    make_delay = 0
    async def get_application(self):
        import proxy as p
        self.out = tempfile.mkdtemp()
        cfg = {**CFG, "comfy_output_dir": self.out, **self.extra_cfg}

        class FakeComfy:
            def __init__(self, out_dir, delay=0):
                self.delay = delay
                self.calls = []
                self.make_exc = None
                Path(out_dir, "a.png").write_bytes(b"png")

            async def __call__(self, method, path, body=None):
                self.calls.append((method, path, body))
                if path.endswith("/characters/import"):
                    return {"id": "x"}
                if method == "POST":
                    await asyncio.sleep(self.delay)
                    if self.make_exc:
                        raise self.make_exc
                    return {"recipe_id": "r1"}
                return {"state": "complete", "images": ["a.png"]}

            def makes(self):
                return [c for c in self.calls if "/make" in (c[1] or "")]

        self.comfy = FakeComfy(self.out, self.make_delay)

        async def upstream(payload, stream):
            return 200, {"choices": [{"message": {"role": "assistant",
                                                   "content": SCENE_MSG + "\n\nWhat do you do?"}}]}

        return p.make_app(cfg, upstream=upstream, comfy=self.comfy)

    async def ask(self):
        r = await self.client.post("/v1/chat/completions", headers=FWD,
                                   json={"messages": MSGS})
        return r.status, await r.json()

    async def regen(self, headers=FWD):
        r = await self.client.post("/v1/scene/regen", headers=headers)
        return r.status, await r.json()


class TestRegenNoAuth(RegenBase):
    async def test_requires_bearer(self):
        r = await self.client.post("/v1/scene/regen")
        self.assertEqual(r.status, 401)

    async def test_wrong_key_is_401(self):
        r = await self.client.post("/v1/scene/regen", headers={"Authorization": "Bearer bad"})
        self.assertEqual(r.status, 401)


class TestRegenEmpty(RegenBase):
    async def test_no_last_render_gives_404(self):
        status, data = await self.regen()
        self.assertEqual(status, 404)
        self.assertIn("no scene", data["error"]["message"])


class TestRegenSuccess(RegenBase):
    async def test_returns_url_after_prior_render(self):
        await self.ask()
        status, data = await self.regen()
        self.assertEqual(status, 200)
        self.assertIn("/img/", data["url"])
        self.assertIn("https://host.example", data["url"])

    async def test_regen_uses_a_new_request_id(self):
        await self.ask()
        await self.regen()
        makes = self.comfy.makes()
        self.assertEqual(len(makes), 2)
        self.assertNotEqual(makes[0][2]["request_id"], makes[1][2]["request_id"])

    async def test_regen_request_id_is_32_lowercase_hex(self):
        # The writer node rejects any other request ID.
        await self.ask()
        await self.regen()
        self.assertRegex(self.comfy.makes()[1][2]["request_id"], r"^[0-9a-f]{32}$")

    async def test_regen_repeats_same_idea(self):
        await self.ask()
        await self.regen()
        ideas = [c[2]["idea"] for c in self.comfy.makes()]
        self.assertEqual(ideas[0], ideas[1])


class TestRegenSlowWriter(RegenBase):
    extra_cfg = {"wait_limit_s": 0.3, "writer_timeout_s": 5}

    async def test_regen_waits_for_writer_timeout_not_wait_limit(self):
        await self.ask()
        self.comfy.delay = 0.6  # longer than wait_limit_s, shorter than writer_timeout_s
        status, data = await self.regen()
        self.assertEqual(status, 200)


class TestRegenFailure(RegenBase):
    async def test_render_failure_gives_500(self):
        await self.ask()
        self.comfy.make_exc = proxy.ComfyError(503, "node error")
        status, data = await self.regen()
        self.assertEqual(status, 500)
        self.assertIn("node error", data["error"]["message"])


if __name__ == "__main__":
    unittest.main()

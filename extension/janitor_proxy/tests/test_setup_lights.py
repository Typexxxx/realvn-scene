"""GET /v1/scene/setup: the last real model request and the last render, as short codes (the screen's lights)."""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import aiohttp
from aiohttp.test_utils import AioHTTPTestCase

import proxy
from test_proxy import AUTH, CFG
from test_proxy_regen import FWD, MSGS, RegenBase
from test_scene_poses import LayerComfy, OldNode, PoseBase, reply

SECRET = "Traceback sk-or-SECRET https://openrouter.ai/x the private prompt"


async def alive(url, timeout=2.0):
    return True


class ModelBase(AioHTTPTestCase):
    extra = {}

    async def get_application(self):
        self.answers, self.asked = [], 0

        async def up(payload, stream):
            self.asked += 1
            answer = self.answers.pop(0)
            return answer() if callable(answer) else answer
        return proxy.make_app({**CFG, "fallback_model": "", **self.extra}, upstream=up, comfy=lambda *a: None, probe=alive)

    async def setup(self):
        r = await self.client.get("/v1/scene/setup", headers=AUTH)
        return await r.text()

    async def say(self, answer, stream=False):
        self.answers.append(answer)
        r = await self.client.post("/v1/chat/completions", headers=AUTH,
                                   json={"messages": [{"role": "user", "content": "hi"}], "stream": stream})
        try:
            await r.read()
        except aiohttp.ClientError:
            pass

    async def model(self):
        return json.loads(await self.setup())["model"]


OK = (200, {"choices": [{"message": {"role": "assistant", "content": "Hello."}}]})


class TestModelState(ModelBase):
    async def test_unknown_before_any_request_and_a_check_asks_the_model_nothing(self):
        j = json.loads(await self.setup())
        self.assertEqual(j, {"comfyui": True, "ollama": True, "model": {"state": "unknown", "why": ""},
                             "pictures": {"state": "unknown", "why": ""}})
        await self.setup()
        self.assertEqual(self.asked, 0)

    async def test_each_answer_has_its_code_and_no_text_leaks(self):
        err = {"error": {"message": SECRET}}
        for status, why in ((401, "key"), (403, "key"), (402, "credit"), (429, "limit"), (408, "timeout"),
                            (504, "timeout"), (500, "down"), (503, "down"), (400, "other")):
            with self.assertLogs("proxy", level="WARNING"):
                await self.say((status, err))
            text = await self.setup()
            self.assertEqual((status, json.loads(text)["model"]), (status, {"state": "failed", "why": why}))
            for part in ("SECRET", "openrouter", "private", CFG["proxy_key"], CFG["openrouter_key"]):
                self.assertNotIn(part, text)
        await self.say(OK)
        self.assertEqual(await self.model(), {"state": "ok", "why": ""})

    async def test_an_error_inside_a_200_is_a_failure(self):
        await self.say((200, {"error": {"code": 402, "message": SECRET}}))
        self.assertEqual(await self.model(), {"state": "failed", "why": "credit"})

    async def test_a_stream_that_works_is_ok_and_one_that_breaks_is_down(self):
        async def good():
            yield b"data: [DONE]\n\n"

        async def broken():
            yield b"data: {}\n\n"
            raise aiohttp.ClientError(SECRET)

        await self.say(good, stream=True)
        self.assertEqual(await self.model(), {"state": "ok", "why": ""})
        await self.say(broken, stream=True)
        self.assertEqual(await self.model(), {"state": "failed", "why": "down"})


class TestModelFallback(ModelBase):
    extra = {"fallback_model": "b"}

    async def test_a_fallback_that_answers_is_ok(self):
        self.answers.append((429, {}))
        await self.say(OK)
        self.assertEqual(await self.model(), {"state": "ok", "why": ""})


class TestRealUpstreamTimeout(unittest.IsolatedAsyncioTestCase):
    async def test_a_timeout_is_told_apart_from_no_connection(self):
        for exc, why in ((TimeoutError(), "timeout"), (aiohttp.ClientConnectionError(), "down")):
            async def post(*_a, _exc=exc, **_k):
                raise _exc
            with mock.patch.object(aiohttp.ClientSession, "post", post):
                status, data = await proxy.real_upstream(CFG)({}, False)
            self.assertEqual((status, proxy.model_why(status, data)), (502, why))


class PicturesBase(RegenBase):
    async def pictures(self):
        with mock.patch.object(proxy, "reachable", alive):
            r = await self.client.get("/v1/scene/setup", headers=FWD)
        text = await r.text()
        self.assertNotIn("SECRET", text)
        return json.loads(text)["pictures"]


class TestPictureState(PicturesBase):
    extra_cfg = {"busy_wait_s": 0.05}

    async def test_ok_failed_busy(self):
        self.assertEqual(await self.pictures(), {"state": "unknown", "why": ""})
        await self.ask()
        self.assertEqual(await self.pictures(), {"state": "ok", "why": ""})
        for exc, why in ((RuntimeError(SECRET), "failed"), (proxy.ComfyError(409, SECRET), "busy")):
            self.comfy.make_exc = exc
            with self.assertLogs("proxy", level="WARNING"):
                await self.regen()
            self.assertEqual(await self.pictures(), {"state": "failed", "why": why})


class TestPicturesOldNode(PoseBase):
    comfy_class = OldNode

    async def pictures(self):
        with mock.patch.object(proxy, "reachable", alive):
            r = await self.client.get("/v1/scene/setup", headers=FWD)
        return (await r.json())["pictures"]

    async def test_restart_stays_through_the_sprite_and_clears_after_the_restart(self):
        with self.assertLogs("proxy", level="WARNING"):
            await self.turn(reply("sitting", face="neutral"))
        await self.last()
        self.assertEqual(await self.pictures(), {"state": "failed", "why": "restart"})
        self.comfy.__class__ = LayerComfy
        await self.turn(reply("sitting", face="neutral", scene="same"), n=2)
        await self.last()
        self.assertEqual(await self.pictures(), {"state": "ok", "why": ""})


if __name__ == "__main__":
    unittest.main()

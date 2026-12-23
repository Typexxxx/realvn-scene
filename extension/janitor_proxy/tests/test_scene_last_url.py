import asyncio
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_proxy import AUTH, FWD, MSGS, RenderBase


class TestSceneLastUrl(RenderBase):
    async def last(self):
        for _ in range(100):
            j = await (await self.client.get("/v1/scene/last", headers=FWD)).json()
            if j["state"] == "ok":
                return j
            await asyncio.sleep(0.05)
        self.fail("no finished render")

    async def test_url_after_st_chat_and_regen(self):
        r = await self.client.post("/st/v1/chat/completions", headers=FWD, json={"messages": MSGS})
        self.assertNotIn("![scene]", (await r.text()))
        first = (await self.last())["url"]
        self.assertRegex(first, r"^https://host\.example/img/[\w-]+$")
        self.assertEqual((await self.client.get(first.replace("https://host.example", ""))).status, 200)
        self.assertNotIn("path", await (await self.client.get("/v1/scene/last", headers=FWD)).json())
        self.assertEqual((await self.client.post("/v1/scene/regen", headers=FWD)).status, 200)
        self.assertNotEqual((await self.last())["url"], first)

    async def test_no_url_before_any_render(self):
        j = await (await self.client.get("/v1/scene/last", headers=AUTH)).json()
        self.assertNotIn("url", j)


if __name__ == "__main__":
    unittest.main()

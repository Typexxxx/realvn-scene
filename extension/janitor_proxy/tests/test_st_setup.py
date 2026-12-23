import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from aiohttp.test_utils import AioHTTPTestCase

import proxy
from test_proxy import AUTH, CFG

ST = "http://127.0.0.1:8000"
NEW = {"model": {"state": "unknown", "why": ""}, "pictures": {"state": "unknown", "why": ""}}


class SetupBase(AioHTTPTestCase):
    up = {"8188": True, "11434": True}

    async def get_application(self):
        self.urls = []

        async def probe(url):
            self.urls.append(url)
            result = self.up[url.split(":")[2].split("/")[0]]
            if isinstance(result, Exception):
                raise result
            return result

        async def up(payload, stream):
            return 200, {}
        return proxy.make_app(dict(CFG), upstream=up, comfy=lambda *a: None, probe=probe)


class TestSetup(SetupBase):
    async def test_requires_key(self):
        self.assertEqual((await self.client.get("/v1/scene/setup")).status, 401)

    async def test_both_true(self):
        r = await self.client.get("/v1/scene/setup", headers=AUTH)
        self.assertEqual((r.status, await r.json()), (200, {"comfyui": True, "ollama": True, **NEW}))
        self.assertEqual(sorted(self.urls), ["http://127.0.0.1:11434/api/version", "http://127.0.0.1:8188/system_stats"])

    async def test_cors_st_origin(self):
        r = await self.client.options("/v1/scene/setup", headers={"Origin": ST})
        self.assertEqual((r.status, r.headers.get("Access-Control-Allow-Origin")), (204, ST))
        r = await self.client.get("/v1/scene/setup", headers={**AUTH, "Origin": ST})
        self.assertEqual(r.headers.get("Access-Control-Allow-Origin"), ST)

    async def test_cors_st_origin_export_routes(self):  # the add-on lists and downloads exports from the ST page
        for path in ("/v1/export", "/v1/export/maya-1234abcd", "/v1/export/maya-1234abcd/file/0"):
            r = await self.client.options(path, headers={"Origin": ST})
            self.assertEqual((path, r.status, r.headers.get("Access-Control-Allow-Origin")), (path, 204, ST))
        r = await self.client.get("/v1/export", headers={**AUTH, "Origin": ST})
        self.assertEqual(r.headers.get("Access-Control-Allow-Origin"), ST)


class TestSetupDown(SetupBase):
    up = {"8188": OSError("refused"), "11434": asyncio.TimeoutError()}

    async def test_both_false_on_errors(self):
        r = await self.client.get("/v1/scene/setup", headers=AUTH)
        self.assertEqual((r.status, await r.json()), (200, {"comfyui": False, "ollama": False, **NEW}))


class TestProbe(unittest.IsolatedAsyncioTestCase):
    async def test_real_probe_false_when_nothing_listens(self):
        self.assertIs(await proxy.reachable("http://127.0.0.1:9/x", timeout=0.5), False)


if __name__ == "__main__":
    unittest.main()

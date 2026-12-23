import unittest
from unittest.mock import AsyncMock

import aiohttp
from aiohttp.test_utils import AioHTTPTestCase

from test_reference_route import BODY, IMAGE

import proxy
from test_proxy import AUTH, CFG


# Base64-encoded 1x1 images.
JPEG = (
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwg"
    "JC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/wAALCAABAAEBAREA/8QAFAABAAAAAAAAAAAAAAAA"
    "AAAACP/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AP7//2Q=="
)
WEBP = "UklGRiQAAABXRUJQVlA4IBgAAAAwAQCdASoBAAEAAUAmJaQAA3AA/v02aAA="
NODE_ROUTE = "/scene-memory/characters/reference"


class ReferenceRouteExtra(AioHTTPTestCase):
    async def get_application(self):
        self.comfy = AsyncMock(return_value={"queued": 1})
        return proxy.make_app(dict(CFG), upstream=AsyncMock(), comfy=self.comfy)

    async def post(self, body):
        return await self.client.post("/v1/scene/reference", json=body, headers=AUTH)

    async def test_rejects_nine_images(self):
        reply = await self.post({**BODY, "images": [IMAGE] * 9})
        self.assertEqual(reply.status, 400)
        self.comfy.assert_not_awaited()

    async def test_rejects_jpeg_claiming_to_be_png(self):
        reply = await self.post({**BODY, "images": [{**IMAGE, "b64": JPEG, "mime": "image/png"}]})
        self.assertEqual(reply.status, 400)
        self.comfy.assert_not_awaited()

    async def test_rejects_empty_images(self):
        reply = await self.post({**BODY, "images": []})
        self.assertEqual(reply.status, 400)
        self.comfy.assert_not_awaited()

    async def test_forwards_webp(self):
        body = {**BODY, "images": [{**IMAGE, "b64": WEBP, "mime": "image/webp"}]}
        reply = await self.post(body)
        self.assertEqual((reply.status, await reply.json()), (200, {"queued": 1}))
        self.comfy.assert_awaited_once_with("POST", NODE_ROUTE, body)

    async def test_preserves_node_500(self):
        self.comfy.side_effect = proxy.ComfyError(500)
        reply = await self.post(BODY)
        self.assertEqual(reply.status, 500)
        self.comfy.assert_awaited_once_with("POST", NODE_ROUTE, BODY)

    async def test_returns_502_when_node_is_unreachable(self):
        self.comfy.side_effect = aiohttp.ClientConnectionError("node unreachable")
        reply = await self.post(BODY)
        self.assertEqual(reply.status, 502)
        self.comfy.assert_awaited_once_with("POST", NODE_ROUTE, BODY)


if __name__ == "__main__":
    unittest.main()

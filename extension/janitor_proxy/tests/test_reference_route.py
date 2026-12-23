import base64
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import aiohttp
from aiohttp.test_utils import AioHTTPTestCase

import proxy
from test_card_files import card_payload, png_file, text_chunk
from test_proxy import AUTH, CFG

PNG = png_file()
IMAGE = {"b64": base64.b64encode(PNG).decode(), "mime": "image/png", "nearby_text": "n", "url": "u"}
BODY = {"source": "janitor", "source_url": "https://x", "character": "Lyra", "card_text": "t", "images": [IMAGE]}


class ReferenceRoute(AioHTTPTestCase):
    async def get_application(self):
        self.calls, self.status = [], None

        async def comfy(method, path, body):
            self.calls.append((method, path, body))
            if self.status:
                raise proxy.ComfyError(self.status)
            return {"queued": len(body["images"])}

        async def up(payload, stream):
            return 200, {}
        return proxy.make_app(dict(CFG), upstream=up, comfy=comfy)

    async def post(self, body, headers=AUTH):
        return await self.client.post("/v1/scene/reference", json=body, headers=headers)

    async def test_reference_route_rejects_bad_key(self):
        for headers in ({}, {"Authorization": "Bearer nope"}):
            self.assertEqual((await self.post(BODY, headers)).status, 401)
        self.assertEqual(self.calls, [])

    async def test_reference_route_forwards_json(self):
        reply = await self.post(BODY)
        self.assertEqual((reply.status, await reply.json()), (200, {"queued": 1}))
        self.assertEqual(self.calls, [("POST", "/scene-memory/characters/reference", BODY)])
        self.assertNotIn("Access-Control-Allow-Origin", reply.headers)
        self.status = 503
        self.assertEqual((await self.post(BODY)).status, 503)

    async def test_card_file_parsed_and_forwarded(self):
        card = {"spec": "chara_card_v2", "data": {"name": "Maya", "description": "d", "personality": "p", "scenario": "s"}}
        png = png_file(text_chunk(b"chara", card_payload(card)))
        form = aiohttp.FormData()
        form.add_field("card", png, filename="k.png", content_type="image/png")
        reply = await self.client.post("/v1/scene/reference", data=form, headers=AUTH)
        self.assertEqual(reply.status, 200)
        sent = self.calls[0][2]
        self.assertEqual((sent["source"], sent["source_url"], sent["character"], sent["card_text"]), ("sillytavern", "", "Maya", "d\np\ns"))
        self.assertEqual(sent["images"], [{"b64": base64.b64encode(png).decode(), "mime": "image/png", "nearby_text": "", "url": ""}])
        bad = aiohttp.FormData()
        bad.add_field("card", b"not a png", filename="k.png", content_type="image/png")
        self.assertEqual((await self.client.post("/v1/scene/reference", data=bad, headers=AUTH)).status, 400)

    async def test_reference_route_rejects_non_image(self):
        junk = base64.b64encode(b"<html>").decode()
        big = base64.b64encode(PNG + b"\0" * (10 * 1024 * 1024)).decode()
        for images in ([{**IMAGE, "mime": "text/html"}], [{**IMAGE, "b64": junk}], [{**IMAGE, "b64": "!!"}], [{**IMAGE, "b64": big}],
                       [IMAGE] * 9, [], "x"):
            self.assertEqual((await self.post({**BODY, "images": images})).status, 400, images if len(str(images)) < 80 else "")
        self.assertEqual((await self.post([1])).status, 400)
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()

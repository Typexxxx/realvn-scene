"""SillyTavern import receipts are durable evidence for one bundle revision."""
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from aiohttp.test_utils import AioHTTPTestCase, TestClient, TestServer

from test_proxy import AUTH, CFG, proxy


EXPORT = "/v1/export"
BUNDLE = "Mara-a1234567"
EDITION_PATH = EXPORT + "/" + BUNDLE
CREATED = "2026-12-11T00:00:00+00:00"
ST_ORIGIN = "http://127.0.0.1:8000"


class ExtensionReceipts(AioHTTPTestCase):
    def make_bridge(self):
        with patch.object(proxy, "HERE", self.root):
            return proxy.make_app({**CFG, "state_file": str(self.root / "chat_state.json")})

    async def get_application(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.seed()
        return self.make_bridge()

    def seed(self, revision=None, root="exports"):
        folder = self.root / root / BUNDLE
        folder.mkdir(parents=True, exist_ok=True)
        bundle = {"id": BUNDLE, "created": CREATED, "name": "Mara",
                  "files": [{"name": "card.png", "kind": "card"}]}
        if revision:
            bundle["revision"] = revision
        (folder / "bundle.json").write_text(json.dumps(bundle), encoding="utf-8")
        (folder / "card.png").write_bytes(b"fixture")

    async def detail(self, client=None):
        reply = await (client or self.client).get(EDITION_PATH, headers=AUTH)
        self.assertEqual(reply.status, 200)
        return await reply.json()

    async def confirm(self, rev=CREATED, done=0, total=0, failures=(), **fields):
        response = await self.client.post(EDITION_PATH, headers={**AUTH, "Origin": ST_ORIGIN}, json={
            "revision": rev, "cardImported": True, "assets": {"done": done, "total": total},
            "failedParts": list(failures), **fields,
        })
        self.assertEqual(response.status, 200, await response.text())
        self.assertEqual(response.headers.get("Access-Control-Allow-Origin"), ST_ORIGIN)
        return (await response.json())["receipt"]

    async def test_download_is_not_import(self):
        reply = await self.client.get(EDITION_PATH + "/file/0", headers=AUTH)
        self.assertEqual(await reply.read(), b"fixture")
        listing = await self.client.get(EXPORT, headers=AUTH)
        self.assertIsNone((await listing.json())["exports"][0].get("receipt"))
        self.assertIn("receipt", await self.detail())
        self.assertIsNone((await self.detail())["receipt"])

    async def test_legacy_receipt_survives_restart_and_identical_retry(self):
        first = await self.confirm()
        self.assertEqual(first, await self.confirm())
        async with TestClient(TestServer(self.make_bridge())) as client:
            self.assertEqual((await self.detail(client))["receipt"], first)

    async def test_partial_can_improve_and_late_receipt_stays_with_its_revision(self):
        self.seed("r1", root="characters")
        part = await self.confirm("r1", 1, 2, ["sprite (HTTP 500)"])
        self.assertEqual(part["assets"], {"done": 1, "total": 2})
        self.seed("r2", root="characters")
        self.assertIsNone((await self.detail())["receipt"])
        self.assertEqual((await self.detail())["priorReceipt"], part)
        current = await self.confirm("r2", 2, 2)
        improved = await self.confirm("r1", 2, 2)
        self.assertEqual(improved["failedParts"], [])
        self.assertEqual(await self.confirm("r1", 1, 2, ["sprite (HTTP 500)"]), improved)
        data = await self.detail()
        self.assertEqual(data["receipt"], current)
        self.assertEqual(data["priorReceipt"], improved)

    async def test_st_preflight_and_auth(self):
        preflight = await self.client.options(EDITION_PATH, headers={"Origin": ST_ORIGIN})
        self.assertEqual(preflight.status, 204)
        self.assertIn("POST", preflight.headers["Access-Control-Allow-Methods"])
        unauthorized = await self.client.post(EDITION_PATH, json={})
        self.assertEqual(unauthorized.status, 401)
        rejected = await self.client.post(EDITION_PATH, headers=AUTH, json={
            "revision": CREATED, "cardImported": False, "assets": {"done": 0, "total": 0}, "failedParts": [],
        })
        self.assertEqual(rejected.status, 400)

import base64
import io
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from aiohttp.test_utils import AioHTTPTestCase

from test_proxy import AUTH, CFG, proxy
from card_files import read_card_bytes
from story import fingerprint


FIXTURES = Path(__file__).with_name("fixtures")
EXPORT = "/v1/export"


class TestProxyExport(AioHTTPTestCase):
    async def get_application(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.output = root / "output"
        self.output.mkdir()
        self.state_file = root / "chat_state.json"
        self.seed_chat_assets()
        self.character = json.loads((FIXTURES / "janitor_export_character.json").read_text(encoding="utf-8"))
        self.script = json.loads((FIXTURES / "janitor_export_script.json").read_text(encoding="utf-8"))
        async def upstream(payload, stream):
            return 200, {"choices": [{"message": {"content": "The shift ends."}}]}

        async def comfy(method, url, data):
            return {"id": "fixture"}

        with patch.object(proxy, "HERE", root):
            return proxy.make_app({**CFG, "comfy_output_dir": str(self.output),
                                   "state_file": str(self.state_file)},
                                  upstream=upstream, comfy=comfy)

    def seed_chat_assets(self):
        self.marks = [fingerprint("The lantern shines."), fingerprint("Fog covers the harbor.")]
        older = {"id": "s1", "parent": None, "t": 1, "mark": self.marks[0]}
        recent = {"id": "s2", "parent": "s1", "t": 2, "mark": self.marks[1]}
        fragment = {"id": "s1", "parent": None, "t": 3, "mark": self.marks[1]}
        state = {
            "wanted": {
                "story": {"scenes": [older, recent], "card": "Mara: The Lighthouse Keeper?"},
                "sprites": {"mara|coat": {"faces": {"joy": "joy.png"}}},
                "rooms": {"harbor": {"file": "harbor.png"}},
            },
            "fragment": {
                "story": {"scenes": [fragment], "card": "Iris"},
                "rooms": {"other": {"file": "other.png"}},
            },
            "other-chat-with-mara": {
                "story": {"scenes": [{**fragment, "mark": self.marks[0]}], "card": "Mara: The Lighthouse Keeper?"},
                "rooms": {"other": {"file": "other.png"}},
            },
            "anonymous-older": {"story": {"scenes": [{**older, "mark": "shared unknown opener"}]}},
            "anonymous-newer": {"story": {"scenes": [{**fragment, "mark": "shared unknown opener"}]},
                                "rooms": {"other": {"file": "other.png"}}},
        }
        self.state_file.write_text(json.dumps(state), encoding="utf-8")
        for filename in ("joy.png", "harbor.png", "other.png"):
            (self.output / filename).write_bytes((FIXTURES / "test_image.png").read_bytes())

    def payload(self, **fields):
        return {"source": "janitor", "character_id": self.character["id"], "character": self.character,
                "script": self.script, "avatar_b64": "", "marks": [], **fields}

    async def post_export(self, **fields):
        response = await self.client.post(EXPORT, headers=AUTH, json=self.payload(**fields))
        self.assertEqual(response.status, 200, await response.text())
        return await response.json()

    async def test_post_export_saves_and_lists(self):
        saved = await self.post_export(marks=["no matching opener"])
        self.assertEqual(saved, {"ok": True, "id": "Mara The Lighthouse Keeper-6445c43b",
                                 "name": self.character["name"], "sprites": 0, "backgrounds": 0,
                                 "lorebook": True, "definition_hidden": False})
        response = await self.client.get(EXPORT, headers=AUTH)
        self.assertEqual(response.status, 200)
        exports = (await response.json())["exports"]
        self.assertEqual([(entry["id"], entry["name"]) for entry in exports], [(saved["id"], saved["name"])])

    async def test_export_unicode_name_with_null_optional_fields(self):
        name = "The Lighthouse Keeper | \U0001d578\U0001d586\U0001d597\U0001d586"
        alternate = "Mara brings an extra lamp."
        for changes, expected_greetings in (
            ({}, self.character["first_messages"][1:]),
            ({"first_messages": [self.character["first_message"], None, alternate]}, [alternate]),
            ({"tags": [None, {"name": None}, {"name": "Adventure"}], "custom_tags": [None, "Lighthouse"]},
             self.character["first_messages"][1:]),
        ):
            with self.subTest(fields=list(changes)):
                saved = await self.post_export(character={**self.character, "name": name, **changes})
                self.assertEqual(saved["name"], name)
                response = await self.client.get(f"{EXPORT}/{saved['id']}/file/0", headers=AUTH)
                self.assertEqual(response.status, 200)
                card = read_card_bytes(await response.read())["raw"]["data"]
                self.assertEqual((card["name"], card["alternate_greetings"], card["tags"]),
                                 (name, expected_greetings, ["Adventure", "Lighthouse"]))

    async def test_get_bundle_and_file(self):
        self.character["showdefinition"] = False
        saved = await self.post_export(script=None)
        self.assertTrue(saved["definition_hidden"])
        self.assertFalse(saved["lorebook"])
        url = f"{EXPORT}/{saved['id']}"
        response = await self.client.get(url, headers=AUTH)
        self.assertEqual(response.status, 200)
        bundle = await response.json()
        self.assertEqual(bundle["files"], [{"kind": "card", "name": "card.png", "label": None}])
        response = await self.client.get(f"{url}/file/0", headers=AUTH)
        self.assertEqual((response.status, response.content_type), (200, "image/png"))
        card = read_card_bytes(await response.read())["raw"]
        self.assertEqual(card["data"]["description"], self.character["description"])

    async def test_chat_messages_become_a_chat_file(self):
        messages = [{"is_bot": True, "message": "Hello.", "created_at": "2026-12-01T10:00:00+00:00", "is_main": True}]
        response = await self.client.post(EXPORT, headers=AUTH, json=self.payload(chat_messages=messages))
        export_id = (await response.json())["id"]
        bundle = await (await self.client.get(f"{EXPORT}/{export_id}", headers=AUTH)).json()
        index = [file["kind"] for file in bundle["files"]].index("chat")
        download = await self.client.get(f"{EXPORT}/{export_id}/file/{index}", headers=AUTH)
        self.assertEqual(download.status, 200)
        lines = [json.loads(line) for line in (await download.text()).split("\n")]
        self.assertEqual((lines[1]["name"], lines[1]["mes"]), (self.character["name"], "Hello."))

    async def test_export_without_messages_has_no_chat_file(self):
        saved = await self.post_export()
        bundle = await (await self.client.get(f"{EXPORT}/{saved['id']}", headers=AUTH)).json()
        self.assertNotIn("chat", [file["kind"] for file in bundle["files"]])

    async def test_unknown_id_404(self):
        saved = await self.post_export()
        for suffix in ("missing", "missing/file/0", f"{saved['id']}/file/99", f"{saved['id']}/file/abc"):
            with self.subTest(suffix=suffix):
                response = await self.client.get(f"{EXPORT}/{suffix}", headers=AUTH)
                self.assertEqual(response.status, 404)

    async def test_bad_body_400(self):
        cases = ["{", "[]", "{}"] + [json.dumps(self.payload(**fields)) for fields in (
            {"source": "other"}, {"character_id": " "}, {"character": []}, {"character": {"name": 7}},
            {"script": []}, {"avatar_b64": None}, {"avatar_b64": "bad!"}, {"marks": [1]},
            {"character": {"name": "Mara", "first_messages": [3]}},
        )]
        for body in cases:
            with self.subTest(body=body[:80]):
                response = await self.client.post(EXPORT, headers=AUTH, data=body)
                self.assertEqual(response.status, 400)
                self.assertIn("error", await response.json())

    async def test_unsupported_script_returns_structured_400(self):
        for script in ({"unexpected": []}, {"script": "{"}, {"script": "null"}, {"script": [3]}):
            with self.subTest(script=script):
                response = await self.client.post(EXPORT, headers=AUTH, json=self.payload(script=script))
                self.assertEqual(response.status, 400, await response.text())
                self.assertIn("script", (await response.json())["error"]["message"])

    async def test_undecodable_avatar_returns_structured_400(self):
        avatar = base64.b64encode(b"This is not an image.").decode("ascii")
        response = await self.client.post(EXPORT, headers=AUTH, json=self.payload(avatar_b64=avatar))
        self.assertEqual(response.status, 400, await response.text())
        self.assertIn("avatar", (await response.json())["error"]["message"])

    async def test_missing_room_reports_label_and_saves_card_and_sprite(self):
        (self.output / "harbor.png").unlink()
        saved = await self.post_export(marks=self.marks)
        self.assertEqual((saved["sprites"], saved["backgrounds"]), (1, 0))
        self.assertIn("harbor", " ".join(saved["notices"]))
        response = await self.client.get(f"{EXPORT}/{saved['id']}", headers=AUTH)
        self.assertEqual([file["kind"] for file in (await response.json())["files"]], ["card", "lorebook", "sprite"])

    async def test_study_bundle_uses_characters_directory_and_preserves_input(self):
        saved = await self.post_export(marks=self.marks)
        folder = self.output.parent / "characters" / saved["id"]
        for filename, payload in (("raw.json", self.character), ("script.json", self.script)):
            self.assertTrue((folder / filename).is_file(), filename)
            self.assertEqual(json.loads((folder / filename).read_text(encoding="utf-8")), payload)
        self.assertTrue((folder / "lorebook.json").is_file())
        self.assertTrue(any((folder / "sprites").glob("*.png")))
        self.assertTrue(any((folder / "backgrounds").glob("*.png")))

    async def test_stale_manifest_download_cannot_read_new_revision_indexes(self):
        saved = await self.post_export(marks=self.marks)
        url = f"{EXPORT}/{saved['id']}"
        response = await self.client.get(url, headers=AUTH)
        first = await response.json()
        revision = first.get("revision", first["created"])
        response = await self.client.get(f"{url}/file/1", headers=AUTH, params={"revision": revision})
        self.assertEqual(response.content_type, "application/json")
        await self.post_export(marks=self.marks, script=None)
        stale = await self.client.get(f"{url}/file/1", headers=AUTH, params={"revision": revision})
        self.assertEqual(stale.status, 404)
        response = await self.client.get(url, headers=AUTH)
        second = await response.json()
        current = await self.client.get(f"{url}/file/1", headers=AUTH,
                                        params={"revision": second["revision"]})
        self.assertEqual(current.content_type, "image/png")

    async def test_chat_prompt_is_never_saved_to_disk(self):
        secret = "Iris keeps a hidden observatory."
        response = await self.client.post("/v1/chat/completions", headers=AUTH, json={"messages": [
            {"role": "system", "content": f"<Iris's Persona>{secret}</Iris's Persona>"},
            {"role": "user", "content": "How does the shift start?"},
        ]})
        self.assertEqual(response.status, 200, await response.text())
        root = self.output.parent
        self.assertEqual([p for p in root.rglob("*") if p.is_file() and secret.encode() in p.read_bytes()], [])

    async def test_shared_opener_uses_matching_card_story(self):
        saved = await self.post_export(marks=[self.marks[1]])
        response = await self.client.get(f"{EXPORT}/{saved['id']}", headers=AUTH)
        self.assertEqual([file["name"] for file in (await response.json())["files"] if file["kind"] == "background"],
                         ["Mara The Lighthouse Keeper - harbor.png"])

    async def test_shared_opener_without_known_identity_omits_assets(self):
        saved = await self.post_export(marks=["shared unknown opener"])
        self.assertEqual((saved["sprites"], saved["backgrounds"]), (0, 0))
        self.assertIn("ambiguous", " ".join(saved["notices"]).lower())

    async def test_shared_opener_for_same_card_can_select_known_chat(self):
        mark = self.marks[0]
        ambiguous = await self.post_export(marks=[mark])
        self.assertEqual(ambiguous["backgrounds"], 0)
        self.assertIn("ambiguous", " ".join(ambiguous["notices"]).lower())
        saved = await self.post_export(marks=[mark], chat_id="wanted")
        response = await self.client.get(f"{EXPORT}/{saved['id']}", headers=AUTH)
        self.assertEqual([file["name"] for file in (await response.json())["files"] if file["kind"] == "background"],
                         ["Mara The Lighthouse Keeper - harbor.png"])

    async def test_needs_bearer(self):
        for method, suffix in (("POST", ""), ("GET", ""), ("GET", "/missing"), ("GET", "/missing/file/0")):
            with self.subTest(method=method, suffix=suffix):
                response = await self.client.request(method, EXPORT + suffix)
                self.assertEqual(response.status, 401)

    async def test_3mb_body_accepted(self):
        image = (FIXTURES / "test_image.png").read_bytes()
        avatar = base64.b64encode(image.ljust(2304 * 1024, b"\0")).decode("ascii")
        self.assertGreaterEqual(len(avatar), 3 * 1024 * 1024)
        self.character["showdefinition"] = False
        body = io.BytesIO(json.dumps(self.payload(avatar_b64=avatar)).encode("utf-8"))
        response = await self.client.post(EXPORT, headers={**AUTH, "Content-Type": "application/json"}, data=body)
        self.assertEqual(response.status, 200, await response.text())
        saved = await response.json()
        self.assertTrue(saved["definition_hidden"])

    async def test_marks_pick_chat_assets(self):
        saved = await self.post_export(marks=self.marks)
        self.assertEqual((saved["sprites"], saved["backgrounds"]), (1, 1))
        url = f"{EXPORT}/{saved['id']}"
        response = await self.client.get(url, headers=AUTH)
        files = (await response.json())["files"]
        self.assertEqual((files[2]["kind"], files[2]["label"]), ("sprite", "joy"))
        self.assertEqual((files[3]["kind"], files[3]["name"]),
                         ("background", "Mara The Lighthouse Keeper - harbor.png"))
        for i, source in ((2, "joy.png"), (3, "harbor.png")):
            response = await self.client.get(f"{url}/file/{i}", headers=AUTH)
            self.assertEqual((response.status, response.content_type), (200, "image/png"))
            self.assertEqual(await response.read(), (self.output / source).read_bytes())

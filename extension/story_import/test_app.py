"""Tests for story_import/app.py (the importer page's local server).

Run from the story_import folder: python -m unittest discover -s . -p "test_app.py"
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from app import detect_kind, import_file, list_stories, make_server
from cards import CardError
from chats import ChatError

CARD = {"spec": "chara_card_v2", "spec_version": "2.0", "data": {"name": "Mira", "first_mes": "Hello."}}
HEADER = {"user_name": "Ash", "character_name": "Mira"}
MSGS = [{"name": "Mira", "is_user": False, "mes": "Hello."}, {"name": "Ash", "is_user": True, "mes": "Hi!"}]


def jsonl(*objs):
    return "".join(json.dumps(o) + "\n" for o in objs).encode("utf-8")


CARD_BYTES = json.dumps(CARD).encode("utf-8")
CHAT_BYTES = jsonl(HEADER, *MSGS)


class StartTest(unittest.TestCase):
    def test_starts_without_its_folder_on_the_import_path(self):
        # ComfyUI's embedded Python does not add the script's folder; -I reproduces that anywhere.
        app = Path(__file__).resolve().parent / "app.py"
        with tempfile.TemporaryDirectory() as elsewhere:
            run = subprocess.run([sys.executable, "-I", str(app), "--help"], cwd=elsewhere,
                                 capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)


class DetectKindTest(unittest.TestCase):
    def test_cases(self):
        cases = [
            (b"\x89PNG\r\n\x1a\nrest", "card"),
            (b"PK\x03\x04rest", "card"),
            (CARD_BYTES, "card"),
            (json.dumps({"name": "Old Tom", "description": "x"}).encode(), "card"),
            (b"\xff\xfe\xfa", "card"),
            (CHAT_BYTES, "chat"),
            (jsonl({"name": "Mira", "mes": "one line chat"}), "chat"),
            (jsonl(HEADER), "chat"),
            ("﻿".encode("utf-8") + CHAT_BYTES, "chat"),
        ]
        for data, kind in cases:
            with self.subTest(data=data[:24]):
                self.assertEqual(detect_kind(data), kind)


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.stories = Path(self._tmp.name) / "stories"

    def tearDown(self):
        self._tmp.cleanup()

    def source(self, folder):
        return (self.stories / folder / "source.txt").read_text(encoding="utf-8")


class ImportFileTest(Base):
    def test_card_then_chat_join(self):
        self.assertEqual(import_file(CARD_BYTES, "mira.json", self.stories),
                         {"folder": "Mira", "name": "Mira", "kind": "card", "joined": False})
        self.assertEqual(import_file(CHAT_BYTES, "mira_chat.jsonl", self.stories),
                         {"folder": "Mira", "name": "Mira", "kind": "chat", "joined": True})
        self.assertIn("from file: mira.json", self.source("Mira"))
        self.assertIn("mira_chat.jsonl", self.source("Mira"))

    def test_chat_alone_makes_story(self):
        self.assertEqual(import_file(CHAT_BYTES, "c.jsonl", self.stories),
                         {"folder": "Mira", "name": "Mira", "kind": "chat", "joined": False})

    def test_only_the_file_name_is_used(self):
        import_file(CARD_BYTES, "..\\..\\evil/mira.json", self.stories)
        self.assertIn("from file: mira.json", self.source("Mira"))

    def test_empty_file_name(self):
        import_file(CARD_BYTES, "", self.stories)
        self.assertIn("from file: upload", self.source("Mira"))

    def test_errors_raise(self):
        with self.assertRaises(CardError):
            import_file(b"garbage", "x.png", self.stories)
        with self.assertRaises(ChatError):
            import_file(b'{"mes": 5}\n{"mes": 6}\n', "x.jsonl", self.stories)


class ListStoriesTest(Base):
    def test_list_newest_first(self):
        self.assertEqual(list_stories(self.stories), [])
        import_file(CARD_BYTES, "mira.json", self.stories)
        past = time.time() - 100
        os.utime(self.stories / "Mira" / "card.json", (past, past))
        import_file(jsonl(dict(HEADER, character_name="Rin"), *MSGS), "rin.jsonl", self.stories)
        (self.stories / "junk").mkdir()
        stories = list_stories(self.stories)
        self.assertEqual([(s["folder"], s["name"], s["kind"], s["messages"]) for s in stories],
                         [("Rin", "Rin", "chat", 2), ("Mira", "Mira", "card", 1)])
        self.assertTrue(all(isinstance(s["imported"], str) and s["imported"] for s in stories))


class ServerTest(Base):
    def setUp(self):
        super().setUp()
        page = Path(self._tmp.name) / "page.html"
        page.write_text("<h1>Importer</h1>", encoding="utf-8")
        self.server = make_server(self.stories, port=0, page=page)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = "http://127.0.0.1:%d" % self.server.server_address[1]
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        super().tearDown()

    def call(self, path, data=None):
        req = urllib.request.Request(self.base + path, data=data, method="GET" if data is None else "POST")
        try:
            with self.opener.open(req, timeout=10) as r:
                return r.status, r.headers.get("Content-Type", ""), r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers.get("Content-Type", ""), e.read()

    def test_page(self):
        status, ctype, body = self.call("/")
        self.assertEqual((status, body), (200, "<h1>Importer</h1>".encode("utf-8")))
        self.assertIn("text/html", ctype)

    def test_binds_this_pc_only(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")

    def test_import_and_list(self):
        status, ctype, body = self.call("/api/import?filename=" + urllib.parse.quote("桜.json"), CARD_BYTES)
        self.assertEqual(status, 200)
        self.assertIn("application/json", ctype)
        self.assertEqual(json.loads(body), {"folder": "Mira", "name": "Mira", "kind": "card", "joined": False})
        status, _, body = self.call("/api/stories")
        self.assertEqual((status, [s["name"] for s in json.loads(body)]), (200, ["Mira"]))
        self.assertIn("from file: 桜.json", self.source("Mira"))

    def test_bad_upload_is_400_with_message(self):
        for data in (b"garbage", b""):
            with self.subTest(data=data):
                status, _, body = self.call("/api/import?filename=x.png", data)
                self.assertEqual(status, 400)
                self.assertTrue(json.loads(body)["error"])

    def test_unknown_path_is_404(self):
        self.assertEqual(self.call("/nope")[0], 404)


if __name__ == "__main__":
    unittest.main()

"""Tests for the story importer's card reader (story_import/cards.py).

Run from the story_import folder: python -m unittest discover -s . -p "test_cards.py"
"""
import base64
import contextlib
import copy
import io
import json
import struct
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path

from cards import CardError, detect_version, import_card, main, read_card, safe_name, to_v3

V2 = {
    "spec": "chara_card_v2",
    "spec_version": "2.0",
    "data": {
        "name": "Mira",
        "description": "A bard.",
        "personality": "warm",
        "scenario": "A tavern at night.",
        "first_mes": "*Mira looks up.* Hello, {{user}}.",
        "mes_example": "",
        "creator_notes": "",
        "system_prompt": "",
        "post_history_instructions": "",
        "alternate_greetings": ["Hi again."],
        "tags": ["fantasy"],
        "creator": "someone",
        "character_version": "1",
        "extensions": {"talkativeness": "0.5"},
        "character_book": {
            "name": "World",
            "entries": [
                {"keys": ["tavern"], "content": "The Rusty Mug tavern.", "enabled": True,
                 "insertion_order": 10, "extensions": {}},
                {"keys": ["moon"], "content": "Two moons."},
            ],
        },
    },
}

V3 = {
    "spec": "chara_card_v3",
    "spec_version": "3.0",
    "data": dict(copy.deepcopy(V2["data"]), name="Mira v3", nickname="Mi", group_only_greetings=[],
                 assets=[{"type": "icon", "uri": "ccdefault:", "name": "main", "ext": "png"}],
                 extensions={"x": {"y": 1}}),
}

V1 = {"name": "Old Tom", "description": "An old sailor.", "personality": "gruff",
      "scenario": "A harbor.", "first_mes": "Ahoy.", "mes_example": "<START>"}

STATE = {"location": "", "inventory": [], "day": 0, "time_of_day": "", "stats": {}, "flags": {}}


def b64(obj):
    return base64.b64encode(json.dumps(obj, ensure_ascii=False).encode("utf-8"))


def png(*chunks):
    """A valid 1x1 PNG with extra (type, data) chunks placed after IHDR."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    body = chunk(b"IHDR", ihdr) + b"".join(chunk(k, d) for k, d in chunks)
    body += chunk(b"IDAT", zlib.compress(b"\x00\x00\x00\x00")) + chunk(b"IEND", b"")
    return b"\x89PNG\r\n\x1a\n" + body


def text(key, payload):
    return (b"tEXt", key.encode("latin-1") + b"\x00" + payload)


def itxt(key, payload, compressed):
    data = zlib.compress(payload) if compressed else payload
    return (b"iTXt", key.encode("latin-1") + b"\x00" + bytes([1 if compressed else 0, 0]) + b"\x00\x00" + data)


def ztxt(key, payload):
    return (b"zTXt", key.encode("latin-1") + b"\x00\x00" + zlib.compress(payload))


def charx(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


class TempDirTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def put(self, name, data):
        path = self.dir / name
        path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
        return path


class ReadCardTest(TempDirTest):
    def assertCardError(self, data, name="c.png"):
        with self.assertRaises(CardError):
            read_card(self.put(name, data))

    def test_json_v2(self):
        self.assertEqual(read_card(self.put("c.json", json.dumps(V2))), V2)

    def test_json_with_utf8_bom(self):
        self.assertEqual(read_card(self.put("c.json", "﻿" + json.dumps(V2))), V2)

    def test_png_chara_text_chunk(self):
        self.assertEqual(read_card(self.put("c.png", png(text("chara", b64(V2))))), V2)

    def test_png_prefers_ccv3_over_chara(self):
        self.assertEqual(read_card(self.put("c.png", png(text("chara", b64(V2)), text("ccv3", b64(V3))))), V3)

    def test_png_itxt_compressed(self):
        self.assertEqual(read_card(self.put("c.png", png(itxt("chara", b64(V2), True)))), V2)

    def test_png_itxt_uncompressed(self):
        self.assertEqual(read_card(self.put("c.png", png(itxt("ccv3", b64(V3), False)))), V3)

    def test_png_ztxt(self):
        self.assertEqual(read_card(self.put("c.png", png(ztxt("chara", b64(V2))))), V2)

    def test_png_base64_with_line_breaks_and_no_padding(self):
        raw = b64(V2).rstrip(b"=")
        wrapped = b"\n".join(raw[i:i + 76] for i in range(0, len(raw), 76))
        self.assertEqual(read_card(self.put("c.png", png(text("chara", wrapped)))), V2)

    def test_png_plain_json_value(self):
        self.assertEqual(read_card(self.put("c.png", png(text("chara", json.dumps(V2).encode("utf-8"))))), V2)

    def test_png_non_ascii_card(self):
        card = copy.deepcopy(V2)
        card["data"]["name"] = "桜 Sakura"
        self.assertEqual(read_card(self.put("c.png", png(text("chara", b64(card)))))["data"]["name"], "桜 Sakura")

    def test_charx(self):
        data = charx({"card.json": json.dumps(V3), "assets/icon/main.png": b"x"})
        self.assertEqual(read_card(self.put("c.charx", data)), V3)

    def test_format_comes_from_content_not_extension(self):
        self.assertEqual(read_card(self.put("c.json", png(text("chara", b64(V2))))), V2)

    def test_png_bytes_after_iend_are_ignored(self):
        self.assertEqual(read_card(self.put("c.png", png(text("chara", b64(V2))) + b"junk")), V2)

    def test_png_without_card(self):
        self.assertCardError(png(text("Comment", b"hello")))

    def test_truncated_png(self):
        self.assertCardError(png(text("chara", b64(V2)))[:60])

    def test_random_bytes(self):
        self.assertCardError(b"\x00\x01garbage", "c.bin")

    def test_json_that_is_not_an_object(self):
        self.assertCardError("[1, 2]", "c.json")

    def test_value_neither_base64_nor_json(self):
        self.assertCardError(png(text("chara", b"!!not a card!!")))

    def test_charx_without_card_json(self):
        self.assertCardError(charx({"other.json": "{}"}), "c.charx")

    def test_missing_file(self):
        with self.assertRaises(CardError):
            read_card(self.dir / "nope.png")


class ToV3Test(unittest.TestCase):
    def test_v2_becomes_v3_and_keeps_fields(self):
        out = to_v3(V2)
        self.assertEqual((out["spec"], out["spec_version"]), ("chara_card_v3", "3.0"))
        d = out["data"]
        self.assertEqual(d["name"], "Mira")
        self.assertEqual(d["alternate_greetings"], ["Hi again."])
        self.assertEqual(d["extensions"], {"talkativeness": "0.5"})
        self.assertEqual(d["tags"], ["fantasy"])
        self.assertEqual(d["group_only_greetings"], [])

    def test_v1_flat_card(self):
        d = to_v3(V1)["data"]
        self.assertEqual((d["name"], d["first_mes"], d["mes_example"]), ("Old Tom", "Ahoy.", "<START>"))
        for key in ("creator_notes", "system_prompt", "post_history_instructions", "creator", "character_version"):
            self.assertEqual(d[key], "", key)
        for key in ("alternate_greetings", "tags", "group_only_greetings"):
            self.assertEqual(d[key], [], key)
        self.assertEqual(d["extensions"], {})

    def test_v2_without_spec_field(self):
        self.assertEqual(to_v3({"data": V2["data"]})["data"]["name"], "Mira")

    def test_v3_keeps_unknown_fields(self):
        d = to_v3(V3)["data"]
        self.assertEqual((d["nickname"], d["extensions"]), ("Mi", {"x": {"y": 1}}))
        self.assertEqual(d["assets"], V3["data"]["assets"])

    def test_world_entry_defaults(self):
        entries = to_v3(V2)["data"]["character_book"]["entries"]
        self.assertEqual(entries[0]["insertion_order"], 10)
        self.assertFalse(entries[0]["use_regex"])
        self.assertEqual(entries[1], {"keys": ["moon"], "content": "Two moons.", "enabled": True,
                                      "insertion_order": 0, "use_regex": False, "extensions": {}})

    def test_book_without_entries_gets_empty_list(self):
        card = copy.deepcopy(V2)
        card["data"]["character_book"] = {"name": "W"}
        book = to_v3(card)["data"]["character_book"]
        self.assertEqual((book["entries"], book["extensions"]), ([], {}))

    def test_null_book_is_dropped(self):
        card = copy.deepcopy(V2)
        card["data"]["character_book"] = None
        self.assertNotIn("character_book", to_v3(card)["data"])

    def test_null_fields_become_defaults(self):
        card = copy.deepcopy(V2)
        card["data"].update(personality=None, tags=None, extensions=None)
        d = to_v3(card)["data"]
        self.assertEqual((d["personality"], d["tags"], d["extensions"]), ("", [], {}))

    def test_input_is_not_changed(self):
        before = copy.deepcopy(V2)
        to_v3(V2)
        self.assertEqual(V2, before)

    def test_no_name_raises(self):
        for bad in ({"description": "no name"}, dict(V1, name="   "), {"spec": "chara_card_v2", "data": {"name": ""}}):
            with self.subTest(bad=bad), self.assertRaises(CardError):
                to_v3(bad)

    def test_unknown_spec_raises(self):
        with self.assertRaises(CardError):
            to_v3({"spec": "something_else", "data": {"name": "X"}})

    def test_detect_version(self):
        found = [detect_version(c) for c in (V1, V2, V3, {"data": {"name": "X"}})]
        self.assertEqual(found, ["v1", "v2", "v3", "v2"])


class SafeNameTest(unittest.TestCase):
    def test_cases(self):
        cases = {"Mira": "Mira", "A/B:C?": "A_B_C_", "  Two   spaces  ": "Two spaces", "  ...  ": "story",
                 "": "story", "CON": "CON_", "lpt1": "lpt1_", "桜 Sakura": "桜 Sakura", "end.": "end",
                 "tab\there": "tab_here", "x" * 100: "x" * 60}
        for given, expected in cases.items():
            with self.subTest(given=given):
                self.assertEqual(safe_name(given), expected)


class ImportCardTest(TempDirTest):
    def setUp(self):
        super().setUp()
        self.stories = self.dir / "stories"

    def read_chat(self, folder):
        lines = (folder / "chat.jsonl").read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines]

    def test_writes_story_folder(self):
        folder = import_card(self.put("mira.png", png(text("chara", b64(V2)))), self.stories)
        self.assertEqual(folder, self.stories / "Mira")
        self.assertEqual(json.loads((folder / "card.json").read_text(encoding="utf-8")), to_v3(V2))
        header, first = self.read_chat(folder)
        self.assertEqual((header["user_name"], header["character_name"]), ("You", "Mira"))
        self.assertIn("create_date", header)
        self.assertEqual(header["chat_metadata"]["scene_memory"], {"state": STATE, "source": "card file"})
        self.assertEqual({k: first[k] for k in ("name", "is_user", "is_system", "mes", "extra")},
                         {"name": "Mira", "is_user": False, "is_system": False,
                          "mes": V2["data"]["first_mes"], "extra": {}})
        self.assertIn("send_date", first)

    def test_source_txt(self):
        folder = import_card(self.put("mira.png", png(text("chara", b64(V2)))), self.stories)
        source = (folder / "source.txt").read_text(encoding="utf-8")
        self.assertIn("mira.png", source)
        self.assertIn("card version: v2", source)

    def test_no_first_message_gives_header_only(self):
        folder = import_card(self.put("tom.json", json.dumps(dict(V1, first_mes=""))), self.stories)
        self.assertEqual(len(self.read_chat(folder)), 1)

    def test_never_overwrites(self):
        path = self.put("mira.json", json.dumps(V2))
        first = import_card(path, self.stories)
        card_before = (first / "card.json").read_bytes()
        second = import_card(path, self.stories)
        third = import_card(path, self.stories)
        self.assertEqual([p.name for p in (first, second, third)], ["Mira", "Mira (2)", "Mira (3)"])
        self.assertEqual((first / "card.json").read_bytes(), card_before)

    def test_bad_file_creates_nothing(self):
        with self.assertRaises(CardError):
            import_card(self.put("bad.png", b"garbage"), self.stories)
        self.assertFalse(self.stories.exists() and any(self.stories.iterdir()))

    def test_non_ascii_name(self):
        card = copy.deepcopy(V2)
        card["data"]["name"] = "桜 Sakura"
        folder = import_card(self.put("s.json", json.dumps(card, ensure_ascii=False)), self.stories)
        self.assertEqual(folder.name, "桜 Sakura")
        self.assertIn("桜", (folder / "card.json").read_text(encoding="utf-8"))
        self.assertIn("桜", (folder / "chat.jsonl").read_text(encoding="utf-8"))

    def test_unsafe_name_is_cleaned(self):
        card = copy.deepcopy(V2)
        card["data"]["name"] = "A/B:C?"
        self.assertEqual(import_card(self.put("x.json", json.dumps(card)), self.stories).name, "A_B_C_")

    def test_main_ok_and_error(self):
        good = self.put("mira.json", json.dumps(V2))
        bad = self.put("bad.png", b"garbage")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(main([str(good), "--out", str(self.stories)]), 0)
            self.assertEqual(main([str(bad), "--out", str(self.stories)]), 1)
        self.assertIn(str(self.stories / "Mira"), out.getvalue())
        self.assertIn("error", err.getvalue().lower())


if __name__ == "__main__":
    unittest.main()

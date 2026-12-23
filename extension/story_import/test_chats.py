"""Tests for story_import/chats.py and the shared helpers it uses from cards.py.

Run from the story_import folder: python -m unittest discover -s . -p "test_chats.py"
"""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from cards import import_card, new_state, new_story_folder, write_chat
from chats import ChatError, find_story, import_chat, import_chat_as_story, import_chat_auto, read_chat

CARD = {"spec": "chara_card_v2", "spec_version": "2.0", "data": {"name": "Mira", "first_mes": "Hello."}}
HEADER = {"user_name": "Ash", "character_name": "Mira", "create_date": "2026-1-2@10h00m00s",
          "chat_metadata": {"note_prompt": "keep"}}
MSGS = [
    {"name": "Mira", "is_user": False, "send_date": "d1", "mes": "Hello."},
    {"name": "Ash", "is_user": True, "send_date": "d2", "mes": "Hi!", "swipes": ["Hi!"]},
    {"name": "Mira", "is_user": False, "send_date": "d3", "mes": "Welcome back."},
]
STATE = {"location": "", "inventory": [], "day": 0, "time_of_day": "", "stats": {}, "flags": {}}


def jsonl(*objs):
    return "".join(json.dumps(o, ensure_ascii=False) + "\n" for o in objs)


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.stories = self.dir / "stories"

    def tearDown(self):
        self._tmp.cleanup()

    def put(self, name, text):
        path = self.dir / name
        path.write_text(text, encoding="utf-8")
        return path

    def story(self, card=CARD):
        return import_card(self.put("card.json", json.dumps(card)), self.stories)

    def chat_lines(self, folder):
        return [json.loads(line) for line in (folder / "chat.jsonl").read_text(encoding="utf-8").splitlines()]


class SharedHelpersTest(Base):
    def test_new_state_is_fresh_each_time(self):
        new_state()["inventory"].append("key")
        self.assertEqual(new_state(), STATE)

    def test_new_story_folder_never_reuses(self):
        first = new_story_folder(self.stories, "A/B")
        second = new_story_folder(self.stories, "A/B")
        self.assertEqual((first.name, second.name), ("A_B", "A_B (2)"))
        self.assertTrue(first.is_dir() and second.is_dir())

    def test_write_chat(self):
        folder = new_story_folder(self.stories, "X")
        write_chat(folder, {"user_name": "You"}, [{"mes": "桜"}])
        self.assertEqual((folder / "chat.jsonl").read_text(encoding="utf-8"), '{"user_name": "You"}\n{"mes": "桜"}\n')


class ReadChatTest(Base):
    def test_header_and_messages(self):
        self.assertEqual(read_chat(self.put("c.jsonl", jsonl(HEADER, *MSGS))), (HEADER, MSGS))

    def test_no_header(self):
        self.assertEqual(read_chat(self.put("c.jsonl", jsonl(*MSGS))), ({}, MSGS))

    def test_bom_and_blank_lines(self):
        text = "﻿" + jsonl(HEADER) + "\n\n" + jsonl(*MSGS)
        self.assertEqual(read_chat(self.put("c.jsonl", text)), (HEADER, MSGS))

    def test_errors(self):
        bad = {"not json": "{oops\n", "not an object": "[1]\n", "no text": jsonl(HEADER, {"name": "Mira"}),
               "text not a string": jsonl({"mes": 5}), "header only": jsonl(HEADER), "empty": ""}
        for label, text in bad.items():
            with self.subTest(label), self.assertRaises(ChatError):
                read_chat(self.put("c.jsonl", text))

    def test_not_utf8(self):
        path = self.dir / "c.jsonl"
        path.write_bytes(b"\xff\xfe\xfa")
        with self.assertRaises(ChatError):
            read_chat(path)

    def test_missing_file(self):
        with self.assertRaises(ChatError):
            read_chat(self.dir / "nope.jsonl")


class ImportChatTest(Base):
    def test_replaces_chat_keeps_backup_and_state(self):
        folder = self.story()
        lines = self.chat_lines(folder)
        lines[0]["chat_metadata"]["scene_memory"]["state"]["location"] = "Inn"
        old_text = jsonl(*lines)
        (folder / "chat.jsonl").write_text(old_text, encoding="utf-8")
        self.assertEqual(import_chat(self.put("c.jsonl", jsonl(HEADER, *MSGS)), folder), folder)
        header, *msgs = self.chat_lines(folder)
        self.assertEqual((header["user_name"], header["character_name"]), ("Ash", "Mira"))
        self.assertEqual(header["create_date"], HEADER["create_date"])
        self.assertEqual(header["chat_metadata"]["note_prompt"], "keep")
        self.assertEqual(header["chat_metadata"]["scene_memory"], {"state": dict(STATE, location="Inn"),
                                                                   "source": "chat file"})
        self.assertEqual([m["mes"] for m in msgs], ["Hello.", "Hi!", "Welcome back."])
        self.assertEqual(msgs[1]["swipes"], ["Hi!"])
        backups = list(folder.glob("chat.before-*.jsonl"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(encoding="utf-8"), old_text)

    def test_messages_get_defaults(self):
        folder = self.story()
        import_chat(self.put("c.jsonl", jsonl({"mes": "a"}, {"is_user": True, "mes": "b"})), folder)
        _, first, second = self.chat_lines(folder)
        self.assertEqual(first, {"mes": "a", "is_user": False, "is_system": False, "send_date": "",
                                 "extra": {}, "name": "Mira"})
        self.assertEqual(second["name"], "You")

    def test_reimport_drops_play_data(self):
        folder = self.story()
        lines = self.chat_lines(folder)
        lines[0]["chat_metadata"]["scene_memory"] = {"state": {"location": "Inn"}, "source": "x",
                                                     "play_id": "abc", "bridge": {"place": "p"}}
        (folder / "chat.jsonl").write_text(jsonl(*lines), encoding="utf-8")
        import_chat(self.put("c.jsonl", jsonl(HEADER, *MSGS)), folder)
        header, *_ = self.chat_lines(folder)
        self.assertEqual(header["chat_metadata"]["scene_memory"], {"state": {"location": "Inn"}, "source": "chat file"})

    def test_two_imports_in_the_same_second_keep_both_backups(self):
        folder = self.story()
        chat = self.put("c.jsonl", jsonl(HEADER, *MSGS))
        import_chat(chat, folder)
        import_chat(chat, folder)
        self.assertEqual(len(list(folder.glob("chat.before-*.jsonl"))), 2)

    def test_source_txt_gets_a_line(self):
        folder = self.story()
        import_chat(self.put("mychat.jsonl", jsonl(HEADER, *MSGS)), folder)
        source = (folder / "source.txt").read_text(encoding="utf-8")
        for part in ("card version: v2", "chat added:", "mychat.jsonl", "3 messages"):
            self.assertIn(part, source)

    def test_bad_chat_changes_nothing(self):
        folder = self.story()
        names_before = sorted(p.name for p in folder.iterdir())
        chat_before = (folder / "chat.jsonl").read_bytes()
        with self.assertRaises(ChatError):
            import_chat(self.put("c.jsonl", "{oops\n"), folder)
        self.assertEqual(sorted(p.name for p in folder.iterdir()), names_before)
        self.assertEqual((folder / "chat.jsonl").read_bytes(), chat_before)

    def test_not_a_story_folder(self):
        empty = self.dir / "empty"
        empty.mkdir()
        with self.assertRaises(ChatError):
            import_chat(self.put("c.jsonl", jsonl(*MSGS)), empty)


class ChatAsStoryTest(Base):
    def test_new_story_from_chat(self):
        folder = import_chat_as_story(self.put("c.jsonl", jsonl(HEADER, *MSGS)), self.stories)
        self.assertEqual(folder.name, "Mira")
        card = json.loads((folder / "card.json").read_text(encoding="utf-8"))
        self.assertEqual((card["spec"], card["data"]["name"], card["data"]["description"]),
                         ("chara_card_v3", "Mira", ""))
        header, *msgs = self.chat_lines(folder)
        self.assertEqual(header["chat_metadata"]["scene_memory"], {"state": STATE, "source": "chat file"})
        self.assertEqual(len(msgs), 3)
        self.assertIn("made from a chat", (folder / "source.txt").read_text(encoding="utf-8"))

    def test_name_from_first_character_message(self):
        msgs = [{"name": "Ash", "is_user": True, "mes": "hi"}, {"name": " Rin ", "is_user": False, "mes": "yo"}]
        self.assertEqual(import_chat_as_story(self.put("c.jsonl", jsonl(*msgs)), self.stories).name, "Rin")

    def test_fallback_name(self):
        folder = import_chat_as_story(self.put("c.jsonl", jsonl({"is_user": True, "mes": "hi"})), self.stories)
        self.assertEqual(folder.name, "Imported chat")

    def test_bad_chat_creates_nothing(self):
        with self.assertRaises(ChatError):
            import_chat_as_story(self.put("c.jsonl", ""), self.stories)
        self.assertFalse(self.stories.exists() and any(self.stories.iterdir()))


class AutoTest(Base):
    def test_find_story_matches_name_ignoring_case_and_spaces(self):
        folder = self.story()
        self.assertEqual(find_story(self.stories, "  mira "), folder)
        self.assertIsNone(find_story(self.stories, "Rin"))
        self.assertIsNone(find_story(self.stories, ""))
        self.assertIsNone(find_story(self.dir / "missing", "Mira"))

    def test_find_story_prefers_newest(self):
        old = self.story()
        new = self.story()
        past = time.time() - 100
        os.utime(old / "card.json", (past, past))
        self.assertEqual(find_story(self.stories, "Mira"), new)

    def test_find_story_skips_broken_folders(self):
        (self.stories / "broken").mkdir(parents=True)
        (self.stories / "broken" / "card.json").write_text("{oops", encoding="utf-8")
        folder = self.story()
        self.assertEqual(find_story(self.stories, "Mira"), folder)

    def test_auto_joins_matching_story(self):
        folder = self.story()
        self.assertEqual(import_chat_auto(self.put("c.jsonl", jsonl(HEADER, *MSGS)), self.stories), (folder, True))
        self.assertEqual(len(self.chat_lines(folder)), 4)

    def test_auto_makes_new_story(self):
        folder, joined = import_chat_auto(self.put("c.jsonl", jsonl(dict(HEADER, character_name="Rin"), *MSGS)),
                                          self.stories)
        self.assertEqual((folder.name, joined), ("Rin", False))


if __name__ == "__main__":
    unittest.main()

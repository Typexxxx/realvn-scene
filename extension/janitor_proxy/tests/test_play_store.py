"""Tests for play_store.py (story folder and prompt module).

The file puts its parent-of-parent folder (the one that holds play_store.py) on sys.path,
so it runs from any folder.
"""
import copy
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import play_store

DEFAULT_LINE = ("Write Mira's next reply in this roleplay with Ann. "
                "Stay in character and keep the story moving.")
HEADER = {
    "user_name": "Ann",
    "character_name": "Mira",
    "create_date": "x",
    "chat_metadata": {"scene_memory": {"state": {}, "source": "test"}},
}


def card_v3(**data):
    data.setdefault("name", "Mira")
    return {"spec": "chara_card_v3", "spec_version": "3.0", "data": data}


def msg(mes, *, user=False, system=False, name=None, date="D0", extra=None):
    if name is None:
        name = "Ann" if user else "System" if system else "Mira"
    return {"name": name, "is_user": user, "is_system": system, "send_date": date,
            "mes": mes, "extra": {} if extra is None else extra}


def write_card(folder, card):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "card.json").write_bytes(json.dumps(card, ensure_ascii=False).encode("utf-8"))


def write_chat(folder, *lines):
    """One line per argument: a dict is written as JSON, a str is written as it is."""
    text = "".join((ln if isinstance(ln, str) else json.dumps(ln, ensure_ascii=False)) + "\n"
                   for ln in lines)
    path = folder / "chat.jsonl"
    path.write_bytes(text.encode("utf-8"))
    return path


class PlayStoreTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "stories"
        self.root.mkdir()

    def make_story(self, messages=(), *, header=HEADER, folder="S", **card):
        """Write a v3 card (data fields from **card, name defaults to Mira) and a chat; return it loaded."""
        path = self.root / folder
        write_card(path, card_v3(**card))
        write_chat(path, *([] if header is None else [header]), *messages)
        return play_store.load(path)

    def build(self, story, player="Hi", upto=None, **limits):
        upto = len(story.messages) if upto is None else upto
        return play_store.build_messages(story, upto, player, **limits)

    def assertStoryError(self, message, func, *args, **kwargs):
        with self.assertRaises(play_store.StoryError) as caught:
            func(*args, **kwargs)
        self.assertEqual(str(caught.exception), message)

    # ---- fixed texts ----------------------------------------------------

    def test_fixed_texts(self):
        self.assertEqual(play_store.DEFAULT_SYSTEM,
                         "Write {{char}}'s next reply in this roleplay with {{user}}. "
                         "Stay in character and keep the story moving.")
        self.assertEqual(play_store.START_LINE, "The story has not begun. Say something to start it.")

    # ---- listing --------------------------------------------------------

    def test_list_missing_dir_is_empty(self):
        self.assertEqual(play_store.list_stories(self.root / "nope"), [])

    def test_list_newest_played_first(self):
        self.make_story([msg("Hello")], folder="A", name="Alma")
        self.make_story([msg("Hello"), msg("Hi", user=True)], folder="B", name="Bea")
        os.utime(self.root / "A" / "chat.jsonl", (100, 100))
        os.utime(self.root / "B" / "chat.jsonl", (200, 200))
        self.assertEqual(play_store.list_stories(self.root), [
            {"folder": "B", "name": "Bea", "messages": 2, "played": 200.0},
            {"folder": "A", "name": "Alma", "messages": 1, "played": 100.0},
        ])

    def test_list_skips_folder_without_named_card(self):
        self.make_story(folder="ok")
        (self.root / "nocard").mkdir()
        write_chat(self.root / "nocard", HEADER, msg("Hello"))
        write_card(self.root / "blank", card_v3(name=""))
        write_chat(self.root / "blank", HEADER, msg("Hello"))
        self.assertEqual([s["folder"] for s in play_store.list_stories(self.root)], ["ok"])

    def test_list_counts_messages_tolerantly(self):
        folder = self.root / "S"
        write_card(folder, card_v3())
        write_chat(folder, HEADER, msg("Hello"), msg("Hi", user=True), "{oops")
        stories = play_store.list_stories(self.root)
        self.assertEqual([(s["folder"], s["messages"]) for s in stories], [("S", 2)])

    # ---- folder names ---------------------------------------------------

    def test_folder_ok(self):
        self.make_story(folder="Café (2)")
        self.assertEqual(play_store.story_folder(self.root, "Café (2)"), self.root / "Café (2)")

    def test_folder_rejects(self):
        # Decoys: each shape below would reach a real story folder if the name were not refused.
        write_card(self.root, card_v3())              # "" and "."
        write_card(self.base, card_v3())              # ".."
        write_card(self.base / "x", card_v3())        # "../x"
        write_card(self.root / "x", card_v3())        # "C:x" (drive-relative name on Windows)
        write_card(self.root / "a" / "b", card_v3())  # "a/b" and "a\\b"
        (self.root / "nocard").mkdir()                # a folder without card.json
        for name in ("", ".", "..", "../x", "a/b", "a\\b", "C:x", "missing", "nocard"):
            with self.subTest(name=name):
                self.assertStoryError("no such story", play_store.story_folder, self.root, name)

    # ---- load -----------------------------------------------------------

    def test_load_header_and_messages(self):
        first, second = msg("Hello"), msg("Hi", user=True)
        story = self.make_story([first, second])
        self.assertEqual(story.folder, self.root / "S")
        self.assertEqual(story.card, {"name": "Mira"})
        self.assertEqual(story.header, HEADER)
        self.assertEqual(story.messages, [first, second])

    def test_load_header_only(self):
        story = self.make_story()
        self.assertEqual(story.header, HEADER)
        self.assertEqual(story.messages, [])

    def test_load_no_header(self):
        first, second = msg("Hello"), msg("Hi", user=True)
        story = self.make_story([first, second], header=None)
        self.assertEqual(story.header, {})
        self.assertEqual(story.messages, [first, second])

    def test_load_missing_chat(self):
        folder = self.root / "S"
        write_card(folder, card_v3())
        story = play_store.load(folder)
        self.assertEqual(story.header, {})
        self.assertEqual(story.messages, [])

    def test_load_broken_line(self):
        folder = self.root / "S"
        write_card(folder, card_v3())
        cases = (
            ("line 3 of chat.jsonl is broken", [HEADER, msg("Hello"), "{oops"]),
            ("line 2 of chat.jsonl is broken", [HEADER, {"name": "x"}]),
        )
        for message, lines in cases:
            with self.subTest(message):
                write_chat(folder, *lines)
                self.assertStoryError(message, play_store.load, folder)

    def test_load_v1_flat_card(self):
        folder = self.root / "S"
        write_card(folder, {"name": "Mira", "description": "D"})
        story = play_store.load(folder)
        self.assertEqual(story.card["name"], "Mira")
        self.assertEqual(story.card, {"name": "Mira", "description": "D"})
        for label, card in (("flat, no name", {"description": "D"}),
                            ("v3, empty name", card_v3(name=""))):
            with self.subTest(label):
                write_card(folder, card)
                self.assertStoryError("card.json has no name", play_store.load, folder)

    # ---- play id --------------------------------------------------------

    def test_play_id_created_once(self):
        header = copy.deepcopy(HEADER)
        header["chat_metadata"]["scene_memory"]["state"] = {"place": "inn"}
        story = self.make_story(header=header)
        pid = play_store.ensure_play_id(story)
        self.assertIsNotNone(re.fullmatch("[0-9a-f]{16}", pid))
        self.assertEqual(play_store.ensure_play_id(story), pid)
        meta = story.header["chat_metadata"]["scene_memory"]
        self.assertEqual(meta["play_id"], pid)
        self.assertEqual(meta["state"], {"place": "inn"})
        self.assertEqual(meta["source"], "test")
        # a story with no chat yet has no header: the missing dicts are created
        bare = self.make_story(header=None, folder="T")
        other = play_store.ensure_play_id(bare)
        self.assertEqual(bare.header["chat_metadata"]["scene_memory"]["play_id"], other)
        self.assertNotEqual(other, pid)

    # ---- save -----------------------------------------------------------

    def test_save_round_trip(self):
        story = self.make_story([msg("Hello")])
        play_store.add_turn(story, "Café ☕", "Hello there", "D1")
        play_store.save(story)
        raw = (story.folder / "chat.jsonl").read_bytes()
        self.assertTrue(raw.endswith(b"\n"))
        self.assertFalse((story.folder / "chat.jsonl.tmp").exists())
        text = raw.decode("utf-8")
        self.assertIn("Café ☕", text)
        self.assertNotIn("\\u", text)
        again = play_store.load(story.folder)
        self.assertEqual(again.header, story.header)
        self.assertEqual(again.messages, story.messages)

    def test_save_retries_permission_error(self):
        story = self.make_story([msg("Hello")])
        play_store.add_turn(story, "Hi", "Yo", "D1")
        chat = story.folder / "chat.jsonl"
        real_replace = os.replace
        seen = []

        def flaky(src, dst):
            seen.append(src)
            if len(seen) <= 2:
                raise PermissionError("locked")
            real_replace(src, dst)

        with mock.patch("os.replace", side_effect=flaky) as replace:
            play_store.save(story, attempts=5, wait_s=0)
        self.assertEqual(replace.call_count, 3)
        self.assertEqual(play_store.load(story.folder).messages, story.messages)
        self.assertFalse((story.folder / "chat.jsonl.tmp").exists())

        before = chat.read_bytes()
        play_store.add_turn(story, "More", "Again", "D2")
        with mock.patch("os.replace", side_effect=PermissionError("locked")) as replace:
            self.assertStoryError("could not save the story", play_store.save, story,
                                  attempts=5, wait_s=0)
        self.assertEqual(replace.call_count, 5)
        self.assertEqual(chat.read_bytes(), before)

    # ---- turns ----------------------------------------------------------

    def test_add_turn_lines(self):
        story = self.make_story([msg("Hello")])
        self.assertEqual(play_store.user_name(story), "Ann")
        self.assertEqual(play_store.char_name(story), "Mira")
        play_store.add_turn(story, "Hi", "Hello there", "D")
        self.assertEqual(len(story.messages), 3)
        self.assertEqual(story.messages[-2:], [
            {"name": "Ann", "is_user": True, "is_system": False, "send_date": "D",
             "mes": "Hi", "extra": {}},
            {"name": "Mira", "is_user": False, "is_system": False, "send_date": "D",
             "mes": "Hello there", "extra": {}},
        ])
        header = {key: value for key, value in HEADER.items() if key != "user_name"}
        nameless = self.make_story(header=header, folder="T")
        self.assertEqual(play_store.user_name(nameless), "You")
        play_store.add_turn(nameless, "Hi", "Yo", "D")
        self.assertEqual([m["name"] for m in nameless.messages], ["You", "Mira"])

    def test_redo_target(self):
        story = self.make_story([msg("Hello"), msg("Hi", user=True), msg("R1")])
        self.assertEqual(play_store.redo_target(story), (2, "Hi"))
        for label, messages in (("greeting only", [msg("Hello")]),
                                ("ends on a player line", [msg("Hello"), msg("Hi", user=True)]),
                                ("empty chat", [])):
            with self.subTest(label):
                story = self.make_story(messages)
                self.assertStoryError("nothing to redo", play_store.redo_target, story)

    def test_replace_reply_keeps_old(self):
        first = msg("R1", date="D1", extra={"scene_memory": {"picture": {"file": "p.png"}}})
        story = self.make_story([msg("Hello"), msg("Hi", user=True), first])
        play_store.replace_reply(story, 2, "R2", "D2")
        reply = story.messages[2]
        self.assertEqual((reply["mes"], reply["swipes"], reply["swipe_id"], reply["send_date"]),
                         ("R2", ["R1", "R2"], 1, "D2"))
        self.assertNotIn("picture", reply.get("extra", {}).get("scene_memory", {}))
        play_store.replace_reply(story, 2, "R3", "D3")
        reply = story.messages[2]
        self.assertEqual((reply["mes"], reply["swipes"], reply["swipe_id"], reply["send_date"]),
                         ("R3", ["R1", "R2", "R3"], 2, "D3"))

    def test_visible_ids_and_macros(self):
        story = self.make_story([msg("Hello {{user}}, I am {{Char}}."), msg("Note", system=True),
                                 msg("Hi", user=True), msg("Yo")])
        shown = play_store.visible(story)
        self.assertEqual([m["id"] for m in shown], ["m0s0", "m2s0", "m3s0"])
        self.assertEqual(shown[0], {"id": "m0s0", "name": "Mira", "is_user": False,
                                    "mes": "Hello Ann, I am Mira."})
        self.assertEqual(shown[1], {"id": "m2s0", "name": "Ann", "is_user": True, "mes": "Hi"})
        play_store.replace_reply(story, 3, "Yo again", "D2")
        self.assertEqual(play_store.visible(story)[-1]["id"], "m3s1")

    # ---- prompt ---------------------------------------------------------

    def test_prompt_order(self):
        story = self.make_story(
            description="D {{char}}", personality="P", scenario="S", mes_example="E",
            character_book={"entries": [
                {"content": "L2", "insertion_order": 2, "constant": True},
                {"content": "L1", "insertion_order": 1, "constant": True},
                {"content": "OFF", "enabled": False, "constant": True},
            ]})
        msgs, active = self.build(story)
        self.assertEqual(msgs[0], {"role": "system", "content":
            "Write Mira's next reply in this roleplay with Ann. Stay in character and keep the "
            "story moving.\n\nD Mira\n\nP\n\nS\n\nL1\n\nL2\n\nE"})
        self.assertEqual(active.left_out, 0)

    def test_prompt_card_system_prompt_wins(self):
        story = self.make_story(system_prompt="SP {{user}}", description="D")
        content = self.build(story)[0][0]["content"]
        self.assertTrue(content.startswith("SP Ann\n\n"))
        self.assertNotIn("Stay in character", content)

    def test_prompt_chat_roles(self):
        story = self.make_story([msg("Hello {{user}}"), msg("Hi", user=True), msg("Yo"),
                                 msg("Note", system=True)])
        msgs, active = self.build(story, "Next", upto=4)
        self.assertEqual(msgs[0], {"role": "system", "content": DEFAULT_LINE})
        self.assertEqual(msgs[1:], [
            {"role": "assistant", "content": "Hello Ann"},
            {"role": "user", "content": "Hi"},
            {"role": "assistant", "content": "Yo"},
            {"role": "user", "content": "Next"},
        ])
        self.assertEqual(active.left_out, 0)
        msgs, _ = self.build(story, "Next", upto=1)  # upto is a slice end: messages[:upto]
        self.assertEqual(msgs[1:], [{"role": "assistant", "content": "Hello Ann"},
                                    {"role": "user", "content": "Next"}])

    def test_prompt_history_budget(self):
        def body(k):
            return f"{k:02d}" * 50  # exactly 100 characters

        def chat(greeting):
            return [msg(greeting)] + [msg(body(k), user=k % 2 == 1) for k in range(1, 21)]

        for greeting in ("G", "G" * 1000):  # a long greeting is still kept
            with self.subTest(greeting_chars=len(greeting)):
                story = self.make_story(chat(greeting))
                msgs, _ = self.build(story, "Next", history_chars=250)
                self.assertEqual(msgs[1:], [
                    {"role": "assistant", "content": greeting},
                    {"role": "user", "content": body(19)},
                    {"role": "assistant", "content": body(20)},
                    {"role": "user", "content": "Next"},
                ])

    def test_prompt_lore_budget(self):
        def book(*sizes):
            return {"entries": [{"content": "abc"[i] * n, "insertion_order": i, "constant": True}
                                for i, n in enumerate(sizes)]}

        story = self.make_story(character_book=book(100, 100, 100))
        msgs, active = self.build(story, lore_chars=250)
        # highest insertion_order is kept first: c, then b; a does not fit
        self.assertTrue(msgs[0]["content"].endswith("b" * 100 + "\n\n" + "c" * 100))
        self.assertNotIn("a" * 10, msgs[0]["content"])
        self.assertEqual(active.left_out, 1)

        story = self.make_story(character_book=book(100, 200, 10))
        msgs, active = self.build(story, lore_chars=150)
        self.assertTrue(msgs[0]["content"].endswith("\n\n" + "c" * 10))
        self.assertNotIn("a" * 10, msgs[0]["content"])
        self.assertNotIn("b" * 10, msgs[0]["content"])  # cut at the first entry that does not fit
        self.assertEqual(active.left_out, 2)

    def test_prompt_post_history(self):
        story = self.make_story([msg("Hello"), msg("Hi", user=True), msg("Yo")],
                                post_history_instructions="PH {{char}}")
        msgs, _ = self.build(story, "Next")
        self.assertEqual(msgs[-2:], [{"role": "user", "content": "Next"},
                                     {"role": "system", "content": "PH Mira"}])

    def test_prompt_empty_parts_skipped(self):
        story = self.make_story(description="D", personality="", scenario="   ", mes_example="",
                                system_prompt="", post_history_instructions="",
                                character_book={"entries": []})
        msgs, active = self.build(story)
        self.assertEqual([m["role"] for m in msgs], ["system", "user"])
        self.assertEqual(msgs[0]["content"], DEFAULT_LINE + "\n\nD")
        self.assertEqual(active.left_out, 0)

    def test_lore_entry_only_when_keyword_recent(self):
        book = {"entries": [{"keys": ["castle"], "content": "The castle is old."}]}
        story = self.make_story(character_book=book)
        msgs, active = self.build(story, "hello")
        self.assertNotIn("The castle is old.", msgs[0]["content"])
        self.assertEqual(active.used, [])
        msgs, active = self.build(story, "Let's go to the castle")
        self.assertIn("The castle is old.", msgs[0]["content"])
        self.assertEqual(active.used, ["0"])

    def test_lore_before_after_depth_placement(self):
        book = {"entries": [
            {"keys": [], "constant": True, "content": "BEFORE", "extensions": {"position": 0}},
            {"keys": [], "constant": True, "content": "AFTER", "extensions": {"position": 1}},
            {"keys": [], "constant": True, "content": "DEPTH", "extensions": {"position": 4, "depth": 0, "role": 1}},
        ]}
        story = self.make_story([msg("Hello")], description="DESC", scenario="SCEN",
                                post_history_instructions="PH", character_book=book)
        msgs, active = self.build(story, "Next")
        system = msgs[0]["content"]
        self.assertLess(system.index("BEFORE"), system.index("DESC"))
        self.assertLess(system.index("SCEN"), system.index("AFTER"))
        self.assertEqual(msgs[-3:], [
            {"role": "user", "content": "Next"},
            {"role": "user", "content": "DEPTH"},
            {"role": "system", "content": "PH"},
        ])

    def test_lore_log_feeds_sticky(self):
        header = copy.deepcopy(HEADER)
        header["chat_metadata"]["scene_memory"]["lore_log"] = {"0": ["e1"]}
        book = {"entries": [{"id": "e1", "keys": ["castle"], "content": "Sticky castle lore.",
                             "extensions": {"sticky": 10}}]}
        story = self.make_story(header=header, character_book=book)
        msgs, active = self.build(story, "hello")
        self.assertIn("Sticky castle lore.", msgs[0]["content"])
        self.assertEqual(active.used, ["e1"])
        self.assertEqual(active.fired, [])

    def test_save_book_creates_book_and_keeps_card_fields(self):
        story = self.make_story(name="Mira", description="D", scenario="S")
        folder = story.folder
        before = json.loads((folder / "card.json").read_text(encoding="utf-8"))
        book = {"entries": [{"keys": ["x"], "content": "y"}]}
        play_store.save_book(folder, book)
        after = json.loads((folder / "card.json").read_text(encoding="utf-8"))
        self.assertEqual(after["data"]["character_book"], book)
        for key, value in before["data"].items():
            self.assertEqual(after["data"][key], value)
        for key, value in before.items():
            if key != "data":
                self.assertEqual(after[key], value)
        self.assertFalse((folder / "card.json.tmp").exists())

    # ---- bridge copy and pictures ---------------------------------------

    def test_bridge_copy_drops_picture_caches(self):
        entry = {
            "place": {"name": "Inn", "tags": ["warm"]},
            "story": {"title": "Arrival", "next": ["I wave"]},
            "roam": {"pos": [1, 2]},
            "rooms": {"inn": "inn.png"},
            "sprites": {"Mira": "mira.png"},
        }
        snapshot = copy.deepcopy(entry)
        dup = play_store.bridge_copy(entry)
        self.assertEqual(dup, {key: snapshot[key] for key in ("place", "story", "roam")})
        self.assertEqual(entry, snapshot)
        dup["place"]["tags"].append("cold")
        dup["story"]["title"] = "Other"
        dup["roam"]["pos"][0] = 9
        self.assertEqual(entry, snapshot)

    def test_pictures(self):
        story = self.make_story([msg("Hi", user=True), msg("R1"), msg("More", user=True), msg("R2")])
        self.assertIsNone(play_store.newest_picture(story))
        a, b = {"file": "a.png"}, {"file": "b.png"}
        play_store.set_picture(story, 1, a)
        self.assertEqual(play_store.newest_picture(story), a)
        play_store.set_picture(story, 3, b)
        self.assertEqual(play_store.newest_picture(story), b)
        self.assertEqual(story.messages[1]["extra"]["scene_memory"]["picture"], a)
        self.assertEqual(story.messages[3]["extra"]["scene_memory"]["picture"], b)

    # ---- robustness and swipe info (follow-up) --------------------------

    def bad_utf8_story(self):
        """A story whose chat.jsonl has a header, two good messages and a last line that is not UTF-8."""
        folder = self.root / "S"
        write_card(folder, card_v3())
        good = "".join(json.dumps(line, ensure_ascii=False) + "\n"
                       for line in (HEADER, msg("Hello"), msg("Hi", user=True)))
        (folder / "chat.jsonl").write_bytes(good.encode("utf-8") + b"\xff\n")
        return folder

    def test_list_survives_bad_utf8(self):
        self.bad_utf8_story()
        stories = play_store.list_stories(self.root)
        self.assertEqual([(s["folder"], s["messages"]) for s in stories], [("S", 2)])

    def test_load_bad_utf8(self):
        self.assertStoryError("chat.jsonl could not be read", play_store.load, self.bad_utf8_story())

    def test_save_write_error(self):
        story = self.make_story([msg("Hello")])
        chat = story.folder / "chat.jsonl"
        before = chat.read_bytes()
        (story.folder / "chat.jsonl.tmp").mkdir()  # the temp file cannot be written
        play_store.add_turn(story, "Hi", "Yo", "D1")
        self.assertStoryError("could not save the story", play_store.save, story,
                              attempts=5, wait_s=0)
        self.assertEqual(chat.read_bytes(), before)

    def test_replace_reply_keeps_swipe_info(self):
        reply = dict(msg("R1", date="D1"), swipes=["R1"], swipe_id=0,
                     swipe_info=[{"send_date": "D1", "extra": {}}])
        story = self.make_story([msg("Hello"), msg("Hi", user=True), reply])
        play_store.replace_reply(story, 2, "R2", "D2")
        self.assertEqual(story.messages[2]["swipes"], ["R1", "R2"])
        self.assertEqual(story.messages[2]["swipe_id"], 1)
        self.assertEqual(story.messages[2]["swipe_info"],
                         [{"send_date": "D1", "extra": {}}, {"send_date": "D2", "extra": {}}])
        plain = self.make_story([msg("Hello"), msg("Hi", user=True), msg("R1")], folder="T")
        play_store.replace_reply(plain, 2, "R2", "D2")
        self.assertNotIn("swipe_info", plain.messages[2])

    # ---- saves, rewind and album ----------------------------------------

    def test_save_slot_list_and_load_round_trip(self):
        story = self.make_story([msg("Hello")])
        meta = play_store.save_slot(story, "Spot", 1000)
        old = (self.root / "S" / "chat.jsonl").read_bytes()
        self.assertEqual((meta["name"], meta["messages"], meta["at"]), ("Spot", 1, 1000))
        play_store.add_turn(story, "Hi", "Yo", "D1")
        play_store.save(story)
        self.assertNotEqual((self.root / "S" / "chat.jsonl").read_bytes(), old)
        again = play_store.load_slot(self.root / "S", meta["id"], 2000)
        self.assertEqual((self.root / "S" / "chat.jsonl").read_bytes(), old)
        self.assertEqual(len(again.messages), 1)
        slots = play_store.list_slots(self.root / "S")
        self.assertEqual([s["name"] for s in slots], ["Before load", "Spot"])

    def test_slot_id_rejected(self):
        self.make_story([msg("Hello")])
        for bad in ("..\\x", "20261217-120000-zzzz"):
            self.assertStoryError("no such save", play_store.slot_path, self.root / "S", bad)

    def test_rewind_keeps_up_to_reply_and_saves_first(self):
        story = self.make_story([msg("Hi", user=True), msg("R1"), msg("More", user=True), msg("R2")])
        play_store.rewind(story, 1, 1000)
        again = play_store.load(self.root / "S")
        self.assertEqual([m["mes"] for m in again.messages], ["Hi", "R1"])
        slots = play_store.list_slots(self.root / "S")
        self.assertEqual([s["name"] for s in slots], ["Before rewind"])

    def test_rewind_refuses_user_line_and_last(self):
        story = self.make_story([msg("Hi", user=True), msg("R1")])
        before = (self.root / "S" / "chat.jsonl").read_bytes()
        for index in (0, 1):
            self.assertStoryError("pick a reply to go back to", play_store.rewind, story, index, 1000)
        self.assertEqual((self.root / "S" / "chat.jsonl").read_bytes(), before)

    def test_branch_slot_makes_new_folder(self):
        header = copy.deepcopy(HEADER)
        header["chat_metadata"]["scene_memory"]["play_id"] = "abcd1234abcd1234"
        story = self.make_story([msg("Hello")], header=header)
        slot = play_store.save_slot(story, "S1", 1000)
        self.assertEqual(play_store.branch_slot(self.root, self.root / "S", slot["id"]), "S (branch 1)")
        self.assertEqual(play_store.branch_slot(self.root, self.root / "S", slot["id"]), "S (branch 2)")
        branch = play_store.load(self.root / "S (branch 1)")
        self.assertNotIn("play_id", branch.header["chat_metadata"]["scene_memory"])
        self.assertEqual([m["mes"] for m in branch.messages], ["Hello"])

    def test_save_slot_write_error_is_story_error(self):
        story = self.make_story([msg("Hello")])
        with mock.patch.object(play_store.Path, "write_bytes", side_effect=OSError("full")):
            self.assertStoryError("could not save the story", play_store.save_slot, story, "Spot", 1000)

    def test_load_slot_locked_file_is_story_error(self):
        story = self.make_story([msg("Hello")])
        slot = play_store.save_slot(story, "Spot", 1000)
        folder = self.root / "S"
        before = (folder / "chat.jsonl").read_bytes()
        with mock.patch.object(play_store.os, "replace", side_effect=PermissionError("locked")), \
                mock.patch.object(play_store.time, "sleep"):
            self.assertStoryError("could not save the story", play_store.load_slot, folder, slot["id"], 2000)
        self.assertEqual((folder / "chat.jsonl").read_bytes(), before)
        self.assertFalse((folder / "chat.jsonl.tmp").exists())

    def test_branch_failure_leaves_no_folder(self):
        story = self.make_story([msg("Hello")])
        slot = play_store.save_slot(story, "Spot", 1000)
        for error, message in ((play_store.StoryError("boom"), "boom"), (OSError("disk"), "could not make the branch")):
            with self.subTest(error=type(error).__name__):
                with mock.patch.object(play_store, "save", side_effect=error):
                    self.assertStoryError(message, play_store.branch_slot, self.root, self.root / "S", slot["id"])
                self.assertFalse((self.root / "S (branch 1)").exists())

    def test_album_newest_first_once(self):
        a, b = {"file": "a.png"}, {"file": "b.png"}
        story = self.make_story([msg("Hi", user=True), msg("R1", extra={"scene_memory": {"picture": a}}),
                                 msg("More", user=True), msg("R2", extra={"scene_memory": {"picture": b}}),
                                 msg("Again", user=True), msg("R3", extra={"scene_memory": {"picture": a}})])
        self.assertEqual([p["file"] for p in play_store.album(story)], ["a.png", "b.png"])


if __name__ == "__main__":
    unittest.main()

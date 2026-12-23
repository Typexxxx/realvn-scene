"""Carrying a Janitor chat into the export bundle."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from st_export import card_from_janitor, export_file, save_export

_NONE = object()


def bot(text, minute, main=True):
    return {"is_bot": True, "message": text, "created_at": f"2026-12-01T10:{minute:02}:00+00:00", "is_main": main}


def user(text, minute):
    return {"is_bot": False, "message": text, "created_at": f"2026-12-01T10:{minute:02}:00+00:00", "is_main": True}


def export(messages=_NONE):
    raw = {"id": "c1", "name": "Mara"}
    card = card_from_janitor(raw, None)
    extra = {} if messages is _NONE else {"messages": messages}
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        bundle = save_export(root, "c1", card, raw, None, None, [], [], **extra)
        for n, file in enumerate(bundle["files"]):
            if file["kind"] == "chat":
                text = export_file(root, bundle["id"], n).read_text(encoding="utf-8")
                return bundle, [json.loads(line) for line in text.split("\n")]
    return bundle, None


class ChatExport(unittest.TestCase):
    def test_header_then_one_line_per_turn_in_time_order(self):
        _, lines = export([user("Hi.", 1), bot("Welcome.", 0)])
        self.assertEqual(lines[0], {"chat_metadata": {}, "user_name": "unused", "character_name": "unused"})
        self.assertEqual(lines[1], {"name": "Mara", "is_user": False, "is_system": False,
                                    "send_date": "2026-12-01T10:00:00+00:00", "mes": "Welcome."})
        self.assertEqual((lines[2]["name"], lines[2]["is_user"], lines[2]["mes"]), ("User", True, "Hi."))
        self.assertEqual(len(lines), 3)

    def test_versions_of_a_reply_become_swipes_with_the_kept_one_shown(self):
        _, lines = export([user("Hi.", 0), bot("A", 1, False), bot("B", 2), bot("C", 3, False), user("Ok.", 4)])
        self.assertEqual(len(lines), 4)
        self.assertEqual((lines[2]["mes"], lines[2]["swipes"], lines[2]["swipe_id"]), ("B", ["A", "B", "C"], 1))

    def test_turn_with_one_version_has_no_swipes(self):
        _, lines = export([bot("Only.", 0)])
        self.assertNotIn("swipes", lines[1])
        self.assertNotIn("swipe_id", lines[1])

    def test_two_kept_replies_in_a_row_stay_two(self):
        _, lines = export([bot("A", 0), bot("B", 1)])
        self.assertEqual([line["mes"] for line in lines[1:]], ["A", "B"])

    def test_line_breaks_quotes_and_markup_are_kept(self):
        text = 'She says "stay".\n\n*She waits.* {{user}} \u00e9 \u2028 end'
        bundle, lines = export([bot(text, 0)])
        self.assertEqual(lines[1]["mes"], text)
        self.assertEqual([file["kind"] for file in bundle["files"]], ["card", "chat"])

    def test_no_messages_or_junk_means_no_chat_file(self):
        for messages in (_NONE, None, [], "junk", [None, 3, {"message": 5}, {"is_bot": True, "message": "  "}]):
            with self.subTest(messages=messages):
                bundle, lines = export(messages)
                self.assertIsNone(lines)
                self.assertEqual([file["kind"] for file in bundle["files"]], ["card"])


if __name__ == "__main__":
    unittest.main()

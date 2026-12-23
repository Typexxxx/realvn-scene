import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import story

CASES = json.loads((Path(__file__).parent / "fixtures" / "fingerprint_cases.json").read_text(encoding="utf-8"))
FULL = ("Hi.\n[[story: title=Arrival; ended=They met; next=I wave | I sit | I leave | extra; beat=2; "
        "chapter=The Inn; arc=a | b]]\n")


OLD_SAMPLE_FIELDS = {
    "title": "Rain at the Gate",
    "ended": "They agreed to meet at dawn",
    "next": "I ring the bell | I look for shelter",
    "chapter": "The Missing Letter",
    "arc": "Meet the guard | Find the letter | Read the seal | Follow the courier | Reach the inn",
}


def same(a: str, b: str) -> bool:
    return a.casefold() == b.casefold()


def snap(place="Tavern", time_="night", outfits=None):
    return {"outfits": outfits or {}, "place": place, "time": time_}


def rec(st, n, reply, marks=(), scene_new=None, items=None, snapshot=None, same_place=same):
    """record() with a request id of its own."""
    return story.record(st, request_id=f"r{n}", marks=set(marks), reply=reply, scene_new=scene_new,
                        snapshot=snapshot if snapshot is not None else snap(), items=items, same_place=same_place)


class TestFingerprint(unittest.TestCase):
    def test_fingerprint_cases(self):
        for case in CASES:
            self.assertEqual(story.fingerprint(case["text"]), case["mark"], case["text"])


class TestRequestMarks(unittest.TestCase):
    REPLY = "She smiles at you. \"Welcome back,\" she says."

    def test_request_marks_skip_name_prefix(self):
        for prefix in ("Seraphina: ", "Mia Chan: ", "A B C D: "):
            self.assertIn(story.fingerprint(self.REPLY), story.request_marks(prefix + self.REPLY), prefix)

    def test_request_marks_plain_text_and_long_text(self):
        self.assertIn(story.fingerprint(self.REPLY), story.request_marks(self.REPLY))
        long = " ".join(f"w{n}" for n in range(60))
        marks = story.request_marks("Name: " + long)
        self.assertIn(story.fingerprint(long), marks)
        self.assertTrue(all(len(m.split()) <= 24 for m in marks))
        self.assertEqual(len(marks), 5)

    def test_request_marks_no_words_no_marks(self):
        self.assertEqual(story.request_marks("  \n ![x](http://y)"), set())


class TestParse(unittest.TestCase):
    def test_parse_full_tag(self):
        text, items = story.parse_story(FULL)
        self.assertEqual(text, "Hi.\n")
        self.assertEqual(items, {"title": "Arrival", "ended": "They met", "next": ["I wave", "I sit", "I leave"],
                                 "beat": 2, "chapter": "The Inn", "arc": ["a", "b"]})

    def test_parse_limits(self):
        _, items = story.parse_story("[[story: title=" + "t" * 100 + "; ended=" + "e" * 300 + "; chapter=" + "c" * 90
                                     + "; next=" + " | ".join(["n" * 100] * 5) + "; beat=Off]]")
        self.assertEqual(len(items["title"]), 60)
        self.assertEqual(len(items["ended"]), 200)
        self.assertEqual(len(items["chapter"]), 50)
        self.assertEqual([len(n) for n in items["next"]], [80, 80, 80])
        self.assertEqual(items["beat"], "off")
        _, items = story.parse_story("[[story: arc=" + "|".join(["a" * 125] * 9) + "]]")  # 1,150 characters inside
        self.assertEqual([len(a) for a in items["arc"]], [120] * 7)

    def test_parse_empty_list_items_dropped(self):
        _, items = story.parse_story("[[story: next=| |; arc= ||; beat=0; title=T]]")
        self.assertEqual(items, {"beat": 0, "title": "T"})

    def test_parse_copied_samples_leave_real_list_items_in_order(self):
        _, items = story.parse_story(
            "[[story: title=Rain at the Gates; next=I ring the bell | I step inside | <idea> | I knock | I wait; "
            "arc=Meet the guard | Question the clerk | <planned step> | Find the ledger; beat=1]]"
        )
        self.assertEqual(items, {"title": "Rain at the Gates", "next": ["I step inside", "I knock", "I wait"],
                                 "arc": ["Question the clerk", "Find the ledger"], "beat": 1})

    def test_parse_garbage_items_ignored(self):
        text, items = story.parse_story("a [[story: beat=soon; colour=red]] b")
        self.assertEqual((text, items), ("a  b", None))
        self.assertEqual(story.parse_story("plain [x] text"), ("plain [x] text", None))
        self.assertIsNone(story.parse_story("[[story: beat=-1]]")[1])

    def test_parse_two_tags_merge_in_order(self):
        text, items = story.parse_story("x[[story: title=A; next=a]]y[[story: title=B]]z")
        self.assertEqual(text, "xyz")
        self.assertEqual(items, {"title": "B", "next": ["a"]})

    def test_parse_lenient_spacing_and_colon(self):
        _, items = story.parse_story("[[ STORY : Title : Hello\nBeat = 3 ]]")
        self.assertEqual(items, {"title": "Hello", "beat": 3})

    def test_parse_overlong_not_matched(self):
        text = "a [[story: title=" + "x" * 1700 + "]] b"
        self.assertEqual(story.parse_story(text), (text, None))

    def test_parse_maximum_tag_fits(self):
        body = ("title=" + "t" * 60 + "; ended=" + "e" * 200 + "; next=" + " | ".join(["n" * 80] * 3) + "; beat=off; chapter="
                + "c" * 50 + "; arc=" + " | ".join(["a" * 120] * 7))
        self.assertGreater(len(body), 1200)
        text, items = story.parse_story("x [[story: " + body + "]] y")
        self.assertEqual(text, "x  y")
        self.assertEqual((len(items["title"]), len(items["ended"]), len(items["arc"])), (60, 200, 7))


class TestStripper(unittest.TestCase):
    def run_pieces(self, pieces):
        s, out = story.StoryStripper(), ""
        for p in pieces:
            out += s.feed(p)
        return out + s.flush(), s.items

    def test_stripper_split_anywhere(self):
        out, items = self.run_pieces(["Text [[sto", "ry: title=A", "rrival]] end"])
        self.assertEqual(out, "Text  end")
        self.assertNotIn("[[", out)
        self.assertEqual(items["title"], "Arrival")

    def test_stripper_every_cut_point(self):
        whole = "She smiles.\n" + FULL.split("\n", 1)[1].rstrip("\n")
        for cut in range(1, len(whole)):
            out, items = self.run_pieces([whole[:cut], whole[cut:]])
            self.assertEqual(out, "She smiles.\n", cut)
            self.assertEqual(items["arc"], ["a", "b"], cut)

    def test_live2_markdown_chapter_is_hidden_at_every_stream_cut(self):
        arc = ["Sana sizes Kai up at the door", "Kai proves he's not spineless",
               "The night out actually happens", "Sana lets one crack in the wall",
               "Something real beneath the spite"]
        prose = "*The door swung inward.*"
        reply = "**Chapter 1 — The Doorway Test**\n*Arc: " + " | ".join(arc) + "*\n\n---\n\n" + prose
        expected = (prose, {"chapter": "The Doorway Test", "arc": arc})
        for cut in range(1, len(reply)):
            self.assertEqual(self.run_pieces([reply[:cut], reply[cut:]]), expected, cut)

    def test_stripper_unclosed_hidden(self):
        out, items = self.run_pieces(["Hi [[story: title=X"])
        self.assertEqual(out, "Hi ")
        self.assertEqual(items, {"title": "X"})

    def test_stripper_long_tag_hidden_whole(self):
        tag = ("[[story: title=" + "t" * 60 + "; ended=" + "e" * 200 + "; next=" + " | ".join(["n" * 80] * 3) + "; arc="
               + " | ".join(["a" * 120] * 7) + "]]")
        self.assertGreater(len(tag), 1200)
        for cut in (5, 300, 700, 1250, len(tag) - 1):
            out, items = self.run_pieces(["Hi. " + tag[:cut], tag[cut:] + " Bye."])
            self.assertEqual(out, "Hi.  Bye.", cut)
            self.assertEqual(len(items["arc"]), 7, cut)

    def test_stripper_unclosed_tag_logs_the_dropped_length(self):
        swallowed = "[[story: title=Secret; next=I wa"
        with self.assertLogs("story", level="WARNING") as cm:
            self.run_pieces(["Hi " + swallowed])
        self.assertEqual(len(cm.records), 1)
        self.assertIn(f"{len(swallowed)} characters", cm.output[0])
        self.assertNotIn("Secret", cm.output[0])  # lengths only, never the chat's words

    def test_stripper_closed_tag_logs_nothing(self):
        with self.assertNoLogs("story", level="WARNING"):
            self.run_pieces(["Hi [[story: title=A]] [[b]]"])

    def test_stripper_releases_non_tag(self):
        out, items = self.run_pieces(["a [[b]] c"])
        self.assertEqual(out, "a [[b]] c")
        self.assertIsNone(items)
        out, items = self.run_pieces(["a [", "[x] d [[sta", "te: place=hall]]"])
        self.assertEqual(out, "a [[x] d [[state: place=hall]]")
        self.assertIsNone(items)


class TestRecord(unittest.TestCase):
    def test_record_first_reply_opens_scene(self):
        st = story.empty()
        scene = rec(st, 1, "She waves.")
        self.assertEqual(len(st["scenes"]), 1)
        self.assertIs(scene, st["scenes"][0])
        self.assertIsNone(scene["parent"])
        self.assertEqual(scene["id"], "s1")
        self.assertEqual(scene["turns"], 1)
        self.assertEqual(scene["mark"], story.fingerprint("She waves."))
        self.assertEqual(scene["state_start"], snap())
        self.assertIsNot(scene["state_start"], scene["state_end"])

    def test_record_without_items_falls_back(self):
        st = story.empty()
        self.assertEqual(rec(st, 1, "x", snapshot=snap("Tavern", "night"))["title"], "Tavern, night")
        self.assertEqual(rec(st, 2, "y", scene_new=True, snapshot=snap("Forest", ""))["title"], "Forest")
        self.assertEqual(rec(st, 3, "z", scene_new=True, snapshot={})["title"], "Scene 3")

    def test_record_same_scene_counts_turns(self):
        st = story.empty()
        first = rec(st, 1, "She waves.")
        again = rec(st, 2, "More.", marks={first["mark"]}, scene_new=False, snapshot=snap(outfits={"A": "red"}))
        self.assertEqual(len(st["scenes"]), 1)
        self.assertIs(again, first)
        self.assertEqual(first["turns"], 2)
        self.assertEqual(first["state_end"]["outfits"], {"A": "red"})
        self.assertEqual(first["state_start"]["outfits"], {})

    def test_record_new_scene_links_parent_and_ended(self):
        st = story.empty()
        first = rec(st, 1, "She waves.")
        second = rec(st, 2, "The woods.", marks={first["mark"]}, snapshot=snap("Forest"),
                     items={"title": "Woods", "ended": "They talked"}, same_place=lambda a, b: False)
        self.assertEqual(len(st["scenes"]), 2)
        self.assertEqual(second["parent"], first["id"])
        self.assertEqual(second["title"], "Woods")
        self.assertEqual(first["summary"], "They talked")
        self.assertEqual(second["summary"], "")

    def test_record_copied_samples_store_no_metadata(self):
        placeholders = {"title": "<short scene title>", "ended": "<what just ended>",
                        "next": "<idea> | <idea>", "chapter": "<chapter title>",
                        "arc": " | ".join(["<planned step>"] * 5), "beat": "<step number or off>"}
        for fields in (OLD_SAMPLE_FIELDS, placeholders):
            with self.subTest(title=fields["title"]):
                st = story.empty()
                prior = rec(st, 1, "The boat approaches the dock.")
                tag = "; ".join(f"{key}={value}" for key, value in fields.items())
                visible, items = story.parse_story(f"We tie up at the pier.\n[[story: {tag}]]")
                self.assertEqual((visible, items), ("We tie up at the pier.\n", None))
                scene = rec(st, 2, visible, marks={prior["mark"]}, scene_new=True,
                            snapshot=snap("Pier", ""), items=items)
                self.assertEqual((scene["title"], scene["next"], scene["beat"]), ("Pier", [], None))
                self.assertEqual((prior["summary"], st["chapters"]), ("", []))

    def test_record_place_change_alone_opens_scene(self):
        st = story.empty()
        first = rec(st, 1, "a one")
        rec(st, 2, "b two", marks={first["mark"]}, scene_new=False, snapshot=snap("Forest"))
        self.assertEqual(len(st["scenes"]), 2)

    def test_record_empty_place_never_splits(self):
        st = story.empty()
        first = rec(st, 1, "a one", snapshot=snap(""))
        rec(st, 2, "b two", marks={first["mark"]}, snapshot=snap("Forest"), same_place=lambda a, b: False)
        self.assertEqual(len(st["scenes"]), 1)  # the old scene has no place to compare with

    def test_record_scene_new_flag_wins(self):
        st = story.empty()
        first = rec(st, 1, "a one")
        rec(st, 2, "b two", marks={first["mark"]}, scene_new=True)
        self.assertEqual(len(st["scenes"]), 2)

    def test_record_empty_reply_is_skipped(self):
        st = story.empty()
        for n, reply in enumerate(("", "  \n", "![scene](https://h.example/img/abc)", "*...*"), 1):
            self.assertIsNone(rec(st, n, reply), reply)
        self.assertEqual(st, story.empty())  # no scene, no request id kept: the id may come again with a reply
        self.assertIsNotNone(rec(st, 1, "She waves."))

    def test_record_retry_adds_nothing(self):
        st = story.empty()
        first = rec(st, 1, "She waves.")
        self.assertIs(rec(st, 1, "She waves."), first)  # the scene that request made, not a second one
        self.assertEqual(len(st["scenes"]), 1)
        self.assertEqual((first["turns"], st["done"]), (1, {"r1": first["id"]}))

    def test_record_reroll_replaces_reply(self):
        st = story.empty()
        first = rec(st, 1, "one one", snapshot=snap("Tavern"), items={"title": "Inn", "next": ["x"]})
        second = rec(st, 2, "two two", marks={first["mark"]}, snapshot=snap("Forest", "dawn"), same_place=lambda a, b: False,
                     items={"title": "Woods", "ended": "They talked", "next": ["I run"]})
        again = rec(st, 2, "two other", marks={first["mark"]}, snapshot=snap("Cave", "dusk", {"A": "red"}),
                    same_place=lambda a, b: False,
                    items={"title": "Cave", "ended": "They fought", "next": ["I hide", "I wait"]})
        self.assertIs(again, second)
        self.assertEqual(len(st["scenes"]), 2)
        self.assertEqual((second["mark"], second["title"], second["turns"]), (story.fingerprint("two other"), "Cave", 1))
        self.assertEqual((second["place"], second["time"], second["parent"]), ("Cave", "dusk", first["id"]))
        self.assertEqual((second["state_start"], second["state_end"]), (snap("Cave", "dusk", {"A": "red"}),) * 2)
        self.assertEqual((second["next"], second["next_at"]), (["I hide", "I wait"], 1))
        self.assertEqual(first["summary"], "They fought")
        self.assertEqual(len(st["done"]), 2)

    def test_record_reroll_without_items_falls_back(self):
        st = story.empty()
        rec(st, 1, "one one", snapshot=snap("Tavern", "night"), items={"title": "Inn", "next": ["x"]})
        scene = rec(st, 1, "other", snapshot=snap("Tavern", "night"))
        self.assertEqual((scene["title"], scene["next"], scene["next_at"]), ("Tavern, night", [], 0))

    def test_record_reroll_inside_a_scene_keeps_turns(self):
        st = story.empty()
        first = rec(st, 1, "one one", items={"next": ["a"]})
        mid = rec(st, 2, "mid mid", marks={first["mark"]}, scene_new=False, snapshot=snap(outfits={"A": "red"}),
                  items={"next": ["b"]})
        again = rec(st, 2, "mid other", marks={first["mark"]}, scene_new=False, snapshot=snap(outfits={"A": "blue"}),
                    items={"next": ["c"]})
        self.assertIs(again, mid)
        self.assertEqual(len(st["scenes"]), 1)
        self.assertEqual((first["turns"], first["mark"]), (2, story.fingerprint("one one")))
        self.assertEqual((first["state_end"]["outfits"], first["state_start"]["outfits"]), ({"A": "blue"}, {}))
        self.assertEqual((first["next"], first["next_at"]), (["c"], 2))

    def test_record_reroll_arc_replaces_the_chapter(self):
        st = story.empty()
        first = rec(st, 1, "one one", items={"chapter": "One", "arc": ["a", "b"]})
        chapter_id = first["chapter"]
        rec(st, 1, "one other", items={"chapter": "Two", "arc": ["x"]})
        self.assertEqual([(c["id"], c["name"], c["arc"]) for c in st["chapters"]], [(chapter_id, "Two", ["x"])])
        self.assertEqual((first["chapter"], first["beat"]), (chapter_id, 0))
        again = rec(st, 1, "one third")  # this reply has no arc: the scene is no part of the plan any more
        self.assertEqual((again["chapter"], again["beat"]), (None, None))
        self.assertEqual(len(st["chapters"]), 1)

    def test_record_reroll_of_a_dropped_scene_does_nothing(self):
        st = story.empty()
        rec(st, 1, "one one")
        st["scenes"].clear()
        self.assertIsNone(rec(st, 1, "other"))
        self.assertEqual(st["scenes"], [])

    def test_record_old_done_list_is_replaced(self):
        st = {**story.empty(), "done": ["r1"]}
        self.assertIsNotNone(rec(st, 1, "one one"))
        self.assertEqual(len(st["scenes"]), 1)
        self.assertEqual(st["done"], {"r1": "s1"})

    def test_record_next_ideas_stamp_turn(self):
        st = story.empty()
        first = rec(st, 1, "a one", items={"next": ["I wave"]})
        self.assertEqual((first["next"], first["next_at"]), (["I wave"], 1))
        rec(st, 2, "b two", marks={first["mark"]}, scene_new=False)
        rec(st, 3, "c three", marks={first["mark"]}, scene_new=False, items={"next": ["I sit", "I go"]})
        self.assertEqual((first["next"], first["next_at"], first["turns"]), (["I sit", "I go"], 3, 3))

    def test_record_arc_makes_chapter(self):
        st = story.empty()
        first = rec(st, 1, "a one", items={"chapter": "The Inn", "arc": ["a", "b"]})
        self.assertEqual(len(st["chapters"]), 1)
        chapter = st["chapters"][0]
        self.assertEqual((chapter["name"], chapter["arc"]), ("The Inn", ["a", "b"]))
        self.assertEqual((first["chapter"], first["beat"]), (chapter["id"], 0))
        second = rec(st, 2, "b two", marks={first["mark"]}, scene_new=True)
        self.assertEqual((second["chapter"], second["beat"]), (chapter["id"], 0))
        third = rec(st, 3, "c three", marks={second["mark"]}, scene_new=True, items={"beat": 1})
        self.assertEqual((third["chapter"], third["beat"]), (chapter["id"], 1))
        fourth = rec(st, 4, "d four", marks={third["mark"]}, scene_new=True, items={"arc": ["x"]})
        self.assertEqual(st["chapters"][1]["name"], "Chapter 2")
        self.assertEqual((fourth["chapter"], fourth["beat"]), (st["chapters"][1]["id"], 0))

    def test_record_without_cur_inherits_nothing(self):
        scene = rec(story.empty(), 1, "x")
        self.assertEqual((scene["chapter"], scene["beat"]), (None, None))

    def test_again_clears_ideas_of_a_swiped_reply(self):
        st = story.empty()
        first = story.record(st, request_id="r1", marks=set(), reply="She opens the door.", scene_new=None,
                             snapshot=snap(), items={"next": ["a"]}, same_place=same)
        second = story.record(st, request_id="r2", marks={first["mark"]}, reply="She steps in.", scene_new=None,
                              snapshot=snap(), items={"next": ["b", "c"]}, same_place=same)
        self.assertIs(story.view(st, second, lambda _: None)["fresh"], True)
        again = story.record(st, request_id="r2", marks={first["mark"]}, reply="She steps outside.", scene_new=None,
                             snapshot=snap(), items=None, same_place=same)
        got = story.view(st, again, lambda _: None)
        self.assertEqual(got["next"], [])
        self.assertIs(got["fresh"], False)
        again = story.record(st, request_id="r2", marks={first["mark"]}, reply="She runs.", scene_new=None,
                             snapshot=snap(), items={"next": ["d"]}, same_place=same)
        got = story.view(st, again, lambda _: None)
        self.assertEqual(got["next"], ["d"])
        self.assertIs(got["fresh"], True)

    def test_record_caps(self):
        st, prev = story.empty(), set()
        for n in range(305):
            prev = {rec(st, n, f"reply number {n}", marks=prev, scene_new=True)["mark"]}
        self.assertEqual(len(st["scenes"]), 300)
        self.assertEqual(st["scenes"][0]["id"], "s6")
        self.assertEqual(len(st["done"]), 100)
        self.assertEqual(list(st["done"])[-1], "r304")
        self.assertEqual(len(story.line(st, st["scenes"][-1])), 300)  # the walk stops at the dropped parent

    def test_line_follows_marks(self):
        st = story.empty()
        s1 = rec(st, 1, "one one")
        s2 = rec(st, 2, "two two", marks={s1["mark"]}, scene_new=True)
        s3 = rec(st, 3, "three three", marks={s2["mark"]}, scene_new=True)
        s4 = rec(st, 4, "four four", marks={s1["mark"], s2["mark"]}, scene_new=True)  # a branch from s2
        self.assertEqual(s4["parent"], s2["id"])
        ids = lambda marks: [s["id"] for s in story.line(st, story.current_scene(st, marks))]  # noqa: E731
        self.assertEqual(ids({s1["mark"], s2["mark"], s4["mark"]}), [s1["id"], s2["id"], s4["id"]])
        self.assertEqual(ids({s1["mark"], s2["mark"], s3["mark"]}), [s1["id"], s2["id"], s3["id"]])
        self.assertIsNone(story.current_scene(st, {"nothing"}))
        self.assertEqual(story.line(st, None), [])


class TestInstruction(unittest.TestCase):
    def scene(self, **kw):
        base = {"id": "s1", "parent": None, "chapter": "c2", "beat": 1, "turns": 1, "next_at": 1, "next": ["I wait"]}
        return {**base, **kw}

    def with_arc(self, arc=("a", "b", "c")):
        return {**story.empty(), "chapters": [{"id": "c2", "name": "N", "arc": list(arc)}]}

    def test_instruction_asks_again_when_saved_ideas_are_only_template(self):
        self.assertNotIn(story.NEXT_AGAIN, story.instruction(story.empty(), self.scene()))
        self.assertIn(story.NEXT_AGAIN, story.instruction(story.empty(), self.scene(next=["<[tone] idea>"])))

    def test_instruction_first_turn(self):
        text = story.instruction(story.empty(), None)
        self.assertIn(story.RULE.format(beat=""), text)
        self.assertIn(story.FIRST, text)
        self.assertIn(story.ARC, text)
        self.assertNotIn(story.PLAN.split("{")[0], text)
        self.assertNotIn(story.NEXT_AGAIN, text)

    def test_instruction_first_turn_uses_one_template_for_scene_and_arc(self):
        text = story.instruction(story.empty(), None)
        self.assertEqual(text.count("[[story:"), 1)
        self.assertEqual(text.count("]]"), 1)
        template = text.split("[[story:", 1)[1].split("]]", 1)[0]
        for field in ("title=", "next=", "chapter=", "arc="):
            self.assertIn(field, template)

    def test_instruction_example_has_separate_next_ideas_and_arc_steps(self):
        text = story.instruction(story.empty(), None)
        template = text.split("[[story:", 1)[1].split("]]", 1)[0]
        fields = dict(field.strip().split("=", 1) for field in template.split(";"))
        self.assertEqual(len(fields["next"].split("|")), 2)
        self.assertEqual(len(fields["arc"].split("|")), 5)

    def test_instruction_omits_old_samples(self):
        cases = ((story.empty(), None), (self.with_arc(), self.scene()), (self.with_arc(), self.scene(beat="off")))
        for st, cur in cases:
            text = story.instruction(st, cur)
            for field in OLD_SAMPLE_FIELDS.values():
                for sample in field.split(" | "):
                    with self.subTest(sample=sample, beat=cur["beat"] if cur else None):
                        self.assertNotIn(sample, text)

    def test_instruction_plan_and_beat(self):
        text = story.instruction(self.with_arc(), self.scene(beat=1))
        self.assertIn(story.RULE.format(beat=story.BEAT), text)
        self.assertIn(story.PLAN.format(step="b"), text)
        self.assertNotIn(story.ARC, text)
        self.assertNotIn(story.FIRST, text)
        self.assertIn(story.PLAN.format(step="a"), story.instruction(self.with_arc(), self.scene(beat=None)))
        self.assertIn(story.PLAN.format(step="a"), story.instruction(self.with_arc(), self.scene(beat=0)))

    def test_instruction_replan(self):
        for beat in ("off", 3, 9):
            text = story.instruction(self.with_arc(), self.scene(beat=beat))
            self.assertIn(story.ARC, text, beat)
            self.assertNotIn(story.PLAN.split("{")[0], text, beat)
        self.assertIn(story.ARC, story.instruction(story.empty(), self.scene(chapter=None)))

    def test_active_plan_finishes_with_the_tag_due_for_this_reply(self):
        for ideas, due in ((["I wait"], "On a scene change"), ([], "This reply")):
            with self.subTest(ideas=ideas):
                text = story.instruction(self.with_arc(), self.scene(next=ideas))
                plan = text.index(story.PLAN.format(step="b"))
                cue = text.rfind(due)
                self.assertGreater(cue, plan)
                self.assertIn("end with", text[cue:text.index("[[story:")])
                self.assertTrue(text.endswith("]]"))
                self.assertNotIn("arc=", text)

    def test_instruction_next_again(self):
        st = self.with_arc()
        self.assertIn(story.NEXT_AGAIN, story.instruction(st, self.scene(turns=7, next_at=1)))
        self.assertNotIn(story.NEXT_AGAIN, story.instruction(st, self.scene(turns=6, next_at=1)))

    def test_instruction_every_reply_asks_for_next(self):
        st = self.with_arc()
        cur = self.scene(turns=2, next_at=2)
        self.assertNotIn(story.NEXT_AGAIN, story.instruction(st, cur))
        text = story.instruction(st, cur, every=True)
        self.assertIn(story.NEXT_AGAIN, text)
        self.assertIn("This reply must end with", text)

    def test_next_asks_for_tone(self):
        for st, cur in ((story.empty(), None), (self.with_arc(), self.scene())):
            text = story.instruction(st, cur)
            self.assertIn(story.TONE_RULE, text)
            self.assertIn("next=<idea> | <idea>", text)

    def test_next_items_lose_copied_angle_brackets(self):
        _, items = story.parse_story(
            "Hi.\n[[story: title=Pool; next=<[kind] ask Rin about her day> | <[bold] slide closer> | <[tone] idea>]]")
        self.assertEqual(items, {"title": "Pool", "next": ["[kind] ask Rin about her day", "[bold] slide closer"]})

    def test_next_items_plain_tone_unchanged(self):
        _, items = story.parse_story("[[story: next=[flirty] guess the price | Leave]]")
        self.assertEqual(items, {"next": ["[flirty] guess the price", "Leave"]})

    def test_instruction_hint_on_first_reply_and_new_chapter(self):
        self.assertEqual(story.HINT,
                         " If it fits, let a character point out somewhere to go or something to decide. Never mention buttons, maps or menus.")
        self.assertIn(story.HINT, story.instruction(story.empty(), None, hint=True))
        self.assertNotIn(story.HINT, story.instruction(story.empty(), None, hint=False))
        self.assertNotIn(story.HINT, story.instruction(self.with_arc(), self.scene(beat=1), hint=True))
        self.assertIn(story.HINT, story.instruction(self.with_arc(), self.scene(beat=3), hint=True))


class ViewSprites(unittest.TestCase):
    def setUp(self):
        self.st = story.empty()
        self.cur = rec(self.st, 1, "She waves.",
                       snapshot=snap("Tavern", "night", {"Rin": "red dress", "Kai": "coat"}))

    def test_view_people_sprites(self):
        got = story.view(self.st, self.cur, lambda p: None,
                         lambda n, o: "U/" + n if n == "Rin" else None)
        self.assertEqual(got["people"], [{"name": "Rin", "outfit": "red dress", "sprite": "U/Rin"},
                                         {"name": "Kai", "outfit": "coat", "sprite": None}])

    def test_view_without_sprite_url_has_no_sprite_key(self):
        got = story.view(self.st, self.cur, lambda p: None)
        for person in got["people"]:
            self.assertNotIn("sprite", person)


class TestView(unittest.TestCase):
    def test_view_shape(self):
        st = story.empty()
        first = rec(st, 1, "one one", snapshot=snap("Tavern", "night"), items={"title": "Arrival", "chapter": "The Inn", "arc": ["a", "b"]})
        second = rec(st, 2, "two two", marks={first["mark"]}, scene_new=True, snapshot=snap("Forest", "dawn"),
                     items={"title": "Woods", "ended": "They talked", "next": ["I run"]})
        st["chapters"].append({"id": "c99", "name": "unused", "arc": []})
        rooms = lambda place: "/img/x" if place == "Tavern" else None  # noqa: E731
        got = story.view(st, second, rooms)
        self.assertEqual(got["on"], True)
        self.assertEqual(got["current"], second["id"])
        self.assertEqual(got["next"], ["I run"])
        self.assertEqual(got["beat"], 0)
        self.assertEqual([s["id"] for s in got["scenes"]], [first["id"], second["id"]])
        self.assertEqual(got["scenes"][0], {"id": first["id"], "title": "Arrival", "summary": "They talked",
                                            "chapter": first["chapter"], "time": "night", "room": "/img/x",
                                            "mark": first["mark"]})
        self.assertIsNone(got["scenes"][1]["room"])
        self.assertEqual(got["chapters"], [{"id": first["chapter"], "name": "The Inn", "arc": ["a", "b"]}])
        json.dumps(got)

    def test_view_prefers_newest_ideas_on_current_parent_chain(self):
        st = story.empty()
        first = rec(st, 1, "At the gate.", items={"next": ["I ring the bell"]})
        second = rec(st, 2, "The door opens.", marks={first["mark"]}, scene_new=True,
                     items={"next": ["I ask about the letter", "I look inside"]})
        third = rec(st, 3, "The hall is quiet.", marks={second["mark"]}, scene_new=True)
        current = rec(st, 4, "We reach the courtyard.", marks={third["mark"]}, scene_new=True)
        rec(st, 5, "A different path.", marks={third["mark"]}, scene_new=True,
            items={"next": ["I take the stairs"]})

        self.assertEqual(story.view(st, current, lambda _: None)["next"],
                         ["I ask about the letter", "I look inside"])

        rec(st, 6, "I spot a bench.", marks={current["mark"]}, items={"next": ["I sit on the bench"]})
        self.assertEqual(story.view(st, current, lambda _: None)["next"], ["I sit on the bench"])

    def test_view_expires_ancestor_ideas_by_turns(self):
        st = story.empty()
        first = rec(st, 1, "At the gate.", items={"next": ["I knock on the gate"]})
        for n in range(2, 6):
            rec(st, n, f"Waiting at the gate. {n}", marks={first["mark"]})
        current = rec(st, 6, "Inside the hall.", marks={first["mark"]}, scene_new=True)

        self.assertEqual(story.view(st, current, lambda _: None)["next"], ["I knock on the gate"])

        rec(st, 7, "The door closes.", marks={current["mark"]})
        self.assertEqual(story.view(st, current, lambda _: None)["next"], [])

    def test_view_cleans_ideas_saved_with_template_brackets(self):
        st = story.empty()
        cur = rec(st, 1, "At the springs.", items={"next": ["<[kind] ask Rin about her day>", "<[tone] idea>", "<idea>"]})
        self.assertEqual(story.view(st, cur, lambda _: None)["next"], ["[kind] ask Rin about her day"])

    def test_view_gains_strip_fields(self):
        st = story.empty()
        first = rec(st, 1, "She waves.",
                    snapshot=snap("Tavern", "evening", {"Mira": "red dress", "Tom": "coat"}),
                    items={"title": "Arrival", "next": ["I wave"]})
        got = story.view(st, first, lambda place: "/img/x" if place == "Tavern" else None)
        self.assertIs(got["fresh"], True)
        self.assertEqual(got["place"], "Tavern")
        self.assertEqual(got["time"], "evening")
        self.assertIsNone(got["chapter"])
        self.assertEqual(got["people"], [{"name": "Mira", "outfit": "red dress"}, {"name": "Tom", "outfit": "coat"}])
        self.assertEqual(got["places"], [{"name": "Tavern", "room": "/img/x"}])

    def test_view_fresh_only_for_the_newest_turn(self):
        st = story.empty()
        first = rec(st, 1, "She waves.", items={"next": ["I wave"]})
        second = rec(st, 2, "She nods.", marks={first["mark"]})
        got = story.view(st, second, lambda _: None)
        self.assertIs(got["fresh"], False)
        self.assertEqual(got["next"], ["I wave"])
        third = rec(st, 3, "She smiles.", marks={first["mark"]}, items={"next": ["I wait"]})
        got = story.view(st, third, lambda _: None)
        self.assertIs(got["fresh"], True)
        self.assertEqual(got["next"], ["I wait"])

    def test_view_places_dedupe_and_order(self):
        st = story.empty()
        first = rec(st, 1, "At the tavern.", snapshot=snap("Tavern", "evening"))
        second = rec(st, 2, "In the forest.", marks={first["mark"]}, snapshot=snap("Forest", "night"), scene_new=True)
        third = rec(st, 3, "Back again.", marks={second["mark"]}, snapshot=snap("tavern ", "night"), scene_new=True)
        got = story.view(st, third, lambda name: "/img/x" if name == "Forest" else None)
        self.assertEqual([p["name"] for p in got["places"]], ["Tavern", "Forest"])
        self.assertEqual(got["places"][1], {"name": "Forest", "room": "/img/x"})

    def test_view_no_scene(self):
        self.assertEqual(story.view(story.empty(), None, lambda p: None),
                         {"on": True, "current": None, "scenes": [], "chapters": [], "next": [], "beat": None,
                          "fresh": False, "place": "", "time": "", "chapter": None, "people": [], "places": []})


if __name__ == "__main__":
    unittest.main()

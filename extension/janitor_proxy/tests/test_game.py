import itertools
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import game
import state
import story

BROKEN = [sys.executable, str(Path(__file__).with_name("broken_engine.py"))]
TAGS = ("[[game: time +2h | feel Ann: trust up]]", "[[state: place=Hall]]", "[[story: title=Night]]")


def through(pieces):
    s = game.GameStripper()
    return "".join(s.feed(p) for p in pieces) + s.flush(), s.body


class TestStripper(unittest.TestCase):
    def test_every_split_of_three_tags_in_every_order(self):
        for order in itertools.permutations(TAGS):
            text = "She waves.\n" + "\n".join(order)
            for i in range(len(text) + 1):
                g, st, sy = game.GameStripper(), state.StateStripper(), story.StoryStripper()
                out = "".join(sy.feed(st.feed(g.feed(p))) for p in (text[:i], text[i:]))
                tail = st.feed(g.flush()) + st.flush()
                out += sy.feed(tail) + sy.flush()
                self.assertEqual(out.strip(), "She waves.", (order, i))
                self.assertEqual(g.body, "time +2h | feel Ann: trust up", (order, i))

    def test_char_by_char_and_spaced_opener(self):
        out, body = through(list("A [b] c.\n[[ Game : time +1h]]\nEnd."))
        self.assertEqual((out, body), ("A [b] c.\nEnd.", "time +1h"))

    def test_never_closed_is_hidden(self):
        self.assertEqual(through(["Hi.\n[[game: time +1h | fact A: b"]), ("Hi.\n", "time +1h | fact A: b"))
        self.assertEqual(through(["Hi.\n[[ga", "me: tim"])[0], "Hi.\n")
        self.assertEqual(through(["Hi.\n[[gam"])[0], "Hi.\n")

    def test_never_closed_ends_before_the_next_block_or_paragraph(self):
        for tail in ("\n[[state: place=Hall]]", "\n[[story: title=x]]", "\n\nShe leaves.", "\n[scene: new]", "\nscene: new"):
            with self.subTest(tail=tail):
                out, body = through(list("[[game: time +1h" + tail))
                self.assertEqual((body, out.strip()), ("time +1h", tail.strip()))

    def test_a_risk_block_of_its_own_is_hidden_and_read(self):  # the real writer did this, live
        text = "She waits.\n\n[[game: time +20m]]\n[[risk 1: STAT wits LEVEL normal]]"
        for i in range(len(text) + 1):
            out, body = through([text[:i], text[i:]])
            self.assertEqual((out.strip(), body), ("She waits.", "time +20m | risk 1: STAT wits LEVEL normal"), i)
        self.assertEqual(through(list("A [[risky]] plan."))[0], "A [[risky]] plan.")

    def test_other_brackets_pass(self):
        self.assertEqual(through(["[sighs] ok [", "[x]] ["])[0], "[sighs] ok [[x]] [")


class TestChild(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.now = 1000.0
        self.child = game.Child(BROKEN, clock=lambda: self.now)
        self.child.limit = 10

    async def asyncTearDown(self):
        await self.child.close()

    async def test_dead_child_restarts_at_most_once_a_minute(self):
        self.assertEqual(await self.child.call("x", "café ☕"), "café ☕")
        with self.assertRaises(game.GameError):
            await self.child.call("x", "die")
        with self.assertRaises(game.GameError):
            await self.child.call("x", "a")
        self.now += 61
        self.assertEqual(await self.child.call("x", "a"), "a")

    async def test_slow_answer_times_out_and_later_answers_match(self):
        await self.child.call("x", "warm")
        self.child.limit = 0.5
        with self.assertRaises(game.GameError):
            await self.child.call("x", "slow")
        self.child.limit = 10
        self.assertEqual(await self.child.call("x", "b"), "b")

    async def test_missing_program(self):
        child = game.Child([str(Path(tempfile.mkdtemp(), "no-node.exe"))])
        with self.assertRaises(game.GameError):
            await child.call("x", "a")


if __name__ == "__main__":
    unittest.main()

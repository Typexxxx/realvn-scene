"""Worked examples for the untrained writer: nearest training examples of the same family, shown in the brief.
No ComfyUI, GPU or renders.

    python_embeded/python.exe -B ComfyUI/custom_nodes/comfyui_scene_memory/tests/test_examples_retrieval.py
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base
import test_anima_prompting as prompting

from smcards import examples_retrieval, limits, recipe_planner, writer_preview


def row(kind, idea, answer, family_key="anima", source="s"):
    return {"messages": [{"role": "system", "content": "s"}, {"role": "user", "content": "u " + idea},
                         {"role": "assistant", "content": answer}],
            "meta": {"kind": kind, "idea": idea, "family": family_key.title(), "family_key": family_key, "source": source}}


ROWS = [
    row("write", "Nadia in bed kissing her partner", '{"prompt": "explicit, nadia brenner, kissing"}'),
    row("write", "Gwen Sorrel on a rooftop in a harness", '{"prompt": "nsfw, gwen sorrel, rooftop"}'),
    row("write", "Nadia on a beach in a bikini", '{"prompt": "sensitive, nadia brenner, beach"}'),
    row("write", "A woman at a window at dusk", '{"prompt": "a woman stands at a window"}', family_key="krea"),
    row("write", "Nadia kissing in a lit bedroom", '{"prompt": "nadia krea prose"}', family_key="krea"),
    row("plan", "Nadia in bed kissing her partner", '{"profile": "p", "stage1_loras": [{"name": "reading_anima_epoch_10.safetensors"}]}'),
]


def write(rows, name="train.jsonl", folder=None):
    folder = Path(folder or tempfile.mkdtemp(dir=base.TEMP))
    (folder/name).write_text("\n".join(r if isinstance(r, str) else json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    return folder/name


class Nearest(unittest.TestCase):
    def test_the_closest_example_of_the_same_family_comes_first(self):
        path = write(ROWS)
        found = examples_retrieval.nearest("Nadia kissing in bed", "anima", "write", k=3, path=path)
        self.assertEqual([e["idea"] for e in found][0], "Nadia in bed kissing her partner")
        self.assertEqual({e["family_key"] for e in found}, {"anima"})
        self.assertEqual(len(found), 3)

    def test_it_stays_in_the_requested_kind_and_family(self):
        path = write(ROWS)
        self.assertEqual({e["kind"] for e in examples_retrieval.nearest("Nadia", "anima", "plan", path=path)}, {"plan"})
        self.assertEqual({e["family_key"] for e in examples_retrieval.nearest("Nadia", "krea", "write", k=5, path=path)}, {"krea"})
        self.assertEqual(examples_retrieval.nearest("Nadia", "moss", "write", path=path), [])

    def test_loras_and_answers_count_for_plan_examples(self):
        path = write(ROWS)
        found = examples_retrieval.nearest("reading", "anima", "plan", path=path)
        self.assertEqual(found[0]["kind"], "plan")

    def test_it_is_deterministic_and_ties_go_to_the_earlier_line(self):
        path = write([row("write", "zzz one", "a"), row("write", "zzz two", "b"), row("write", "zzz three", "c")])
        runs = [[e["idea"] for e in examples_retrieval.nearest("nothing alike", "anima", "write", k=2, path=path)] for _ in range(3)]
        self.assertEqual(runs[0], ["zzz one", "zzz two"])
        self.assertEqual(runs[0], runs[1])
        self.assertEqual(runs[1], runs[2])

    def test_the_holdout_file_is_never_read(self):
        folder = Path(tempfile.mkdtemp(dir=base.TEMP))
        write([row("write", "HOLDOUT secret nadia", "x")], "holdout.jsonl", folder)
        write(ROWS, "train.jsonl", folder)
        found = examples_retrieval.nearest("HOLDOUT secret nadia", "anima", "write", k=5, path=folder/"train.jsonl")
        self.assertFalse(any("HOLDOUT" in e["idea"] for e in found))
        self.assertEqual(examples_retrieval.train_path().name, "train.jsonl")

    def test_a_missing_empty_or_damaged_file_gives_nothing_without_an_error(self):
        folder = Path(tempfile.mkdtemp(dir=base.TEMP))
        self.assertEqual(examples_retrieval.nearest("x", "anima", "write", path=folder/"nope.jsonl"), [])
        self.assertEqual(examples_retrieval.nearest("x", "anima", "write", path=write([], folder=folder)), [])
        damaged = write(["{not json", json.dumps({"messages": []}), json.dumps(ROWS[0]), '{"messages": [{"role": "user"'], folder=folder, name="d.jsonl")
        self.assertEqual([e["idea"] for e in examples_retrieval.nearest("nadia", "anima", "write", path=damaged)], ["Nadia in bed kissing her partner"])

    def test_the_file_is_read_again_when_it_changes(self):
        path = write(ROWS[:1])
        self.assertEqual(len(examples_retrieval.nearest("nadia", "anima", "write", k=5, path=path)), 1)
        path.write_text("\n".join(json.dumps(r) for r in ROWS[:3]) + "\n", encoding="utf-8")
        os.utime(path, ns=(10**18, 10**18))  # a new modification time, whatever the clock resolution
        self.assertEqual(len(examples_retrieval.nearest("nadia", "anima", "write", k=5, path=path)), 3)


class Block(unittest.TestCase):
    def test_the_block_holds_idea_and_answer_and_stays_short(self):
        path = write([row("plan", f"Nadia scene {n}", "x" * 3000) for n in range(5)])
        text = examples_retrieval.block("Nadia scene", "anima", "plan", path=path)
        self.assertIn("Worked examples", text)
        self.assertIn("Nadia scene 0", text)
        self.assertLessEqual(len(text), 2500)

    def test_no_examples_means_no_block(self):
        self.assertEqual(examples_retrieval.block("x", "anima", "write", path=write([])), "")
        self.assertEqual(examples_retrieval.block("x", "General still", "write", path=write(ROWS)), "")  # not a family

    def test_the_switch_reads_render_selection(self):
        self.assertTrue(examples_retrieval.examples_enabled(None))
        self.assertTrue(examples_retrieval.examples_enabled({"writer_auto": True}))
        self.assertFalse(examples_retrieval.examples_enabled({"examples": False}))
        with self.assertRaises(ValueError):
            examples_retrieval.examples_enabled({"examples": "no"})


class Wiring(unittest.TestCase):
    def build(self, profile="Anima", context_tokens=None, idea="Nadia kissing in bed", **options):
        node = prompting.node_module()
        node.library = mock.Mock()
        node.library.return_value.approved.return_value = []
        with mock.patch.object(recipe_planner, "writer_hints", return_value=""):
            return node.WriterBrief().build(idea, profile, 1, 0, 0, "selected profile",
                settings_override={**prompting.SETTINGS, **({"context_tokens": context_tokens} if context_tokens else {})}, context_override={"examples": [], "guidance": []},
                prompt_only=True, faithful=True, **options)[0]

    def test_the_write_brief_gets_the_block_when_asked_and_is_unchanged_otherwise(self):
        with mock.patch.object(examples_retrieval, "TRAIN_PATH", write(ROWS)):
            plain, with_block = self.build(), self.build(worked_examples=True)
            krea = self.build("Krea 2", worked_examples=True)
        with mock.patch.object(examples_retrieval, "TRAIN_PATH", write([])):
            empty = self.build(worked_examples=True)
        self.assertEqual(plain, empty)  # off, or an empty file: the brief is what it was
        self.assertIn("Worked examples", with_block)
        self.assertIn("Nadia in bed kissing her partner", with_block)
        self.assertNotIn("Gwen Sorrel on a rooftop", krea)  # the other family's examples stay out
        self.assertLessEqual(len(with_block) - len(plain), 2600)

    def size(self, brief):
        body = brief.split(chr(10), 1)[1]  # the budget counts the brief without its settings line
        return limits.token_estimate(body) + prompting.SETTINGS["output_tokens"] + 256

    def test_examples_are_dropped_one_by_one_before_the_brief_is_refused(self):
        idea = "Nadia kissing in bed " + "with a long pose text " * 5
        rows = [row("write", f"Nadia kissing in bed {n}", "{\"prompt\": \"" + "x" * 400 + "\"}") for n in range(3)]
        with mock.patch.object(examples_retrieval, "TRAIN_PATH", write(rows)):
            plain = self.build(idea=idea)
            full = self.build(idea=idea, worked_examples=True)
            one = examples_retrieval.block(idea, "Anima", "write", k=1)
            fits_plain = self.size(plain) + 10            # room for the brief alone
            fits_one = self.size(plain) + limits.token_estimate(one) + 10   # room for one example
            self.assertGreater(self.size(full), fits_one)  # three examples really do not fit
            body = lambda text: text.split(chr(10), 1)[1]  # the first line repeats the settings, including the context size
            self.assertEqual(body(self.build(idea=idea, context_tokens=fits_plain, worked_examples=True)), body(plain))
            squeezed = self.build(idea=idea, context_tokens=fits_one, worked_examples=True)
            self.assertEqual(squeezed.count("\nAnswer: "), 1)
            self.assertLessEqual(self.size(squeezed), fits_one)
            with self.assertRaises(ValueError):  # still over budget with no examples at all
                self.build(idea=idea, context_tokens=self.size(plain) - 10, worked_examples=True)

    def test_the_longest_chat_request_fits_the_users_own_writer_settings(self):
        # Live failure: a byte was counted as a token, so with a 10,000 token context every scene was refused.
        idea = ("Heather sits on the couch by the television light. " * 100)[:3900]
        look = "\nCharacter sheet:\n- Heather: " + "long black hair, dark eyeliner, " * 30 + "\n"
        node = prompting.node_module()
        with mock.patch.dict(prompting.SETTINGS, output_tokens=2048, detail="extensive"):
            brief = self.build(idea=idea, sheet_text=look, context_tokens=10000)
            payload = node.LocalWriter.payload(brief, "m", 1, "GPU", 10000, 2048)  # the second check agrees
        self.assertIn(look.strip(), brief)  # nothing was cut
        self.assertTrue(brief.endswith(idea.strip()))
        self.assertEqual(payload["options"]["num_ctx"], 10000)

    def test_the_token_estimate_stays_above_the_real_count(self):
        # Measured on the writer model: a 7,689 byte brief is 1,832 tokens.
        self.assertGreaterEqual(limits.token_estimate("x" * 7689), 1832 * 2)
        self.assertEqual(limits.token_estimate("\u96ea" * 10), 30)  # other scripts still count every byte

    def test_a_long_character_sheet_is_shortened_before_the_brief_is_refused(self):
        # Live test: a 1500-character card look made every chat render fail on the budget.
        idea = "Odette pours tea by the window"
        short = self.build(idea=idea, sheet_text="\nCharacter sheet:\n- Odette: purple hair\n")
        long_sheet = "\nCharacter sheet:\n- Odette: purple hair, " + "story text " * 400 + "\n"
        brief = self.build(idea=idea, sheet_text=long_sheet, context_tokens=self.size(short) + 200)
        self.assertLessEqual(self.size(brief), self.size(short) + 200)
        self.assertIn("- Odette: purple hair", brief)
        self.assertTrue(brief.rstrip().endswith(idea))  # the request itself is never cut

    def test_the_checkpoint_pick_gets_plan_examples_unless_switched_off(self):
        with mock.patch.object(examples_retrieval, "TRAIN_PATH", write(ROWS)):
            on = writer_preview.pick_system("Nadia kissing in bed", "Anima", True)
            off = writer_preview.pick_system("Nadia kissing in bed", "Anima", False)
        self.assertIn("Worked examples", on)
        self.assertIn("reading_anima_epoch_10", on)
        self.assertNotIn("Worked examples", off)
        self.assertTrue(on.startswith(off))


if __name__ == "__main__":
    unittest.main()

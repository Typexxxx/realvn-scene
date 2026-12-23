"""What the writer gets for a chat scene: fixed text from WRITER_PROMPT.md, the rules of one moment, the scene before
the background, no worked examples, and the last request saved for reading. No GPU, no Ollama, nothing rendered.

    python_embeded/python.exe -B ComfyUI/custom_nodes/comfyui_scene_memory/tests/test_chat_prompt.py
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base
from test_anima_prompting import SETTINGS, node_module
from test_vn_moment import preview

from smcards import examples_retrieval, model_settings, recipe_planner

IDEA = "Visible: Heather\nPosition: Heather sits on the couch\n\nRoom: living room, sofa"
SHEET = "\nCharacter sheet. Every tag must appear as written.\n- Heather: outfit: black top\n"
LOOK = "<<LOOK>>\nlook: green eyes\n<</LOOK>>"
SCHOOL = "no school uniforms, school settings, students or teacher roles"
HEADER = "Requested idea (write the prompt from this request alone; nothing from the examples):\n"
JOB = "Turn the request below into one image prompt for Anima."
STYLE = {"format": "tags, then sentences", "rating_tags": ["safe", "explicit"], "trigger_words": ["newest"],
         "avoid": ["4k"], "notes": "One rating tag first (safe unless asked); then count, then the rest. Keep it short."}


def home():
    """A project folder of its own: ComfyUI/user for the node's files."""
    folder = Path(tempfile.mkdtemp(dir=base.TEMP))
    (folder/"ComfyUI"/"user"/"scene_memory").mkdir(parents=True)
    return folder


def docs(folder):
    """Where the optional WRITER_PROMPT.md of this test lives (PROMPT_DIR is pointed there while the test runs)."""
    from smcards import chat_prompt
    path = folder/"prompt"
    path.mkdir(exist_ok=True)
    patch = mock.patch.object(chat_prompt, "PROMPT_DIR", path)
    patch.start()
    unittest.addModuleCleanup(patch.stop)
    return path


def saved_request(folder):
    return folder/"ComfyUI"/"user"/"scene_memory"/"LAST_WRITER_REQUEST.md"


def build(moment="event", folder=None, sheet=SHEET, checkpoint="", worked=True):
    node = node_module()
    node.library = mock.Mock()
    node.library.return_value.approved.return_value = []
    with mock.patch.object(node.folder_paths, "get_user_directory",
                           return_value=str((folder or home())/"ComfyUI"/"user")), \
         mock.patch.object(recipe_planner, "writer_hints", return_value=""):
        return node, node.WriterBrief().build(
            IDEA, "Anima", 1, 0, 0, "selected profile", checkpoint=checkpoint,
            settings_override={**SETTINGS, **({"moment": moment} if moment else {})},
            context_override={"examples": [], "guidance": []}, prompt_only=True, faithful=True,
            worked_examples=worked, sheet_text=sheet, look_text=LOOK)[0]


class ChatBrief(unittest.TestCase):
    def test_no_worked_examples_for_a_chat_scene(self):
        train = Path(tempfile.mkdtemp(dir=base.TEMP))/"train.jsonl"
        train.write_text(json.dumps({"meta": {"kind": "write", "family_key": "anima", "idea": "Heather on the couch"},
                                     "messages": [{"role": "assistant", "content": "safe, 1girl"}]}), encoding="utf-8")
        with mock.patch.object(examples_retrieval, "TRAIN_PATH", train):
            self.assertNotIn("Worked examples", build()[1])
            self.assertIn("Worked examples", build(moment=None)[1])  # other writer uses keep them

    def test_only_the_rules_of_the_moment_are_sent(self):
        node, event = build("event")
        _, talk = build("talk")
        self.assertIn(node.EVENT_RULE, event)
        self.assertIn("set moment to event", event)
        self.assertNotIn("white background", event)
        self.assertIn("white background", talk)
        self.assertIn("set moment to talk", talk)
        self.assertNotIn(node.EVENT_RULE, talk)
        for brief in (event, talk):
            self.assertNotIn("only for an important moment", brief)  # how to choose: it is already chosen
            self.assertNotIn(node.SEX_NUDITY, brief)  # a clothed request: no sex act rule

    def test_each_rule_is_sent_once(self):
        brief = build()[1]
        for once in ("Use solo only with exactly one person", "1girl, 1boy for a woman and a man",
                     "exactly one safety tag", "Copy each character name", "Do not write quality or score tags",
                     "short plain sentence", "unsupported", SCHOOL, "Character sheet. Every tag"):
            self.assertEqual(brief.count(once), 1, once)
        for gone in ("Never write solo", "End with one or two plain sentences", "Head count rule: count the people "
                     "the scene shows and write the matching count tags first: solo and 1girl for one woman alone; "
                     "1girl, 1boy for a woman and a man; 2girls, 1boy and so on for more. Head"):
            self.assertNotIn(gone, brief)

    def test_the_request_is_headed_to_be_written_from_alone(self):
        brief = build()[1]
        self.assertEqual(brief.count(HEADER), 1)
        self.assertNotIn("Requested idea:", brief)
        self.assertIn("\n\n" + HEADER + IDEA.strip(), brief)

    def test_the_scene_comes_before_the_background(self):
        brief = build()[1]
        self.assertLess(brief.index(HEADER + IDEA), brief.index("Character sheet:\n- Heather: outfit"))
        self.assertLess(brief.index("Character sheet:\n"), brief.index("<<LOOK>>"))

    def test_a_wearing_line_is_the_whole_outfit(self):
        sheet = ("\nCharacter sheet. header\n- Heather: look: green eyes; outfit: black top, black pants; styles: warm\n"
                 "- Sadie: outfit: red dress\n")
        idea = "Visible: Heather, Sadie\nWearing: Heather: white t-shirt"
        with mock.patch(__name__ + ".IDEA", idea):
            brief = build(sheet=sheet)[1]
        self.assertIn("- Heather: look: green eyes; styles: warm\n- Sadie: outfit: red dress", brief)
        self.assertNotIn("black pants", brief)
        self.assertIn("A Wearing line is that person's whole outfit", brief)

    def test_the_examples_come_before_the_rules_they_must_not_override(self):
        brief = build()[1]
        self.assertLess(brief.index("Examples of the style"), brief.index("Write lowercase Danbooru-style"))
        self.assertIn("never reuse an example's sentence", brief)
        self.assertLess(brief.index("Character sheet. Every tag"), brief.index("one short plain sentence"))  # last rule read

    def test_two_short_examples_in_the_shape_of_a_chat_request(self):
        brief = build()[1]
        examples = brief[brief.index("Examples of the style"):brief.index("Write lowercase Danbooru-style")]
        requests = examples.split("Request:\n")[1:]
        self.assertEqual(len(requests), 2)
        for request in requests:
            for label in ("Visible:", "Position:", "Wearing:", "Place:", "Light:", "View:", "prompt: safe, "):
                self.assertIn(label, request)
        self.assertIn("View: from the viewer's own eyes", requests[0])
        self.assertEqual(requests[1].count("Wearing: "), 2)
        for old in ("Harbor Nine", "skirt hem", "mira vale", "onsen"):
            self.assertNotIn(old, brief)

    def test_a_clothed_request_gets_no_sex_act_rule(self):
        node, brief = build()
        self.assertNotIn("Adult scene rule", brief)
        self.assertNotIn("see the", brief)  # the Job text no longer points at a rule that is not there
        self.assertNotIn("naked or nearly", brief)
        self.assertIn("Keep every detail the request states.", brief)

    def test_a_request_with_a_sex_act_gets_the_rule_unchanged_before_the_sheet(self):
        idea = IDEA + "\nPosition: she rides him, vaginal sex"
        with mock.patch(__name__ + ".IDEA", idea):
            node, brief = build()
        self.assertEqual(brief.count(node.SEX_NUDITY), 1)
        self.assertLess(brief.index("Never name a series"), brief.index(node.SEX_NUDITY))  # after the people text
        self.assertLess(brief.index(node.SEX_NUDITY), brief.index(HEADER))
        talk_idea = "Visible: Heather\nPosition: she is sexy\nRoom: bed, sexy lamp"  # the Room line and part words do not count
        with mock.patch(__name__ + ".IDEA", talk_idea):
            self.assertNotIn("Adult scene rule", build()[1])

    def rule_for(self, position):
        with mock.patch(__name__ + ".IDEA", IDEA + "\nPosition: " + position):
            return build()[0].SEX_NUDITY in build()[1]

    def test_more_sex_acts_get_the_rule(self):
        for act in ("she masturbates on the bed", "they are making love", "a handjob", "paizuri", "she has an orgasm",
                    "a creampie", "intercourse", "oral sex", "she grinds on him", "he thrusts into her",
                    "she is in the reverse cowgirl position", "reverse cowgirl"):
            self.assertTrue(self.rule_for(act), act)

    def test_words_that_only_look_like_a_sex_act_do_not(self):
        for text in ("she grinds coffee", "she thrusts her fist at him", "a cowgirl hat", "he fights a battle"):
            self.assertFalse(self.rule_for(text), text)

    def test_each_person_is_asked_for_apart(self):
        brief = build()[1]
        for part in ("one short plain sentence for each person", "Never repeat a tag",
                     "Never name a series unless one is supplied"):
            self.assertIn(part, brief)

    def test_only_the_render_models_own_facts_are_added(self):
        sheet = mock.Mock()
        sheet.model.return_value = {"prompt_style": STYLE}
        with mock.patch.object(model_settings, "load", return_value=sheet):
            brief = build(checkpoint="anima.safetensors")[1]
        for part in ("newest", "4k", "Keep it short."):
            self.assertIn(part, brief)
        for part in ("safe unless asked", "rating tags", "tags, then sentences"):
            self.assertNotIn(part, brief)

    def test_other_writer_uses_do_not_read_the_file(self):
        folder = home()
        (docs(folder)/"WRITER_PROMPT.md").write_text("## Job\nDraw a poster.\n", encoding="utf-8")
        self.assertNotIn("Draw a poster.", build(None, folder)[1])
        self.assertIn("Draw a poster.", build("event", folder)[1])


class PlainQuotes(unittest.TestCase):
    """A raw inch mark copied by the writer closes its JSON "prompt" string."""

    def test_heights_in_any_spelling(self):
        from smcards.limits import plain_quotes
        for height in ("5'8\"", "5' 8\"", "5'8''", "5’8”", "5′8″", "5'8"):
            self.assertEqual(plain_quotes(f"{height}, voluptuous"), "5 ft 8 in, voluptuous", height)
        self.assertEqual(plain_quotes("5'10.5\" tall"), "5 ft 10.5 in tall")

    def test_inches_and_quoted_text(self):
        from smcards.limits import plain_quotes
        for length in ('6"', "6”", "6″"):
            self.assertEqual(plain_quotes(f"{length} heels"), "6 in heels", length)
        self.assertEqual(plain_quotes('a "route 66" sign, 6" heels, say "hi"'),
                         "a 'route 66' sign, 6 in heels, say 'hi'")
        self.assertEqual(plain_quotes('"open\n8" heels'), "'open\n8 in heels")
        self.assertEqual(plain_quotes("the 80's, rock'n'roll"), "the 80's, rock'n'roll")

    def test_the_writer_gets_no_raw_inch_mark(self):
        idea = 'Visible: Heather "Red"\nWearing: Heather "Red": a shirt saying "hi"'
        sheet = SHEET.replace("- Heather: outfit: black top", '- Heather "Red": look: 5\'8", voluptuous; outfit: black top')
        for moment in ("event", None):
            with mock.patch(__name__ + ".IDEA", idea):
                brief = build(moment, sheet=sheet)[1]
            self.assertIn("look: 5 ft 8 in, voluptuous", brief)
            self.assertNotIn('5\'8"', brief)
            if moment:
                after = brief.split(HEADER, 1)[1]
                self.assertNotIn('"', after)
                self.assertNotIn("black top", after)  # the Wearing line still matches the sheet name


class Sentences(unittest.TestCase):
    """The writer often closed "prompt" right after the tags, so the sentences get their own required field."""
    TWO = "Heather sits on the left, in a black top. Sadie stands on the right, in a red dress."

    def parsed(self, tags, sentences=None):
        from smcards.library import parse_response
        doc = {"prompt": tags, "rating": "safe", **({} if sentences is None else {"sentences": sentences})}
        return parse_response(json.dumps(doc))[0]["prompt"]

    def schema(self, brief):
        return node_module().LocalWriter.payload(brief, "m", 1, "GPU", 8192, 1024)["format"]

    def test_only_a_chat_brief_asks_for_sentences(self):
        schema = self.schema(build()[1])
        self.assertEqual(list(schema["properties"]), ["moment", "prompt", "sentences", "rating"])
        self.assertEqual(schema["required"], list(schema["properties"]))
        self.assertEqual(schema["properties"]["sentences"], {"type": "string", "minLength": 40, "maxLength": 600})
        header = "SceneMemorySettings " + json.dumps({**SETTINGS, "moment": "event", "prompt_only": True})
        self.assertEqual(list(self.schema(header + "\nwrite a scene")["properties"]), ["moment", "prompt", "rating"])
        self.assertNotIn("sentences", self.schema(build(moment=None)[1])["properties"])

    def test_the_chat_brief_asks_for_the_split(self):
        brief = build()[1]
        self.assertIn('Put only the tags in "prompt". In "sentences" write one short plain sentence for each person:', brief)
        self.assertIn('the "prompt" tags, the "sentences" and a "rating"', brief)
        self.assertNotIn("End the prompt with", brief)
        self.assertIn("looking at viewer\nsentences: The woman sits", brief)
        self.assertIn("from side\nsentences: The woman in a green dress", brief)

    def test_tags_and_sentences_are_joined(self):
        self.assertEqual(self.parsed("safe, 2girls, couch. ,", " " + self.TWO), "safe, 2girls, couch. " + self.TWO)
        self.assertEqual(self.parsed("safe, couch", "heather sits."), "safe, couch. Heather sits.")
        for done in ("Heather sits 3.5 ft away.", "Heather says 'hi.'"):
            capped = (done + " Sadie sta" + "n" * 600)[:600]
            self.assertEqual(self.parsed("safe, couch", capped), "safe, couch. " + done)
        both = "Heather sits on the left. Sadie stands on the right in a red dress"
        self.assertEqual(self.parsed("safe, couch", both), "safe, couch. " + both + ".")
        self.assertEqual(self.parsed("safe, couch", "heather sits on the"), "safe, couch. Heather sits on the.")
        for none in (None, "", "  ", 5):
            self.assertEqual(self.parsed("safe, couch. heather sits", none), "safe, couch. heather sits", none)

    def test_no_people_get_a_sentence_about_the_place(self):
        self.assertIn("never reuse an example's sentence. With no people, write one sentence about the place.", build()[1])

    def test_a_sentence_starting_with_a_digit_or_quote_is_not_read_as_tags(self):
        from smcards import chat_prompt
        for start in ("3D sits", "'Red' sits", '"Red" sits'):
            text = f"safe, 1girl, couch. {start}, tv, tv, on the left."
            self.assertEqual(chat_prompt.clean_tags(text), text)

    def test_capped_tags_are_trimmed_and_the_joined_prompt_is_left_alone(self):
        from smcards.limits import PROMPT_CAP, trim_capped
        tags = ("safe, " + ", ".join(f"tag{n}" for n in range(400)))[:PROMPT_CAP]
        joined = self.parsed(tags, self.TWO)
        self.assertEqual(joined, trim_capped(tags) + ". " + self.TWO)
        self.assertGreater(len(joined), PROMPT_CAP)
        self.assertEqual(trim_capped(joined), joined)

    def test_a_saved_draft_keeps_the_sentences_of_both_people(self):
        tags = ("safe, 2girls, " + ", ".join(f"tag{n}" for n in range(400)))[:1500]
        answer = json.dumps({"moment": "event", "prompt": tags, "sentences": self.TWO, "rating": "safe"})
        for moment in ("event", None):
            draft, _ = preview(answer, directory=str(home()/"ComfyUI"/"user"), **({"moment": moment} if moment else {}))
            self.assertTrue(draft["prompt"].endswith(". " + self.TWO), draft["prompt"][-200:])


class TheFile(unittest.TestCase):
    def test_an_edit_changes_the_next_request_and_notes_are_not_sent(self):
        folder = home()
        path = docs(folder)/"WRITER_PROMPT.md"
        path.write_text("# Title\nintro\n## Job\n> my secret note\nDraw a poster.\n## Format\nUse {words} words.\n",
                        encoding="utf-8")
        brief = build(folder=folder)[1]
        self.assertIn("Draw a poster.", brief)
        for gone in ("secret note", "intro", "{words}", JOB):
            self.assertNotIn(gone, brief)
        path.write_text("## Job\nDraw a mural.\n", encoding="utf-8")
        self.assertIn("Draw a mural.", build(folder=folder)[1])

    def test_an_emptied_section_sends_nothing_and_a_missing_one_is_built_in(self):
        folder = home()
        (docs(folder)/"WRITER_PROMPT.md").write_text("## Job\nDraw it.\n## Examples\n", encoding="utf-8")
        node, brief = build(folder=folder)
        self.assertNotIn("Examples of the style", brief)
        self.assertIn(node.EVENT_RULE, brief)

    def test_missing_empty_or_broken_file_uses_the_built_in_copy(self):
        for data in (b"", b"\xff\xfe\x00\x81 junk", b"no headings at all"):
            with self.subTest(data=data):
                folder = home()
                if data is not None:
                    (docs(folder)/"WRITER_PROMPT.md").write_bytes(data)
                with self.assertLogs(level="WARNING"):
                    brief = build(folder=folder)[1]
                self.assertIn(JOB, brief)
                self.assertIn(SCHOOL, brief)

    def test_no_file_uses_the_built_in_copy_quietly(self):
        folder = home()
        docs(folder)
        with self.assertNoLogs(level="WARNING"):
            brief = build(folder=folder)[1]
        self.assertIn(JOB, brief)
        self.assertIn(SCHOOL, brief)

    def test_a_file_too_long_for_the_writer_never_stops_the_picture(self):
        folder = home()
        (docs(folder)/"WRITER_PROMPT.md").write_text("## Job\n" + "long words " * 4000, encoding="utf-8")
        with self.assertLogs(level="WARNING"):
            brief = build(folder=folder)[1]
        self.assertNotIn("long words long words", brief)
        self.assertIn(JOB, brief)

    def test_the_school_limit_is_sent_whatever_the_file_says(self):
        folder = home()
        (docs(folder)/"WRITER_PROMPT.md").write_text(
            "".join(f"## {name}\n" for name in ("Job", "Format", "Examples", "Full scene", "Just talking", "People", "Look")),
            encoding="utf-8")
        self.assertIn(SCHOOL, build(folder=folder)[1])


class CleanedAnswer(unittest.TestCase):
    """The writer repeats tags and counts people twice; code fixes that for chat pictures only."""
    def clean(self, prompt):
        from smcards import chat_prompt
        return chat_prompt.clean_tags(prompt)

    def test_a_repeated_tag_is_kept_once_and_the_sentences_are_not_touched(self):
        sentences = "Heather sits, on the left, on the left. Heather sits, on the left, on the left."
        self.assertEqual(self.clean("safe, couch, Couch, tv, couch, tv. " + sentences), "safe, couch, tv. " + sentences)
        self.assertEqual(self.clean("safe, tv, tv\nHe waits, tv, tv."), "safe, tv\nHe waits, tv, tv.")
        self.assertEqual(self.clean("safe, dr. stone, tv, tv"), "safe, dr. stone, tv")

    def test_solo_goes_when_more_than_one_person_is_counted(self):
        for counted in ("2girls", "1girl, 1boy", "1girl, 1other", "3boys", "multiple girls"):
            self.assertEqual(self.clean(f"safe, {counted}, solo, couch. They sit."), f"safe, {counted}, couch. They sit.")
        for alone in ("1girl", "1boy", "1girl, solo focus"):
            self.assertEqual(self.clean(f"safe, {alone}, solo, couch"), f"safe, {alone}, solo, couch")

    def test_one_girl_beside_two_girls_goes_and_so_for_boys(self):
        self.assertEqual(self.clean("safe, 2girls, 1girl, heather, 1girl. A."), "safe, 2girls, heather. A.")
        self.assertEqual(self.clean("safe, 1boy, 2boys, 1girl"), "safe, 2boys, 1girl")
        self.assertEqual(self.clean("safe, 1girl, 1boy"), "safe, 1girl, 1boy")

    def test_solo_goes_when_the_request_shows_two_people(self):
        from smcards import chat_prompt
        idea = "Visible: Heather, Madeline\nPosition: they sit"
        self.assertEqual(chat_prompt.clean_tags("safe, 1girl, solo, heather. They sit.", idea), "safe, 1girl, heather. They sit.")
        one = "Visible: Heather\nPosition: she sits"
        self.assertEqual(chat_prompt.clean_tags("safe, 1girl, solo, heather", one), "safe, 1girl, solo, heather")

    def test_nudity_tags_go_from_a_request_without_a_sex_act_or_nudity(self):
        from smcards import chat_prompt
        idea = "Visible: Heather\nWearing: Heather: white t-shirt\nRoom: bedroom, bed"
        got = chat_prompt.clean_tags("safe, 1girl, nude, completely nude, nipples, pussy, sex, vaginal, cum, white t-shirt, couch. "
                                     "Heather sits.", idea)
        self.assertEqual(got, "safe, 1girl, white t-shirt, couch. Heather sits.")

    def test_nudity_tags_stay_when_the_request_asks_for_them(self):
        from smcards import chat_prompt
        tags = "explicit, 1girl, nude, nipples, pussy"
        for idea in ("Visible: Heather\nPosition: she rides him, vaginal sex", "Visible: Heather\nWearing: Heather: nothing, naked",
                     "Visible: Heather\nPosition: she lies topless", ""):
            self.assertEqual(chat_prompt.clean_tags(tags, idea), tags, idea)

    def test_nudity_stays_for_more_words_of_undress_and_bathing(self):
        from smcards import chat_prompt
        tags = "explicit, 1girl, completely nude, nipples, pussy"
        for position in ("bathes in the hot spring", "she undresses", "she is shirtless", "in the shower", "wears no bra",
                         "takes off her top", "bare shoulders", "an onsen at night", "she masturbates on the bed"):
            self.assertEqual(chat_prompt.clean_tags(tags, f"Visible: Heather\nPosition: {position}"), tags, position)

    def test_nobody_in_the_picture_counts_as_nobody(self):
        from smcards import chat_prompt
        idea = "Visible: nobody, no people in the picture"
        self.assertEqual(chat_prompt.clean_tags("safe, scenery, solo, room", idea), "safe, scenery, solo, room")

    def test_the_unseen_player_gets_no_man_tag(self):
        from smcards import chat_prompt
        lap = "Visible: Heather\nPosition: Heather sits on the player's lap, her back against their chest"
        tags = "safe, 1girl, 1boy, adult woman, adult man, solo, heather, pov. She leans back."
        self.assertEqual(chat_prompt.clean_tags(tags, lap), "safe, 1girl, adult woman, solo, heather, pov. She leans back.")
        no_pronoun = "Visible: Heather\nPosition: Heather sits on the player's lap"  # the answer tells it
        self.assertEqual(chat_prompt.clean_tags("safe, 1girl, 1boy, pov. She leans back.", no_pronoun), "safe, 1girl, pov. She leans back.")

    def test_a_man_who_belongs_there_keeps_his_tag(self):
        from smcards import chat_prompt
        tags = "safe, 1girl, 1boy, couch. They sit."
        for idea in ("Visible: Heather\nPosition: Heather straddles the player, her hands on his chest",  # a sex act
                     "Visible: Heather, Tom\nPosition: she sits beside him",
                     "Visible: Tom\nPosition: Tom sits on the player's lap, his back against her chest",
                     "Visible: Tom\nPosition: Tom sits on the couch", ""):  # nothing says who it is
            self.assertEqual(chat_prompt.clean_tags(tags, idea), tags, idea)

    def test_a_chat_picture_is_cleaned_before_it_is_saved_and_painted(self):
        folder = home()
        saved = saved_request(folder)
        answer = json.dumps({"moment": "talk", "rating": "safe",
                             "prompt": "safe, 2girls, solo, 1girl, heather, heather. Heather sits."})
        draft, _ = preview(answer, directory=str(folder/"ComfyUI"/"user"), moment="talk")
        self.assertTrue(draft["prompt"].endswith("safe, 2girls, heather. Heather sits."), draft["prompt"])
        self.assertIn(draft["prompt"], saved.read_text(encoding="utf-8"))
        other, _ = preview(answer, directory=str(folder/"ComfyUI"/"user"))  # the writer page keeps the answer
        self.assertIn("solo, 1girl, heather, heather", other["prompt"])


class LastRequest(unittest.TestCase):
    ANSWER = json.dumps({"moment": "talk", "prompt": "safe, 1girl, heather", "rating": "safe"})

    def test_the_last_chat_request_answer_and_tags_are_saved(self):
        folder = home()
        saved = saved_request(folder)
        draft, sent = preview(self.ANSWER, directory=str(folder/"ComfyUI"/"user"), moment="talk")
        text = saved.read_text(encoding="utf-8")
        for part in (sent["messages"][0]["content"].strip(), self.ANSWER, draft["prompt"]):
            self.assertIn(part, text)
        saved.unlink()
        preview(self.ANSWER, directory=str(folder/"ComfyUI"/"user"))  # not a chat scene: the writer page
        self.assertFalse(saved.exists())

    def test_a_file_that_cannot_be_written_does_not_stop_the_picture(self):
        folder = home()
        saved_request(folder).mkdir()
        with self.assertLogs(level="WARNING"):
            draft, _ = preview(self.ANSWER, directory=str(folder/"ComfyUI"/"user"), moment="talk")
        self.assertIn("heather", draft["prompt"])


if __name__ == "__main__":
    unittest.main()

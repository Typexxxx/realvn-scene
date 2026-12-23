"""Reference collection job: model calls injected, no Ollama."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base

from smcards import characters, reference_jobs

DESC = {"description": "silver bob, red eyes", "art_style": "cel", "model": "m"}


def styled(description, art_style="flat cel, vibrant palette, bold lines, fair skin; x", **style):
    base = {"palette": "vibrant", "line_weight": "bold", "rendering": "flat cel", "skin_tone": "fair"}
    return {"description": description, "art_style": art_style, "model": "m", "style": {**base, **style}}


class Jobs(unittest.TestCase):
    def setUp(self):
        self.user = Path(tempfile.mkdtemp(dir=base.TEMP))
        (self.user/"scene_memory").mkdir()
        self.described = []

    def describe(self, path):
        self.described.append(path)
        return DESC

    def payload(self, images=1, character=None):
        return {"source": "janitor", "source_url": "u", "character": character, "card_text": "card",
                "images": [{"sha256": str(i) * 64, "path": f"{i}.png", "nearby_text": "", "url": ""} for i in range(images)]}

    def rows(self):
        return {r["name"]: r for r in json.loads((self.user/"scene_memory"/"characters.json").read_text(encoding="utf-8"))}

    @staticmethod
    def cards(*rows):
        return lambda prompt: json.dumps({"characters": [{"name": n, "appearance": "a " + n, "role": r} for n, r in rows]})

    def test_single_character_single_image_direct(self):
        asked = []
        def ask(prompt):
            asked.append(prompt)
            return self.cards(("Nora", "main"))(prompt)
        self.assertEqual(reference_jobs.collect(self.user, self.payload(character=" NORA "), describe=self.describe, ask=ask), ["saved"])
        self.assertEqual(len(asked), 1)  # card read only, no pick question
        self.assertEqual(self.rows()["Nora"]["reference"]["description"], "silver bob, red eyes")

    def test_direct_only_when_page_name_matches_card(self):
        for page_name in ("Someone Else", None):
            asked = []

            def ask(prompt):
                asked.append(prompt)
                return "nora" if "Which character" in prompt else self.cards(("Nora", "main"))(prompt)
            out = reference_jobs.collect(self.user, self.payload(character=page_name), describe=self.describe, ask=ask)
            self.assertEqual(out, ["saved"])
            self.assertEqual(len(asked), 2)  # card read, then the pick question

    def test_vote_style_majority_per_field(self):
        out = reference_jobs.vote_style([styled("first", palette="muted"), styled("b", palette="muted", skin_tone="tan"),
                                         styled("c", palette="warm", skin_tone="tan")])
        self.assertEqual((out["style"]["palette"], out["style"]["skin_tone"]), ("muted", "tan"))
        self.assertEqual(out["description"], "first")
        self.assertEqual(out["art_style"], "flat cel, muted palette, bold lines, tan skin; x")

    def test_vote_style_tie_first_seen(self):
        out = reference_jobs.vote_style([styled("a", rendering="painterly"), styled("b", rendering="flat cel")])
        self.assertEqual(out["style"]["rendering"], "painterly")

    def test_vote_style_skips_results_without_style(self):
        first_styled = styled("first styled", palette="muted")
        result = reference_jobs.vote_style([
            {"description": "no style"},
            first_styled,
            {"description": "non-dict style", "style": "warm"},
            styled("second styled", palette="warm"),
        ])
        self.assertEqual(result["description"], "first styled")
        self.assertEqual(result["style"], first_styled["style"])
        self.assertEqual(result["art_style"], "flat cel, muted palette, bold lines, fair skin; x")

    def test_vote_style_returns_none_without_votes(self):
        for results in ([], [{"description": "no style"}, {"description": "null style", "style": None}]):
            with self.subTest(results=results):
                self.assertIsNone(reference_jobs.vote_style(results))

    def test_collect_votes_multiple_images_one_character(self):
        results = iter([styled("one", palette="muted"), styled("two", palette="warm"), styled("three", palette="muted")])
        out = reference_jobs.collect(self.user, self.payload(images=3, character="Nora"), describe=lambda p: next(results),
                                     ask=lambda q: "nora" if "Which character" in q else self.cards(("Nora", "main"))(q))
        self.assertEqual(out, ["saved"] * 3)
        ref = self.rows()["Nora"]["reference"]
        self.assertEqual((ref["sha256"], ref["description"]), ("0" * 64, "one"))
        self.assertIn("muted palette", ref["art_style"])

    def test_two_characters_matched_by_answer(self):
        def ask(prompt):
            return " nora " if "Which character" in prompt else self.cards(("Nora", "main"), ("Bo", "side"))(prompt)
        self.assertEqual(reference_jobs.collect(self.user, self.payload(), describe=self.describe, ask=ask), ["saved"])
        rows = self.rows()
        self.assertIn("reference", rows["Nora"])
        self.assertNotIn("reference", rows["Bo"])

    def test_unlisted_or_hedged_answer_dropped(self):
        chars = [{"name": "Nora", "appearance": "", "role": "main"}, {"name": "Bo", "appearance": "", "role": "side"}]
        for answer in ("Probably Nora?", "Zed", "Nora and Bo", ""):
            self.assertIsNone(reference_jobs.pick_character("d", "n", chars, lambda p, a=answer: a))
        self.assertEqual(reference_jobs.pick_character("d", "n", chars, lambda p: "BO"), "Bo")

    def test_none_answer_drops_image(self):
        def ask(prompt):
            return "none" if "Which character" in prompt else self.cards(("Nora", "main"), ("Bo", "side"))(prompt)
        self.assertEqual(reference_jobs.collect(self.user, self.payload(), describe=self.describe, ask=ask), ["unmatched"])
        self.assertTrue(all("reference" not in r for r in self.rows().values()))

    def test_side_characters_saved(self):
        reference_jobs.collect(self.user, self.payload(images=0), describe=self.describe,
                               ask=self.cards(("Bo", "side"), ("Nora", "main")))
        rows = self.rows()
        self.assertEqual((rows["Nora"]["role"], rows["Bo"]["role"]), ("main", "side"))
        self.assertEqual(reference_jobs.card_characters("c", self.cards(("Bo", "side"), ("Nora", "main")))[0]["name"], "Nora")

    def test_bad_card_answer_and_describe_failure(self):
        self.assertEqual(reference_jobs.card_characters("c", lambda p: "not json"), [])
        out = reference_jobs.collect(self.user, self.payload(character="Nora"), describe=lambda p: None, ask=lambda p: "x")
        self.assertEqual(out, ["no_description"])


def tag_run(model, character, score, series="Glass Harbor"):
    return {"model_id": model, "revision": model + "-r1", "threshold_profile": "default",
            "tags": [{"category": "character", "tag": character, "score": score},
                     {"category": "copyright", "tag": series, "score": .95}]}


def subject(sid, name, clothing):
    return {"subject_id": sid, "identity_candidates": [name] if name else [], "clothing": [clothing],
            "appearance": ["silver hair"], "expression": "", "pose": "", "spatial_position": "", "uncertainty": []}


def picture(runs=(), subjects=(), image_id="picture"):
    return {"image_id": image_id, "tagger_runs": list(runs),
            "vision_analysis": {"subjects": list(subjects), "rendering_style": ["watercolor"],
                                "lighting": [], "composition": "", "materials_textures": [], "background": ""}}


class Recognition(unittest.TestCase):
    def setUp(self):
        vocabulary = mock.patch.object(reference_jobs.tagger, "character_tags",
                                       return_value={"pixai": {"vale_asha", "talia_quill"}})
        vocabulary.start()
        self.addCleanup(vocabulary.stop)
        self.thresholds = {"pixai": {"t1": .5, "t2": .85}, "cl": {"t1": .7, "t2": .9}}

    def recognise(self, runs, names=(), text="", subjects=()):
        return reference_jobs.recognise([picture(runs, subjects)], list(names), text, self.thresholds)

    def test_card_match_confirms_canon(self):
        for model in self.thresholds:
            with self.subTest(model=model):
                out = self.recognise([tag_run(model, "vale_asha", self.thresholds[model]["t1"])],
                                     ["The Keeper", "Asha Vale"])
                self.assertEqual(out["canon"], {"character_tag": "vale_asha", "series_tag": "Glass Harbor",
                                                "confidence": self.thresholds[model]["t1"], "confirmed_by_card": True})

    def test_contradicting_card_name_drops_tag(self):
        out = self.recognise([tag_run("pixai", "vale_asha", .99)], ["Talia Quill"], "Glass Harbor")
        self.assertIsNone(out["canon"])
        self.assertIsNone(out["canon_suggestion"])

    def test_persona_name_needs_t2_and_series_in_text(self):
        for model, limits in self.thresholds.items():
            for score, text, confirmed in ((limits["t2"], "Set in Glass Harbor.", True),
                                          (limits["t2"] - .01, "Glass Harbor", False),
                                          (.99, "Glass Harborview", False)):
                with self.subTest(model=model, score=score, text=text):
                    out = self.recognise([tag_run(model, "vale_asha", score)], ["The Keeper"], text)
                    self.assertEqual(bool(out["canon"]), confirmed)

    def test_mid_confidence_no_card_is_suggestion(self):
        out = self.recognise([tag_run("pixai", "vale_asha", .6)])
        self.assertIsNone(out["canon"])
        self.assertEqual(out["canon_suggestion"]["character_tag"], "vale_asha")

    def test_scores_never_averaged_across_models(self):
        runs = [tag_run("cl", "vale_asha", .30), tag_run("pixai", "vale_asha", .55)]
        out = self.recognise(runs, ["Asha Vale"])
        self.assertEqual(out["canon"]["confidence"], .55)
        self.assertEqual([(e["model_id"], e["revision"], e["threshold_profile"], e["category"], e["score"])
                          for e in out["evidence"] if e["category"] == "character"],
                         [("cl", "cl-r1", "default", "character", .3),
                          ("pixai", "pixai-r1", "default", "character", .55)])

    def test_vlm_identity_alone_is_suggestion(self):
        out = self.recognise([], ["Asha Vale"], subjects=[subject("a", "Asha Vale", "coat")])
        self.assertIsNone(out["canon"])
        self.assertEqual(out["canon_suggestion"]["character_tag"], "Asha Vale")

    def test_ambiguous_qualified_names_stay_suggestions(self):
        runs = [tag_run("pixai", "Vale_Asha_(Harbor)", .91), tag_run("cl", "Asha Vale (Woods)", .94, "Woods")]
        out = self.recognise(runs, ["Asha Vale"])
        self.assertIsNone(out["canon"])
        self.assertTrue(out["canon_suggestion"])

    def test_qualifier_cannot_borrow_another_copyright(self):
        out = self.recognise([tag_run("pixai", "vale_asha_(Woods)", .99)],
                             ["The Keeper"], "The story is set in Glass Harbor.")
        self.assertIsNone(out["canon"])
        self.assertFalse(out["canon_suggestion"]["series_tag"])

    def test_qualified_card_rejects_a_homonym_from_another_series(self):
        for tag in ("vale_asha_(Woods)", "vale_asha"):
            with self.subTest(tag=tag):
                out = self.recognise([tag_run("pixai", tag, .95, "Woods")], ["Asha Vale (Glass Harbor)"], "Woods")
                self.assertIsNone(out["canon"])
                self.assertIsNone(out["canon_suggestion"])

    def test_series_confirmation_stays_with_the_model_that_saw_it(self):
        p = tag_run("pixai", "vale_asha", .99, "Woods")
        c = tag_run("cl", "vale_asha", .75)
        out = self.recognise([p, c], ["The Keeper"], "Glass Harbor")
        self.assertIsNone(out["canon"])

    def test_unqualified_tag_cannot_borrow_series_from_a_qualified_character(self):
        run = tag_run("pixai", "talia_quill", .99, "Woods")
        run["tags"].extend([
            {"category": "character", "tag": "vale_asha_(glass_harbor)", "score": .91},
            {"category": "copyright", "tag": "Glass Harbor", "score": .95},
        ])

        out = self.recognise([run], ["The Keeper"], "Glass Harbor")

        self.assertEqual(out["canon"]["character_tag"], "vale_asha_(glass_harbor)")
        self.assertEqual(out["canon"]["series_tag"], "Glass Harbor")

    def test_unqualified_tag_cannot_borrow_the_only_copyright_in_a_group(self):
        run = tag_run("pixai", "vale_asha_(glass_harbor)", .91)
        run["tags"].append({"category": "character", "tag": "talia_quill", "score": .99})

        out = self.recognise([run], ["The Keeper"], "Glass Harbor")

        self.assertEqual(out["canon"]["character_tag"], "vale_asha_(glass_harbor)")

        keeper = subject("a", "The Keeper", "coat")
        keeper["identity_candidates"].append("Talia Quill")
        scoped = self.recognise([run], ["The Keeper"], "Glass Harbor",
                                 [keeper, subject("b", "Asha Vale", "boots")])
        self.assertIsNone(scoped["canon"])

    def test_invalid_subjects_cannot_supply_a_suggestion_from_a_record(self):
        with self.assertLogs(reference_jobs.log, level="WARNING"):
            out = self.recognise([], subjects=[subject("", "Visitor", "coat")])
        self.assertIsNone(out["canon_suggestion"])

    def test_unresolved_same_model_homonyms_stay_uncertain(self):
        run = tag_run("pixai", "vale_asha_(Glass_Harbor)", .86)
        run["tags"].append({"category": "character", "tag": "asha_vale_(Woods)", "score": .85})
        out = self.recognise([run], ["Asha Vale"])
        self.assertIsNone(out["canon"])
        self.assertEqual(len(out["canon_suggestion"]["candidates"]), 2)

    def test_unqualified_tag_with_conflicting_series_is_ambiguous(self):
        runs = [tag_run("pixai", "vale_asha", .91), tag_run("cl", "Asha Vale", .94, "Woods")]
        out = self.recognise(runs, ["Asha Vale"])
        self.assertIsNone(out["canon"])
        self.assertEqual({c["series_tag"] for c in out["canon_suggestion"]["candidates"]}, {"Woods", "Glass Harbor"})

    def test_vlm_suggestion_is_scoped_to_the_named_subject(self):
        out = self.recognise([], ["The Keeper"], subjects=[subject("1", "The Keeper", "coat"),
                                                           subject("2", "Visitor", "boots")])
        self.assertEqual(out["canon_suggestion"]["character_tag"], "The Keeper")


class PictureCollection(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=base.TEMP)
        self.addCleanup(tmp.cleanup)
        self.user = Path(tmp.name)
        self.assets = self.user / "scene_memory" / "assets"
        self.assets.mkdir(parents=True)
        self.sha = "a" * 64
        self.path = self.assets / (self.sha + ".png")
        self.payload = {"source": "janitor", "source_url": "", "character": "Asha Vale", "card_text": "Glass Harbor",
                        "images": [{"sha256": self.sha, "path": str(self.path), "nearby_text": ""}]}
        self.people = [subject("a", "Asha Vale", "green coat"), subject("b", "Talia Quill", "red scarf")]
        self.runs = [tag_run("pixai", "vale_asha", .8)]
        self.runs[0]["tags"].append({"tag": "talia_quill", "score": .75, "category": "character"})

    def collect(self, subjects, runs, cards):
        vision = picture(subjects=subjects)["vision_analysis"]
        refs = {}
        def save(user, name, ref):
            refs[name] = ref
            return "saved"
        with mock.patch.object(reference_jobs.tagger, "available_backends", return_value=["pixai"]), \
             mock.patch.object(reference_jobs.tagger, "run_taggers", return_value=runs) as tag, \
             mock.patch.object(reference_jobs, "analyse_image", return_value=vision) as analyse, \
             mock.patch.object(reference_jobs.tagger, "character_tags", return_value={}), \
             mock.patch.object(reference_jobs, "set_reference", side_effect=save):
            out = reference_jobs.collect(self.user, self.payload, ask=Jobs.cards(*cards))
        self.assertEqual(out, ["saved"])
        self.assertEqual(tag.call_args.args[0], self.path)
        analyse.assert_called_once_with(self.path)
        return refs

    def test_two_characters_each_to_matching_name(self):
        refs = self.collect(self.people, self.runs, [("Asha Vale", "main"), ("Talia Quill", "side")])
        self.assertEqual({n: ref["canon"]["character_tag"] for n, ref in refs.items()},
                         {"Asha Vale": "vale_asha", "Talia Quill": "talia_quill"})
        data = json.loads(next(self.assets.rglob("*.json")).read_text(encoding="utf-8"))
        self.assertEqual(data, picture(self.runs, self.people, self.sha))

    def test_tag_only_picture_attaches_to_the_matching_series_homonym(self):
        refs = self.collect([], [tag_run("pixai", "vale_asha", .95, "Woods")],
                            [("Asha Vale (Woods)", "main"), ("Asha Vale (Glass Harbor)", "side")])

        self.assertEqual(list(refs), ["Asha Vale (Woods)"])
        self.assertEqual(refs["Asha Vale (Woods)"]["canon"]["series_tag"], "Woods")

    def test_other_subject_clothing_not_merged(self):
        ref = self.collect(self.people, self.runs, [("Asha Vale", "main")])["Asha Vale"]
        self.assertIn("green coat", ref["description"])
        self.assertNotIn("red scarf", ref["description"])

    def test_no_tagger_still_describes(self):
        ref = self.collect(self.people[:1], [], [("Asha Vale", "main")])["Asha Vale"]
        self.assertIn("green coat", ref["description"])
        self.assertIsNone(ref["canon"])
        self.assertEqual(ref["style"]["style_family"], "watercolor")

    def test_persona_can_use_confirmed_tagger_identity_without_vision_subjects(self):
        self.payload["character"] = "The Keeper"
        refs = self.collect([], [tag_run("pixai", "vale_asha", .85)], [("The Keeper", "main")])

        ref = refs["The Keeper"]
        self.assertEqual(ref["canon"]["character_tag"], "vale_asha")
        self.assertEqual(ref["canon"]["series_tag"], "Glass Harbor")
        self.assertEqual(ref["look"], {"appearance": [], "clothing": []})

    def test_tagger_does_not_assign_unconfirmed_persona_without_vision_subjects(self):
        self.payload["character"] = "The Keeper"
        for score, text in ((.84, "Glass Harbor"), (.99, "Hillside")):
            with self.subTest(score=score, card_text=text):
                self.payload["card_text"] = text
                pic = picture([tag_run("pixai", "vale_asha", score)])
                with mock.patch.object(reference_jobs.tagger, "character_tags", return_value={}), \
                     mock.patch.object(reference_jobs, "set_reference") as save:
                    outcome = reference_jobs.collect(self.user, self.payload, describe=lambda path: pic,
                                                    ask=Jobs.cards(("The Keeper", "main")))
                self.assertEqual(outcome, ["unmatched"])
                save.assert_not_called()

    def test_persona_never_borrows_the_side_characters_identity(self):
        people = [subject("p", "The Keeper", "blue coat"), subject("b", "Talia Quill", "red scarf")]
        refs = self.collect(people, [tag_run("pixai", "talia_quill", .99)],
                            [("The Keeper", "main"), ("Talia Quill", "side")])
        self.assertIsNone(refs["The Keeper"]["canon"])
        self.assertEqual(refs["The Keeper"]["canon_suggestion"]["character_tag"], "The Keeper")
        self.assertEqual(refs["Talia Quill"]["canon"]["character_tag"], "talia_quill")

    def test_weak_tag_cannot_attach_the_picture_to_an_unseen_side_character(self):
        runs = [tag_run("pixai", "vale_asha", .91), tag_run("cl", "talia_quill", .21)]
        refs = self.collect(self.people[:1], runs, [("Asha Vale", "main"), ("Talia Quill", "side")])
        self.assertEqual(list(refs), ["Asha Vale"])

    def test_shared_picture_reports_a_failed_save(self):
        pic = picture(self.runs, self.people)
        with mock.patch.object(reference_jobs, "describe_character", return_value=pic), \
             mock.patch.object(reference_jobs, "set_reference", side_effect=["saved", OSError("disk full")]), \
             self.assertLogs(reference_jobs.log, level="ERROR"):
            out = reference_jobs.collect(self.user, self.payload, ask=Jobs.cards(("Asha Vale", "main"), ("Talia Quill", "side")))
        self.assertEqual(out, ["error"])

    def test_collect_votes_distinct_assets_and_combines_only_the_matched_look(self):
        records = []
        self.payload["images"] = []
        for digit, style, outfit in [("a", "greyscale", "coat"), ("b", "greyscale", "boots"),
                                     ("c", "pastel colors", "hat"), ("c", "pastel colors", "hat")]:
            digest = digit * 64
            path = self.assets / (digest + ".png")
            self.payload["images"].append({"sha256": digest, "path": str(path)})
            run = tag_run("pixai", "vale_asha", .9)
            run["tags"].extend([{"tag": style, "score": .8, "category": "general"},
                                {"tag": "ink_artist", "score": .8, "category": "artist"}])
            records.append(picture([run], [subject("a", "Asha Vale", outfit), self.people[1]], digest))
        with mock.patch.object(reference_jobs, "set_reference", return_value="saved") as save:
            it = iter(records)
            result = reference_jobs.collect(self.user, self.payload, describe=lambda path: next(it),
                                            ask=Jobs.cards(("Asha Vale", "main")))
        self.assertEqual(result, ["saved"] * 4)
        save.assert_called_once()
        ref = save.call_args.args[2]
        self.assertEqual(ref["style"]["palette"], "monochrome")
        self.assertEqual(ref["style_tags"], ["greyscale"])
        self.assertEqual(ref["artist_tags"], ["ink_artist"])
        self.assertEqual(ref["look"], {"appearance": ["silver hair"], "clothing": ["coat", "boots", "hat"]})
        self.assertEqual(len(list(self.assets.rglob("*.json"))), 3)

    def test_missing_backend_logs_once_and_vision_runs_for_each_picture(self):
        reference_jobs._warn_no_tagger.cache_clear()
        self.addCleanup(reference_jobs._warn_no_tagger.cache_clear)
        with mock.patch.object(reference_jobs.tagger, "available_backends", return_value=[]), \
             mock.patch.object(reference_jobs.tagger, "run_taggers") as tag, \
             mock.patch.object(reference_jobs, "analyse_image", return_value=picture()["vision_analysis"]) as vision, \
             self.assertLogs(reference_jobs.log, level="WARNING") as logs:
            for _ in range(2):
                self.assertEqual(reference_jobs.describe_character(self.path)["tagger_runs"], [])
        tag.assert_not_called()
        self.assertEqual(vision.call_count, 2)
        self.assertEqual(len(logs.records), 1)

    def test_bad_subject_ids_dropped_with_warning(self):
        invalid = [subject(" ", "Talia Quill", "white coat"), subject("b", "Talia Quill", "blue coat")]
        with self.assertLogs(reference_jobs.log, level="WARNING") as logs:
            self.collect(self.people + invalid, self.runs, [("Asha Vale", "main")])
        self.assertTrue(any("subject_id" in line for line in logs.output))
        data = json.loads(next(self.assets.rglob("*.json")).read_text(encoding="utf-8"))
        self.assertEqual(data["vision_analysis"]["subjects"], self.people[:1])

    def test_discarded_subject_does_not_turn_group_picture_into_a_solo_portrait(self):
        self.payload["character"] = "The Keeper"
        people = [subject("a", "The Keeper", "blue coat"), subject("", "Talia Quill", "red scarf")]
        with self.assertLogs(reference_jobs.log, level="WARNING"):
            refs = self.collect(people, [tag_run("pixai", "talia_quill", .99)], [("The Keeper", "main")])

        ref = refs["The Keeper"]
        self.assertIsNone(ref["canon"])
        self.assertEqual(ref["canon_suggestion"]["character_tag"], "The Keeper")
        self.assertEqual(ref["look"]["clothing"], ["blue coat"])

    def test_disputed_sole_subject_does_not_supply_the_known_characters_clothing(self):
        pic = picture([tag_run("pixai", "talia_quill", .99)], self.people[1:])
        with mock.patch.object(reference_jobs, "describe_character", return_value=pic), \
             mock.patch.object(reference_jobs.tagger, "character_tags", return_value={"pixai": {"vale_asha", "talia_quill"}}), \
             mock.patch.object(reference_jobs, "set_reference") as save:
            outcome = reference_jobs.collect(self.user, self.payload, ask=Jobs.cards(("Asha Vale", "main")))
            self.assertEqual(outcome, ["unmatched"])
            save.assert_not_called()
            reference_jobs.describe_manual(self.user, [("Asha Vale", self.sha, self.path)])
            self.assertNotIn("red scarf", save.call_args.args[2]["description"])


if __name__ == "__main__":
    unittest.main()

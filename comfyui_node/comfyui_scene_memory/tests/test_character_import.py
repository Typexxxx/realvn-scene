"""Character import from the Janitor bridge. Runs against a temporary directory, without ComfyUI.

    python_embeded\\python.exe -B ComfyUI\\custom_nodes\\comfyui_scene_memory\\tests\\test_character_import.py
"""
import asyncio
import base64
import io
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base

from smcards import character_lookup, characters, chat_render, reference_jobs, tagger

CARD = {"name": "Lyra", "appearance": "silver hair, green eyes", "outfit": "black dress", "traits": "shy"}


class SaveCharacter(unittest.TestCase):
    def setUp(self):
        self.user = Path(tempfile.mkdtemp(dir=base.TEMP))
        (self.user/"scene_memory").mkdir()

    def rows(self):
        return json.loads((self.user/"scene_memory"/"characters.json").read_text(encoding="utf-8"))

    def edit(self, **fields):
        path = self.user/"scene_memory"/"characters.json"
        rows = self.rows()
        rows[0].update(fields)
        path.write_text(json.dumps(rows), encoding="utf-8")

    def test_original_character_saved(self):
        self.assertEqual(characters.save_character(self.user, CARD), "Lyra")
        row = self.rows()[0]
        self.assertEqual((row["name"], row["look"], row["outfits"]["default"], row["traits"]),
                         ("Lyra", "silver hair, green eyes", "black dress", "shy"))
        self.assertEqual([r["name"] for r in characters.load_characters(self.user)], ["Lyra"])

    def test_edited_fields_not_overwritten(self):
        characters.save_character(self.user, CARD)
        self.edit(look="silver hair, red eyes (edited)")
        characters.save_character(self.user, {**CARD, "appearance": "gold hair", "traits": "bold"})
        row = self.rows()[0]
        self.assertEqual(row["look"], "silver hair, red eyes (edited)")
        self.assertEqual(row["traits"], "bold")  # untouched field still updates

    def test_second_import_updates_untouched_fields(self):
        characters.save_character(self.user, CARD)
        characters.save_character(self.user, {**CARD, "appearance": "gold hair", "outfit": "red coat"})
        row = self.rows()[0]
        self.assertEqual((row["look"], row["outfits"]["default"]), ("gold hair", "red coat"))
        self.assertEqual(len(self.rows()), 1)

    def test_empty_incoming_field_keeps_stored_value(self):
        characters.save_character(self.user, CARD)
        characters.save_character(self.user, {**CARD, "appearance": "", "outfit": "  "})
        row = self.rows()[0]
        self.assertEqual((row["look"], row["outfits"]["default"]), ("silver hair, green eyes", "black dress"))

    def test_human_made_character_is_never_touched(self):
        path = self.user/"scene_memory"/"characters.json"
        made = [{"name": "Ida Hoshimura", "aliases": ["Ida"], "tags": "t", "look": "mine", "outfits": {"default": "x"}}]
        path.write_text(json.dumps(made), encoding="utf-8")
        self.assertEqual(characters.save_character(self.user, {**CARD, "name": "ida"}), "Ida Hoshimura")
        self.assertEqual(self.rows(), made)

    def test_missing_name_is_an_error(self):
        with self.assertRaises(ValueError):
            characters.save_character(self.user, {"appearance": "x"})


class ImportRoute(unittest.TestCase):
    def route(self, user):
        found = {}

        class Routes:
            def __getattr__(self, method):
                return lambda path: lambda handler: found.setdefault((method, path), handler)

        with mock.patch.object(chat_render.folder_paths, "get_user_directory", lambda: str(user)):
            chat_render.register_chat_routes(mock.Mock(routes=Routes()), None)
        return found[("post", "/scene-memory/characters/import")]

    def test_route_saves_and_rejects_bad_bodies(self):
        user = Path(tempfile.mkdtemp(dir=base.TEMP))
        handler = self.route(user)
        ask = lambda body: asyncio.run(handler(mock.Mock(json=mock.AsyncMock(return_value=body))))
        with mock.patch.object(chat_render.folder_paths, "get_user_directory", lambda: str(user)):
            reply = ask(CARD)
            self.assertEqual((reply.status, json.loads(reply.text)), (200, {"id": "Lyra"}))
            self.assertEqual(ask([1]).status, 400)
            self.assertEqual(ask({"name": "  "}).status, 400)

REF = {"sha256": "a" * 64, "source": "janitor", "source_url": "https://janitorai.com/characters/1",
       "description": "silver bob, red eyes", "art_style": "anime cel shading", "model": "m"}
CANON = {"character_tag": "lyra", "series_tag": "glass_harbor", "confidence": 0.9, "confirmed_by_card": True}
V3_STYLE = {"style_family": "watercolor", "shading": "soft gradient", "lighting": "soft diffuse",
            "palette": "muted", "line_weight": "fine", "composition": "portrait", "detail": "moderate"}


class Reference(unittest.TestCase):
    def setUp(self):
        self.user = Path(tempfile.mkdtemp(dir=base.TEMP))
        (self.user/"scene_memory").mkdir()
        self.path = self.user/"scene_memory"/"characters.json"

    def rows(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def test_set_reference_on_imported_entry(self):
        characters.save_character(self.user, CARD)
        self.assertEqual(characters.set_reference(self.user, "lyra", REF), "saved")
        ref = self.rows()[0]["reference"]
        self.assertEqual((ref["description"], ref["art_style"], ref["source"], ref["sha256"]),
                         ("silver bob, red eyes", "anime cel shading", "janitor", "a" * 64))
        self.assertEqual(ref["imported"], {"description": "silver bob, red eyes", "art_style": "anime cel shading",
                                           "style": None})

    def test_set_reference_stores_style(self):
        style = {"palette": "muted", "line_weight": "fine", "rendering": "soft cel", "skin_tone": "fair"}
        characters.save_character(self.user, CARD)
        characters.set_reference(self.user, "lyra", REF)
        self.assertNotIn("style", self.rows()[0]["reference"])
        characters.set_reference(self.user, "lyra", {**REF, "style": style})
        self.assertEqual(self.rows()[0]["reference"]["style"], style)

    def test_set_reference_stores_canon_and_style_v3(self):
        characters.save_character(self.user, CARD)
        details = {"canon": CANON, "style": V3_STYLE, "style_tags": ["limité palette"],
                   "look": {"appearance": ["silver hair"], "clothing": ["black dress"]},
                   "differs_from_canon": "shorter hair"}
        self.assertEqual(characters.set_reference(self.user, "Lyra", {**REF, **details}), "saved")
        ref = characters.load_characters(self.user)[0]["reference"]
        self.assertEqual({key: ref.get(key) for key in details}, details)
        self.assertEqual(ref["imported"], {"description": REF["description"], "art_style": REF["art_style"], **details})

    def test_edited_canon_kept_on_redescribe(self):
        characters.save_character(self.user, CARD)
        suggestion = {**CANON, "confirmed_by_card": False}
        characters.set_reference(self.user, "Lyra", {**REF, "canon_suggestion": suggestion})
        rows = self.rows()
        ref = rows[0]["reference"]
        ref["canon"] = ref.pop("canon_suggestion", suggestion)
        self.path.write_text(json.dumps(rows), encoding="utf-8")
        competing = {**CANON, "character_tag": "another_lyra"}
        newer = {**REF, "canon": competing, "description": "new look"}
        self.assertEqual(characters.set_reference(self.user, "Lyra", newer), "kept_edited")
        self.assertEqual(self.rows()[0]["reference"], ref)

    def test_edited_reference_details_kept_on_redescribe(self):
        characters.save_character(self.user, CARD)
        details = {"style": V3_STYLE, "style_tags": ["muted color"],
                   "look": {"appearance": ["green eyes"], "clothing": []}, "differs_from_canon": "green eyes"}
        characters.set_reference(self.user, "Lyra", {**REF, **details})
        saved = self.path.read_text(encoding="utf-8")
        edits = {"art_style": "", "style": {**V3_STYLE, "palette": "pastel"},
                 "style_tags": [], "differs_from_canon": "edited by hand"}
        for field, value in edits.items():
            with self.subTest(field=field):
                rows = json.loads(saved)
                rows[0]["reference"][field] = value
                self.path.write_text(json.dumps(rows), encoding="utf-8")
                self.assertEqual(characters.set_reference(self.user, "Lyra", {**REF, **details}), "kept_edited")
                self.assertEqual(self.rows(), rows)
        rows = json.loads(saved)
        rows[0]["reference"].pop("look", None)
        self.path.write_text(json.dumps(rows), encoding="utf-8")
        self.assertEqual(characters.set_reference(self.user, "Lyra", {**REF, **details}), "kept_edited")
        self.assertEqual(self.rows(), rows)

    def test_unedited_identity_clears_when_redescribe_cannot_confirm_it(self):
        characters.save_character(self.user, CARD)
        characters.set_reference(self.user, "Lyra", {**REF, "canon": CANON})
        self.assertEqual(self.rows()[0]["reference"].get("canon"), CANON)
        self.assertEqual(characters.set_reference(self.user, "Lyra", {**REF, "canon": None}), "saved")
        ref = self.rows()[0]["reference"]
        self.assertNotIn("canon", ref)
        self.assertNotIn("canon", ref["imported"])

    def test_old_four_field_style_loads(self):
        legacy = {"palette": "muted", "line_weight": "fine", "rendering": "soft cel", "skin_tone": "fair"}
        old_ref = {**REF, "style": legacy, "imported": {"description": REF["description"], "art_style": REF["art_style"]}}
        self.path.write_text(json.dumps([{"name": "Lyra", "imported": {}, "reference": old_ref}]), encoding="utf-8")
        rows = characters.load_characters(self.user)
        self.assertEqual(rows[0]["reference"], old_ref)
        self.assertIn(REF["description"], characters.sheet_for("Lyra", rows))
        self.assertEqual(characters.set_reference(self.user, "Lyra", {**REF, "style": V3_STYLE}), "saved")
        ref = self.rows()[0]["reference"]
        self.assertEqual(ref["style"], V3_STYLE)
        self.assertEqual(ref["imported"].get("style"), V3_STYLE)

    def test_seven_field_style_saved_before_snapshots_can_refresh(self):
        old_ref = {**REF, "style": V3_STYLE, "imported": {"description": REF["description"], "art_style": REF["art_style"]}}
        self.path.write_text(json.dumps([{"name": "Lyra", "imported": {}, "reference": old_ref}]), encoding="utf-8")
        newer_style = {**V3_STYLE, "palette": "warm"}
        self.assertEqual(characters.set_reference(self.user, "Lyra", {**REF, "style": newer_style}), "saved")
        self.assertEqual(self.rows()[0]["reference"]["style"], newer_style)

    def test_style_added_by_user_after_a_styleless_import_is_kept(self):
        characters.save_character(self.user, CARD)
        characters.set_reference(self.user, "Lyra", REF)
        rows = self.rows()
        rows[0]["reference"]["style"] = {"palette": "warm"}
        self.path.write_text(json.dumps(rows), encoding="utf-8")
        self.assertEqual(characters.set_reference(self.user, "Lyra", {**REF, "style": V3_STYLE}), "kept_edited")
        self.assertEqual(self.rows(), rows)

    def test_explicit_null_style_is_an_edit_after_a_styleless_import(self):
        characters.save_character(self.user, CARD)
        characters.set_reference(self.user, "Lyra", REF)
        rows = self.rows()
        rows[0]["reference"]["style"] = None
        self.path.write_text(json.dumps(rows), encoding="utf-8")
        self.assertEqual(characters.set_reference(self.user, "Lyra", {**REF, "style": V3_STYLE}), "kept_edited")
        self.assertEqual(self.rows(), rows)

    def test_collection_persists_vision_only_suggestion_and_look(self):
        subject = {"subject_id": "subject_1", "identity_candidates": ["Lyra"], "appearance": ["silver hair"],
                   "clothing": ["black dress"], "pose": "", "spatial_position": "", "expression": "", "uncertainty": []}
        picture = {"tagger_runs": [], "vision_analysis": {"subjects": [subject], "rendering_style": ["watercolor"],
                                                        "lighting": [], "composition": "", "materials_textures": [], "background": ""}}
        payload = {"source": "janitor", "source_url": "", "character": "Lyra", "card_text": "",
                   "images": [{"sha256": REF["sha256"], "path": str(self.user / "test.png")}]}
        with mock.patch.object(reference_jobs.tagger, "character_tags", return_value={}):
            self.assertEqual(reference_jobs.collect(self.user, payload, describe=lambda path: picture), ["saved"])
        ref = self.rows()[0]["reference"]
        self.assertNotIn("canon", ref)
        self.assertEqual(ref.get("canon_suggestion", {}).get("character_tag"), "Lyra")
        self.assertEqual(ref.get("look"), {"appearance": ["silver hair"], "clothing": ["black dress"]})
        self.assertEqual(ref["style"]["style_family"], "watercolor")

    def test_unknown_name(self):
        self.assertEqual(characters.set_reference(self.user, "Nobody", REF), "unknown")

    def test_curated_entry_gets_no_auto_reference(self):
        self.path.write_text(json.dumps([{"name": "Ida", "look": "mine"}]), encoding="utf-8")
        self.assertEqual(characters.set_reference(self.user, "Ida", REF), "curated")
        self.assertNotIn("reference", self.rows()[0])
        self.assertEqual(characters.set_reference(self.user, "Ida", {**REF, "source": "manual"}), "saved")
        self.assertEqual(self.rows()[0]["reference"]["source"], "manual")

    def test_manual_beats_auto(self):
        characters.save_character(self.user, CARD)
        characters.set_reference(self.user, "Lyra", {**REF, "source": "manual", "description": "manual look"})
        self.assertEqual(characters.set_reference(self.user, "Lyra", REF), "kept_manual")
        self.assertEqual(self.rows()[0]["reference"]["description"], "manual look")

    def test_newer_auto_replaces_auto_not_manual(self):
        characters.save_character(self.user, CARD)
        characters.set_reference(self.user, "Lyra", REF)
        self.assertEqual(characters.set_reference(self.user, "Lyra", {**REF, "sha256": "b" * 64, "description": "new"}), "saved")
        self.assertEqual(self.rows()[0]["reference"]["sha256"], "b" * 64)
        characters.set_reference(self.user, "Lyra", {**REF, "source": "manual", "sha256": "c" * 64})
        characters.set_reference(self.user, "Lyra", {**REF, "sha256": "d" * 64})
        self.assertEqual(self.rows()[0]["reference"]["sha256"], "c" * 64)

    def test_user_edited_description_kept(self):
        characters.save_character(self.user, CARD)
        characters.set_reference(self.user, "Lyra", REF)
        rows = self.rows()
        rows[0]["reference"]["description"] = "my edit"
        self.path.write_text(json.dumps(rows), encoding="utf-8")
        before = self.rows()[0]["reference"]
        newer = {**REF, "sha256": "e" * 64, "description": "newer", "art_style": "watercolor", "model": "m2"}
        self.assertEqual(characters.set_reference(self.user, "Lyra", newer), "kept_edited")
        self.assertEqual(self.rows()[0]["reference"], before)

    def test_concurrent_save_and_set_reference_keep_both(self):
        characters.save_character(self.user, CARD)
        for n in range(8):
            errors = []

            def save():
                try:
                    characters.save_character(self.user, {**CARD, "name": f"New{n}"})
                except Exception as exc:
                    errors.append(exc)

            def ref():
                try:
                    characters.set_reference(self.user, "Lyra", {**REF, "sha256": str(n) * 64})
                except Exception as exc:
                    errors.append(exc)

            threads = [threading.Thread(target=save), threading.Thread(target=ref)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            self.assertEqual(errors, [])
            rows = {r["name"]: r for r in self.rows()}
            self.assertIn(f"New{n}", rows)
            self.assertEqual(rows["Lyra"]["reference"]["sha256"], str(n) * 64)

    def test_side_character_saved_with_role(self):
        characters.save_character(self.user, {**CARD, "name": "Bo", "role": "side"})
        characters.save_character(self.user, CARD)
        self.assertEqual([r["role"] for r in self.rows()], ["side", "main"])

    def test_sheet_uses_reference_description_instead_of_card_text(self):
        characters.save_character(self.user, CARD)
        characters.set_reference(self.user, "Lyra", REF)
        with mock.patch.object(character_lookup, "lookup", return_value=None):
            sheet = characters.sheet_for("Lyra at the beach", characters.load_characters(self.user))
        self.assertIn("silver bob, red eyes", sheet)
        self.assertNotIn("silver hair, green eyes", sheet)  # the picture decides over the card text
        with mock.patch.object(character_lookup, "lookup", return_value=None):
            plain = characters.sheet_for("Lyra", [{"name": "Lyra", "tags": "t", "look": "l"}])
        self.assertNotIn("reference", plain)


class WriterCharacterInput(unittest.TestCase):
    def setUp(self):
        self.vocab = self.enterContext(mock.patch.object(tagger, "character_tags", return_value={}))

    def test_sheet_canon_first_then_look_then_style(self):
        ref = {"canon": CANON, "look": {"appearance": ["green eyes"], "clothing": ["blue coat"]},
               "description": "green eyes, blue coat", "differs_from_canon": "shorter hair",
               "style_tags": ["muted color", "gradient shading"], "style": {**V3_STYLE, "detail": "unknown"},
               "artist_tags": ["artist_a"]}
        row = {"name": "Lyra", "version": "adult", "tags": "earrings", "look": "green eyes",
               "reference": ref, "outfits": {"default": "black dress"}}
        sheet = characters.sheet_for("Lyra reads a map", [row])
        parts = ("Lyra (adult)", "canon tag: lyra", "series tag: glass_harbor", "earrings", "green eyes",
                 "blue coat", "shorter hair", "muted color, gradient shading", "style family: watercolor",
                 "shading: soft gradient", "lighting: soft diffuse")
        self.assertEqual([sheet.index(part) for part in parts], sorted(sheet.index(part) for part in parts))
        self.assertEqual(sheet.count("green eyes"), 1)
        self.assertEqual(sheet.count("blue coat"), 1)
        for unused in ("black dress", "artist_a", "detail: unknown"):
            self.assertNotIn(unused, sheet)
        self.vocab.assert_not_called()

    def test_no_canon_no_tag_line(self):
        self.vocab.return_value = {"pixai": {"lyra_(glass_harbor)"}}
        for reference in ({"canon_suggestion": CANON}, {"canon_suggestion": [CANON]},
                          {"canon": None, "imported": {"canon": CANON}}, {"imported": {"canon": CANON}},
                          {"imported": {"canon_suggestion": CANON}}):
            with self.subTest(reference=reference):
                row = {"name": "Lyra", "look": "from Glass Harbor", "reference": reference}
                sheet = characters.sheet_for("Lyra at the pier", [row])
                self.assertNotIn("canon tag:", sheet)
                self.assertNotIn("series tag:", sheet)
                self.assertNotIn("lyra_(glass_harbor)", sheet)
        self.vocab.assert_not_called()

    def test_promoted_suggestion_is_current_identity(self):
        ref = {"canon": {**CANON, "confirmed_by_card": False}, "imported": {"canon_suggestion": CANON}}
        sheet, fields = characters.writer_input_for("Lyra", [{"name": "Lyra", "reference": ref}])
        self.assertIn("canon tag: lyra", sheet)
        self.assertEqual(fields, {"canon_tag": "lyra"})
        self.vocab.assert_not_called()

    def test_lookup_uses_saved_card_values_without_inventing_a_series(self):
        self.vocab.return_value = {"pixai": {"lyra_(glass_harbor)"}}
        row = {"name": "Lyra", "aliases": ["Lye"], "imported": {"traits": "from Glass Harbor"}}
        sheet = characters.sheet_for("Lye by the pier", [row])
        self.assertNotIn("lyra_(glass_harbor)", sheet)
        for field, value in (("tags", "Glass Harbor"), ("look", "from Glass Harbor"),
                             ("traits", "Glass Harbor medic"), ("outfits", {"default": "Glass Harbor coat"})):
            with self.subTest(field=field):
                sheet, fields = characters.writer_input_for("Lye by the pier", [{**row, field: value}])
                self.assertIn("canon tag: lyra_(glass_harbor)", sheet)
                self.assertNotIn("series tag:", sheet)
                self.assertEqual(fields, {"canon_tag": "lyra_(glass_harbor)"})
        self.assertNotIn("reference", row)

    def test_recipe_evidence_uses_earliest_reference_and_keeps_raw_tags(self):
        self.vocab.return_value = {"pixai": {"port_iris"}}
        rows = [{"name": "Lyra", "aliases": ["Lye"], "reference": {"canon": CANON, "description": "red eyes"}},
                {"name": "Bea", "aliases": ["Bee", "B"], "reference": {
                    "look": {"appearance": ["brown eyes"], "clothing": []},
                    "style": {"palette": "muted"}, "style_tags": ["thin lines", "muted color"]}},
                {"name": "Port Iris", "aliases": ["Iris"]}]
        sheet, fields = characters.writer_input_for("Iris meets Bee, then Lye and B", rows)
        self.assertIn("Lyra: canon tag: lyra; series tag: glass_harbor; reference look: red eyes", sheet)
        self.assertIn("Bea: reference look: brown eyes", sheet)
        self.assertIn("Port Iris: canon tag: port_iris", sheet)
        self.assertEqual(fields, {"style": {"palette": "muted"}, "style_tags": ["thin lines", "muted color"]})
        _, tied = characters.writer_input_for("Bee", [{**rows[0], "aliases": ["Bee"]}, rows[1]])
        self.assertEqual(tied, {"canon_tag": "lyra"})
        self.assertEqual(characters.writer_input_for("Lyrae and beer", rows), ("", {}))

    def test_requested_and_named_outfits_override_observed_clothing(self):
        row = {"name": "Lyra", "outfits": {"default": "gray coat", "ferry uniform": "white shirt"},
               "reference": {"description": "silver hair, black dress", "look": {
                   "appearance": ["silver hair"], "clothing": ["black dress"]}}}
        for scene, present, omitted in (("Lyra at the pier", "black dress", "white shirt"),
                                        ("Lyra wears a red jacket", "use the clothing the request describes", "black dress"),
                                        ("Lyra reads while wearing a red jacket",
                                         "use the clothing the request describes", "black dress"),
                                        ("Lyra in the ferry uniform", "white shirt", "black dress")):
            with self.subTest(scene=scene):
                sheet = characters.sheet_for(scene, [row])
                self.assertIn(present, sheet)
                self.assertIn("silver hair", sheet)
                self.assertNotIn(omitted, sheet)
                self.assertNotIn("gray coat", sheet)

    def test_edited_description_replaces_imported_look_and_reads_legacy_style(self):
        old = {"description": "red eyes, black dress", "look": {
            "appearance": ["red eyes"], "clothing": ["black dress"]}}
        row = {"name": "Lyra", "reference": {**old, "description": "blue eyes, white blouse", "imported": old,
               "style": {"rendering": "soft cel", "palette": "muted", "line_weight": "fine", "skin_tone": "fair"}}}
        sheet = characters.sheet_for("Lyra looks outside", [row])
        self.assertIn("blue eyes", sheet)
        self.assertIn("white blouse", sheet)
        self.assertIn("fair skin", sheet.split("; styles:")[0])
        for part in ("rendering: soft cel", "palette: muted", "line weight: fine"):
            self.assertIn(part, sheet)
        for stale in ("red eyes", "black dress", "skin tone:"):
            self.assertNotIn(stale, sheet)

    def test_explicit_clothing_replaces_only_its_subjects_legacy_outfit(self):
        rows = [{"name": "Lyra", "aliases": ["Lye"], "reference": {"description": "silver hair, white blouse"}},
                {"name": "Bea", "aliases": ["Bee"], "reference": {"description": "green eyes, black dress"}}]
        sheet = characters.sheet_for("Lye wears a red jacket while Bee reads", rows)
        lyra = next(line for line in sheet.splitlines() if line.startswith("- Lyra:"))
        bea = next(line for line in sheet.splitlines() if line.startswith("- Bea:"))
        self.assertIn("silver hair", lyra)
        self.assertNotIn("white blouse", lyra)
        self.assertIn("use the clothing the request describes", lyra)
        self.assertIn("green eyes", bea)
        self.assertIn("black dress", bea)

    def test_clothing_in_another_clause_does_not_replace_the_subjects_outfit(self):
        row = {"name": "Lyra", "reference": {"look": {"clothing": ["blue dress"]}}}
        for scene in ("Lyra reads while Captain Aster wears a red coat",
                      "Lyra reads and Captain Aster wears a red coat",
                      "Lyra on the pier; a red coat hangs from a hook",
                      "Captain Aster in a red coat greets Lyra",
                      "Lyra with Captain Aster wearing a red coat",
                      "Lyra in a boat carries a red coat",
                      "Lyra folds a red coat",
                      "Lyra at the top of a hill"):
            with self.subTest(scene=scene):
                sheet = characters.sheet_for(scene, [row])
                self.assertIn("outfit: blue dress", sheet)
                self.assertNotIn("use the clothing the request describes", sheet)

    def test_preposed_clothing_belongs_to_the_following_subject_or_group(self):
        rows = [{"name": "Lyra", "outfits": {"default": "yellow coat"}},
                {"name": "Bea", "outfits": {"default": "black dress"}}]
        sheet = characters.sheet_for("Lyra waves. In a red jacket, Bea answers.", rows)
        self.assertIn("Lyra: outfit: yellow coat", sheet)
        self.assertIn("Bea: use the clothing the request describes", sheet)
        self.assertNotIn("black dress", sheet)
        sheet = characters.sheet_for("In identical jackets, Lyra and Bea wait.", rows)
        self.assertIn("Lyra: use the clothing the request describes", sheet)
        self.assertIn("Bea: use the clothing the request describes", sheet)
        self.assertNotIn("black dress", sheet)

    def test_non_clothing_and_ambiguous_phrases_keep_pictured_outfit(self):
        row = {"name": "Lyra", "reference": {"look": {"clothing": ["blue dress"]}}}
        for scene in ("Lyra wears her hair in a braid", "Lyra wears a smile",
                      "Lyra is in a coat shop", "Lyra with a coat over her arm waits",
                      "With a red coat in her hands, Lyra waits"):
            with self.subTest(scene=scene):
                line = characters.sheet_for(scene, [row]).splitlines()[-1]
                self.assertEqual(line, "- Lyra: outfit: blue dress")

    def test_only_a_worn_named_outfit_supplies_its_pieces(self):
        row = {"name": "Lyra", "reference": {"look": {"clothing": ["blue dress"]}},
               "outfits": {"ferry uniform": "white shirt"}}
        for scene, expected in (("Lyra wears no ferry uniform", "outfit: blue dress"),
                                ("Lyra wears a red coat and carries her ferry uniform",
                                 "use the clothing the request describes"),
                                ("Lyra wears her ferry uniform and carries a red coat", "outfit: white shirt")):
            with self.subTest(scene=scene):
                self.assertEqual(characters.sheet_for(scene, [row]).splitlines()[-1], "- Lyra: " + expected)

    def test_explicit_exclusion_removes_only_the_matching_reference_or_default(self):
        for row in ({"name": "Lyra", "reference": {"look": {"clothing": ["ferry uniform", "boots"]}}},
                    {"name": "Lyra", "outfits": {"default": "ferry uniform, boots"}}):
            for scene in ("Lyra wears no ferry uniform", "Lyra without her ferry uniform"):
                with self.subTest(scene=scene, row=row):
                    self.assertEqual(characters.sheet_for(scene, [row]).splitlines()[-1], "- Lyra: outfit: boots")

    def test_identity_or_style_only_card_look_gets_exact_missing_look_instruction(self):
        instruction = "Appearance and outfit are unspecified. Use the supplied name or tag and omit unsupported details."
        for look, reference in (("from Glass Harbor", {"canon_suggestion": [CANON]}), ("thin lines", {"canon": CANON})):
            with self.subTest(look=look):
                row = {"name": "Lyra", "look": look, "reference": reference}
                self.assertIn(instruction, characters.sheet_for("Lyra waits", [row]).splitlines()[-1])

    def test_card_look_preserves_authored_appearance_starting_with_from(self):
        look = "from head to toe she is covered in golden scales"
        row = {"name": "Lyra", "look": look, "reference": {"canon_suggestion": [CANON]}}
        self.assertIn(f"look: {look}", characters.sheet_for("Lyra waits", [row]).splitlines()[-1])

    def test_outfit_keeps_its_label_when_other_fields_mention_it(self):
        row = {"name": "Lyra", "look": "green eyes, white shirt, black dress", "tags": "earrings",
               "reference": {"look": {"clothing": ["white shirt"]}}}
        line = characters.sheet_for("Lyra waits", [row]).splitlines()[-1]
        self.assertEqual(line, "- Lyra: tags: earrings; look: green eyes, black dress; outfit: white shirt")
        row["tags"] = "white shirt, earrings"
        line = characters.sheet_for("Lyra waits", [row]).splitlines()[-1]
        self.assertIn("outfit: white shirt", line)
        self.assertIn("earrings", line)

    def test_legacy_clothing_override_keeps_appearance_in_the_same_phrase(self):
        for description, look in (("silver hair and green eyes with a white dress", "silver hair and green eyes"),
                                  ("white dress and green eyes", "green eyes"),
                                  ("silver hair in a white dress", "silver hair")):
            with self.subTest(description=description):
                row = {"name": "Lyra", "reference": {"description": description}}
                sheet = characters.sheet_for("Lyra wears a red coat", [row])
                self.assertIn(f"reference look: {look}", sheet)
                self.assertIn("use the clothing the request describes", sheet)
                self.assertNotIn("white dress", sheet)

    def test_curated_tags_follow_the_requested_look_and_outfit(self):
        row = {"name": "Lyra", "tags": "lyra, blue dress, green eyes"}
        sheet = characters.sheet_for("Lyra wears a red coat and has blue eyes", [row])
        self.assertIn("Every tag and look tag that agrees with the request", sheet)
        self.assertIn("tags: lyra, blue dress, green eyes", sheet)
        self.assertIn("use the clothing the request describes", sheet)
        self.assertIn("For clothing, follow the request first, then the outfit line.", sheet)

    def test_explicit_clothing_wins_over_a_named_outfit_the_user_rejects(self):
        row = {"name": "Lyra", "outfits": {"default": "gray coat", "ferry uniform": "white shirt"}}
        sheet = characters.sheet_for("Lyra wears a red coat instead of her ferry uniform.", [row])
        self.assertIn("use the clothing the request describes", sheet)
        self.assertNotIn("white shirt", sheet)

    def test_identity_tags_and_style_do_not_supply_appearance(self):
        row = {"name": "Lyra", "tags": "lyra, glass harbor", "reference": {
            "canon": CANON, "style": {"palette": "muted"}, "style_tags": ["thin lines"]}}
        sheet = characters.sheet_for("Lyra by the pier", [row])
        self.assertIn("Appearance and outfit are unspecified.", sheet)
        self.assertIn("palette: muted", sheet)

    def test_lookup_qualifier_and_curated_style_tags_are_not_appearance(self):
        self.vocab.return_value = {"pixai": {"lyra_(glass_harbor)"}}
        row = {"name": "Lyra", "tags": "lyra, glass harbor, thin lines"}
        sheet, fields = characters.writer_input_for("Lyra by the pier", [row])
        self.assertIn("Appearance and outfit are unspecified.", sheet)
        self.assertIn("tags: lyra, glass harbor, thin lines", sheet)
        self.assertNotIn("series tag:", sheet)
        self.assertEqual(fields, {"canon_tag": "lyra_(glass_harbor)"})
        sheet = characters.sheet_for("Lyra by the pier", [{"name": "Lyra", "look": "from Glass Harbor"}])
        self.assertIn("Appearance and outfit are unspecified.", sheet)
        self.assertNotIn("reference look:", sheet)
        self.assertNotIn("look: from Glass Harbor", sheet)

    def test_cleared_structured_look_does_not_restore_the_imported_description(self):
        imported = {"description": "silver hair, red coat", "look": {
            "appearance": ["silver hair"], "clothing": ["red coat"]}}
        row = {"name": "Lyra", "reference": {**imported, "look": {}, "imported": imported}}
        sheet = characters.sheet_for("Lyra by the pier", [row])
        self.assertIn("Appearance and outfit are unspecified.", sheet)
        self.assertNotIn("silver hair", sheet)
        self.assertNotIn("red coat", sheet)


def _png():
    out = io.BytesIO()
    Image.new("RGB", (4, 4), "red").save(out, "PNG")
    return base64.b64encode(out.getvalue()).decode()


PNG = _png()


class ManualWiring(unittest.TestCase):
    def setUp(self):
        self.user = Path(tempfile.mkdtemp(dir=base.TEMP))
        (self.user/"scene_memory").mkdir()
        characters.save_character(self.user, CARD)
        self.refs = self.user/"scene_memory"/"character_refs"

    def rows(self):
        return json.loads((self.user/"scene_memory"/"characters.json").read_text(encoding="utf-8"))

    def test_load_characters_syncs_manual_file(self):
        self.refs.mkdir()
        (self.refs/"LYRA.png").write_bytes(base64.b64decode(PNG))
        done = threading.Event()

        def describe(path):
            done.set()
            return {"description": "manual look", "art_style": "ink", "model": "m"}
        with mock.patch.object(reference_jobs, "describe_character", describe):
            self.assertEqual([r["name"] for r in characters.load_characters(self.user)], ["Lyra"])
            self.assertTrue(done.wait(10))
            deadline = time.time() + 10
            while time.time() < deadline and self.rows()[0].get("reference", {}).get("description") != "manual look":
                time.sleep(0.05)
        ref = self.rows()[0]["reference"]
        self.assertEqual((ref["source"], ref["description"], ref["art_style"]), ("manual", "manual look", "ink"))
        self.assertEqual(len(ref["sha256"]), 64)
        self.assertIn("Lyra", json.loads((self.refs/".seen.json").read_text(encoding="utf-8")))
        with mock.patch.object(reference_jobs, "describe_character", side_effect=AssertionError("described again")):
            characters.load_characters(self.user)  # unchanged file: nothing queued

    def test_missing_refs_folder_is_noop(self):
        self.assertEqual(len(characters.load_characters(self.user)), 1)
        self.assertFalse(self.refs.exists())

    def test_corrupt_seen_file_and_sync_failure_do_not_raise(self):
        self.refs.mkdir()
        (self.refs/".seen.json").write_text("{broken", encoding="utf-8")
        (self.refs/"lyra.png").write_bytes(b"not an image")
        self.assertEqual(len(characters.load_characters(self.user)), 1)


class ReferenceRoute(ImportRoute):
    def handler(self, user):
        found = {}

        class Routes:
            def __getattr__(self, method):
                return lambda path: lambda handler: found.setdefault((method, path), handler)

        with mock.patch.object(chat_render.folder_paths, "get_user_directory", lambda: str(user)):
            chat_render.register_chat_routes(mock.Mock(routes=Routes()), None)
        return found[("post", "/scene-memory/characters/reference")]

    def ask(self, body):
        user = Path(tempfile.mkdtemp(dir=base.TEMP))
        handler = self.handler(user)
        with mock.patch.object(chat_render.folder_paths, "get_user_directory", lambda: str(user)):
            return user, asyncio.run(handler(mock.Mock(json=mock.AsyncMock(return_value=body))))

    def test_reference_route_queues_and_returns(self):
        done, seen = threading.Event(), {}

        def collect(user, payload, **_):
            seen["payload"] = payload
            done.set()
            return []

        body = {"source": "janitor", "source_url": "u", "character": "Lyra", "card_text": "t",
                "images": [{"b64": PNG, "mime": "image/png", "nearby_text": "n", "url": "x"}]}
        with mock.patch.object(reference_jobs, "collect", collect):
            user, reply = self.ask(body)
            self.assertTrue(done.wait(10))
        self.assertEqual((reply.status, json.loads(reply.text)), (200, {"queued": 1}))
        image = seen["payload"]["images"][0]
        self.assertTrue(Path(image["path"]).is_file())
        self.assertEqual((image["nearby_text"], len(image["sha256"])), ("n", 64))

    def test_reference_route_rejects_non_image(self):
        base_body = {"source": "janitor", "source_url": "u", "character": None, "card_text": "",
                     "images": [{"b64": PNG, "mime": "image/png", "nearby_text": "", "url": ""}]}
        with mock.patch.object(reference_jobs, "collect") as collect:
            for bad in ({"b64": PNG, "mime": "text/html"}, {"b64": "!!!", "mime": "image/png"},
                        {"b64": base64.b64encode(b"not an image").decode(), "mime": "image/png"}):
                self.assertEqual(self.ask({**base_body, "images": [bad]})[1].status, 400)
            self.assertEqual(self.ask({**base_body, "images": [base_body["images"][0]] * 9})[1].status, 400)
            self.assertEqual(self.ask({**base_body, "source": "manual"})[1].status, 400)
            collect.assert_not_called()


if __name__ == "__main__":
    unittest.main()

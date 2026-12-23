"""The writer input survives lookup errors and damaged draft settings.

    python_embeded\\python.exe -B ComfyUI\\custom_nodes\\comfyui_scene_memory\\tests\\test_writer_input_errors.py
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base  # noqa: F401  (sets up the smcards package)

from smcards import character_lookup, characters, recipe_routes, tagger


class WriterInputFixes(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(tagger, "character_tags", return_value={}))

    def test_lookup_error_is_logged_and_sheet_still_built(self):
        rows = [{"name": "Lyra", "tags": "t", "look": "l"}]
        with mock.patch.object(character_lookup, "lookup", side_effect=OSError("vocabulary missing")), \
                self.assertLogs(characters.log, "WARNING"):
            sheet, fields = characters.writer_input_for("Lyra at the beach", rows)
        self.assertIn("Lyra", sheet)
        self.assertEqual(fields, {})

    def test_reference_with_no_fields_does_not_hide_lookup_canon(self):
        rows = [{"name": "Lyra", "tags": "t", "look": "l", "reference": {"look": {"appearance": ["red eyes"]}}},
                {"name": "Ida", "tags": "t", "look": "l"}]
        found = lambda names, text, folder: {"tag": "ida_tag", "status": "canon"} if "Ida" in names else None
        with mock.patch.object(character_lookup, "lookup", side_effect=found):
            _, fields = characters.writer_input_for("Lyra and Ida at the beach", rows)
        self.assertEqual(fields, {"canon_tag": "ida_tag"})


class DraftReferenceFixes(unittest.TestCase):
    def test_corrupt_draft_settings_give_ordinary_recipe(self):
        draft = {"prompt": "scene", "settings": "{not json"}
        with mock.patch.object(recipe_routes, "Feedback") as feedback, \
                mock.patch.object(recipe_routes.folder_paths, "get_user_directory", return_value="."), \
                self.assertLogs(recipe_routes.log, "WARNING"):
            feedback.return_value.draft.return_value = draft
            self.assertEqual(recipe_routes._draft_character_reference("a" * 32, "scene"), {})


if __name__ == "__main__":
    unittest.main()

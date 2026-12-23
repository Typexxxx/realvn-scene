"""Card-name lookup against temporary tagger vocabularies."""
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock


package = types.ModuleType("sm_lookup_tests")
package.__path__ = [str(Path(__file__).resolve().parents[1])]
sys.modules[package.__name__] = package

from sm_lookup_tests import character_lookup, tagger


class CharacterLookupTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def write_labels(self, path, data):
        file = self.folder / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(data), encoding="utf-8")

    def put_pixai(self, *characters):
        self.write_labels("pixai/config.json", {
            "tags": ["holding_book", *characters, "artist_a"],
            "tags_split": [["general", 1], ["character", len(characters)], ["style", 1]],
            "category_best_threshold": {"general": 0.17, "character": 0.27, "style": 0.15},
        })

    def put_cl(self, character):
        self.write_labels("cl_tagger_v2/model_vocabulary.json", {
            "idx_to_tag": {"0": character, "1": "meta_a"},
            "tag_to_category": {character: "Character", "meta_a": "Meta"},
        })

    def test_full_name_unique_is_canon(self):
        self.put_pixai("hoshimura_ida")
        self.put_cl("hoshimura_ida")
        self.assertEqual(character_lookup.lookup(["Ida Hoshimura"], "", self.folder), {
            "tag": "hoshimura_ida", "status": "canon", "models": ["pixai", "cl"],
        })

    def test_spelling_variants_across_backends_are_one_character(self):
        self.put_pixai("hoshimura_ida")
        self.put_cl("hoshimura ida")
        self.assertEqual(character_lookup.lookup(["Ida Hoshimura"], "", self.folder), {
            "tag": "hoshimura_ida", "status": "canon", "models": ["pixai", "cl"],
        })

    def test_qualified_spelling_variants_are_one_character(self):
        self.put_pixai("dahlia_(skyguard)")
        self.put_cl("dahlia (skyguard)")
        self.assertEqual(character_lookup.lookup(["Dahlia"], "From Skyguard.", self.folder), {
            "tag": "dahlia_(skyguard)", "status": "canon", "models": ["pixai", "cl"],
        })

    def test_single_word_name_without_series_is_suggestion(self):
        self.put_pixai("dahlia_(skyguard)")
        self.assertEqual(
            character_lookup.lookup(["Dahlia", "Unknown Alias"], "A field medic.", self.folder),
            {"tag": "dahlia_(skyguard)", "status": "suggestion", "models": ["pixai"]},
        )

    def test_qualifier_in_card_text_makes_canon(self):
        self.put_pixai("dahlia_(skyguard)")
        self.assertEqual(character_lookup.lookup(["Dahlia"], "A medic in Skyguard.", self.folder), {
            "tag": "dahlia_(skyguard)", "status": "canon", "models": ["pixai"],
        })
        self.put_cl("sable_[silver_city]")
        self.assertEqual(character_lookup.lookup(["Sable"], "From Silver City.", self.folder), {
            "tag": "sable_[silver_city]", "status": "canon", "models": ["cl"],
        })

    def test_ambiguous_name_resolved_by_series(self):
        self.put_pixai("dahlia_(skyguard)", "dahlia_(silver_city)")
        self.put_cl("dahlia_(silver_city)")
        self.assertEqual(character_lookup.lookup(["Dahlia"], "From SILVER CITY.", self.folder), {
            "tag": "dahlia_(silver_city)", "status": "suggestion", "models": ["pixai", "cl"],
        })

    def test_ambiguous_name_no_series_returns_none(self):
        self.put_pixai("dahlia_(skyguard)", "dahlia_(silver_city)")
        for text in ("A field medic.", "An overwatcher.", "Skyguard meets Silver City."):
            with self.subTest(text=text):
                self.assertIsNone(character_lookup.lookup(["Dahlia"], text, self.folder))

    def test_no_backends_returns_none(self):
        self.assertIsNone(character_lookup.lookup(["Dahlia"], "Skyguard", self.folder))

    def test_character_tags_reads_labels_without_weights(self):
        self.put_pixai("hoshimura_ida")
        self.put_cl("dahlia_(skyguard)")
        self.put_cl("sable_[silver_city]")
        expected = {
            "pixai": {"hoshimura_ida"},
            "cl": {"dahlia_(skyguard)"},
            "cl": {"sable_[silver_city]"},
        }
        with mock.patch.object(tagger, "_load_runtime", side_effect=AssertionError("runtime loaded")):
            self.assertEqual(tagger.character_tags(self.folder), expected)
            self.put_pixai("replacement")
            self.assertEqual(tagger.character_tags(self.folder), expected)


if __name__ == "__main__":
    unittest.main()

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lora_aliases import AmbiguousAlias, UnknownAlias, make_alias, resolve


class LoraAliasTests(unittest.TestCase):
    def test_filename_and_inventory_id_round_trip(self):
        card = {"name": r"styles\Chibi_SD.safetensors", "id": 17}
        alias = make_alias(card, set())
        self.assertEqual(alias, "chibi-sd-17")
        self.assertEqual(resolve(alias.upper(), {17: alias}), 17)

    def test_similar_names_skip_taken_suffixes(self):
        first = make_alias({"name": "Ink wash.safetensors"}, set())
        taken = {first.upper(), first + "-2"}
        self.assertEqual(make_alias({"name": "Ink_Wash.safetensors"}, taken), "ink-wash-3")

    def test_alias_stable_when_unrelated_aliases_are_added(self):
        card = {"name": "Soft_Glow.safetensors"}
        self.assertEqual(make_alias(card, set()), make_alias(card, {"ink-wash"}))

    def test_long_filename_stays_short(self):
        alias = make_alias({"name": "Fine_detail_" * 12 + "v1.safetensors"}, set())
        self.assertLess(len(alias), 32)
        self.assertRegex(alias, r"^fine-detail(?:-[a-z0-9]+)*$")

    def test_unknown_and_partial_aliases(self):
        for registry in ({}, {17: "chibi-sd-17"}):
            with self.subTest(registry=registry), self.assertRaises(UnknownAlias):
                resolve("chibi", registry)

    def test_two_matching_ids_are_ambiguous(self):
        with self.assertRaises(AmbiguousAlias):
            resolve("ink", {4: "INK", 9: "ink"})


if __name__ == "__main__":
    unittest.main()

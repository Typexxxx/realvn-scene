import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from manual_refs import find_manual, sync_manual


class ManualReferenceTests(unittest.TestCase):
    def setUp(self):
        self.refs_dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.characters = {"Ida Linden": {"aliases": ["ida"]}}
        self.references = {}
        self.stored = []
        self.updates = []
        self.seen = {}

    def store_asset(self, path):
        self.stored.append(path)
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def set_reference(self, name, ref):
        self.updates.append(name)
        self.references[name] = ref
        return "saved"

    def sync(self):
        return sync_manual(
            self.refs_dir, self.characters, self.store_asset, self.set_reference, self.seen
        )

    def test_manual_alias_case_insensitive_and_wins(self):
        path = self.refs_dir / "IDA.PNG"
        path.write_bytes(b"manual portrait")
        self.references["Ida Linden"] = {"source": "janitor", "sha256": "a" * 64}
        digest = hashlib.sha256(b"manual portrait").hexdigest()

        self.assertEqual(find_manual(self.refs_dir, ["Ida Linden", "ida"]), path)
        self.assertEqual(self.sync(), ["Ida Linden"])
        self.assertEqual(self.stored, [path])
        self.assertEqual(self.seen, {"Ida Linden": digest})
        self.assertEqual(self.references["Ida Linden"], {
            "sha256": digest,
            "source": "manual",
            "source_url": "",
            "description": "",
            "art_style": "",
            "model": "",
        })

    def test_unchanged_file_not_reimported(self):
        path = self.refs_dir / "ida.png"
        path.write_bytes(b"portrait")

        self.assertEqual(self.sync(), ["Ida Linden"])
        self.assertEqual(self.sync(), [])
        self.assertEqual(self.stored, [path])
        self.assertEqual(self.updates, ["Ida Linden"])

    def test_changed_file_is_reimported(self):
        path = self.refs_dir / "ida.png"
        path.write_bytes(b"first portrait")
        self.assertEqual(self.sync(), ["Ida Linden"])

        path.write_bytes(b"second portrait")

        self.assertEqual(self.sync(), ["Ida Linden"])
        digest = hashlib.sha256(b"second portrait").hexdigest()
        self.assertEqual(self.seen["Ida Linden"], digest)
        self.assertEqual(self.references["Ida Linden"]["sha256"], digest)

    def test_only_saved_results_are_recorded(self):
        (self.refs_dir / "ida.png").write_bytes(b"portrait")
        self.set_reference = lambda name, ref: "kept_edited"
        self.assertEqual(self.sync(), [])
        self.assertEqual(self.seen, {})

    def test_newest_file_wins_then_name(self):
        old, new = self.refs_dir / "ida.png", self.refs_dir / "Ida Linden.jpg"
        old.write_bytes(b"old")
        new.write_bytes(b"new")
        os.utime(old, (1000, 1000))
        os.utime(new, (2000, 2000))
        self.assertEqual(find_manual(self.refs_dir, ["Ida Linden", "ida"]), new)
        os.utime(old, (2000, 2000))
        self.assertEqual(find_manual(self.refs_dir, ["Ida Linden", "ida"]), new)  # tie: name.casefold(), "ida linden.jpg" < "ida.png"

    def test_bad_entries_are_skipped(self):
        (self.refs_dir / "ida.png").write_bytes(b"portrait")
        self.characters = {"Bad": None, "Worse": {"aliases": "ida"}, "Ida Linden": {"aliases": ["ida"]}}
        self.assertEqual(self.sync(), ["Ida Linden"])

    def test_missing_folder_is_fine(self):
        self.refs_dir /= "missing"

        self.assertIsNone(find_manual(self.refs_dir, ["ida"]))
        self.assertEqual(self.sync(), [])
        self.assertEqual(self.stored, [])
        self.assertEqual(self.updates, [])

    def test_other_extensions_ignored(self):
        (self.refs_dir / "ida.txt").write_bytes(b"text")
        (self.refs_dir / "ida.gif").write_bytes(b"gif")

        self.assertIsNone(find_manual(self.refs_dir, ["ida"]))
        self.assertEqual(self.sync(), [])
        self.assertEqual(self.stored, [])

    def test_matches_character_name_with_each_supported_extension(self):
        self.characters = {"Ida Linden": {}}
        root = self.refs_dir
        for extension in ("png", "webp", "jpg", "jpeg"):
            with self.subTest(extension=extension):
                self.refs_dir = root / extension
                self.refs_dir.mkdir()
                path = self.refs_dir / f"IDA LINDEN.{extension}"
                path.write_bytes(extension.encode())

                self.assertEqual(find_manual(self.refs_dir, ["Ida Linden"]), path)
                self.assertEqual(self.sync(), ["Ida Linden"])


if __name__ == "__main__":
    unittest.main()

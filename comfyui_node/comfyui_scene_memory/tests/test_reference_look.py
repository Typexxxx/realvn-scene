"""Reference look: tags + style vector + describer text, cached by image hash. Fakes only, no GPU, no ComfyUI.

    python_embeded\\python.exe -B ComfyUI\\custom_nodes\\comfyui_scene_memory\\tests\\test_reference_look.py
"""
import hashlib
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import style_pkg  # noqa: F401  (registers the "smstyle" package)

from smstyle import reference_look

TAGS = [
    {"tag": "long_hair", "category": "general", "score": 0.9},
    {"tag": "ida_hoshimura", "category": "character", "score": 0.95},
    {"tag": "seishun_buta_yarou", "category": "copyright", "score": 0.8},
    {"tag": "some_artist", "category": "artist", "score": 0.7},
    {"tag": "explicit", "category": "rating", "score": 0.99},
    {"tag": "highres", "category": "meta", "score": 0.99},
    {"tag": "blue_eyes", "category": "general", "score": 0.95},
    {"tag": "long_hair", "category": "general", "score": 0.5},
]


class Counting:
    """A fake tagger/embedder/describer that counts its calls."""

    def __init__(self, result):
        self.result, self.calls = result, 0

    def __call__(self, path):
        self.calls += 1
        return self.result


class LookTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.user = self.folder / "user"
        self.image = self.folder / "ref.png"
        Image.new("RGB", (4, 4), (200, 100, 50)).save(self.image)
        self.tagger = Counting(TAGS)
        self.embedder = Counting([0.5, 0.25, 0.0])
        self.describer = Counting("a girl with long hair")

    def run_analyze(self, image=None, **kw):
        kw.setdefault("tagger", self.tagger)
        return reference_look.analyze(image or self.image, self.user, **kw)

    def test_groups_tags_by_category_best_first_without_duplicates(self):
        look = self.run_analyze()
        self.assertEqual(look["tags"], {
            "character": ["ida hoshimura"], "copyright": ["seishun buta yarou"], "artist": ["some artist"],
            "general": ["blue eyes", "long hair"], "rating": ["explicit"],
        })

    def test_sha256_is_of_the_file_bytes(self):
        self.assertEqual(self.run_analyze()["sha256"], hashlib.sha256(self.image.read_bytes()).hexdigest())

    def test_no_embedder_or_describer_gives_none(self):
        look = self.run_analyze()
        self.assertIsNone(look["style_vec"])
        self.assertIsNone(look["describer"])

    def test_embedder_and_describer_results_are_stored(self):
        look = self.run_analyze(embedder=self.embedder, describer=self.describer)
        self.assertEqual(look["style_vec"], [0.5, 0.25, 0.0])
        self.assertEqual(look["describer"], "a girl with long hair")

    def test_second_call_reads_the_cache_and_runs_nothing(self):
        first = self.run_analyze(embedder=self.embedder, describer=self.describer)
        second = self.run_analyze(embedder=self.embedder, describer=self.describer)
        self.assertEqual(first, second)
        self.assertEqual((self.tagger.calls, self.embedder.calls, self.describer.calls), (1, 1, 1))
        cache = self.user / "scene_memory" / "looks" / f"{first['sha256']}.json"
        self.assertEqual(json.loads(cache.read_text(encoding="utf-8")), first)

    def test_same_picture_under_another_name_hits_the_same_cache(self):
        copy = self.folder / "copy.png"
        copy.write_bytes(self.image.read_bytes())
        self.run_analyze()
        self.run_analyze(copy)
        self.assertEqual(self.tagger.calls, 1)

    def test_a_later_embedder_fills_only_the_missing_vector(self):
        self.run_analyze()
        look = self.run_analyze(embedder=self.embedder)
        self.assertEqual(look["style_vec"], [0.5, 0.25, 0.0])
        self.assertEqual((self.tagger.calls, self.embedder.calls), (1, 1))

    def test_corrupt_cache_is_recomputed_with_a_warning(self):
        look = self.run_analyze()
        cache = self.user / "scene_memory" / "looks" / f"{look['sha256']}.json"
        cache.write_text("{broken", encoding="utf-8")
        with self.assertLogs(reference_look.log, "WARNING"):
            again = self.run_analyze()
        self.assertEqual(again, look)
        self.assertEqual(self.tagger.calls, 2)

    def test_unusable_embedder_output_raises_and_caches_nothing(self):
        for bad in ([], [float("nan"), 1.0], "text"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.run_analyze(embedder=Counting(bad))
        self.assertFalse((self.user / "scene_memory" / "looks").exists())

    def test_default_tagger_is_pixai_through_the_existing_tagger_module(self):
        runs = [{"model_id": "pixai", "tags": TAGS}]
        with mock.patch("smstyle.tagger.run_taggers", return_value=runs) as run:
            look = reference_look.analyze(self.image, self.user)
        self.assertEqual(run.call_args.args[1], ["pixai"])
        self.assertTrue(run.call_args.kwargs["keep_loaded"])  # one onnx session per process, not one per picture
        self.assertEqual(look["tags"]["character"], ["ida hoshimura"])

    def test_missing_tagger_output_raises_instead_of_caching_an_empty_look(self):
        with mock.patch("smstyle.tagger.run_taggers", return_value=[]):
            with self.assertRaises(RuntimeError):
                reference_look.analyze(self.image, self.user)
        self.assertFalse((self.user / "scene_memory" / "looks").exists())

    def test_user_directory_defaults_to_comfyui_user_directory(self):
        stub = types.SimpleNamespace(get_user_directory=lambda: str(self.user))
        with mock.patch.dict(sys.modules, folder_paths=stub):
            look = reference_look.analyze(self.image, tagger=self.tagger)
        self.assertTrue((self.user / "scene_memory" / "looks" / f"{look['sha256']}.json").is_file())

    def test_cosine(self):
        self.assertAlmostEqual(reference_look.cosine([1, 0], [1, 0]), 1.0)
        self.assertAlmostEqual(reference_look.cosine([1, 0], [0, 1]), 0.0)
        self.assertAlmostEqual(reference_look.cosine([1, 1], [-1, -1]), -1.0)
        self.assertIsNone(reference_look.cosine(None, [1, 0]))
        self.assertIsNone(reference_look.cosine([0, 0], [1, 0]))
        self.assertIsNone(reference_look.cosine([1, 0], [1, 0, 0]))


if __name__ == "__main__":
    unittest.main()

"""Auto score: style likeness + identity overlap of a render against its reference look, stars on top, JSONL history.
Fakes only, no GPU, no ComfyUI.

    python_embeded\\python.exe -B ComfyUI\\custom_nodes\\comfyui_scene_memory\\tests\\test_auto_score.py
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import style_pkg  # noqa: F401  (registers the "smstyle" package)

from smstyle import auto_score


def look(vec=None, character=(), general=()):
    return {"sha256": "x", "style_vec": vec, "describer": None,
            "tags": {"character": list(character), "copyright": [], "artist": [], "general": list(general), "rating": []}}


REF = look([1.0, 0.0], ["ida"], ["long hair", "blue eyes", "large breasts", "smile", "kimono"])


class ScoreTests(unittest.TestCase):
    def test_style_is_the_cosine_of_the_vectors(self):
        self.assertAlmostEqual(auto_score.score(look([1, 0]), look([2, 0]))["style"], 1.0)
        self.assertAlmostEqual(auto_score.score(look([1, 0]), look([1, 1]))["style"], 0.7071, places=3)

    def test_opposite_or_unrelated_vectors_score_zero_not_negative(self):
        self.assertEqual(auto_score.score(look([1, 0]), look([0, 1]))["style"], 0.0)
        self.assertEqual(auto_score.score(look([1, 0]), look([-1, 0]))["style"], 0.0)

    def test_style_is_none_when_a_vector_is_missing(self):
        self.assertIsNone(auto_score.score(look(None), look([1, 0]))["style"])
        self.assertIsNone(auto_score.score(look([1, 0]), look(None))["style"])

    def test_identity_is_the_share_of_character_hair_eye_body_tags_found_again(self):
        render = look(None, ["ida"], ["long hair", "blue eyes", "smile"])
        self.assertAlmostEqual(auto_score.score(REF, render)["identity"], 0.75)  # ida, long hair, blue eyes of 4

    def test_other_tags_do_not_count_for_identity(self):
        render = look(None, ["ida"], ["long hair", "blue eyes", "large breasts", "bikini"])
        self.assertEqual(auto_score.score(REF, render)["identity"], 1.0)

    def test_identity_is_none_when_the_reference_has_no_identity_tags(self):
        self.assertIsNone(auto_score.score(look(None, [], ["smile", "kimono"]), look(None, ["ida"]))["identity"])

    def test_total_is_the_mean_of_what_is_known(self):
        render = look([1, 0], ["ida"], ["long hair", "blue eyes"])
        result = auto_score.score(REF, render)
        self.assertAlmostEqual(result["total"], (1.0 + 0.75) / 2)
        self.assertAlmostEqual(auto_score.score(REF, look(None, ["ida"]))["total"], 0.25)  # identity only
        self.assertIsNone(auto_score.score(look(None), look(None))["total"])

    def test_stars_dominate_the_total(self):
        great_image, poor_image = look([1, 0], ["ida"], ["long hair", "blue eyes", "large breasts"]), look([0, 1])
        high_stars_poor_image = auto_score.score(REF, poor_image, stars=5)["total"]
        low_stars_great_image = auto_score.score(REF, great_image, stars=1)["total"]
        self.assertGreater(high_stars_poor_image, low_stars_great_image)
        self.assertAlmostEqual(high_stars_poor_image, 0.7)
        self.assertAlmostEqual(low_stars_great_image, 0.3)

    def test_stars_alone_give_the_total_when_nothing_else_is_known(self):
        self.assertAlmostEqual(auto_score.score(look(None), look(None), stars=3)["total"], 0.5)

    def test_stars_do_not_change_style_and_identity(self):
        render = look([1, 0], ["ida"])
        without, with_stars = auto_score.score(REF, render), auto_score.score(REF, render, stars=4)
        self.assertEqual((without["style"], without["identity"]), (with_stars["style"], with_stars["identity"]))

    def test_stars_outside_1_to_5_are_rejected(self):
        for bad in (0, 6, True, "5", float("nan")):
            with self.subTest(stars=bad), self.assertRaises(ValueError):
                auto_score.score(REF, REF, stars=bad)


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.store = Path(self.enterContext(tempfile.TemporaryDirectory())) / "sub" / "scores.jsonl"

    def row(self, **kw):
        return {"ref_sha": "abc", "render_path": "out/1.png", "model": "m.safetensors",
                "loras": [{"name": "a.safetensors", "strength": 0.6}], "prompt": "1girl",
                "scores": {"style": 0.5, "identity": 0.5, "total": 0.5}, "stars": None, **kw}

    def test_record_appends_one_json_line_per_row_and_creates_the_folder(self):
        auto_score.record(self.store, self.row())
        auto_score.record(self.store, self.row(stars=4, render_path="out/2.png"))
        lines = self.store.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 2)
        first, second = json.loads(lines[0]), json.loads(lines[1])
        self.assertEqual(set(first), {"ts", "ref_sha", "render_path", "model", "loras", "prompt", "scores", "stars"})
        self.assertEqual((second["stars"], second["render_path"]), (4, "out/2.png"))
        self.assertTrue(first["ts"])

    def test_a_given_ts_is_kept_and_missing_fields_become_none(self):
        auto_score.record(self.store, {"ts": "2026-12-14T10:00:00", "ref_sha": "abc"})
        (saved,) = auto_score.load(self.store)
        self.assertEqual((saved["ts"], saved["ref_sha"], saved["model"], saved["scores"]), ("2026-12-14T10:00:00", "abc", None, None))

    def test_unknown_field_is_an_error_and_writes_nothing(self):
        with self.assertRaises(ValueError):
            auto_score.record(self.store, self.row(promt="typo"))
        self.assertFalse(self.store.exists())

    def test_load_returns_the_rows_and_skips_damaged_lines_with_a_warning(self):
        auto_score.record(self.store, self.row())
        with self.store.open("a", encoding="utf-8") as file:
            file.write("{broken\n")
        auto_score.record(self.store, self.row(render_path="out/3.png"))
        with self.assertLogs(auto_score.log, "WARNING"):
            rows = auto_score.load(self.store)
        self.assertEqual([r["render_path"] for r in rows], ["out/1.png", "out/3.png"])

    def test_load_of_a_missing_store_is_empty(self):
        self.assertEqual(auto_score.load(self.store), [])

    def test_rate_adds_the_stars_to_a_render_with_a_new_row_and_a_new_total(self):
        auto_score.record(self.store, self.row(scores={"style": 0.5, "identity": 0.5, "total": 0.5}))
        new = auto_score.rate(self.store, "out/1.png", 5)
        self.assertEqual((new["stars"], new["render_path"], new["scores"]["style"]), (5, "out/1.png", 0.5))
        self.assertAlmostEqual(new["scores"]["total"], 0.7 + 0.3 * 0.5)
        self.assertEqual(len(auto_score.load(self.store)), 2)

    def test_rate_of_an_unknown_render_returns_none_and_writes_nothing(self):
        auto_score.record(self.store, self.row())
        self.assertIsNone(auto_score.rate(self.store, "out/other.png", 4))
        self.assertEqual(len(auto_score.load(self.store)), 1)

    def test_rate_rejects_bad_stars(self):
        auto_score.record(self.store, self.row())
        with self.assertRaises(ValueError):
            auto_score.rate(self.store, "out/1.png", 9)

    def test_current_keeps_the_latest_row_of_each_render(self):
        auto_score.record(self.store, self.row())
        auto_score.record(self.store, self.row(render_path="out/2.png"))
        auto_score.rate(self.store, "out/1.png", 2)
        rows = auto_score.current(auto_score.load(self.store))
        self.assertEqual({r["render_path"]: r["stars"] for r in rows}, {"out/1.png": 2, "out/2.png": None})


if __name__ == "__main__":
    unittest.main()

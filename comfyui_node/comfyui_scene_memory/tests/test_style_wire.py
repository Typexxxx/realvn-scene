"""Style wiring: main character's reference -> look -> pick -> LOOK block, pending score after the render, stars, index build.
Fakes only, no GPU, no ComfyUI, no renders.

    python_embeded\\python.exe -B ComfyUI\\custom_nodes\\comfyui_scene_memory\\tests\\test_style_wire.py
"""
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import style_pkg  # noqa: F401  (registers the "smstyle" package)

from smstyle import auto_score, style_library, style_wire

X, Y = [1.0, 0.0], [0.0, 1.0]
REF_TAGS = {"character": ["odile"], "copyright": [], "artist": [], "rating": [],
            "general": ["long hair", "green eyes", "smile", "pointy ears"]}


def look(name, vec, general=(), character=("odile",), describer=None):
    return {"sha256": name, "style_vec": vec, "describer": describer,
            "tags": {**REF_TAGS, "character": list(character), "general": list(general)}}


class FakeAnalyze:
    """Looks by file stem; unknown pictures are an error, like an unreadable image."""

    def __init__(self, looks):
        self.looks, self.calls = looks, []

    def __call__(self, path):
        self.calls.append(Path(path).stem)
        if Path(path).stem not in self.looks:
            raise OSError(f"cannot identify image file {path}")
        return self.looks[Path(path).stem]


def entry(name, kind="lora", role="style", vec=None, strength=0.6, triggers=()):
    return {"name": name, "kind": kind, "family": "anima", "style_family": "", "role": role, "strength": strength,
            "triggers": list(triggers), "preview": "p.jpeg", "mtime": 1.0}


class Base(unittest.TestCase):
    def setUp(self):
        self.user = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = self.user / "scene_memory"
        self.assets = self.root / "assets"
        self.assets.mkdir(parents=True)
        self.output = self.user / "output"
        self.output.mkdir()
        self.ref_look = look("refsha", X, REF_TAGS["general"], describer=" ".join(f"w{i}" for i in range(100)))
        self.analyze = FakeAnalyze({"refsha": self.ref_look})

    def character(self, name, sha="refsha", aliases=(), image=True):
        if image:
            (self.assets / f"{sha}.png").write_bytes(b"png")
        return {"name": name, "aliases": list(aliases), "reference": {"sha256": sha}}


class MainReferenceTests(Base):
    def test_the_earliest_mentioned_character_with_a_picture_wins(self):
        rows = [self.character("Wren", "wrensha"), self.character("Odile", "odilsha", aliases=["Odille"])]
        found = style_wire.main_reference("Wren waves while Odile reads", rows, self.assets)
        self.assertEqual((found["name"], found["sha256"]), ("Wren", "wrensha"))
        self.assertEqual(found["path"], self.assets / "wrensha.png")
        self.assertEqual(style_wire.main_reference("Odille reads", rows, self.assets)["name"], "Odile")

    def test_a_character_without_a_stored_picture_or_reference_is_skipped(self):
        rows = [self.character("Wren", "wrensha", image=False), {"name": "Stark", "reference": {}},
                {"name": "Himmel"}, self.character("Odile", "odilsha")]
        self.assertEqual(style_wire.main_reference("Wren, Stark, Himmel and Odile", rows, self.assets)["name"], "Odile")

    def test_names_match_whole_words_only_and_nothing_gives_none(self):
        rows = [self.character("Wren")]
        self.assertIsNone(style_wire.main_reference("a fernery in bloom", rows, self.assets))
        self.assertIsNone(style_wire.main_reference("nobody here", rows, self.assets))


class LookBlockTests(Base):
    def test_exact_format(self):
        block = style_wire.look_block(self.ref_look, [{"name": "a", "strength": 0.6, "triggers": ["@aniod", "odile"]},
                                                      {"name": "b", "strength": 0.6, "triggers": ["odile", "newest"]}])
        words = " ".join(f"w{i}" for i in range(60))
        self.assertEqual(block, "<<LOOK>>\ncharacter: odile\nlook: long hair, green eyes, pointy ears\n"
                                f"picture: {words}\ntriggers: @aniod, odile, newest\n<</LOOK>>")

    def test_lines_without_content_are_left_out(self):
        bare = look("x", None, general=["smile"], character=(), describer=None)
        self.assertEqual(style_wire.look_block(bare, []), "")
        only_character = look("x", None, general=[], character=["wren", "odile", "himmel"])
        self.assertEqual(style_wire.look_block(only_character, []), "<<LOOK>>\ncharacter: wren, odile\n<</LOOK>>")


class PlanStyleTests(Base):
    def setUp(self):
        super().setUp()
        self.rows = [self.character("Odile")]
        self.looks = {"style-near": look("n", [1.0, 0.1]), "style-far": look("f", Y)}

    def write_index(self):
        entries = [entry("near.safetensors", triggers=["@near"]), entry("far.safetensors")]
        previews = {"near.safetensors": self.looks["style-near"], "far.safetensors": self.looks["style-far"]}
        for e in entries:
            e["preview"] = e["name"]
        style_library.build(self.root / "style_index.json", entries, lambda path: previews[path])

    def plan(self, idea="Odile reads", **kw):
        return style_wire.plan_style(idea, "anima", self.user, rows=self.rows, analyze=self.analyze, **kw)

    def test_no_reference_character_means_no_style_plan(self):
        self.assertIsNone(self.plan("a girl in a field"))

    def test_an_unreadable_reference_picture_means_no_style_plan_and_a_warning(self):
        self.analyze.looks.clear()
        with self.assertLogs(style_wire.log, "WARNING"):
            self.assertIsNone(self.plan())

    def test_picks_from_the_index_and_builds_the_adapters_and_block(self):
        self.write_index()
        plan = self.plan()
        self.assertEqual(plan["adapters"][0], {"file": "near.safetensors", "strength": 0.6})
        self.assertEqual(plan["ref"]["sha256"], "refsha")
        self.assertIn("<<LOOK>>", plan["block"])
        self.assertIn("triggers: @near", plan["block"])
        self.assertEqual(plan["pick"]["loras"][0]["name"], "near.safetensors")

    def test_without_an_index_the_look_still_goes_to_the_writer_but_nothing_is_picked(self):
        plan = self.plan()
        self.assertEqual((plan["model"], plan["adapters"]), (None, []))
        self.assertIn("character: odile", plan["block"])

    def test_only_installed_loras_become_adapters_and_the_installed_spelling_is_used(self):
        self.write_index()
        plan = self.plan(installed=["sub\\near.safetensors", "near.safetensors"])
        self.assertEqual([a["file"] for a in plan["adapters"]], ["near.safetensors"])
        plan = self.plan(installed=["other.safetensors"])
        self.assertEqual(plan["adapters"], [])
        self.assertTrue(any("not installed" in reason for reason in plan["pick"]["reasons"]))
        self.assertNotIn("@near", plan["block"])

    def test_past_scores_are_read_from_the_store(self):
        self.write_index()
        auto_score.record(self.root / "auto_scores.jsonl", {"model": None, "loras": [{"name": "far.safetensors"}],
                                                           "scores": {"total": 1.0}, "render_path": "a.png"})
        with mock.patch.object(style_wire.style_pick, "pick", wraps=style_wire.style_pick.pick) as pick:
            self.plan()
        self.assertEqual(len(pick.call_args.args[3]), 1)


class AfterRenderTests(Base):
    def setUp(self):
        super().setUp()
        (self.output / "Anima").mkdir()
        (self.output / "Anima" / "r1.png").write_bytes(b"png")
        self.analyze.looks["r1"] = look("r1", X, ["long hair", "green eyes", "pointy ears"])  # a faithful render
        self.entries = [entry("near.safetensors"), entry("far.safetensors")]
        for e in self.entries:
            e["preview"] = e["name"]
        previews = {e["name"]: look(e["name"], X) for e in self.entries}
        style_library.build(self.root / "style_index.json", self.entries, lambda path: previews[path])
        self.pending = {"ref_sha": "refsha", "ref_path": str(self.assets / "refsha.png"), "model": "m.safetensors",
                        "loras": [{"name": "near.safetensors", "strength": 0.6}], "prompt": "1girl"}

    def rows(self):
        return auto_score.load(self.root / "auto_scores.jsonl")

    def score(self, images=("Anima/r1.png",)):
        return style_wire.score_pending(self.user, self.output, "a" * 32, list(images), analyze=self.analyze)

    def test_a_pending_render_is_scored_recorded_and_the_pending_file_is_gone(self):
        style_wire.save_pending(self.user, "a" * 32, self.pending)
        row = self.score()
        self.assertEqual((row["render_path"], row["model"], row["ref_sha"]), ("Anima/r1.png", "m.safetensors", "refsha"))
        self.assertAlmostEqual(row["scores"]["style"], 1.0)
        self.assertEqual(self.rows(), [row])
        self.assertFalse(list((self.root / "style_pending").glob("*")))

    def test_a_second_poll_does_not_score_again(self):
        style_wire.save_pending(self.user, "a" * 32, self.pending)
        self.score()
        self.assertIsNone(self.score())
        self.assertEqual(len(self.rows()), 1)

    def test_nothing_pending_or_no_images_does_nothing(self):
        self.assertIsNone(self.score())
        style_wire.save_pending(self.user, "a" * 32, self.pending)
        self.assertIsNone(self.score(images=()))

    def test_a_high_total_adds_the_render_as_a_sample_of_the_models_in_the_index_only(self):
        style_wire.save_pending(self.user, "a" * 32, {**self.pending, "loras": [{"name": "near.safetensors"}, {"name": "gone.safetensors"}]})
        row = self.score()
        self.assertGreaterEqual(row["scores"]["total"], 0.75)
        index = style_library.load(self.root / "style_index.json")["entries"]
        self.assertEqual(len(index["near.safetensors"]["samples"]), 1)
        self.assertEqual(index["near.safetensors"]["samples"][0]["image"], str(self.output / "Anima" / "r1.png"))
        self.assertEqual(index["far.safetensors"]["samples"], [])

    def test_a_low_total_adds_no_sample(self):
        self.analyze.looks["r1"] = look("r1", Y, [], character=())
        style_wire.save_pending(self.user, "a" * 32, self.pending)
        self.assertLess(self.score()["scores"]["total"], 0.75)
        self.assertEqual(style_library.load(self.root / "style_index.json")["entries"]["near.safetensors"]["samples"], [])

    def test_an_unreadable_render_is_a_warning_not_a_crash(self):
        style_wire.save_pending(self.user, "a" * 32, self.pending)
        (self.output / "Anima" / "bad.png").write_bytes(b"x")
        with self.assertLogs(style_wire.log, "WARNING"):
            self.assertIsNone(self.score(["Anima/bad.png"]))
        self.assertEqual(self.rows(), [])

    def test_on_render_complete_scores_in_the_background_and_only_when_pending(self):
        self.assertIsNone(style_wire.on_render_complete(self.user, self.output, "a" * 32, ["Anima/r1.png"], analyze=self.analyze))
        style_wire.save_pending(self.user, "a" * 32, self.pending)
        thread = style_wire.on_render_complete(self.user, self.output, "a" * 32, ["Anima/r1.png"], analyze=self.analyze)
        thread.join(10)
        self.assertEqual(len(self.rows()), 1)

    def test_stars_update_the_row_and_can_make_it_a_sample(self):
        self.analyze.looks["r1"] = look("r1", [1.0, 1.0], ["long hair"], character=())  # middling: total below 0.75
        style_wire.save_pending(self.user, "a" * 32, self.pending)
        self.assertLess(self.score()["scores"]["total"], 0.75)
        row = style_wire.rate_render(self.user, self.output, "Anima/r1.png", 10, analyze=self.analyze)
        self.assertEqual(row["stars"], 5.0)
        self.assertGreaterEqual(row["scores"]["total"], 0.75)
        self.assertEqual(len(style_library.load(self.root / "style_index.json")["entries"]["near.safetensors"]["samples"]), 1)
        self.assertEqual(len(auto_score.current(self.rows())), 1)

    def test_ratings_of_other_images_or_cleared_ratings_are_ignored(self):
        style_wire.save_pending(self.user, "a" * 32, self.pending)
        self.score()
        self.assertIsNone(style_wire.rate_render(self.user, self.output, "Anima/other.png", 8, analyze=self.analyze))
        self.assertIsNone(style_wire.rate_render(self.user, self.output, "Anima/r1.png", None, analyze=self.analyze))
        self.assertEqual(len(self.rows()), 1)

    def test_one_to_ten_maps_to_one_to_five_stars(self):
        self.assertEqual([style_wire.stars_from_rating(n) for n in (1, 2, 7, 10)], [1.0, 1.0, 3.5, 5.0])


class EmbedderTests(Base):
    def test_the_default_embedder_is_the_csd_one_when_it_loads(self):
        sentinel = object()
        with mock.patch("smstyle.style_embed.default_embedder", return_value=sentinel):
            self.assertIs(style_wire._embedder(), sentinel)

    def test_the_default_look_analysis_gets_that_embedder(self):
        with mock.patch.object(style_wire, "_embedder", return_value="E"), \
             mock.patch.object(style_wire.reference_look, "analyze") as analyze:
            style_wire.default_analyze(self.user)("x.png")
        self.assertEqual((analyze.call_args.kwargs["embedder"], analyze.call_args.kwargs["user_directory"]), ("E", self.user))


class BuildIndexTests(Base):
    def test_builds_from_the_sheet_and_the_previews_next_to_the_files(self):
        loras, models = self.user / "loras", self.user / "models"
        loras.mkdir()
        models.mkdir()
        (loras / "a.safetensors").write_bytes(b"x")
        (loras / "a.jpeg").write_bytes(b"jpeg")
        (self.root / "model_settings.json").write_text(json.dumps({
            "diffusion_models": {"anima-base.safetensors": {}},
            "loras": {"a.safetensors": {"triggers": ["@a"], "strength": "0.7", "role": "style"}}}), encoding="utf-8")
        looks = FakeAnalyze({"a": look("a", X)})
        with mock.patch.dict(sys.modules, folder_paths=types.ModuleType("folder_paths")):
            index = style_wire.build_index(self.user, loras, models, analyze=looks)
            style_wire.build_index(self.user, loras, models, analyze=looks)
        self.assertEqual(set(index["entries"]), {"anima-base.safetensors", "a.safetensors"})
        self.assertEqual(index["entries"]["a.safetensors"]["style_vec"], X)
        self.assertEqual(index["entries"]["a.safetensors"]["strength"], 0.7)
        self.assertEqual(looks.calls, ["a"])  # the second build skipped the unchanged preview
        self.assertEqual(style_library.load(self.root / "style_index.json"), index)

    def test_a_missing_sheet_is_a_clear_error(self):
        with self.assertRaisesRegex(FileNotFoundError, "model_settings.json"):
            style_wire.build_index(self.user, self.user, self.user, analyze=FakeAnalyze({}))


if __name__ == "__main__":
    unittest.main()

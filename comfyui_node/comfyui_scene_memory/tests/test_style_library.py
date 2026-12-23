"""Style library: one index entry per model/LoRA (settings + preview picture look), incremental, with extra samples.
Fakes only, no GPU, no ComfyUI.

    python_embeded\\python.exe -B ComfyUI\\custom_nodes\\comfyui_scene_memory\\tests\\test_style_library.py
"""
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import style_pkg  # noqa: F401  (registers the "smstyle" package)

from smstyle import style_library

SETTINGS = {
    "diffusion_models": {
        "anima-base-v1.0.safetensors": {"cfg": 4},
        "krea-2-turbo.safetensors": {"cfg": 1},
    },
    "user_recommended": {"Rimixoa.safetensors": {"cfg": 4}},
    "loras": {
        "Anima/Odile.safetensors": {"triggers": ["odile"], "strength": "0.8", "role": "character",
                                      "style_family": "odile-s1"},
        "ANIOD_V1.1.safetensors": {"triggers": ["@aniod"], "strength": "unknown", "role": "style",
                                   "style_family": "artist-aniod"},
        "NoPicture.safetensors": {"triggers": [], "strength": "0.5-0.7", "role": "detail", "style_family": "quality"},
        "Klein.safetensors": {"triggers": [], "strength": "unknown", "role": "style", "style_family": "x"},
    },
}


def look_for(path):
    """A fake look whose vector depends on the file name, so each picture differs."""
    n = float(len(Path(path).stem))
    return {"sha256": Path(path).stem, "tags": {"general": [Path(path).stem]}, "style_vec": [n, 1.0], "describer": None}


class Analyzer:
    def __init__(self):
        self.calls = []

    def __call__(self, path):
        self.calls.append(Path(path).name)
        return look_for(path)


class SettingsEntryTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.dict(sys.modules, folder_paths=types.ModuleType("folder_paths")))
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.loras, self.models = root / "loras", root / "diffusion_models"
        (self.loras / "Anima").mkdir(parents=True)
        self.models.mkdir()
        for name in ("Anima/Odile.safetensors", "ANIOD_V1.1.safetensors", "NoPicture.safetensors", "Klein.safetensors"):
            (self.loras / name).write_bytes(b"x")
        (self.loras / "Anima" / "Odile.jpeg").write_bytes(b"jpeg")
        (self.loras / "ANIOD_V1.1.png").write_bytes(b"png")
        (self.loras / "ANIOD_V1.1.metadata.json").write_text('{"base_model": "Anima"}', encoding="utf-8")
        (self.loras / "Klein.metadata.json").write_text('{"base_model": "Flux.2 Klein 9B"}', encoding="utf-8")
        (self.models / "anima-base-v1.0.safetensors").write_bytes(b"x")
        (self.models / "Rimixoa.metadata.json").write_text('{"base_model": "Unknown"}', encoding="utf-8")
        self.entries = {e["name"]: e for e in style_library.entries_from_settings(SETTINGS, self.loras, self.models)}

    def test_every_listed_model_and_lora_becomes_one_entry(self):
        self.assertEqual(set(self.entries), {
            "anima-base-v1.0.safetensors", "krea-2-turbo.safetensors", "Rimixoa.safetensors",
            "Anima/Odile.safetensors", "ANIOD_V1.1.safetensors", "NoPicture.safetensors", "Klein.safetensors"})
        self.assertEqual(self.entries["Anima/Odile.safetensors"]["kind"], "lora")
        self.assertEqual(self.entries["Rimixoa.safetensors"]["kind"], "checkpoint")

    def test_lora_fields_come_from_the_sheet(self):
        entry = self.entries["Anima/Odile.safetensors"]
        self.assertEqual((entry["role"], entry["style_family"], entry["triggers"], entry["strength"]),
                         ("character", "odile-s1", ["odile"], 0.8))

    def test_unknown_strength_gets_the_role_default_and_a_range_its_low_end(self):
        self.assertEqual(self.entries["ANIOD_V1.1.safetensors"]["strength"], 0.6)
        self.assertEqual(self.entries["NoPicture.safetensors"]["strength"], 0.5)

    def test_preview_is_the_sidecar_picture_next_to_the_file(self):
        self.assertEqual(Path(self.entries["Anima/Odile.safetensors"]["preview"]), self.loras / "Anima" / "Odile.jpeg")
        self.assertEqual(Path(self.entries["ANIOD_V1.1.safetensors"]["preview"]), self.loras / "ANIOD_V1.1.png")
        self.assertIsNone(self.entries["NoPicture.safetensors"]["preview"])

    def test_mtime_is_the_previews(self):
        entry = self.entries["ANIOD_V1.1.safetensors"]
        self.assertEqual(entry["mtime"], os.stat(entry["preview"]).st_mtime)
        self.assertIsNone(self.entries["krea-2-turbo.safetensors"]["mtime"])

    def test_family_from_sidecar_then_name_then_anima(self):
        self.assertEqual(self.entries["ANIOD_V1.1.safetensors"]["family"], "anima")
        self.assertEqual(self.entries["krea-2-turbo.safetensors"]["family"], "krea")
        self.assertEqual(self.entries["Rimixoa.safetensors"]["family"], "anima")
        self.assertEqual(self.entries["Klein.safetensors"]["family"], "flux.2 klein 9b")


class BuildTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.index = self.folder / "style_index.json"
        self.analyze = Analyzer()

    def entry(self, name, preview="a.jpeg", mtime=1.0, **kw):
        return {"name": name, "kind": "lora", "family": "anima", "style_family": "s", "role": "style", "strength": 0.6,
                "triggers": ["t"], "preview": preview, "mtime": mtime, **kw}

    def test_entry_gets_vector_and_tags_from_its_preview(self):
        index = style_library.build(self.index, [self.entry("a.safetensors", "p/a.jpeg")], self.analyze)
        row = index["entries"]["a.safetensors"]
        self.assertEqual(row["style_vec"], [1.0, 1.0])
        self.assertEqual(row["tags"], {"general": ["a"]})
        self.assertEqual((row["kind"], row["family"], row["role"], row["strength"], row["triggers"], row["style_family"]),
                         ("lora", "anima", "style", 0.6, ["t"], "s"))
        self.assertEqual(style_library.load(self.index), index)

    def test_entry_without_a_preview_is_kept_without_a_vector(self):
        row = style_library.build(self.index, [self.entry("n.safetensors", None, None)], self.analyze)["entries"]["n.safetensors"]
        self.assertIsNone(row["style_vec"])
        self.assertEqual(row["tags"], {})
        self.assertEqual(self.analyze.calls, [])

    def test_second_build_skips_entries_with_the_same_mtime(self):
        entries = [self.entry("a.safetensors", "a.jpeg", 1.0), self.entry("b.safetensors", "b.jpeg", 2.0)]
        style_library.build(self.index, entries, self.analyze)
        entries[1]["mtime"] = 3.0
        index = style_library.build(self.index, entries, self.analyze)
        self.assertEqual(self.analyze.calls, ["a.jpeg", "b.jpeg", "b.jpeg"])
        self.assertEqual(index["entries"]["b.safetensors"]["mtime"], 3.0)

    def test_sheet_changes_refresh_without_re_analysing(self):
        style_library.build(self.index, [self.entry("a.safetensors")], self.analyze)
        index = style_library.build(self.index, [self.entry("a.safetensors", strength=0.9, triggers=["new"])], self.analyze)
        self.assertEqual(self.analyze.calls, ["a.jpeg"])
        self.assertEqual((index["entries"]["a.safetensors"]["strength"], index["entries"]["a.safetensors"]["triggers"]),
                         (0.9, ["new"]))

    def test_entries_gone_from_the_sheet_leave_the_index(self):
        style_library.build(self.index, [self.entry("a.safetensors"), self.entry("b.safetensors")], self.analyze)
        index = style_library.build(self.index, [self.entry("a.safetensors")], self.analyze)
        self.assertEqual(set(index["entries"]), {"a.safetensors"})

    def test_unreadable_preview_is_warned_and_retried_next_time(self):
        def broken(path):
            raise OSError("cannot identify image file")
        with self.assertLogs(style_library.log, "WARNING"):
            row = style_library.build(self.index, [self.entry("a.safetensors")], broken)["entries"]["a.safetensors"]
        self.assertIsNone(row["style_vec"])
        style_library.build(self.index, [self.entry("a.safetensors")], self.analyze)
        self.assertEqual(self.analyze.calls, ["a.jpeg"])

    def test_missing_index_loads_empty(self):
        self.assertEqual(style_library.load(self.folder / "none.json"), {"version": 1, "entries": {}})


class SampleTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.index, self.analyze = folder / "style_index.json", Analyzer()
        entries = [{"name": n, "kind": "lora", "family": "anima", "style_family": "s", "role": "style", "strength": 0.6,
                    "triggers": [], "preview": "p.jpeg", "mtime": 1.0} for n in ("a.safetensors", "b.safetensors")]
        style_library.build(self.index, entries, self.analyze)

    def samples(self, name):
        return style_library.load(self.index)["entries"][name]["samples"]

    def test_a_good_render_becomes_a_sample_of_its_entry(self):
        style_library.add_sample(self.index, "a.safetensors", "out/render1.png", 0.9, self.analyze)
        (sample,) = self.samples("a.safetensors")
        self.assertEqual((sample["style_vec"], sample["score"], sample["image"]), ([7.0, 1.0], 0.9, "out/render1.png"))
        self.assertEqual(self.samples("b.safetensors"), [])

    def test_a_combo_adds_the_sample_to_every_member(self):
        style_library.add_sample(self.index, ["a.safetensors", "b.safetensors"], "out/r.png", 0.8, self.analyze)
        self.assertEqual(len(self.samples("a.safetensors")), 1)
        self.assertEqual(len(self.samples("b.safetensors")), 1)

    def test_the_same_render_twice_replaces_its_score(self):
        style_library.add_sample(self.index, "a.safetensors", "out/r.png", 0.5, self.analyze)
        style_library.add_sample(self.index, "a.safetensors", "out/r.png", 0.9, self.analyze)
        self.assertEqual([s["score"] for s in self.samples("a.safetensors")], [0.9])

    def test_unknown_name_is_an_error_and_changes_nothing(self):
        with self.assertRaises(ValueError):
            style_library.add_sample(self.index, ["a.safetensors", "zzz.safetensors"], "out/r.png", 0.9, self.analyze)
        self.assertEqual(self.samples("a.safetensors"), [])

    def test_samples_survive_a_rebuild(self):
        style_library.add_sample(self.index, "a.safetensors", "out/r.png", 0.9, self.analyze)
        entries = [{"name": "a.safetensors", "kind": "lora", "family": "anima", "style_family": "s", "role": "style",
                    "strength": 0.6, "triggers": [], "preview": "p.jpeg", "mtime": 2.0}]
        style_library.build(self.index, entries, self.analyze)
        self.assertEqual(len(self.samples("a.safetensors")), 1)


if __name__ == "__main__":
    unittest.main()

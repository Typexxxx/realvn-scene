"""Example pictures the user drops into user/scene_memory/style_samples/<model file stem>/ become samples of that model.
Fakes only, nothing rendered, ComfyUI's output folder is never read.

    python_embeded\\python.exe -B ComfyUI\\custom_nodes\\comfyui_scene_memory\\tests\\test_style_samples.py
"""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import style_pkg  # noqa: F401  (registers the "smstyle" package)

from smstyle import style_library, style_wire


class Analyze:
    def __init__(self):
        self.calls = []

    def __call__(self, path):
        self.calls.append(Path(path).name)
        return {"sha256": Path(path).name, "style_vec": [1.0, 0.0], "describer": None,
                "tags": {"character": [], "copyright": [], "artist": [], "general": ["x"], "rating": []}}


class ImportSamples(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.base = self.root / "scene_memory"
        entries = [{"name": name, "kind": kind, "family": "anima", "style_family": "", "role": "", "strength": None,
                    "triggers": [], "preview": None, "mtime": None}
                   for name, kind in (("Model A.safetensors", "checkpoint"), ("b.safetensors", "checkpoint"),
                                      ("lora.safetensors", "lora"))]
        style_library.build(self.base / "style_index.json", entries, lambda path: (None, None, {}))
        self.folder = self.base / "style_samples"
        for stem, names in (("Model A", ("1.png", "2.JPG", "notes.txt")), ("nope", ("3.png",)), ("lora", ("4.png",))):
            (self.folder / stem).mkdir(parents=True)
            for name in names:
                (self.folder / stem / name).write_bytes(b"x")

    def samples(self, name="Model A.safetensors"):
        return [Path(s["image"]).name for s in style_library.load(self.base / "style_index.json")["entries"][name]["samples"]]

    def test_pictures_become_samples_of_the_model_and_other_files_are_ignored(self):
        analyze = Analyze()
        with self.assertLogs(style_wire.log, "WARNING"):
            result = style_wire.import_samples(self.root, analyze=analyze)
        self.assertEqual(sorted(self.samples()), ["1.png", "2.JPG"])
        self.assertEqual((result["added"], result["skipped"]), (2, 0))
        self.assertEqual(sorted(analyze.calls), ["1.png", "2.JPG"])

    def test_a_folder_that_matches_no_checkpoint_warns_once_with_the_valid_names(self):
        with self.assertLogs(style_wire.log, "WARNING") as logged:
            result = style_wire.import_samples(self.root, analyze=Analyze())
        lines = [line for line in logged.output if "nope" in line]
        self.assertEqual(len(lines), 1)
        self.assertIn("Model A", lines[0])
        self.assertIn("b", lines[0])
        self.assertEqual(sorted(result["unknown"]), ["lora", "nope"])  # a LoRA is not a model folder

    def test_a_second_run_skips_what_is_imported_and_takes_only_new_pictures(self):
        with self.assertLogs(style_wire.log, "WARNING"):
            style_wire.import_samples(self.root, analyze=Analyze())
        (self.folder / "Model A" / "5.webp").write_bytes(b"x")
        analyze = Analyze()
        with self.assertLogs(style_wire.log, "WARNING"):
            result = style_wire.import_samples(self.root, analyze=analyze)
        self.assertEqual(analyze.calls, ["5.webp"])
        self.assertEqual((result["added"], result["skipped"]), (1, 2))
        self.assertEqual(len(self.samples()), 3)

    def test_the_folder_name_ignores_case_and_the_score_is_full(self):
        (self.folder / "Model A").rename(self.folder / "MODEL a")
        (self.folder / "MODEL a" / "6.png").write_bytes(b"x")
        with self.assertLogs(style_wire.log, "WARNING"):
            style_wire.import_samples(self.root, analyze=Analyze())
        samples = style_library.load(self.base / "style_index.json")["entries"]["Model A.safetensors"]["samples"]
        self.assertIn("6.png", [Path(s["image"]).name for s in samples])
        self.assertEqual({s["score"] for s in samples}, {1.0})

    def test_a_readme_lists_the_exact_folder_names(self):
        with self.assertLogs(style_wire.log, "WARNING"):
            style_wire.import_samples(self.root, analyze=Analyze())
        text = (self.folder / "README.txt").read_text(encoding="utf-8")
        self.assertIn("Model A\n", text)
        self.assertIn("b\n", text)
        self.assertNotIn("lora\n", text)

    def test_no_samples_folder_is_no_work(self):
        shutil.rmtree(self.folder)
        result = style_wire.import_samples(self.root, analyze=Analyze())
        self.assertEqual((result["added"], result["skipped"], result["unknown"]), (0, 0, []))
        self.assertTrue((self.folder / "README.txt").is_file())


if __name__ == "__main__":
    unittest.main()

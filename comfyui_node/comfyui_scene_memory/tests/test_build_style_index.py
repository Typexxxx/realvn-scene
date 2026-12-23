"""The build-the-style-index command: arguments, the --fresh switch, the summary, errors. The index build itself is faked.

    python_embeded\\python.exe -B ComfyUI\\custom_nodes\\comfyui_scene_memory\\tests\\test_build_style_index.py
"""
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build_style_index


class Cli(unittest.TestCase):
    def setUp(self):
        self.user = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.index = self.user / "scene_memory" / "style_index.json"
        self.index.parent.mkdir()
        self.index.write_text("{}", encoding="utf-8")
        self.built = []

        def build_index(user, loras, models, **kw):
            self.built.append((Path(user), Path(loras), Path(models), self.index.exists()))
            return {"entries": {"a": {"style_vec": [1.0]}, "b": {"style_vec": None}, "c": {"style_vec": [0.5]}}}
        self.wire = SimpleNamespace(build_index=build_index, import_samples=lambda user: {"added": 2, "skipped": 1, "unknown": ["x"]})
        self.enterContext(mock.patch.object(build_style_index, "load_style_wire", return_value=self.wire))

    def run_main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = build_style_index.main(["--user-dir", str(self.user), "--loras-dir", "L", "--models-dir", "M", *args])
        return code, out.getvalue(), err.getvalue()

    def test_builds_with_the_given_folders_and_reports_the_counts(self):
        code, out, _ = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("Samples: 2 added, 1 already imported, 1 folders", out)
        self.assertEqual(self.built, [(self.user, Path("L"), Path("M"), True)])
        self.assertIn("3 entries", out)
        self.assertIn("2 with a style vector", out)

    def test_fresh_removes_the_old_index_first(self):
        self.run_main("--fresh")
        self.assertFalse(self.built[0][3])

    def test_a_missing_sheet_is_reported_not_raised(self):
        def missing(*a, **k):
            raise FileNotFoundError("model_settings.json not found at x")
        self.wire.build_index = missing
        code, _, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("model_settings.json not found", err)

    def test_defaults_point_at_the_comfyui_folders_beside_this_node(self):
        comfy = Path(build_style_index.__file__).resolve().parents[2]
        args = build_style_index.parse([])
        self.assertEqual((args.user_dir, args.loras_dir, args.models_dir),
                         (comfy / "user", comfy / "models" / "loras", comfy / "models" / "diffusion_models"))


if __name__ == "__main__":
    unittest.main()

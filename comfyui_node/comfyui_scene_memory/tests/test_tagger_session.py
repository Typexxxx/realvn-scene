"""Tagger session reuse: opt-in, so the default still opens and releases each model per call. Fake onnx runtime.

    python_embeded\\python.exe -B ComfyUI\\custom_nodes\\comfyui_scene_memory\\tests\\test_tagger_session.py
"""
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tagger


class SessionReuseTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.image = self.folder / "image.png"
        Image.new("RGB", (4, 2), (200, 100, 50)).save(self.image)
        (self.folder / "cl_tagger_v2").mkdir()
        (self.folder / "cl_tagger_v2" / "model.onnx").write_bytes(b"weights")
        (self.folder / "cl_tagger_v2" / "model.onnx.data").write_bytes(b"weights")
        (self.folder / "cl_tagger_v2" / "model_vocabulary.json").write_text(json.dumps({
            "idx_to_tag": {"0": "long_hair"}, "tag_to_category": {"long_hair": "general"}}), encoding="utf-8")
        self.opened = 0
        self.runtime = SimpleNamespace(InferenceSession=self.open_session)
        self.enterContext(mock.patch.dict(sys.modules, onnxruntime=self.runtime))
        self.addCleanup(tagger.release_sessions)
        tagger.release_sessions()

    def open_session(self, path, providers):
        self.opened += 1

        class Session:
            def get_inputs(self):
                return [SimpleNamespace(name="pixels")]

            def get_outputs(self):
                return [SimpleNamespace(name=n) for n in ("initial", "refined")]

            def run(self, selected, inputs):
                return [np.array([[math.log(0.9 / 0.1)]], dtype=np.float32)]
        return Session()

    def run_cl(self, **kw):
        return tagger.run_taggers(self.image, ["cl"], self.folder, **kw)

    def test_default_opens_the_model_for_every_call(self):
        self.run_cl()
        self.run_cl()
        self.assertEqual(self.opened, 2)

    def test_keep_loaded_opens_the_model_once_per_process(self):
        first, second = self.run_cl(keep_loaded=True), self.run_cl(keep_loaded=True)
        self.assertEqual(self.opened, 1)
        self.assertEqual(first, second)
        self.assertEqual([t["tag"] for t in first[0]["tags"]], ["long_hair"])

    def test_release_sessions_makes_the_next_call_open_it_again(self):
        self.run_cl(keep_loaded=True)
        tagger.release_sessions()
        self.run_cl(keep_loaded=True)
        self.assertEqual(self.opened, 2)


if __name__ == "__main__":
    unittest.main()

"""Tagger tests with fake model artifacts and inference backends."""
import hashlib
import json
import math
import sys
import tempfile
import unittest
import weakref
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tagger


class NameTests(unittest.TestCase):
    def test_normalise_name_order_and_qualifier(self):
        expected = "hoshimura ida"
        self.assertEqual(tagger.normalise_name("hoshimura_ida_(lantern_nights)"), expected)
        self.assertEqual(tagger.normalise_name("  Ida Hoshimura [Lantern Nights] "), expected)

    def test_normalise_name_treats_hyphen_underscore_space_alike(self):
        self.assertEqual(tagger.normalise_name("sui-feng"), tagger.normalise_name("sui_feng"))
        self.assertEqual(tagger.normalise_name("sui-feng"), tagger.normalise_name("Sui Feng"))

    def test_corrupt_label_file_is_skipped_with_warning(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "pixai" / "config.json"
            path.parent.mkdir()
            path.write_text("{broken", encoding="utf-8")
            with self.assertLogs(tagger.log, "WARNING"):
                self.assertEqual(tagger.character_tags(Path(folder)), {})

    def test_name_matches_alias(self):
        self.assertTrue(tagger.name_matches("neve_(one_piece)", ["Navigator", "Neve"]))
        self.assertFalse(tagger.name_matches("neve_(one_piece)", ["Namiko"]))
        self.assertFalse(tagger.name_matches("_(one_piece)", [" "]))


class TaggerTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.image = self.folder / "image.png"
        Image.new("RGB", (4, 2), (200, 100, 50)).save(self.image)
        self.logits_by_model = {}
        self.calls = {}
        self.session_refs = []
        self.runtime = SimpleNamespace(InferenceSession=self.make_session)
        self.enterContext(mock.patch.dict(sys.modules, onnxruntime=self.runtime))

    def write_json(self, path, data):
        full_path = self.folder / path
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.write_text(json.dumps(data), encoding="utf-8")

    def put_cl(self, tags, categories, probs):
        self.write_json("cl_tagger_v2/model_vocabulary.json", {
            "idx_to_tag": dict(enumerate(tags)),
            "tag_to_category": dict(zip(tags, categories, strict=True)),
        })
        self.put_weights("cl_tagger_v2/model.onnx", probs)
        return self.put_weights("cl_tagger_v2/model.onnx.data", probs)

    def put_weights(self, path, probs):
        model_path = self.folder / path
        model_path.write_bytes(path.encode())
        self.logits_by_model[model_path.name] = [
            math.log(prob / (1 - prob)) for prob in probs
        ]
        return hashlib.sha256(model_path.read_bytes()).hexdigest()[:12]

    def make_session(self, path, providers):
        model_file = Path(path).name
        outputs = ["logits"]
        for previous in self.session_refs:
            self.assertIsNone(previous(), "Previous session retained when opening the next model")
        test = self

        class FakeSession:
            def get_inputs(self):
                return [SimpleNamespace(name="pixels")]

            def get_outputs(self):
                return [SimpleNamespace(name=name) for name in outputs]

            def run(self, selected, inputs):
                test.calls[model_file] = (selected, inputs)
                return [np.array([test.logits_by_model[model_file]], dtype=np.float32)]

        session = FakeSession()
        self.session_refs.append(weakref.ref(session))
        return session

    def test_run_keeps_model_category_score(self):
        cl_rev = self.put_cl(["shared", "quality_a", "meta_a"], ["Character", "Quality", "Meta"], [0.85, 0.6, 0.5])
        [cl] = tagger.run_taggers(self.image, ["cl"], self.folder)
        self.assertEqual((cl["model_id"], cl["revision"], cl["threshold_profile"]), ("cl", cl_rev, "default"))
        self.assertEqual([(t["tag"], t["category"]) for t in cl["tags"]],
                         [("shared", "character"), ("quality_a", "quality")])
        self.assertAlmostEqual(cl["tags"][0]["score"], 0.85, places=6)
        self.assertTrue(all(ref() is None for ref in self.session_refs))

    def test_threshold_per_category(self):
        self.write_json("pixai/config.json", {
            "img_size": 1008, "tags": ["book", "low_character", "high_character", "artist_a", "rating:g"],
            "tags_split": [["general", 1], ["character", 2], ["style", 1], ["rating", 1]],
            "category_best_threshold": {"general": 0.17, "character": 0.27, "style": 0.15, "rating": 0.41},
        })
        rev = self.put_weights("pixai/model.safetensors", [0.2, 0.2, 0.29, 0.16, 0.36])
        with mock.patch.object(tagger, "_load_runtime", return_value=None), mock.patch.object(
            tagger, "_pixai_logits",
            return_value=np.array(self.logits_by_model["model.safetensors"], dtype=np.float32),
        ):
            [result] = tagger.run_taggers(self.image, ["pixai"], self.folder)
        self.assertEqual((result["model_id"], result["revision"], result["threshold_profile"]),
                         ("pixai", rev, "category"))
        self.assertEqual([(t["tag"], t["category"]) for t in result["tags"]],
                         [("high_character", "character"), ("book", "general"), ("artist_a", "artist")])

    def test_pixai_preprocesses_and_runs_with_fake_weights(self):
        import torch

        config = {
            "img_size": 4, "patch_size": 2, "embed_dim": 4, "depth": 1, "num_heads": 1,
            "mlp_ratio": 1, "qkv_bias": True, "window_size": 2, "global_att_blocks": [0],
            "use_rope": True, "pretrain_img_size": 4, "num_classes": 1,
        }
        test = self

        class FakeBackbone(torch.nn.Module):
            def __init__(self, **kwargs):
                super().__init__()
                self.scale = torch.nn.Parameter(torch.empty((), device=kwargs["device"]))

            def forward(self, pixels):
                test.assertEqual(tuple(pixels.shape), (1, 3, 4, 4))
                test.assertTrue(torch.all(pixels[0, :, 0, 0] == -1))
                torch.testing.assert_close(pixels[0, :, 1, 0], torch.tensor([200, 100, 50]) / 127.5 - 1)
                return self.scale * torch.ones(1, 4, 2, 2)

        state = {
            "scale": torch.tensor(1.0),
            "head_pool.norm.weight": torch.ones(4),
            "head_pool.norm.bias": torch.zeros(4),
            "head_pool.q": torch.zeros(4),
            "head_pool.pos_embed": torch.zeros(4, 4),
            "head_pool.kv.weight": torch.zeros(8, 4),
            "head_pool.kv.bias": torch.zeros(8),
            "head_pool.proj.weight": torch.zeros(4, 4),
            "head_pool.proj.bias": torch.zeros(4),
            "head.weight": torch.zeros(1, 4),
            "head.bias": torch.ones(1),
        }
        fake_weights = SimpleNamespace(load_file=mock.Mock(return_value=state))
        runtime = (torch, fake_weights, SimpleNamespace(ViTDet=FakeBackbone),
                   SimpleNamespace(get_torch_device=lambda: torch.device("cpu")))
        path = self.folder / "model.safetensors"
        np.testing.assert_array_equal(tagger._pixai_logits(path, config, self.image, runtime), [1.0])
        fake_weights.load_file.assert_called_once_with(str(path), device="cpu")

    def test_cl_preprocessing(self):
        self.put_cl(["tag"], ["General"], [0.75])
        tagger.run_taggers(self.image, ["cl"], self.folder)
        outputs, inputs = self.calls["model.onnx"]
        self.assertEqual(outputs, ["logits"])
        pixels = inputs["pixels"]
        self.assertEqual(pixels.shape, (1, 3, 384, 384))
        self.assertEqual(pixels.dtype, np.float32)
        np.testing.assert_allclose(pixels[0, :, 0, 0], np.array([200, 100, 50]) / 127.5 - 1, atol=1e-6)

    def test_missing_backend_skipped_logged(self):
        self.put_cl(["tag"], ["General"], [0.75])
        with self.assertLogs(tagger.__name__, level="WARNING") as logs:
            runs = tagger.run_taggers(self.image, ["pixai", "cl"], self.folder)
        self.assertEqual([run["model_id"] for run in runs], ["cl"])
        self.assertEqual(len(logs.records), 1)
        self.assertIn("pixai", logs.records[0].getMessage())
        self.assertIn("model.safetensors", logs.records[0].getMessage())

    def test_failing_backend_does_not_stop_others(self):
        self.write_json("pixai/config.json", {"tags": [], "tags_split": [], "category_best_threshold": {}})
        (self.folder / "pixai/model.safetensors").write_bytes(b"x")
        self.put_cl(["tag"], ["General"], [0.75])
        with mock.patch.object(tagger, "_load_runtime", side_effect=[RuntimeError("fake load failure"), self.runtime]), \
             self.assertLogs(tagger.__name__, level="WARNING") as logs:
            runs = tagger.run_taggers(self.image, ["pixai", "cl"], self.folder)
        self.assertEqual([run["model_id"] for run in runs], ["cl"])
        self.assertEqual(len(logs.records), 1)
        self.assertIn("fake load failure", logs.records[0].getMessage())

    def test_available_backends_requires_artifacts_and_runtime(self):
        self.put_cl(["tag"], ["General"], [0.75])
        self.assertEqual(tagger.available_backends(self.folder), ["cl"])
        with mock.patch.dict(sys.modules, onnxruntime=None):
            self.assertEqual(tagger.available_backends(self.folder), [])
        (self.folder / "cl_tagger_v2/model.onnx.data").unlink()
        self.assertEqual(tagger.available_backends(self.folder), [])

    def test_cl_backend_uses_cl_tagger_v2_root_layout(self):
        self.put_cl(["tag"], ["General"], [0.75])
        self.assertIn("cl", tagger.available_backends(self.folder))
        old_folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (old_folder / "cl" / "v2_00").mkdir(parents=True)
        for name in ("model.onnx", "model_vocabulary.json", "model.onnx.data"):
            (old_folder / "cl" / "v2_00" / name).write_bytes(b"x")
        self.assertNotIn("cl", tagger.available_backends(old_folder))

    def test_unknown_backend_is_skipped(self):
        with self.assertLogs(tagger.__name__, level="WARNING") as logs:
            self.assertEqual(tagger.run_taggers(self.image, ["unknown"], self.folder), [])
        self.assertIn("unknown", logs.records[0].getMessage())


if __name__ == "__main__":
    unittest.main()

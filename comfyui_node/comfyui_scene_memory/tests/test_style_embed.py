"""CSD style embedder: the CLIP vision transformer, strict loading of the checkpoint, preprocessing, caching, the default.
A tiny model and a synthetic checkpoint stand in for the real 2.4 GB one. No GPU, no download.

    python_embeded\\python.exe -B ComfyUI\\custom_nodes\\comfyui_scene_memory\\tests\\test_style_embed.py
"""
import argparse
import logging
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import torch
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import style_pkg  # noqa: F401  (registers the "smstyle" package)

from smstyle import style_embed

TINY = style_embed.Config(width=16, layers=2, heads=2, patch=14, resolution=28, out_dim=8)


def checkpoint_for(model, **extra):
    """What the CSD training script saved: every key under 'module.', the unused content head, optimizer, args."""
    state = {f"module.{k}": v for k, v in model.state_dict().items()}
    state["module.last_layer_content"] = torch.zeros(TINY.width, TINY.out_dim)
    return {"model_state_dict": state, "opt_bb": {"state": {}}, "iter": 15000, "args": argparse.Namespace(arch="vit_large"),
            "fp16_scaler": {"scale": 32768.0}, **extra}


def random_model():
    torch.manual_seed(0)
    model = style_embed.CSD(TINY)
    with torch.no_grad():
        for parameter in model.parameters():
            parameter.normal_(0, 0.5)
    return model.eval()


class Base(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.model = random_model()
        self.path = self.folder / "pytorch_model.bin"
        self.image = self.folder / "a.png"
        Image.fromarray((np.random.default_rng(1).random((40, 50, 3)) * 255).astype("uint8")).save(self.image)
        style_embed.load_embedder.cache_clear()
        self.addCleanup(style_embed.load_embedder.cache_clear)

    def save(self, checkpoint):
        torch.save(checkpoint, self.path)


class ModelTests(Base):
    def test_the_style_vector_has_the_output_size_and_unit_length(self):
        out = self.model(torch.randn(3, 3, 28, 28))
        self.assertEqual(tuple(out.shape), (3, TINY.out_dim))
        self.assertTrue(torch.allclose(out.norm(dim=1), torch.ones(3), atol=1e-5))

    def test_the_real_configuration_is_vit_large_patch_14(self):
        self.assertEqual(tuple(style_embed.CSD_VIT_L), (1024, 24, 16, 14, 224, 768))

    def test_the_parameter_names_are_the_checkpoints(self):
        names = set(self.model.state_dict())
        for expected in ("last_layer_style", "backbone.class_embedding", "backbone.positional_embedding", "backbone.conv1.weight",
                         "backbone.ln_pre.weight", "backbone.ln_post.bias", "backbone.transformer.resblocks.1.attn.in_proj_weight",
                         "backbone.transformer.resblocks.0.attn.out_proj.bias", "backbone.transformer.resblocks.0.mlp.c_fc.weight",
                         "backbone.transformer.resblocks.1.mlp.c_proj.bias", "backbone.transformer.resblocks.0.ln_2.weight"):
            self.assertIn(expected, names)
        self.assertEqual(tuple(self.model.state_dict()["backbone.positional_embedding"].shape), (5, TINY.width))


class LoadTests(Base):
    def test_the_loaded_model_gives_the_same_vectors_as_the_one_saved(self):
        self.save(checkpoint_for(self.model))
        loaded = style_embed.load_model(self.path, TINY)
        x = torch.randn(2, 3, 28, 28)
        with torch.no_grad():
            self.assertTrue(torch.allclose(loaded(x), self.model(x), atol=1e-6))
        self.assertFalse(loaded.training)

    def test_a_missing_weight_is_refused_naming_it(self):
        checkpoint = checkpoint_for(self.model)
        del checkpoint["model_state_dict"]["module.backbone.transformer.resblocks.1.ln_1.bias"]
        self.save(checkpoint)
        with self.assertRaisesRegex(RuntimeError, r"resblocks\.1\.ln_1\.bias"):
            style_embed.load_model(self.path, TINY)

    def test_an_unexpected_weight_is_refused_naming_it(self):
        checkpoint = checkpoint_for(self.model)
        checkpoint["model_state_dict"]["module.backbone.proj"] = torch.zeros(TINY.width, TINY.out_dim)
        self.save(checkpoint)
        with self.assertRaisesRegex(RuntimeError, r"backbone\.proj"):
            style_embed.load_model(self.path, TINY)

    def test_a_wrongly_shaped_weight_is_refused(self):
        checkpoint = checkpoint_for(self.model)
        checkpoint["model_state_dict"]["module.last_layer_style"] = torch.zeros(TINY.width, TINY.out_dim + 1)
        self.save(checkpoint)
        with self.assertRaisesRegex(RuntimeError, "last_layer_style"):
            style_embed.load_model(self.path, TINY)

    def test_a_file_without_model_state_dict_is_refused(self):
        self.save({"something": 1})
        with self.assertRaisesRegex(RuntimeError, "model_state_dict"):
            style_embed.load_model(self.path, TINY)

    def test_the_weights_only_loader_runs_and_a_pickled_object_is_not_executed(self):
        marker = self.folder / "marker.txt"

        class Evil:
            def __reduce__(self):
                return (marker.write_text, ("ran",))
        self.save({**checkpoint_for(self.model), "evil": Evil()})
        with self.assertRaises(Exception):
            style_embed.load_model(self.path, TINY)
        self.assertFalse(marker.exists())


class EmbedTests(Base):
    def test_preprocess_resizes_crops_and_normalises(self):
        white = self.folder / "white.png"
        Image.new("RGB", (80, 40), (255, 255, 255)).save(white)
        x = style_embed.preprocess(white, TINY)
        self.assertEqual(tuple(x.shape), (1, 3, 28, 28))
        mean, std = (0.48145466, 0.4578275, 0.40821073), (0.26862954, 0.26130258, 0.27577711)
        for channel in range(3):
            self.assertTrue(torch.allclose(x[0, channel], torch.full((28, 28), (1 - mean[channel]) / std[channel]), atol=1e-4))

    def test_the_embedder_returns_a_unit_python_list_and_matches_the_model(self):
        self.save(checkpoint_for(self.model))
        embed = style_embed.load_embedder(self.path, "cpu", TINY)
        vector = embed(self.image)
        self.assertIsInstance(vector, list)
        self.assertEqual(len(vector), TINY.out_dim)
        self.assertAlmostEqual(float(np.linalg.norm(vector)), 1.0, places=5)
        with torch.no_grad():
            expected = self.model(style_embed.preprocess(self.image, TINY))[0].tolist()
        np.testing.assert_allclose(vector, expected, atol=1e-5)
        self.assertEqual(embed(self.image), vector)

    def test_an_unreadable_picture_is_an_oserror(self):
        self.save(checkpoint_for(self.model))
        bad = self.folder / "bad.png"
        bad.write_bytes(b"not an image")
        with self.assertRaises(OSError):
            style_embed.load_embedder(self.path, "cpu", TINY)(bad)

    def test_the_model_is_loaded_once_per_process(self):
        self.save(checkpoint_for(self.model))
        with mock.patch.object(style_embed.torch, "load", wraps=style_embed.torch.load) as load:
            style_embed.load_embedder(self.path, "cpu", TINY)
            style_embed.load_embedder(self.path, "cpu", TINY)
        self.assertEqual(load.call_count, 1)


class DefaultTests(Base):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(style_embed, "DEFAULT_CHECKPOINT", self.path))
        style_embed._default.cache_clear()
        self.addCleanup(style_embed._default.cache_clear)

    def test_no_checkpoint_file_means_no_embedder_and_no_noise(self):
        with self.assertNoLogs(style_embed.log, logging.WARNING):
            self.assertIsNone(style_embed.default_embedder())

    def test_a_broken_checkpoint_logs_one_clear_line_once_and_falls_back(self):
        self.path.write_bytes(b"not a checkpoint")
        with self.assertLogs(style_embed.log, "WARNING") as logged:
            self.assertIsNone(style_embed.default_embedder())
            self.assertIsNone(style_embed.default_embedder())
        self.assertEqual(len(logged.records), 1)
        self.assertIn("tag matching", logged.records[0].getMessage())

    def test_a_good_checkpoint_gives_the_embedder_on_the_cpu(self):
        self.save(checkpoint_for(self.model))
        with mock.patch.object(style_embed, "CSD_VIT_L", TINY):
            embed = style_embed.default_embedder()
        self.assertEqual(len(embed(self.image)), TINY.out_dim)
        self.assertEqual(embed.device, "cpu")


if __name__ == "__main__":
    unittest.main()

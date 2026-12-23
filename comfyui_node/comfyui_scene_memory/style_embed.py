"""CSD style embedder: a picture in, a 768-number style vector out (unit length, so a dot product is the cosine).

The vision transformer follows the architecture of openai/CLIP (clip/model.py, MIT); the loading and the style head
follow learn2phoenix/CSD (MIT). The weights are the CSD ViT-L checkpoint from tomg-group-umd/CSD-ViT-L (CC-BY-4.0):
models/style_embed/CSD-ViT-L/pytorch_model.bin. Nothing is downloaded and the OpenAI weights are not used.

The checkpoint is read with torch's weights_only loader, plus a short allowlist of the plain data classes CSD's
training script saved next to the weights (numpy scalars and dtypes, argparse.Namespace). Every weight of the
backbone and the style head must be present, unexpected and misshapen ones are refused: a model never runs half loaded.
Default device is the CPU (fp32), so ComfyUI keeps the GPU; pass device="cuda" to use it. The model loads once per process.
"""
import argparse
import functools
import logging
import pickle
from collections import OrderedDict
from pathlib import Path
from typing import NamedTuple

import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image
from torch import nn

log = logging.getLogger(__name__)

DEFAULT_CHECKPOINT = Path(__file__).resolve().parents[2] / "models" / "style_embed" / "CSD-ViT-L" / "pytorch_model.bin"
MEAN = np.array((0.48145466, 0.4578275, 0.40821073), dtype=np.float32)  # CLIP's normalisation
STD = np.array((0.26862954, 0.26130258, 0.27577711), dtype=np.float32)


class Config(NamedTuple):
    width: int
    layers: int
    heads: int
    patch: int
    resolution: int
    out_dim: int


CSD_VIT_L = Config(width=1024, layers=24, heads=16, patch=14, resolution=224, out_dim=768)


class _QuickGELU(nn.Module):
    def forward(self, x):
        return x * torch.sigmoid(1.702 * x)


class _Block(nn.Module):
    def __init__(self, width: int, heads: int):
        super().__init__()
        self.attn = nn.MultiheadAttention(width, heads)
        self.ln_1 = nn.LayerNorm(width)
        self.mlp = nn.Sequential(OrderedDict([("c_fc", nn.Linear(width, 4 * width)), ("gelu", _QuickGELU()),
                                              ("c_proj", nn.Linear(4 * width, width))]))
        self.ln_2 = nn.LayerNorm(width)

    def forward(self, x):
        y = self.ln_1(x)
        x = x + self.attn(y, y, y, need_weights=False)[0]
        return x + self.mlp(self.ln_2(x))


class _Transformer(nn.Module):
    def __init__(self, width: int, layers: int, heads: int):
        super().__init__()
        self.resblocks = nn.Sequential(*[_Block(width, heads) for _ in range(layers)])

    def forward(self, x):
        return self.resblocks(x)


class _Vision(nn.Module):
    """CLIP's VisionTransformer without its output projection (CSD replaces it with the style head)."""

    def __init__(self, config: Config):
        super().__init__()
        self.conv1 = nn.Conv2d(3, config.width, config.patch, config.patch, bias=False)
        self.class_embedding = nn.Parameter(torch.empty(config.width))
        self.positional_embedding = nn.Parameter(torch.empty((config.resolution // config.patch) ** 2 + 1, config.width))
        self.ln_pre = nn.LayerNorm(config.width)
        self.transformer = _Transformer(config.width, config.layers, config.heads)
        self.ln_post = nn.LayerNorm(config.width)

    def forward(self, x):
        x = self.conv1(x).flatten(2).transpose(1, 2)
        x = torch.cat([self.class_embedding.expand(x.shape[0], 1, -1), x], dim=1) + self.positional_embedding
        x = self.transformer(self.ln_pre(x).transpose(0, 1)).transpose(0, 1)
        return self.ln_post(x[:, 0])


class CSD(nn.Module):
    """Backbone feature (width) @ last_layer_style (width x out_dim), L2-normalised. Build it with load_model: a
    model made directly has uninitialised weights."""

    def __init__(self, config: Config):
        super().__init__()
        self.backbone = _Vision(config)
        self.last_layer_style = nn.Parameter(torch.empty(config.width, config.out_dim))

    def forward(self, x):
        return F.normalize(self.backbone(x) @ self.last_layer_style, dim=1)


def _data_globals() -> list:
    """The plain data classes CSD's training script pickled next to the weights."""
    try:
        from numpy._core.multiarray import scalar
    except ImportError:  # numpy 1.x
        from numpy.core.multiarray import scalar
    return [(scalar, "numpy.core.multiarray.scalar"), (scalar, "numpy._core.multiarray.scalar"), np.dtype,
            np.dtypes.Float64DType, np.dtypes.Float32DType, np.dtypes.Int64DType, argparse.Namespace]


def load_model(path, config: Config = CSD_VIT_L, device: str = "cpu") -> CSD:
    """The CSD model with every weight loaded from the checkpoint, in eval mode. Raises RuntimeError naming the
    keys when the file does not fit the model."""
    with torch.serialization.safe_globals(_data_globals()):
        checkpoint = torch.load(path, map_location="cpu", weights_only=True)
    state = checkpoint.get("model_state_dict") if isinstance(checkpoint, dict) else None
    if not isinstance(state, dict):
        raise RuntimeError(f"{path} has no model_state_dict.")
    state = {key.removeprefix("module."): value for key, value in state.items()}
    state.pop("last_layer_content", None)  # the content head is not used for style
    with torch.device("meta"):
        model = CSD(config)
    try:
        model.load_state_dict(state, strict=True, assign=True)
    except RuntimeError as exc:
        raise RuntimeError(f"The style checkpoint {path} does not fit the CSD model: {exc}") from exc
    return model.to(device).eval().requires_grad_(False)


def preprocess(image_path, config: Config = CSD_VIT_L) -> torch.Tensor:
    """Resize the short side to config.resolution (bicubic), centre-crop, normalise: a [1, 3, res, res] tensor."""
    size = config.resolution
    with Image.open(image_path) as source:
        image = source.convert("RGB")
    width, height = image.size
    short, long = min(width, height), max(width, height)
    new_short, new_long = size, int(size * long / short)
    new = (new_short, new_long) if width <= height else (new_long, new_short)
    image = image.resize(new, Image.Resampling.BICUBIC)
    left, top = int(round((new[0] - size) / 2.0)), int(round((new[1] - size) / 2.0))
    pixels = (np.asarray(image.crop((left, top, left + size, top + size)), dtype=np.float32) / 255.0 - MEAN) / STD
    return torch.from_numpy(np.ascontiguousarray(pixels.transpose(2, 0, 1)[None]))


class StyleEmbedder:
    """image path -> style vector (a list of floats of unit length)."""

    def __init__(self, model: CSD, config: Config, device: str):
        self.model, self.config, self.device = model, config, device

    def __call__(self, image_path) -> list[float]:
        pixels = preprocess(image_path, self.config).to(self.device)
        with torch.inference_mode():
            return self.model(pixels)[0].float().cpu().tolist()


@functools.cache
def load_embedder(path=DEFAULT_CHECKPOINT, device: str = "cpu", config: Config = CSD_VIT_L) -> StyleEmbedder:
    """The embedder for a checkpoint, loaded once per process."""
    return StyleEmbedder(load_model(path, config, device), config, device)


@functools.cache
def _default(device: str):
    try:
        return load_embedder(DEFAULT_CHECKPOINT, device, CSD_VIT_L)
    except (OSError, RuntimeError, ValueError, KeyError, pickle.UnpicklingError) as exc:
        log.warning("Style embedder not loaded (%s); the style picker uses tag matching.", exc)
        return None


def default_embedder(device: str = "cpu"):
    """The embedder for the CSD ViT-L file under models/style_embed, or None when the file is not there or cannot be
    loaded (one clear warning, once): the style picker then matches by tags."""
    return _default(device) if DEFAULT_CHECKPOINT.is_file() else None

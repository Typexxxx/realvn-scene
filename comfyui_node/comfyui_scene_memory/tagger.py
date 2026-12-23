"""Local PixAI and CL taggers with separate provenance for each run."""
import hashlib
import json
import logging
import re
import threading
from functools import cache
from importlib import import_module
from pathlib import Path
from typing import TypedDict

import numpy as np
from PIL import Image


log = logging.getLogger(__name__)

MODELS_DIR = Path(__file__).resolve().parents[2] / "models" / "booru_tagger"

_BACKEND_FILES = {
    "pixai": ("model.safetensors", "config.json"),
    "cl": ("model.onnx", "model_vocabulary.json", "model.onnx.data"),
}
_BACKEND_DIRS = {"cl": "cl_tagger_v2"}
_CL_THRESHOLD = 0.55
_RGB_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
_RGB_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


class TaggerTag(TypedDict):
    tag: str
    category: str
    score: float


class TaggerRun(TypedDict):
    model_id: str
    revision: str
    threshold_profile: str
    tags: list[TaggerTag]


def normalise_name(s: str) -> str:
    name = re.sub(r"[-_]", " ", s.lower())
    name = re.sub(r"(?:\([^()]*\)|\[[^\[\]]*\])\s*$", "", name)
    return " ".join(sorted(name.split()))


def name_matches(tag: str, names: list[str]) -> bool:
    name = normalise_name(tag)
    return bool(name) and any(name == normalise_name(candidate) for candidate in names)


def _backend_paths(models_dir: Path, model_id: str) -> tuple[Path, ...]:
    folder = models_dir / _BACKEND_DIRS.get(model_id, model_id)
    paths = tuple(folder / filename for filename in _BACKEND_FILES[model_id])
    for path in paths:
        if not path.is_file():
            raise FileNotFoundError(f"missing {path}")
    return paths


def _load_runtime(model_id: str):
    if model_id == "pixai":
        return (
            import_module("torch"),
            import_module("safetensors.torch"),
            import_module("comfy.ldm.sam3.sam"),
            import_module("comfy.model_management"),
        )
    return import_module("onnxruntime")


def available_backends(models_dir: Path) -> list[str]:
    """Report backends with complete local files and importable runtimes."""
    available = []
    for model_id in _BACKEND_FILES:
        try:
            _backend_paths(models_dir, model_id)
            _load_runtime(model_id)
        except Exception:
            continue
        available.append(model_id)
    return available


def _pixai_image(torch, path: Path, size: int):
    with Image.open(path) as source:
        if source.mode != "RGB":
            rgba = source.convert("RGBA")
            source = Image.new("RGB", rgba.size, "white")
            source.paste(rgba, mask=rgba.getchannel("A"))
        pixels = torch.from_numpy(np.array(source, dtype=np.float32))
    batch = pixels.permute(2, 0, 1)[None] / 255.0
    height, width = batch.shape[-2:]
    if (height, width) != (size, size):
        side = max(height, width)
        height = max(1, height * size // side)
        width = max(1, width * size // side)
        batch = torch.nn.functional.interpolate(
            batch, size=(height, width), mode="bilinear", align_corners=False, antialias=True,
        )
        left = (size - width) // 2
        top = (size - height) // 2
        batch = torch.nn.functional.pad(batch, (left, size - width - left, top, size - height - top))
    return batch * 2 - 1


def _pixai_logits(weights: Path, config: dict, image_path: Path, runtime) -> np.ndarray:
    torch, safetensors, sam, model_management = runtime
    nn = torch.nn
    dim = config["embed_dim"]
    num_heads = config["num_heads"]
    head_dim = dim // num_heads
    grid = config["img_size"] // config["patch_size"]

    class AttentionPool(nn.Module):
        def __init__(self):
            super().__init__()
            self.norm = nn.LayerNorm(dim, device="meta")
            self.q = nn.Parameter(torch.empty(dim, device="meta"))
            self.pos_embed = nn.Parameter(torch.empty(grid * grid, dim, device="meta"))
            self.kv = nn.Linear(dim, 2 * dim, device="meta")
            self.proj = nn.Linear(dim, dim, device="meta")

        def forward(self, tokens):
            batch, length, _ = tokens.shape
            key, value = self.kv(self.norm(tokens) + self.pos_embed).chunk(2, dim=-1)
            key = key.reshape(batch, length, num_heads, head_dim).transpose(1, 2)
            value = value.reshape(batch, length, num_heads, head_dim).transpose(1, 2)
            query = self.q.reshape(1, num_heads, 1, head_dim).expand(batch, -1, -1, -1)
            pooled = nn.functional.scaled_dot_product_attention(query, key, value)
            return self.proj(pooled.reshape(batch, dim))

    class Classifier(nn.Module):
        def __init__(self):
            super().__init__()
            options = {
                key: config[key] for key in ("img_size", "patch_size", "embed_dim", "depth", "num_heads",
                                             "mlp_ratio", "qkv_bias", "window_size", "global_att_blocks",
                                             "use_rope", "pretrain_img_size")
            }
            self.backbone = sam.ViTDet(**options, device="meta", operations=nn)
            self.head_pool = AttentionPool()
            self.head = nn.Linear(dim, config["num_classes"], device="meta")

        def forward(self, pixels):
            tokens = self.backbone(pixels).flatten(2).transpose(1, 2)
            return self.head(self.head_pool(tokens))

    device = model_management.get_torch_device()
    model = Classifier().eval()
    # Call with the checkpoint tensors directly. The meta template allocates no duplicate weights.
    state = {
        (name if name.startswith(("head.", "head_pool.")) else f"backbone.{name}"): tensor
        for name, tensor in safetensors.load_file(str(weights), device=str(device)).items()
    }
    state.update(model.named_buffers())
    batch = _pixai_image(torch, image_path, config["img_size"]).to(device, dtype=state["head.weight"].dtype)
    logits = torch.func.functional_call(model, state, (batch,), strict=True)
    return logits[0].float().cpu().numpy()


def _onnx_image(path: Path) -> np.ndarray:
    with Image.open(path) as source:
        image = source.convert("RGB")
    image = image.resize((384, 384), Image.Resampling.BICUBIC)
    rgb = np.asarray(image, dtype=np.float32) / 127.5 - 1.0
    return np.ascontiguousarray(rgb.transpose(2, 0, 1)[None])


_SESSIONS: dict[Path, object] = {}
_SESSIONS_LOCK = threading.Lock()


def release_sessions() -> None:
    """Drop the onnx sessions kept by run_taggers(keep_loaded=True)."""
    with _SESSIONS_LOCK:
        _SESSIONS.clear()


def _session(weights: Path, runtime, keep: bool):
    if not keep:
        return runtime.InferenceSession(str(weights), providers=["CPUExecutionProvider"])
    with _SESSIONS_LOCK:
        if weights not in _SESSIONS:
            _SESSIONS[weights] = runtime.InferenceSession(str(weights), providers=["CPUExecutionProvider"])
        return _SESSIONS[weights]


def _onnx_logits(weights: Path, image_path: Path, runtime, keep: bool = False) -> np.ndarray:
    session = _session(weights, runtime, keep)
    input_name = session.get_inputs()[0].name
    outputs = session.get_outputs()
    (predictions,) = session.run([outputs[0].name], {input_name: _onnx_image(image_path)})
    return predictions[0]


def _load_labels(
    metadata: Path, model_id: str,
) -> tuple[dict, list[tuple[int, str, str, float]], str]:
    with metadata.open(encoding="utf-8") as file:
        config = json.load(file)

    if model_id == "pixai":
        profile = "category"
        labels = []
        offset = 0
        for category, count in config["tags_split"]:
            threshold = config["category_best_threshold"][category]
            # PixAI v1.0 calls its artist vocabulary "style".
            tag_category = "artist" if category == "style" else category
            for index in range(offset, offset + count):
                labels.append((index, config["tags"][index], tag_category, threshold))
            offset += count
    else:
        profile = "default"
        threshold = _CL_THRESHOLD
        categories = config["tag_to_category"]
        labels = [(int(index), tag, categories[tag].lower(), threshold)
                  for index, tag in config["idx_to_tag"].items()]
    return config, labels, profile


@cache
def _character_tags_from_metadata(metadata: Path, model_id: str) -> frozenset[str]:
    _, labels, _ = _load_labels(metadata, model_id)
    return frozenset(tag for _, tag, category, _ in labels if category == "character")


def character_tags(models_dir: Path) -> dict[str, set[str]]:
    """Return character labels by backend, caching each local vocabulary for the process."""
    models_dir = models_dir.resolve()
    tags = {}
    for model_id, (_weights, metadata, *_external_weights) in _BACKEND_FILES.items():
        path = models_dir / _BACKEND_DIRS.get(model_id, model_id) / metadata
        try:
            tags[model_id] = set(_character_tags_from_metadata(path, model_id))
        except FileNotFoundError:
            continue
        except ValueError as exc:
            log.warning("skipping corrupt label file %s: %s", path, exc)
    return tags


def _run_backend(image_path: Path, model_id: str, models_dir: Path, keep: bool = False) -> TaggerRun:
    weights, metadata, *external_weights = _backend_paths(models_dir, model_id)
    runtime = _load_runtime(model_id)
    config, labels, profile = _load_labels(metadata, model_id)
    if model_id == "pixai":
        logits = _pixai_logits(weights, config, image_path, runtime)
    else:
        logits = _onnx_logits(weights, image_path, runtime, keep)

    scores = np.exp(-np.logaddexp(0, -logits))
    tags: list[TaggerTag] = [
        {"tag": tag, "category": category, "score": float(scores[index])}
        for index, tag, category, threshold in labels if scores[index] >= threshold
    ]
    tags.sort(key=lambda item: item["score"], reverse=True)
    revision_file = external_weights[0] if external_weights else weights
    with revision_file.open("rb") as file:
        revision = hashlib.file_digest(file, "sha256").hexdigest()[:12]
    return {"model_id": model_id, "revision": revision, "threshold_profile": profile, "tags": tags}


def run_taggers(
    image_path: Path, backends: list[str], models_dir: Path, *, keep_loaded: bool = False,
) -> list[TaggerRun]:
    """Run the requested local backends in order, releasing each before the next.
    keep_loaded=True keeps the onnx sessions for the next call (until release_sessions()), for repeated single images."""
    runs = []
    for model_id in backends:
        try:
            runs.append(_run_backend(image_path, model_id, models_dir, keep_loaded))
        except Exception as exc:
            log.warning("Tagger %s skipped: %s", model_id, str(exc))
    return runs

"""The "look" of one picture: booru tags (PixAI), a style vector and an optional describer text.

A look is computed once per image and cached by the SHA-256 of the file in
user/scene_memory/looks/<sha256>.json, so later turns read it back in milliseconds. The style embedder
(e.g. CSD) and the describer (a vision model) are injected callables `image_path -> value`; without
one the matching field stays None. The tagger defaults to PixAI through tagger.py.
"""
import hashlib
import json
import logging
import os
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)

TAG_CATEGORIES = ("character", "copyright", "artist", "general", "rating")


def cosine(a, b) -> float | None:
    """Cosine similarity of two vectors; None when either is missing, empty, zero or the lengths differ."""
    if a is None or b is None or len(a) != len(b):
        return None
    x, y = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    norm = np.linalg.norm(x) * np.linalg.norm(y)
    return float(x @ y / norm) if norm else None


def _pixai_tags(image_path: Path) -> list[dict]:
    from . import tagger
    runs = tagger.run_taggers(image_path, ["pixai"], tagger.MODELS_DIR, keep_loaded=True)
    if not runs:
        raise RuntimeError("The PixAI tagger gave no result (model files or torch missing; see the log).")
    return runs[0]["tags"]


def _group(tags: list[dict]) -> dict[str, list[str]]:
    grouped = {category: [] for category in TAG_CATEGORIES}
    for item in sorted(tags, key=lambda item: -item["score"]):
        name = item["tag"].lower().replace("_", " ")
        if item["category"] in grouped and name not in grouped[item["category"]]:
            grouped[item["category"]].append(name)
    return grouped


def _vector(raw) -> list[float]:
    try:
        vec = np.asarray(raw, dtype=float)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"The style embedder returned something that is not numbers: {exc}") from exc
    if vec.ndim != 1 or vec.size == 0 or not np.isfinite(vec).all():
        raise ValueError("The style embedder must return a non-empty 1-D vector of finite numbers.")
    return vec.tolist()


def _read_cache(path: Path, sha: str) -> dict | None:
    try:
        look = json.loads(path.read_text(encoding="utf-8"))
        if look["sha256"] == sha and set(look["tags"]) == set(TAG_CATEGORIES) and {"style_vec", "describer"} <= set(look):
            return look
        raise ValueError("unexpected content")
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError) as exc:
        log.warning("Ignoring unreadable look cache %s (%s); recomputing.", path, exc)
        return None


def _write_cache(path: Path, look: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(look, ensure_ascii=False), encoding="utf-8")
    os.replace(temp, path)


def analyze(image_path, user_directory=None, *, tagger=None, embedder=None, describer=None) -> dict:
    """Return {sha256, tags:{character, copyright, artist, general, rating}, style_vec, describer} for an image.

    `tagger(path)` returns [{"tag", "category", "score"}] (default: PixAI); `embedder(path)` returns a vector;
    `describer(path)` returns text. Parts missing from an older cache are filled in when their callable is given;
    nothing already cached is run again. user_directory defaults to ComfyUI's user directory.
    """
    if user_directory is None:
        import folder_paths
        user_directory = folder_paths.get_user_directory()
    image_path = Path(image_path)
    with image_path.open("rb") as file:
        sha = hashlib.file_digest(file, "sha256").hexdigest()
    cache = Path(user_directory) / "scene_memory" / "looks" / f"{sha}.json"
    look = _read_cache(cache, sha)
    fresh = look is None
    if fresh:
        look = {"sha256": sha, "tags": _group((tagger or _pixai_tags)(image_path)), "style_vec": None, "describer": None}
    if look["style_vec"] is None and embedder is not None:
        look["style_vec"], fresh = _vector(embedder(image_path)), True
    if look["describer"] is None and describer is not None:
        look["describer"], fresh = describer(image_path), True
    if fresh:
        _write_cache(cache, look)
    return look

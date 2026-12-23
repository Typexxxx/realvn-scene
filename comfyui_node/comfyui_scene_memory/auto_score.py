"""Automatic score of a render against its reference look, with the user's stars on top, and a JSONL score history.

style    = cosine of the two style vectors, clipped to 0..1 (None when either vector is missing)
identity = share of the reference's character tags and hair/eye/body tags that the render shows again
           (None when the reference has none)
total    = mean of the known parts; with stars (1-5) STARS_WEIGHT of the total is the stars, so they dominate.
All scores are 0..1. A history row is one JSON line, see record().
"""
import json
import logging
from datetime import datetime
from pathlib import Path

from .reference_look import cosine

log = logging.getLogger(__name__)

STARS_WEIGHT = 0.7
IDENTITY_WORDS = frozenset({
    "hair", "ahoge", "twintails", "ponytail", "braid", "braids", "bangs",  # hair
    "eyes", "heterochromia",  # eyes
    "breasts", "skin", "tan", "mole", "freckles", "muscular", "petite", "horns", "ears", "tail", "wings",  # body
})
ROW_FIELDS = ("ts", "ref_sha", "render_path", "model", "loras", "prompt", "scores", "stars")


def _identity_tags(look: dict) -> set[str]:
    general = {tag for tag in look["tags"]["general"] if IDENTITY_WORDS & set(tag.split())}
    return set(look["tags"]["character"]) | general


def _stars_fraction(stars) -> float:
    if isinstance(stars, bool) or not isinstance(stars, (int, float)) or not 1 <= stars <= 5:
        raise ValueError(f"stars must be a number from 1 to 5, got {stars!r}")
    return (stars - 1) / 4


def _total(style, identity, stars) -> float | None:
    fraction = None if stars is None else _stars_fraction(stars)
    known = [part for part in (style, identity) if part is not None]
    auto = sum(known) / len(known) if known else None
    if fraction is None:
        return auto
    return fraction if auto is None else STARS_WEIGHT * fraction + (1 - STARS_WEIGHT) * auto


def score(ref_look: dict, render_look: dict, stars=None) -> dict:
    """{style, identity, total} for a render; see the module text. Raises ValueError for stars outside 1-5."""
    if stars is not None:
        _stars_fraction(stars)
    similarity = cosine(ref_look["style_vec"], render_look["style_vec"])
    style = None if similarity is None else min(1.0, max(0.0, similarity))
    wanted = _identity_tags(ref_look)
    shown = set(render_look["tags"]["character"]) | set(render_look["tags"]["general"])
    identity = len(wanted & shown) / len(wanted) if wanted else None
    return {"style": style, "identity": identity, "total": _total(style, identity, stars)}


def record(store_path, row: dict) -> None:
    """Append one row {ts, ref_sha, render_path, model, loras, prompt, scores, stars} to the JSONL store.
    Fields not given are None, ts defaults to now; an unknown field raises ValueError and writes nothing."""
    if unknown := set(row) - set(ROW_FIELDS):
        raise ValueError(f"Unknown score row fields: {sorted(unknown)}")
    clean = {field: row.get(field) for field in ROW_FIELDS}
    clean["ts"] = clean["ts"] or datetime.now().isoformat(timespec="seconds")
    path = Path(store_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(clean, ensure_ascii=False) + "\n")


def load(store_path) -> list[dict]:
    """All rows of the store in order ([] when it does not exist); damaged lines are skipped with a warning."""
    try:
        lines = Path(store_path).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    rows = []
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError("not an object")
        except ValueError as exc:
            log.warning("Skipping damaged line %d of %s (%s).", number, store_path, exc)
            continue
        rows.append(row)
    return rows


def current(rows: list[dict]) -> list[dict]:
    """One row per render: the latest (a rating adds a newer row for the same render_path)."""
    return list({row.get("render_path"): row for row in rows}.values())


def rate(store_path, render_path: str, stars) -> dict | None:
    """Add the user's stars to a recorded render: appends a newer row for it with the total recomputed
    and returns that row, or None when the store has no row for render_path. Stars outside 1-5 raise ValueError."""
    _stars_fraction(stars)
    old = next((row for row in reversed(load(store_path)) if row.get("render_path") == render_path), None)
    if old is None:
        return None
    scores = old.get("scores") or {}
    new = {**old, "ts": None, "stars": stars,
           "scores": {**scores, "total": _total(scores.get("style"), scores.get("identity"), stars)}}
    record(store_path, new)
    return load(store_path)[-1]

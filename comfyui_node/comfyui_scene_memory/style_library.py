"""Style library: one index entry per checkpoint/LoRA, so a style picker can compare a reference picture to them.

Each entry holds what model_settings.json says (family, style_family, role, strength, triggers) plus the look
(style vector and tags) of the preview picture that sits next to the model file (same stem, .jpeg/.jpg/.png/.webp).
Good renders can be added later as extra samples of the models that made them. The index is one JSON file
(user/scene_memory/style_index.json). The look analyzer is injected: `analyze(image_path) -> look`
(see reference_look.analyze), so tests and offline builds choose their own tagger/embedder.
"""
import json
import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)

PREVIEW_EXTENSIONS = (".jpeg", ".jpg", ".png", ".webp")
FAMILIES = ("krea", "moss", "anima")  # order matters: checked in this order against the file's base-model text or name
DEFAULT_FAMILY = "anima"
SHEET_SECTIONS = (("diffusion_models", "checkpoint"), ("user_recommended", "checkpoint"), ("loras", "lora"))
DISK_FAMILIES = ("krea", "moss")  # families whose LoRAs are also read from the disk when the sheet lacks them
ENTRY_FIELDS = ("name", "kind", "family", "style_family", "role", "strength", "triggers")


def _family(text: str) -> str | None:
    text = text.casefold()
    return next((family for family in FAMILIES if family in text), None)


def _read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _mtime(path: Path | None) -> float | None:
    try:
        return os.stat(path).st_mtime if path else None
    except OSError:
        return None


def _entry(name: str, raw: dict, kind: str, folder: Path) -> dict:
    from .model_settings import parse_strength
    path = Path(folder) / name
    preview = next((p for ext in PREVIEW_EXTENSIONS if (p := path.with_name(path.stem + ext)).is_file()), None)
    base = _read_json(path.with_name(path.stem + ".metadata.json")).get("base_model")
    base = base.strip() if isinstance(base, str) and base.strip().casefold() != "unknown" else None
    family = raw["family"].strip().casefold() if isinstance(raw.get("family"), str) and raw["family"].strip() else (
        (base and (_family(base) or base.casefold())) or _family(name) or DEFAULT_FAMILY)
    triggers = raw.get("triggers")
    return {
        "name": name, "kind": kind, "family": family,
        "style_family": raw["style_family"] if isinstance(raw.get("style_family"), str) else "",
        "role": raw["role"] if isinstance(raw.get("role"), str) else "",
        "strength": parse_strength(raw.get("strength"), raw.get("role"))[0] if kind == "lora" else None,
        "triggers": [t for t in triggers if isinstance(t, str)] if kind == "lora" and isinstance(triggers, list) else [],
        "preview": str(preview) if preview else None,
        "mtime": _mtime(preview or path),
    }


def entries_from_settings(settings: dict, loras_dir, models_dir) -> list[dict]:
    """Entries for build(): every checkpoint (diffusion_models, user_recommended) and LoRA in the sheet.

    `mtime` is the preview picture's modification time (what the style vector comes from), else the model file's,
    else None. `family` comes from the sheet's own "family", else the sidecar <stem>.metadata.json base_model,
    else krea/moss/anima found in the file name, else anima.
    """
    found = {}
    for section, kind in SHEET_SECTIONS:
        rows = settings.get(section)
        for name, raw in (rows.items() if isinstance(rows, dict) else ()):
            if isinstance(raw, dict):
                found[name] = _entry(name, raw, kind, Path(loras_dir if kind == "lora" else models_dir))
    for entry in _disk_loras(loras_dir, set(found)):
        found[entry["name"]] = entry
    return list(found.values())


def _disk_loras(loras_dir, listed: set[str]) -> list[dict]:
    """Krea and MOSS LoRAs on disk that the sheet does not list, read from their sidecar <stem>.metadata.json: the
    family from base_model, triggers from civitai trainedWords, role "style" when the page tags it so (else "unknown",
    which the picker never uses). The sheet describes the Anima LoRAs; this keeps the other families pickable."""
    folder, known = Path(loras_dir), {Path(name).as_posix() for name in listed}
    found = []
    for path in sorted(folder.rglob("*.safetensors")) if folder.is_dir() else ():
        name = str(path.relative_to(folder))
        data = _read_json(path.with_name(path.stem + ".metadata.json"))
        base = data.get("base_model")
        family = _family(base) if isinstance(base, str) else None
        if family not in DISK_FAMILIES or path.relative_to(folder).as_posix() in known:
            continue
        civitai = data.get("civitai") if isinstance(data.get("civitai"), dict) else {}
        words = civitai.get("trainedWords")
        page = civitai.get("model") if isinstance(civitai.get("model"), dict) else {}
        tags = {tag.casefold() for value in (page.get("tags"), data.get("tags")) if isinstance(value, list)
                for tag in value if isinstance(tag, str)}
        found.append(_entry(name, {"family": family, "role": "style" if "style" in tags else "unknown",
                                   "triggers": words if isinstance(words, list) else []}, "lora", folder))
    return found


def load(index_path) -> dict:
    """The index, or an empty one when the file is missing or unreadable (a warning is logged for the latter)."""
    try:
        index = json.loads(Path(index_path).read_text(encoding="utf-8"))
        if isinstance(index.get("entries"), dict):
            return index
        raise ValueError("no entries")
    except FileNotFoundError:
        pass
    except (OSError, ValueError, AttributeError) as exc:
        log.warning("Ignoring unreadable style index %s (%s).", index_path, exc)
    return {"version": 1, "entries": {}}


def _save(index_path, index: dict) -> None:
    path = Path(index_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
    os.replace(temp, path)


def _look(entry: dict, analyze) -> tuple[float | None, list | None, dict]:
    """(mtime to store, style_vec, tags) for an entry's preview; a failed preview stores mtime None so it is retried."""
    if not entry.get("preview"):
        return entry["mtime"], None, {}
    try:
        look = analyze(entry["preview"])
    except (OSError, ValueError) as exc:
        log.warning("No look for %s from %s (%s); will retry next build.", entry["name"], entry["preview"], exc)
        return None, None, {}
    return entry["mtime"], look["style_vec"], look["tags"]


def build(index_path, entries: list[dict], analyze) -> dict:
    """Write the index for `entries` and return it. An entry whose mtime is unchanged keeps its stored look
    (settings fields are always refreshed); entries no longer listed are dropped; samples are kept."""
    old = load(index_path)["entries"]
    new = {}
    for entry in entries:
        prior = old.get(entry["name"])
        row = {field: entry[field] for field in ENTRY_FIELDS}
        if prior and prior.get("mtime") == entry["mtime"]:
            row["mtime"], row["style_vec"], row["tags"] = prior["mtime"], prior["style_vec"], prior["tags"]
        else:
            row["mtime"], row["style_vec"], row["tags"] = _look(entry, analyze)
        row["samples"] = prior.get("samples", []) if prior else []
        new[entry["name"]] = row
    index = {"version": 1, "entries": new}
    _save(index_path, index)
    return index


def add_sample(index_path, name_or_combo, image_path, score: float, analyze) -> None:
    """Add a good render as a sample of one entry, or of every entry in a combo (list of names).
    The same picture added again replaces its earlier sample. Unknown names raise ValueError and change nothing."""
    names = [name_or_combo] if isinstance(name_or_combo, str) else list(name_or_combo)
    index = load(index_path)
    if missing := [name for name in names if name not in index["entries"]]:
        raise ValueError(f"Not in the style index: {missing}")
    look = analyze(image_path)
    sample = {"sha256": look["sha256"], "image": str(image_path), "score": score,
              "style_vec": look["style_vec"], "tags": look["tags"]}
    for name in names:
        samples = index["entries"][name]["samples"]
        samples[:] = [s for s in samples if s["sha256"] != sample["sha256"]] + [sample]
    _save(index_path, index)

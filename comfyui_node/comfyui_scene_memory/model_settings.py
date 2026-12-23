"""The user's model settings sheet (user/scene_memory/model_settings.json).

The values are community-observed starting points, not fixed settings. Every lookup falls back to
"nothing known", so callers keep their built-in defaults when the file or an entry is missing.
"""
import json
import logging
import re
from pathlib import Path

import folder_paths

SAMPLER_NAMES = {"euler_a": "euler_ancestral", "euler a": "euler_ancestral", "euler-a": "euler_ancestral",
                 "dpm++ 2m": "dpmpp_2m", "dpm++_2m": "dpmpp_2m"}
LORA_BOOST = 3.0  # one extra matched term's worth of ranking score
log = logging.getLogger(__name__)
LORA_STOP = {"lora", "anima", "model", "style", "version", "weight", "trigger", "strength", "base", "this", "your"}
LORA_ROLES = ("character", "pose", "composition", "style", "detail")
LORA_ROLE_STRENGTHS = {"character": 0.8, "pose": 0.7, "detail": 0.6, "style": 0.6, "composition": 0.6}
_STRENGTH_NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
_STRENGTH_RANGE = re.compile(rf"\s*({_STRENGTH_NUMBER})\s*-\s*({_STRENGTH_NUMBER})\s*")
B_MODES = ("none", "fixed", "writer")
B_START = 0.63  # where model B takes over when the sheet gives no (valid) fraction
STOP = {"like", "just", "only", "with", "that", "this", "from", "best", "good", "unknown", "anything", "works",
        "more", "most", "very", "well", "when", "user", "thinks", "than", "other", "mostly", "great"}
# Words that are not evidence for a LoRA: filler, colours, body parts of a character description, booru filler.
WEAK = {"the", "and", "with", "her", "his", "she", "for", "solo", "girl", "boy", "woman", "man", "very", "dark", "light", "lighting",
        "red", "blue", "green", "pink", "purple", "violet", "white", "black", "gold", "golden", "silver", "brown", "grey", "gray",
        "orange", "yellow", "blonde", "eyes", "hair", "face", "hand", "hands", "skin", "body", "long", "short", "large", "small"}


def strong(words):
    """Words that can count as evidence: 4+ letters, not stop, filler, colour or body words."""
    return {w for w in words if len(w) >= 4 and w not in WEAK and w not in STOP and w not in LORA_STOP}


def number(value, integer=False):
    """A number, or the midpoint of an 'a-b' range; None if it is neither."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(?:-\s*(\d+(?:\.\d+)?))?\s*", value)
        if not match:
            return None
        low = float(match[1])
        value = (low + float(match[2])) / 2 if match[2] else low
    if not isinstance(value, (int, float)):
        return None
    return int(value) if integer else round(float(value), 2)  # steps: midpoint rounded down


def parse_strength(value, role: str | None = None) -> tuple[float | None, bool]:
    """Return a LoRA strength and whether it came from the role default."""
    if isinstance(value, str):
        try:
            value = float(value)
        except ValueError:
            match = _STRENGTH_RANGE.fullmatch(value)
            value = min(float(match[1]), float(match[2])) if match else None
    if value is None:
        default = LORA_ROLE_STRENGTHS.get(role, 0.5) if isinstance(role, str) else 0.5
        return default, True
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value <= 1.5:
        return None, False
    return float(value), False


def sampler(value):
    """First sampler of a list, in ComfyUI's name."""
    if isinstance(value, list):
        value = next((item for item in value if isinstance(item, str) and item.strip()), None)
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip().casefold()
    return SAMPLER_NAMES.get(value, value)


def key(name):
    folder, slash, basename = str(name).strip().replace("\\", "/").casefold().rpartition("/")
    return folder + slash + re.sub(r"[\s_]+", "-", basename.removesuffix(".safetensors"))


def _resolve(raw):
    options = raw.get("settings_options")
    if isinstance(options, list) and options and isinstance(options[0], dict):
        raw = {**raw, **options[0]}
    entry = {}
    if sampler(raw.get("sampler")):
        entry["sampler"] = sampler(raw["sampler"])
    if isinstance(raw.get("scheduler"), str) and raw["scheduler"].strip():
        entry["scheduler"] = raw["scheduler"].strip()
    for field, integer in (("cfg", False), ("steps", True), ("width", True), ("height", True)):
        if (value := number(raw.get(field), integer)) is not None:
            entry[field] = value
    best = raw.get("best_for")
    if isinstance(best, str) and best.strip() and best.strip().casefold() != "unknown":
        entry["best_for"] = best.strip()
    loras = raw.get("good_loras")
    if isinstance(loras, list):
        entry["good_loras"] = [item for item in loras if isinstance(item, str)]
    if prompt_style := style(raw.get("prompt_style")):
        entry["prompt_style"] = prompt_style
    return entry


STYLE_LISTS = ("quality_tags", "rating_tags", "trigger_words", "avoid")
STYLE_TEXTS = ("format", "notes", "basis")


def style(raw):
    """A model's prompt_style, keeping only well-formed fields; {} when nothing usable."""
    if not isinstance(raw, dict):
        return {}
    out = {}
    for field in STYLE_LISTS:
        items = raw.get(field)
        if isinstance(items, list) and (kept := [i.strip() for i in items if isinstance(i, str) and i.strip()]):
            out[field] = kept
    for field in STYLE_TEXTS:
        if isinstance(raw.get(field), str) and raw[field].strip():
            out[field] = raw[field].strip()
    return out


class Sheet:
    error = ''  # set by load() when the file could not be read

    def __init__(self, data):
        data = data if isinstance(data, dict) else {}
        self.models = {}
        self.model_files = {}  # key -> the file name as the sheet writes it
        for section in ("diffusion_models", "user_recommended"):  # the user's list overlays the rest
            rows = data.get(section)
            for name, raw in (rows.items() if isinstance(rows, dict) else ()):
                if isinstance(raw, dict):
                    self.models[key(name)] = {**self.models.get(key(name), {}), **_resolve(raw)}
                    self.model_files[key(name)] = name
        loras = data.get("loras")
        self.loras = {}
        self._lora_defaults = {}
        for name, raw in (loras.items() if isinstance(loras, dict) else ()):
            if not isinstance(raw, dict):
                continue
            strength, is_default = parse_strength(raw.get("strength"), raw.get("role"))
            if strength is not None:
                file = Path(name).name.casefold()
                self.loras[file] = strength
                self._lora_defaults[file] = is_default
        self.lora_meta = {Path(name).name.casefold(): raw for name, raw in (loras.items() if isinstance(loras, dict) else ())
                          if isinstance(raw, dict)}
        self.lora_rows = [(name, raw) for name, raw in (loras.items() if isinstance(loras, dict) else ())
                          if isinstance(raw, dict)]
        self.b_policy = data.get("model_b_policy") if isinstance(data.get("model_b_policy"), dict) else {}

    def model(self, name):
        return self.models.get(key(name)) or None

    def card_fields(self, name):
        entry = self.model(name) or {}
        return {"best_for": entry["best_for"]} if "best_for" in entry else {}

    def style_text(self, name, quality=True):
        """The model's prompt style as brief text, or '' when the sheet has none. quality=False leaves out the quality tags."""
        found = (self.model(name) or {}).get("prompt_style")
        if not found:
            return ""
        parts = []
        if "format" in found:
            parts.append(f"format: {found['format']}")
        for field, label in (("quality_tags", "quality tags"), ("rating_tags", "rating tags"),
                             ("trigger_words", "trigger words"), ("avoid", "avoid")):
            if field in found and (quality or field != "quality_tags"):
                parts.append(f"{label}: {', '.join(found[field])}")
        if "notes" in found:
            parts.append(found["notes"].rstrip("."))
        return "; ".join(parts)

    def best_for_terms(self, name):
        words = re.findall(r"[^\W\d_]{4,}", (self.model(name) or {}).get("best_for", "").casefold())
        return {word for word in words if word not in STOP}

    def good_loras(self, name, installed):
        """Installed LoRA files (by file name, any folder) that the sheet lists for this model."""
        text = " ".join(item.split("->", 1)[1] if "->" in item else item
                        for item in (self.model(name) or {}).get("good_loras", [])).casefold()
        return {file for file in installed if text and Path(file).name.casefold() in text}

    def resolve_lora(self, alias):
        """The one LoRA file (as the sheet writes it) whose file stem or "alias" equals the alias once both are
        lowercased and stripped of non-alphanumerics; None when nothing or more than one matches. Never a fuzzy guess."""
        squash = lambda text: re.sub(r"[^a-z0-9]", "", str(text).casefold())
        want = squash(alias) if isinstance(alias, str) else ""
        if not want:
            return None
        hits = {name for name, raw in self.lora_rows if want in (squash(Path(name).stem), squash(raw.get("alias", "")))}
        return hits.pop() if len(hits) == 1 else None

    def lora_strength(self, file):
        return self.loras.get(Path(file).name.casefold())

    def lora_default(self, name) -> bool:
        return self._lora_defaults.get(Path(name).name.casefold(), False)

    def lora_role(self, file):
        role = (self.lora_meta.get(Path(file).name.casefold()) or {}).get("role")
        return role if role in LORA_ROLES else "unknown"

    def lora_style_family(self, file):
        family = (self.lora_meta.get(Path(file).name.casefold()) or {}).get("style_family")
        return family.strip().casefold() if isinstance(family, str) else ""

    def lora_liked(self, file):
        return (self.lora_meta.get(Path(file).name.casefold()) or {}).get("liked") is True

    def lora_terms(self, file):
        """Scene-matching words from a LoRA's file name and description."""
        raw = self.lora_meta.get(Path(file).name.casefold()) or {}
        text = f"{Path(file).stem} {raw.get('description', '') if isinstance(raw.get('description'), str) else ''}"
        return strong(re.findall(r"[^\W\d_]{4,}", text.casefold()))

    def model_b_policy(self, checkpoint):
        """How model B is chosen for this checkpoint: {"mode": none|fixed|writer, "model", "start_fraction"}.
        Anything missing, malformed or for a checkpoint the sheet does not list means mode "none"."""
        off = {"mode": "none", "model": None, "start_fraction": B_START}
        per_checkpoint = self.b_policy.get("per_checkpoint")
        row = next((v for k, v in (per_checkpoint.items() if isinstance(per_checkpoint, dict) else ()) if key(k) == key(checkpoint)),
                   self.b_policy.get("default"))
        if self.model(checkpoint) is None or not isinstance(row, dict) or row.get("mode") not in B_MODES:
            return off
        model = row.get("model") if isinstance(row.get("model"), str) and row["model"].strip() else None
        if row["mode"] == "fixed" and model is None:
            return off
        fraction = number(row.get("start_fraction"))
        return {"mode": row["mode"], "model": model if row["mode"] == "fixed" else None,
                "start_fraction": fraction if fraction is not None and 0 < fraction <= 1 else B_START}


def load(directory=None):
    path = Path(directory if directory is not None else folder_paths.get_user_directory())/"scene_memory"/"model_settings.json"
    try:
        return Sheet(json.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return Sheet({})
    except (OSError, ValueError) as exc:
        log.warning('Could not read %s (%s); using built-in defaults.', path, exc)
        sheet = Sheet({})
        sheet.error = f'Could not read model_settings.json ({exc}); built-in defaults were used.'
        return sheet

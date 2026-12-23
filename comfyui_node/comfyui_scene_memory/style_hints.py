"""Search terms for the art style stored with a character reference."""
import json
import logging
import re
from pathlib import Path

from .style_tags import STYLE_FIELDS, TAG_STYLE_MAP

log = logging.getLogger(__name__)

STYLE_TERMS = {
    "palette": {
        "monochrome": ("monochrome", "greyscale", "grayscale", "black and white", "ink"),
        "muted": ("muted", "desaturated", "pale", "soft colors"),
        "pastel": ("pastel", "soft colors"),
        "vibrant": ("vibrant", "colorful", "saturated"),
        "warm": ("warm",),
        "dark": ("dark", "moody"),
    },
    "rendering": {
        "flat cel": ("flat color", "cel shading", "bold lines", "lineart", "webcomic"),
        "soft cel": ("cel shading", "soft shading"),
        "painterly": ("painterly", "painting", "brush", "soft"),
        "semi-realistic": ("semi-realistic", "realistic", "realism", "2.5d"),
        "detailed manga lineart": ("manga", "lineart", "ink", "hatching", "detailed lines"),
        "3d render": ("3d", "render"),
    },
    "line_weight": {
        "bold": ("thick lines", "bold lines", "outline"),
        "medium": ("medium lines",),
        "fine": ("thin lines", "fine lines"),
        "minimal": ("lineless", "no lineart", "soft"),
    },
    "skin_tone": {
        "pale": ("pale skin",),
        "fair": ("fair skin",),
        "tan": ("tan skin",),
        "dark": ("dark skin",),
    },
}
STOP_WORDS = {"with", "and", "the", "that", "mood", "style", "from", "this", "very", "into", "palette"}
FIELD_TERMS = {(field, value.casefold()): {value.casefold()}
               for field, values in STYLE_FIELDS.items() for value in values}
for _term, (_field, _value) in TAG_STYLE_MAP.items():
    FIELD_TERMS[_field, _value.casefold()].add(_term)
FIELD_TERMS["detail", "minimal"] = {"minimal detail"}
FIELD_TERMS["detail", "moderate"] = {"moderate detail"}


def _style_value(value):
    return " ".join(value.casefold().split()) if isinstance(value, str) else ""


def known_style_fields(style):
    """Return comparable fields from a reference or model label."""
    if not isinstance(style, dict):
        return {}
    return {field: value for field in STYLE_FIELDS
            if (value := _style_value(style.get(field))) and (field, value) in FIELD_TERMS}


def load_labels(user_dir: Path) -> dict:
    """Read the model rows written by the labelling job."""
    path = user_dir / "scene_memory" / "model_style_labels.json"
    try:
        document = json.loads(path.read_text(encoding="utf-8-sig"))
        rows = document.get("rows") if isinstance(document, dict) else None
        if not isinstance(rows, dict):
            raise ValueError("Expected a rows object.")
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        log.warning("Could not read %s (%s). Using word overlap for style matching.", path, exc)
        return {}
    return {name: row for name, row in rows.items() if isinstance(row, dict)}


def matching_style_fields(style: dict, label: dict) -> dict[str, int]:
    """Give compatible field matches the same coverage keys across models."""
    labelled = known_style_fields(label)
    return {f"{field}: {value}": 2 if field == "style_family" else 1
            for field, value in known_style_fields(style).items() if labelled.get(field) == value}


def style_score(style: dict, label: dict) -> int:
    return sum(matching_style_fields(style, label).values())


def style_terms(style: dict | None, art_style: str = "", style_tags=()) -> set[str]:
    """Map style fields and tags to phrases for models without structured labels."""
    terms = set()
    if style and isinstance(style, dict):
        for field in STYLE_TERMS.keys() | STYLE_FIELDS.keys():
            value = _style_value(style.get(field))
            legacy = STYLE_TERMS.get(field, {}).get(value)
            terms.update(legacy if legacy is not None else FIELD_TERMS.get((field, value), ()))
    elif isinstance(art_style, str):  # free text only when there is no structured style
        terms.update(re.findall(r"[^\W\d_]{4,}", art_style.casefold()))
    if isinstance(style_tags, (list, tuple)):
        terms.update(phrase for tag in style_tags if (phrase := _style_value(tag)))
    return terms - STOP_WORDS


def matching_style_terms(hint: set[str] | frozenset[str], *texts: str) -> set[str]:
    """Match whole words and phrases, treating punctuation as a word separator."""
    if not hint:
        return set()
    words = re.compile(r"[^\W_]+")
    searchable = [" " + " ".join(words.findall(text.casefold())) + " " for text in texts if isinstance(text, str)]
    matches = set()
    for term in hint:
        phrase = " ".join(words.findall(term.casefold()))
        if phrase and any(f" {phrase} " in text for text in searchable):
            matches.add(phrase)
    return matches

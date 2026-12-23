"""Look up card names in local tagger vocabularies."""
import re
from pathlib import Path
from typing import Literal, TypedDict

from . import tagger


class CharacterMatch(TypedDict):
    tag: str
    status: Literal["canon", "suggestion"]
    models: list[str]


def _key(text: str) -> str:
    return " ".join(re.sub(r"[-_]", " ", text.casefold()).split())


def tag_qualifier(tag: str) -> str:
    """Return the normalized qualifier at the end of a character tag."""
    match = re.search(r"(?:\(([^()]*)\)|\[([^\[\]]*)\])\s*$", tag)
    return _key(match[1] or match[2] or "") if match else ""


def _qualifier_in_text(tag: str, text: str) -> bool:
    qualifier = tag_qualifier(tag)
    return bool(qualifier and re.search(rf"(?<!\w){re.escape(qualifier)}(?!\w)", text))


def lookup(names: list[str], card_text: str, models_dir: Path) -> CharacterMatch | None:
    """Return a matching character tag with its confidence status and source backends."""
    # One character per spelling-insensitive key; the bracket qualifier stays in the key.
    matches: dict[str, tuple[str, list[str]]] = {}
    for model_id, tags in tagger.character_tags(models_dir).items():
        for tag in sorted(tags):
            if tagger.name_matches(tag, names):
                shown, models = matches.setdefault(_key(tag), (tag, []))
                if "_" in tag and "_" not in shown:
                    shown = tag
                matches[_key(tag)] = (shown, models + [model_id] if model_id not in models else models)
    if not matches:
        return None

    text = _key(card_text)
    qualified = [key for key, (tag, _) in matches.items() if _qualifier_in_text(tag, text)]
    status: Literal["canon", "suggestion"] = "suggestion"
    if len(matches) == 1:
        key = next(iter(matches))
        if qualified or len(tagger.normalise_name(matches[key][0]).split()) >= 2:
            status = "canon"
    elif len(qualified) == 1:
        key = qualified[0]
    else:
        return None

    tag, models = matches[key]
    return {"tag": tag, "status": status, "models": models}

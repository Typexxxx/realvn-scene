"""Character memory: a named character brings its agreed tags and look into the writer brief."""
import functools
import json
import re
import logging
import threading
from pathlib import Path

from . import character_lookup, tagger
from .style_hints import STYLE_TERMS
from .style_tags import STYLE_FIELDS, STYLE_TAG_SET

log = logging.getLogger(__name__)

DEFAULT_OUTFIT = "default"
CLOTHING = re.compile(
    r"\b(?:bikini|swimsuit|shirt|t-shirt|tank top|top(?!s?\s+of\b)|dress|skirt|shorts|pants|jeans|trousers|uniform|"
    r"lingerie|bra|panties|underwear|bodysuit|catsuit|leotard|bunnysuit|bunny suit|kimono|yukata|jacket|coat|"
    r"hoodie|sweater|robe|towel|apron|outfit|costume|clothes|clothing|naked|nude|"
    r"negligee|babydoll|stockings|thighhighs|socks|gown|armor|suit|blouse|boots|shoes|gloves|hat)s?\b", re.I)
_JOINED_SUBJECTS = re.compile(r"\s*(?:,|,?\s*(?:and|or|&))\s*", re.I)
_CLAUSE_BREAK = re.compile(
    r"[.;!?\n]+|\bwhereas\b|\b(?:while|but)\b(?!\s+(?:wearing|wears|dressed|in)\b)", re.I)
_LEADING_OUTFIT = re.compile(r"\s*(?:both\s+)?(?:in|without|wearing|dressed in)\s+[^,]+,\s*", re.I)
_WARDROBE_CUE = re.compile(
    r"(?:^\s*[,:(]?\s*(?:(?:is|are|was|were)\s+)?(?:both\s+)?"
    r"(?:(?P<bare>nude|naked)\b|(?:in|wears?|wearing|dressed in|(?P<exclude>without))\s+)"
    r"|\b(?:while|and|but)\s+(?:wears?|wearing|dressed in)\s+)"
    r"(?:(?:a|an|the|her|his|their)\s+)?", re.I)
_OBJECT_END = re.compile(
    r"[,():]|\b(?:and|but|while|instead of|rather than|without|with|wears?|wearing|dressed|in|on|at|near|beside|"
    r"a|an|the|her|his|their)\b", re.I)
_GARMENT_HEAD = re.compile(CLOTHING.pattern + r"$", re.I)
_LOOK_CONNECTOR = re.compile(r"(\s+(?:and|with|wearing|dressed in|in)\s+)", re.I)
_LOOK_DETAIL = re.compile(r"\b(?:hair|eyes?|skin|eyebrows?|freckles|bangs|braids?|ponytail|scars?|face)\b", re.I)
_UNSPECIFIED = "Appearance and outfit are unspecified. Use the supplied name or tag and omit unsupported details."


def load_characters(user_directory):
    """The character list, or [] when the file does not exist yet. Also picks up new pictures in character_refs."""
    rows = _read_characters(user_directory)
    try:
        if _sync_manual(user_directory, rows):
            rows = _read_characters(user_directory)
    except Exception:  # a broken picture or folder must never stop the writer
        log.exception("Manual reference sync failed")
    return rows


def _read_characters(user_directory):
    path = Path(user_directory) / "scene_memory" / "characters.json"
    if not path.is_file():
        return []
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Could not read {path}: {exc}") from exc
    if not isinstance(rows, list):
        raise ValueError(f"{path} must hold a list of characters.")
    return [row for row in rows if isinstance(row, dict) and isinstance(row.get("name"), str)]


def _sync_manual(user_directory, rows):
    """Import new or changed pictures from scene_memory/character_refs; returns True when a reference was saved."""
    refs = Path(user_directory) / "scene_memory" / "character_refs"
    if not refs.is_dir():
        return False
    from . import manual_refs, reference_jobs
    seen_path = refs / ".seen.json"
    with _LOCK:
        try:
            seen = json.loads(seen_path.read_text(encoding="utf-8")) if seen_path.is_file() else {}
            if not isinstance(seen, dict):
                raise ValueError("not an object")
        except (OSError, ValueError):
            log.exception("Could not read %s; syncing from scratch", seen_path)
            seen = {}
        paths = {}

        def store(path):
            sha, stored = reference_jobs.store_asset(user_directory, path.read_bytes())
            paths[sha] = stored
            return sha
        synced = manual_refs.sync_manual(refs, {row["name"]: row for row in rows}, store,
                                         lambda name, ref: set_reference(user_directory, name, ref), seen)
        if synced:
            seen_path.write_text(json.dumps(seen), encoding="utf-8")
    if synced:
        jobs = [(name, seen[name], paths[seen[name]]) for name in synced]
        threading.Thread(target=reference_jobs.describe_manual, args=(user_directory, jobs), daemon=True).start()
    return bool(synced)


def _mentions(text, name):
    name = name.strip()
    return re.finditer(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text, re.I) if name else ()


def sheet_for(idea, characters):
    """Brief text for every character the idea names, or '' when it names none."""
    return writer_input_for(idea, characters)[0]


def writer_input_for(idea, characters):
    """Return the writer's sheet and the recipe evidence from its earliest mentioned reference."""
    matched = []
    for row in characters:
        names = [row["name"], *(alias for alias in row.get("aliases") or () if isinstance(alias, str))]
        spans = sorted({match.span() for name in names for match in _mentions(idea, name)})
        if spans:
            matched.append((row, names, spans))
    if not matched:
        return "", {}

    requests = _request_scopes(idea, (span for _, _, spans in matched for span in spans))
    lines, owners = [], []
    for row, names, spans in matched:
        reference = _mapping(row.get("reference"))
        outfits = _mapping(row.get("outfits"))
        canon, series = _identity(row, names, reference, outfits)
        style = reference.get("style")
        style_tags = reference.get("style_tags")
        lines.append(_sheet_line(row, names, reference, outfits, [requests[start] for start, _ in spans], canon, series))
        fields = {"canon_tag": canon} if canon else {}
        if isinstance(style, dict):
            fields["style"] = style.copy()
        if isinstance(style_tags, list):
            fields["style_tags"] = style_tags.copy()
        if fields:  # a reference holding only a look must not hide another character's canon tag
            owners.append((not reference, spans[0][0], fields))
    fields = min(owners, key=lambda owner: owner[:2])[2] if owners else {}
    pictured = any(_reference_look(_mapping(row.get("reference")))[0] for row, _, _ in matched)
    PICTURE_RULE = (", except that a reference look (taken from the character's picture) decides hair, eyes, makeup, piercings "
                    "and body over any other appearance wording" if pictured else "")
    sheet = ("\nCharacter sheet. Every tag and look tag that agrees with the request or fills a gap must appear as written. "
             "Use the supplied name and series tags, then hair, eyes and the outfit pieces when provided. "
             "Copy each character name exactly as spelled in the sheet, in the tags and in the sentence. "
             "Use the request first for each character's appearance" + PICTURE_RULE + ". For clothing, follow the request first, then the outfit line. "
             "Use clothing details from other fields only when compatible with that outfit.\n")
    return sheet + "\n".join(lines) + "\n", fields


def drop_card_looks(idea, looks, rows):
    """idea with the card line of every person who has a look from a picture cut down to the bare name: the picture decides."""
    for name, line in looks.items():
        row = _find(rows, name)
        if row and _reference_look(_mapping(row.get("reference")))[0] and line:
            idea = idea.replace(line, name, 1)
    return idea


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _text(value):
    return value if isinstance(value, str) and value.strip() else ""


def _terms(value):
    if isinstance(value, str):
        value = value.split(",")
    return [part.strip() for part in value if _text(part)] if isinstance(value, (list, tuple)) else []


def _term_key(value):
    return " ".join(value.casefold().replace("_", " ").split())


def _identity(row, names, reference, outfits):
    canon = _mapping(reference.get("canon"))
    if tag := _text(canon.get("character_tag")):
        return tag, _text(canon.get("series_tag"))
    imported = _mapping(reference.get("imported"))
    if reference.get("canon_suggestion") or imported.get("canon") or imported.get("canon_suggestion"):
        return "", ""
    card_text = " ".join(_text(value) for value in (row.get("tags"), row.get("look"), *outfits.values(), row.get("traits")))
    try:
        match = character_lookup.lookup(names, card_text, tagger.MODELS_DIR)
    except Exception:
        log.warning("Canon tag lookup failed for %s; writing without a canon tag", names, exc_info=True)
        return "", ""
    return (match["tag"], "") if match and match["status"] == "canon" else ("", "")


def _request_scopes(idea, spans):
    """Scope an outfit request to its named subject or group of coordinated names."""
    groups = []
    for start, end in sorted(set(spans)):
        if groups:
            starts, last_end = groups[-1]
            if start < last_end or _JOINED_SUBJECTS.fullmatch(idea[last_end:start]):
                starts.append(start)
                groups[-1] = (starts, max(last_end, end))
                continue
        groups.append(([start], end))

    scopes = {}
    previous_end = 0
    for index, (starts, end) in enumerate(groups):
        leading = _CLAUSE_BREAK.split(idea[previous_end:starts[0]])
        next_start = groups[index + 1][0][0] if index + 1 < len(groups) else len(idea)
        scope = _CLAUSE_BREAK.split(idea[end:next_start], maxsplit=1)[0]
        if (index == 0 or len(leading) > 1) and _LEADING_OUTFIT.fullmatch(leading[-1]):
            scope = leading[-1] + scope
        scopes.update(dict.fromkeys(starts, scope))
        previous_end = end
    return scopes


def _reference_look(reference):
    look = _mapping(reference.get("look"))
    imported = _mapping(reference.get("imported"))
    description = reference.get("description")
    edited_look = "look" in imported and reference.get("look") != imported["look"]
    edited_description = "description" in imported and description != imported["description"]
    appearance, clothing = _terms(look.get("appearance")), _terms(look.get("clothing"))
    if not edited_look and (edited_description or not (appearance or clothing)):
        return _legacy_look(description)
    return appearance, clothing


def _legacy_look(description):
    appearance, clothing = [], []
    for term in _terms(description):
        if not CLOTHING.search(term):
            appearance.append(term)
            continue
        parts = _LOOK_CONNECTOR.split(term)
        text = parts[0]
        destination = clothing if CLOTHING.search(text) else appearance
        for separator, fragment in zip(parts[1::2], parts[2::2]):
            target = destination
            if CLOTHING.search(fragment):
                target = clothing
            elif _LOOK_DETAIL.search(fragment):
                target = appearance
            if target is destination:
                text += separator + fragment
            else:
                destination.append(text)
                text, destination = fragment, target
        destination.append(text)
    return appearance, clothing


def _requested_wardrobe(scope):
    """Return an outfit request and exclusion, leaving ambiguous wording to the writer."""
    cue = _WARDROBE_CUE.search(scope)
    if not cue:
        return "", ""
    if cue["bare"]:
        return cue["bare"], ""
    tail = scope[cue.end():]
    negative = re.match(r"(?:no|not|never)\s+(?:(?:a|an|the|her|his|their)\s+)?", tail, re.I)
    phrase = _OBJECT_END.split(tail[negative.end():] if negative else tail, maxsplit=1)[0].strip()
    return ("", phrase) if negative or cue["exclude"] else (phrase, "")


def _series_hints(reference):
    """Read known series wording for classifying look text, without confirming an identity."""
    for record in (reference, _mapping(reference.get("imported"))):
        for field in ("canon", "canon_suggestion"):
            result = record.get(field)
            for candidate in result if isinstance(result, list) else (result,):
                candidate = _mapping(candidate)
                yield _text(candidate.get("series_tag"))
                yield character_lookup.tag_qualifier(_text(candidate.get("character_tag")))


def _sheet_line(row, names, reference, outfits, requests, canon, series):
    parts = [f"{label}: {value}" for label, value in (("canon tag", canon), ("series tag", series)) if value]
    seen = set()

    def add(label, values):
        unique = []
        for value in values:
            key = _term_key(value)
            if key not in seen:
                seen.add(key)
                unique.append(value)
        if unique:
            parts.append(f"{label}: " + ", ".join(unique))

    tags, card_look = _terms(row.get("tags")), _terms(row.get("look"))
    appearance, clothing = _reference_look(reference)
    picture_look = bool(appearance)  # the picture decides over the card's text
    style = _mapping(reference.get("style"))
    skin = _text(style.get("skin_tone")).strip().casefold()
    if skin in STYLE_TERMS["skin_tone"]:
        appearance.extend(STYLE_TERMS["skin_tone"][skin])
    wardrobe = [_requested_wardrobe(request) for request in requests]
    selected = {_term_key(phrase) for phrase, _ in wardrobe if phrase}
    excluded = {_term_key(phrase) for _, phrase in wardrobe if phrase}
    named = next((_terms(pieces) for name, pieces in outfits.items()
                  if name != DEFAULT_OUTFIT and _term_key(name) in selected), [])
    requested = any(_GARMENT_HEAD.search(phrase) for phrase, _ in wardrobe)
    fallback = clothing or _terms(outfits.get(DEFAULT_OUTFIT))
    outfit = named or ([] if requested else [piece for piece in fallback if _term_key(piece) not in excluded])
    identities = {tagger.normalise_name(name) for name in
                  (*names, canon, series, character_lookup.tag_qualifier(canon), *_series_hints(reference))}
    voted_tags = _terms(reference.get("style_tags"))
    style_keys = STYLE_TAG_SET.union(_term_key(tag) for tag in voted_tags)
    card_look = [] if picture_look else [term for term in card_look
                 if tagger.normalise_name(_term_key(term).removeprefix("from ")) not in identities]
    add("tags", tags)
    outfit_keys = {_term_key(piece) for piece in outfit}
    seen.update(outfit_keys)  # Overlapping observations belong on the authoritative outfit line.
    add("reference look", appearance)
    add("look", card_look)
    seen.difference_update(outfit_keys)
    add("outfit", outfit)
    if requested and not named:
        parts.append("use the clothing the request describes")
    differences = _terms(reference.get("differs_from_canon"))
    add("differs from canon", differences)
    card_appearance = any(_term_key(term) not in style_keys and tagger.normalise_name(term) not in identities
                          for term in (*tags, *card_look))
    if not (card_appearance or appearance or outfit or requested or differences):
        parts.append(_UNSPECIFIED)
    add("style tags", voted_tags)

    style_fields = {"rendering": STYLE_TERMS["rendering"], **STYLE_FIELDS}
    known = []
    for field, allowed in style_fields.items():
        value = _text(style.get(field)).strip()
        if value.casefold() in {item.casefold() for item in allowed}:
            known.append(f"{field.replace('_', ' ')}: {value}")
    if known:
        parts.append("styles: " + ", ".join(known))
    version = f" ({row['version']})" if row.get("version") else ""
    return f"- {row['name']}{version}: " + "; ".join(parts)


FIELD_MAX = 1500
_REFERENCE_DETAIL_FIELDS = ("canon", "canon_suggestion", "style_tags", "look", "differs_from_canon")
_LOCK = threading.RLock()  # characters.json is read, changed and rewritten as a whole: one writer at a time


def _locked(function):
    @functools.wraps(function)
    def wrapper(*args, **kwargs):
        with _LOCK:
            return function(*args, **kwargs)
    return wrapper


def _stored(row, field):
    if field == "outfit":
        return (row.get("outfits") or {}).get(DEFAULT_OUTFIT, "")
    return row.get("look" if field == "appearance" else field, "")


def _store(row, field, value):
    if field == "outfit":
        row.setdefault("outfits", {})[DEFAULT_OUTFIT] = value
    else:
        row["look" if field == "appearance" else field] = value


@_locked
def save_character(user_directory, card):
    """Save a card imported from outside (the Janitor bridge); returns the character name.

    A character made by hand (no "imported" marker) is never changed. For an imported one, a field the user
    edited since the last import (stored value differs from the value last imported) is kept, and an empty
    incoming field never blanks a stored one.
    """
    if not isinstance(card, dict) or not isinstance(card.get("name"), str) or not card["name"].strip():
        raise ValueError("A character needs a name.")
    name = card["name"].strip()[:200]
    incoming = {field: card[field].strip()[:FIELD_MAX] for field in ("appearance", "outfit", "traits")
                if isinstance(card.get(field), str) and card[field].strip()}
    path, rows = _rows(user_directory)
    row = _find(rows, name)
    if row is None:
        row = {"name": name, "aliases": [], "tags": "", "look": "", "outfits": {}, "imported": {}, "role": "main"}
        rows.append(row)
    elif not isinstance(row.get("imported"), dict):
        return row["name"]
    if card.get("role") in ("main", "side"):
        row["role"] = card["role"]
    for field, value in incoming.items():
        current = _stored(row, field)
        if not current or current == row["imported"].get(field):
            _store(row, field, value)
            row["imported"][field] = value
    _write(path, rows)
    return row["name"]


def _rows(user_directory):
    path = Path(user_directory) / "scene_memory" / "characters.json"
    rows = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []
    if not isinstance(rows, list):
        raise ValueError(f"{path} must hold a list of characters.")
    return path, rows


def _find(rows, name):
    wanted = name.strip().lower()
    return next((r for r in rows if isinstance(r, dict) and isinstance(r.get("name"), str) and
                 wanted in [r["name"].lower(), *(a.lower() for a in r.get("aliases", []) if isinstance(a, str))]), None)


def _write(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)


@_locked
def set_reference(user_directory, name, ref):
    """Store a picture-based reference on a character: 'saved', 'kept_manual', 'kept_edited', 'curated' or 'unknown'.

    A manual reference is never replaced by an automatic one; a newer automatic one replaces an older automatic one.
    A hand-made character (no "imported" marker) only takes a manual reference. Editing, adding or removing a
    stored description or reference detail keeps the whole reference ('kept_edited').
    """
    path, rows = _rows(user_directory)
    row = _find(rows, name)
    if row is None:
        return "unknown"
    manual = ref["source"] == "manual"
    if not isinstance(row.get("imported"), dict) and not manual:
        return "curated"
    old = row.get("reference") or {}
    if old.get("source") == "manual" and not manual:
        return "kept_manual"
    previous = old.get("imported") or {}
    missing = object()
    old_style = old.get("style", missing)
    # Older imports saved style without a snapshot. New snapshots use null for a styleless import.
    imported_style = previous.get("style", old_style)
    if "style" in previous and imported_style is None:
        imported_style = missing
    fields = ("description", "art_style", *_REFERENCE_DETAIL_FIELDS)
    if old_style != imported_style or any(old.get(field, missing) != previous.get(field, missing) for field in fields):
        return "kept_edited"
    imported = {"description": ref["description"], "art_style": ref["art_style"]}
    imported.update({field: ref[field] for field in _REFERENCE_DETAIL_FIELDS if ref.get(field) is not None})
    if isinstance(ref.get("style"), dict):
        imported["style"] = ref["style"]
    metadata = {key: ref[key] for key in ("sha256", "source", "source_url", "model")}
    row["reference"] = {**metadata, **imported, "imported": {"style": None, **imported}}
    _write(path, rows)
    return "saved"

"""Style picker: the checkpoint and up to three LoRAs that fit a reference look, in milliseconds, no model run.

Candidates are limited to one image family (anima, moss, krea): the caller's, or, when it names none, the family whose
previews are closest by style vector (choose_family: the mean of a family's top three cosines, a small nudge for Krea
on realistic tags, and a near tie keeps the default family). Checkpoints and role-"style" LoRAs are ranked by the
cosine of the reference's style vector with the entry's preview vector (or with one of its good-render samples);
when either vector is missing the rank falls back to tag overlap (artist + general tags, plus triggers and
style_family words) with a flat bonus when the reference's artist tag matches the entry. A "character" LoRA is added
when its file name or a trigger holds all the words of a character tag of the look. Strengths and triggers come from
the index (which got them from model_settings.json). Past scores add a small bonus (HISTORY_WEIGHT x the average
total of past renders that used that entry); it can break near ties but never overturns a clear difference.
The same inputs always give the same answer (ties go to the file name).
"""
import re
from pathlib import Path

from .reference_look import cosine
from .tagger import normalise_name

HISTORY_WEIGHT = 0.1
ARTIST_MATCH = 0.5
DEFAULT_STRENGTH = 0.6
DEFAULT_FAMILY = "anima"
FAMILY_MARGIN = 0.05  # another family's score must be this much higher than the default's before it is chosen
FAMILY_TOP = 3  # a family's score is the mean of its top three cosines (its best one when it has fewer entries)
REALISTIC_NUDGE = 0.05  # Krea's score rises by this when the look carries one of REALISTIC_TAGS
# Tags that say the booru tagger sees a photo, 3D render or realistic picture (also what asks for the describer text).
REALISTIC_TAGS = frozenset({"realistic", "photorealistic", "photo (medium)", "3d", "real life"})


def _phrase(text: str) -> str:
    """A trigger as a plain lowercase phrase: '@Some_Artist,' -> 'some artist'."""
    return re.sub(r"\s+", " ", text.lower().lstrip("@").replace("_", " ")).strip(" ,.;")


def _trigger_terms(entry: dict) -> set[str]:
    terms = {_phrase(trigger) for trigger in entry["triggers"]}
    if entry["style_family"].startswith("artist-"):
        terms.add(entry["style_family"][len("artist-"):].replace("-", " "))
    return terms - {""}


def _tag_overlap(look: dict, entry: dict) -> float:
    entry_tags = [entry["tags"], *(sample.get("tags") or {} for sample in entry["samples"])]
    artists = {tag for tags in entry_tags for tag in tags.get("artist", [])} | _trigger_terms(entry)
    have = artists | {tag for tags in entry_tags for tag in tags.get("general", [])}
    wanted = set(look["tags"]["artist"]) | set(look["tags"]["general"])
    score = len(wanted & have) / len(wanted | have) if wanted | have else 0.0
    return score + (ARTIST_MATCH if set(look["tags"]["artist"]) & artists else 0.0)


def _vector_similarity(look: dict, entry: dict) -> float | None:
    """Best cosine of the look's style vector with the entry's preview vector or one of its samples; None without any."""
    vectors = [entry["style_vec"], *(sample.get("style_vec") for sample in entry["samples"])]
    sims = [sim for vec in vectors if (sim := cosine(look["style_vec"], vec)) is not None]
    return max(sims) if sims else None


def _similarity(look: dict, entry: dict) -> float:
    sim = _vector_similarity(look, entry)
    return _tag_overlap(look, entry) if sim is None else sim


def choose_family(look: dict, index: dict, default: str = DEFAULT_FAMILY, families=None,
                  margin: float = FAMILY_MARGIN) -> tuple[str, str]:
    """(family, reason): the family whose entries' previews (or good renders) are closest to the look by style vector.
    Any checkpoint or LoRA counts as evidence: its preview was drawn by that family's model. A family's score is the
    mean of its top FAMILY_TOP cosines (its best one when it has fewer entries), so a big family does not win by size
    alone; Krea gets REALISTIC_NUDGE more when the look carries a realistic, photo or 3d tag. The default family stays
    unless another is at least `margin` higher, and when the default or the look has no vector to compare.
    `families` limits who competes."""
    default = default.casefold()
    allowed = None if families is None else {family.casefold() for family in families}
    found: dict[str, list[tuple[float, str]]] = {}
    for entry in sorted(index["entries"].values(), key=lambda e: e["name"]):
        if allowed is not None and entry["family"] not in allowed:
            continue
        sim = _vector_similarity(look, entry)
        if sim is not None:
            found.setdefault(entry["family"], []).append((sim, entry["name"]))
    nudge = {"krea": REALISTIC_NUDGE} if REALISTIC_TAGS & set(look["tags"]["general"]) else {}
    score: dict[str, float] = {}
    best: dict[str, str] = {}
    for family, rows in found.items():
        rows.sort(key=lambda row: (-row[0], row[1]))
        top = rows[:FAMILY_TOP]
        mean = sum(sim for sim, _ in top) / len(top) if len(rows) >= FAMILY_TOP else rows[0][0]
        score[family], best[family] = mean + nudge.get(family, 0.0), rows[0][1]
    if not score:
        return default, f"family {default}: kept, no style vector to compare"
    if default not in score:
        return default, f"family {default}: kept, none of its entries has a style vector to compare"
    top = min(score, key=lambda family: (-score[family], family))
    note = f" (+{REALISTIC_NUDGE} realistic tag)" if top in nudge else ""
    if top != default and score[top] - score[default] >= margin:
        return top, (f"family {top}: {score[top]:.2f}{note} against {default} {score[default]:.2f} "
                     f"(margin {margin}; best {best[top]})")
    if top != default:
        return default, (f"family {default}: kept, {top} ({score[top]:.2f}{note}) is not {margin} higher "
                         f"than {default} {score[default]:.2f}")
    return default, f"family {default}: {score[default]:.2f} (best {best[default]})"


def _history_bonus(history) -> dict[str, float]:
    totals: dict[str, list[float]] = {}
    for row in history:
        total = (row.get("scores") or {}).get("total")
        if total is None:
            continue
        used = [row.get("model"), *((lora["name"] if isinstance(lora, dict) else lora) for lora in row.get("loras") or [])]
        for name in {name for name in used if name}:
            totals.setdefault(name, []).append(total)
    return {name: HISTORY_WEIGHT * sum(values) / len(values) for name, values in totals.items()}


def _ranked(look: dict, entries: list[dict], bonus: dict[str, float]) -> list[tuple[float, float, dict]]:
    """(similarity + history bonus, history bonus, entry), best first; entries with no similarity are left out."""
    scored = [(sim + bonus.get(entry["name"], 0.0), bonus.get(entry["name"], 0.0), entry)
              for entry in entries if (sim := _similarity(look, entry)) > 0]
    return sorted(scored, key=lambda item: (-item[0], item[2]["name"]))


def _character_loras(look: dict, loras: list[dict], limit: int) -> list[tuple[dict, str]]:
    found: list[tuple[dict, str]] = []
    for tag in look["tags"]["character"]:
        words = set(normalise_name(tag).split())
        for entry in loras:
            names = [Path(entry["name"]).stem, *(_phrase(trigger) for trigger in entry["triggers"])]
            if (words and entry["role"] == "character" and all(entry is not other for other, _ in found)
                    and any(words <= set(normalise_name(name).split()) for name in names)):
                found.append((entry, tag))
    return found[:limit]


def _lora(entry: dict) -> dict:
    strength = entry["strength"] if entry["strength"] is not None else DEFAULT_STRENGTH
    return {"name": entry["name"], "strength": strength, "triggers": list(entry["triggers"])}


def pick(look: dict, family: str | None, index: dict, history=(), max_loras: int = 3, *,
         default: str = DEFAULT_FAMILY, families=None) -> dict:
    """{family, model, loras:[{name, strength, triggers}], reasons:[str]} for a reference look.

    `index` is style_library.load(...); `history` is the rows of auto_score.load(...). A given `family` is kept and the
    pick stays inside it. With family None the look decides it (choose_family, `default` and `families` as there) and
    the first reason says why. model is None when no checkpoint of the family has any similarity (the caller keeps its
    own). At most (max_loras + 1) // 2 character LoRAs come first, then the best style LoRAs, max_loras in all.
    """
    reasons: list[str] = []
    if family is None:
        family, why = choose_family(look, index, default, families)
        reasons.append(why)
    family = family.casefold()
    entries = sorted((e for e in index["entries"].values() if e["family"] == family), key=lambda e: e["name"])
    bonus = _history_bonus(history)

    def why(sim_with_bonus: float, extra: float) -> str:
        return f"similarity {sim_with_bonus - extra:.2f}" + (f" (+{extra:.2f} from past scores)" if extra else "")

    checkpoints = _ranked(look, [e for e in entries if e["kind"] == "checkpoint"], bonus)
    model = checkpoints[0][2]["name"] if checkpoints else None
    reasons.append(f"model {model}: {why(checkpoints[0][0], checkpoints[0][1])}" if checkpoints
                   else f"no {family} checkpoint matched the look; keep the current checkpoint")

    loras = [e for e in entries if e["kind"] == "lora"]
    chosen = []
    for entry, tag in _character_loras(look, loras, (max_loras + 1) // 2):
        chosen.append(_lora(entry))
        reasons.append(f"character LoRA {entry['name']}: matches the character tag '{tag}'")
    for score, extra, entry in _ranked(look, [e for e in loras if e["role"] == "style"], bonus):
        if len(chosen) >= max_loras:
            break
        chosen.append(_lora(entry))
        reasons.append(f"style LoRA {entry['name']}: {why(score, extra)}")
    return {"family": family, "model": model, "loras": chosen, "reasons": reasons}

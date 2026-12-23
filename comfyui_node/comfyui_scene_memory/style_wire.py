"""Glue between the chat render path and the style modules (reference_look, style_library, style_pick, auto_score).

Before the writer: plan_style(idea, ...) finds the scene's main character that has a stored reference picture, reads its
look (cached), picks the family (when the caller fixes none), the checkpoint and LoRAs that fit it, and builds the
<<LOOK>> block for the writer brief. A picture the booru tagger reads poorly (realistic, 3D, in-between, or a family
that is not anime) also gets a short text from the local vision model, once, in a background thread (style_describe): the
turn that first sees the picture goes on with the tags, later turns carry the text. Nothing here touches the
GPU: the tagger, the style embedder and the describer run on the CPU.
After the render: save_pending(...) when the recipe is planned, then on_render_complete(...) scores the finished picture
against the reference in a background thread (never delaying the reply), records it in auto_scores.jsonl and adds a
good render to the style index as a sample; rate_render(...) adds the user's rating as stars to the same row.
build_index(...) builds or refreshes the style index (see also build_style_index.py).
"""
import functools
import json
import logging
import os
import re
import threading
from pathlib import Path

from . import auto_score, reference_look, style_library, style_pick

log = logging.getLogger(__name__)

HIGH_SCORE = 0.75  # a render at or above this total joins the style index as a sample
LOOK_WORDS = 60  # the describer text is cut to this many words in the brief
LOOK_TAGS = 12  # key look tags (hair, eyes, body) in the brief
# The booru tagger reads these pictures poorly, so the vision model describes them once, in the background: a
# realistic, photo or 3D tag (style_pick.REALISTIC_TAGS), or hardly any general tags, or a family that is not anime.
LOW_TAGS = 8  # fewer general tags than this means the tagger found little to say
_DESCRIBE_FAILED: set[str] = set()  # pictures whose description failed in this run: not asked again until a restart
_DESCRIBERS: dict[str, threading.Thread] = {}  # picture hash -> its describer thread (running or finished)
_DESCRIBE_LOCK = threading.Lock()
LOOK_RULE = ("Reference picture of the main character (the picture decides hair, eyes and art style; "
             "the request decides outfit, pose and setting; write every trigger word exactly as given):")


def _root(user_directory) -> Path:
    return Path(user_directory) / "scene_memory"


def main_reference(idea: str, characters: list[dict], assets: Path) -> dict | None:
    """{name, sha256, path} of the earliest-mentioned character (name or alias, whole word) whose reference
    picture is stored in the asset folder (<sha256>.<ext>); None when no such character is mentioned."""
    best = None
    for row in characters:
        reference = row.get("reference")
        sha = reference.get("sha256") if isinstance(reference, dict) else None
        path = next(iter(sorted(Path(assets).glob(f"{sha}.*"))), None) if isinstance(sha, str) and sha else None
        if path is None:
            continue
        for name in (row["name"], *(a for a in row.get("aliases") or () if isinstance(a, str))):
            match = re.search(r"(?<!\w)" + re.escape(name.strip()) + r"(?!\w)", idea, re.I) if name.strip() else None
            if match and (best is None or match.start() < best[0]):
                best = (match.start(), {"name": row["name"], "sha256": sha, "path": path})
    return best[1] if best else None


def look_block(look: dict, loras: list[dict]) -> str:
    """The <<LOOK>> slot of the writer brief ('' when there is nothing to say). Format, one line each, empty lines left out:
        <<LOOK>>
        character: <up to 2 character tags, comma separated>
        look: <up to 12 hair/eye/body tags, comma separated>
        picture: <describer text, first 60 words>
        triggers: <trigger words of the picked LoRAs, comma separated, no repeats>
        <</LOOK>>
    """
    tags = look["tags"]
    triggers = list(dict.fromkeys(t for lora in loras for t in lora["triggers"]))
    fields = [("character", ", ".join(tags["character"][:2])),
              ("look", ", ".join([t for t in tags["general"] if auto_score.IDENTITY_WORDS & set(t.split())][:LOOK_TAGS])),
              ("picture", " ".join((look.get("describer") or "").split()[:LOOK_WORDS])),
              ("triggers", ", ".join(triggers))]
    lines = [f"{name}: {value}" for name, value in fields if value]
    return "\n".join(["<<LOOK>>", *lines, "<</LOOK>>"]) if lines else ""


def _installed(loras: list[dict], installed: list[str] | None) -> tuple[list[dict], list[str]]:
    """The picked LoRAs spelled as ComfyUI lists them, and a reason for each one that is not installed."""
    if installed is None:
        return loras, []
    spelled = {name.replace("\\", "/"): name for name in installed}
    kept = [{**lora, "name": spelled[lora["name"].replace("\\", "/")]} for lora in loras if lora["name"].replace("\\", "/") in spelled]
    return kept, [f"skipped {lora['name']}: not installed" for lora in loras if lora["name"].replace("\\", "/") not in spelled]


def _embedder():
    """The CSD style embedder on the CPU, or None when its file is missing or does not load (style_embed logs that):
    the look then has no vector and the picker uses tags."""
    from . import style_embed  # imports torch, which ComfyUI already holds
    return style_embed.default_embedder()


def default_analyze(user_directory):
    return functools.partial(reference_look.analyze, user_directory=user_directory, embedder=_embedder())


def default_describe():
    """The picture describer (style_describe: local vision model on the CPU)."""
    from . import style_describe
    return style_describe.describe


def wants_describer(look: dict, family: str) -> bool:
    """True when the booru tags alone are a poor account of the picture: a family that is not anime, a realistic, photo
    or 3D tag, or hardly any general tags."""
    general = look["tags"]["general"]
    return family != "anima" or bool(style_pick.REALISTIC_TAGS & set(general)) or len(general) < LOW_TAGS


def _describe(sha: str, path, analyze, describe) -> None:
    """The describer thread: analyze() asks the vision model and writes the text into the look cache. A failure is one
    log line, and that picture is not asked again until a restart."""
    try:
        analyze(path, describer=describe or default_describe())
    except (OSError, ValueError, RuntimeError) as exc:
        _DESCRIBE_FAILED.add(sha)
        log.warning("No describer text for %s (%s); the tags and the style vector go alone.", Path(path).name, exc)


def _described(look: dict, path, family: str, analyze, describe) -> dict:
    """The look as it is now. A picture the tagger reads poorly that has no describer text yet gets its description
    started in a background thread (a minute on the CPU): this turn goes on with the tags, later turns find the text in
    the look cache. Never a second thread for a picture whose first is still running, and never again after a failure."""
    sha = look["sha256"]
    if look.get("describer") or not wants_describer(look, family):
        return look
    with _DESCRIBE_LOCK:
        running = _DESCRIBERS.get(sha)
        if sha in _DESCRIBE_FAILED or (running is not None and running.is_alive()):
            return look
        _DESCRIBERS[sha] = threading.Thread(target=_describe, args=(sha, path, analyze, describe), daemon=True,
                                            name="style-describe")
        _DESCRIBERS[sha].start()
    return look


def plan_style(idea: str, family: str | None, user_directory, *, rows=None, analyze=None, installed=None,
               describe=None, families=None, default: str = style_pick.DEFAULT_FAMILY) -> dict | None:
    """The style plan for a chat scene, or None when no mentioned character has a stored reference picture (or its
    look cannot be read): the existing planner then decides alone.
    {ref, look, family, pick, model, adapters:[{file, strength}], block}; model/adapters are empty when the index has no
    match. `family` fixes the family; None lets the picture choose among `families` (all when None), `default` on a near
    tie. `describe(path)` is the describer (default style_describe), started (in the background) only for pictures wants_describer names."""
    if rows is None:
        from . import characters
        rows = characters.load_characters(user_directory)
    ref = main_reference(idea, rows, _root(user_directory) / "assets")
    if ref is None:
        return None
    analyze = analyze or default_analyze(user_directory)
    try:
        look = analyze(ref["path"])
    except (OSError, ValueError, RuntimeError) as exc:
        log.warning("Style pick skipped: no look for the reference of %s (%s).", ref["name"], exc)
        return None
    index = style_library.load(_root(user_directory) / "style_index.json")
    if index["entries"]:
        history = auto_score.current(auto_score.load(_root(user_directory) / "auto_scores.jsonl"))
        picked = style_pick.pick(look, family, index, history, default=default, families=families)
    else:
        picked = {"family": (family or default).casefold(), "model": None, "loras": [],
                  "reasons": ["no style index yet; the planner decides"]}
    look = _described(look, ref["path"], picked["family"], analyze, describe)
    loras, skipped = _installed(picked["loras"], installed)
    picked = {**picked, "loras": loras, "reasons": [*picked["reasons"], *skipped]}
    return {"ref": ref, "look": look, "family": picked["family"], "pick": picked, "model": picked["model"],
            "adapters": [{"file": lora["name"], "strength": lora["strength"]} for lora in loras],
            "block": look_block(look, loras)}


def _write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, path)


def save_pending(user_directory, recipe_id: str, data: dict) -> None:
    """Remember what a planned render should be scored against: {ref_sha, ref_path, model, loras:[{name, strength}], prompt}."""
    _write_json(_root(user_directory) / "style_pending" / f"{recipe_id}.json", data)


def _add_sample(user_directory, output_directory, row: dict, analyze) -> None:
    index_path = _root(user_directory) / "style_index.json"
    known = style_library.load(index_path)["entries"]
    names = [name for name in [row["model"], *(lora["name"] for lora in row["loras"] or [])] if name in known]
    if names:
        style_library.add_sample(index_path, names, Path(output_directory) / row["render_path"], row["scores"]["total"], analyze)


def score_pending(user_directory, output_directory, recipe_id: str, images: list[str], *, analyze=None) -> dict | None:
    """Score the first finished image of a recipe against its reference and record it (None: nothing pending, no
    image, or a picture that cannot be read, which is logged). The pending note is used up, so a repeat does nothing."""
    pending = _root(user_directory) / "style_pending" / f"{recipe_id}.json"
    claimed = pending.with_suffix(".claimed")
    try:
        os.replace(pending, claimed)
    except FileNotFoundError:
        return None
    try:
        if not images:
            return None
        note = json.loads(claimed.read_text(encoding="utf-8"))
        analyze = analyze or default_analyze(user_directory)
        scores = auto_score.score(analyze(note["ref_path"]), analyze(Path(output_directory) / images[0]))
        row = {"ref_sha": note["ref_sha"], "render_path": images[0], "model": note["model"], "loras": note["loras"],
               "prompt": note["prompt"], "scores": scores, "stars": None}
        auto_score.record(_root(user_directory) / "auto_scores.jsonl", row)
        if scores["total"] is not None and scores["total"] >= HIGH_SCORE:
            _add_sample(user_directory, output_directory, row, analyze)
        return auto_score.load(_root(user_directory) / "auto_scores.jsonl")[-1]
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        log.warning("Auto score of %s skipped: %s", recipe_id, exc)
        return None
    finally:
        claimed.unlink(missing_ok=True)


def on_render_complete(user_directory, output_directory, recipe_id: str, images: list[str], *, analyze=None):
    """Called when a recipe's render is finished and reported: scores it in a background thread when it has a pending
    note. Returns the started thread, or None. Never waits for the score."""
    if not images or not (_root(user_directory) / "style_pending" / f"{recipe_id}.json").is_file():
        return None
    thread = threading.Thread(target=score_pending, args=(user_directory, output_directory, recipe_id, images),
                              kwargs={"analyze": analyze}, daemon=True, name="style-auto-score")
    thread.start()
    return thread


def stars_from_rating(rating) -> float:
    """The app rates 1-10, the score uses 1-5 stars: half, never below 1."""
    return max(1.0, rating / 2)


def rate_render(user_directory, output_directory, render_path: str, rating, *, analyze=None) -> dict | None:
    """Add the user's 1-10 rating as stars to the scored row of render_path (None: no such row, or the rating was
    cleared). A row that reaches HIGH_SCORE joins the style index as a sample."""
    if rating is None:
        return None
    row = auto_score.rate(_root(user_directory) / "auto_scores.jsonl", render_path, stars_from_rating(rating))
    if row is not None and row["scores"]["total"] is not None and row["scores"]["total"] >= HIGH_SCORE:
        try:
            _add_sample(user_directory, output_directory, row, analyze or default_analyze(user_directory))
        except (OSError, ValueError, RuntimeError) as exc:
            log.warning("Could not add %s to the style index: %s", render_path, exc)
    return row


SAMPLE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")


def import_samples(user_directory, analyze=None) -> dict:
    """Import the example pictures the user put in style_samples/<checkpoint file stem>/ as samples of that model
    (score 1.0), and rewrite the README listing the valid folder names. Pictures already imported are skipped, a folder
    that matches no checkpoint in the index gets one warning naming the valid folders. Only that folder is read.
    Returns {added, skipped, unknown:[folder names]}."""
    folder, index_path = _root(user_directory) / "style_samples", _root(user_directory) / "style_index.json"
    entries = style_library.load(index_path)["entries"]
    models = {Path(name).stem.casefold(): name for name, entry in entries.items() if entry["kind"] == "checkpoint"}
    names = sorted({Path(name).stem for name in models.values()}, key=str.casefold)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "README.txt").write_text(
        "Put 2-4 example pictures (jpg, png or webp) of a model in a folder named exactly like the model file without\n"
        "its extension, then run build_style_index.py. Use only pictures you chose, not past renders.\n"
        "Folder names to use:\n" + "\n".join(names) + "\n", encoding="utf-8")
    result = {"added": 0, "skipped": 0, "unknown": []}
    for sub in sorted(path for path in folder.iterdir() if path.is_dir()):
        name = models.get(sub.name.casefold())
        if name is None:
            result["unknown"].append(sub.name)
            log.warning("style_samples folder %r matches no model; valid folder names: %s", sub.name, ", ".join(names))
            continue
        done = {sample["image"] for sample in entries[name]["samples"]}
        for picture in sorted(sub.iterdir()):
            if picture.suffix.lower() not in SAMPLE_EXTENSIONS:
                continue
            if str(picture) in done:
                result["skipped"] += 1
                continue
            analyze = analyze or default_analyze(user_directory)
            style_library.add_sample(index_path, name, picture, 1.0, analyze)
            result["added"] += 1
    return result


def build_index(user_directory, loras_dir, models_dir, *, analyze=None) -> dict:
    """Build or refresh user/scene_memory/style_index.json from model_settings.json and the preview pictures next to
    the model files. Unchanged previews are skipped, so a repeat is quick. Returns the index."""
    sheet = _root(user_directory) / "model_settings.json"
    try:
        settings = json.loads(sheet.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"model_settings.json not found at {sheet}") from exc
    entries = style_library.entries_from_settings(settings, loras_dir, models_dir)
    return style_library.build(_root(user_directory) / "style_index.json", entries, analyze or default_analyze(user_directory))

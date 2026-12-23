"""Image ratings with the context the Teacher needs. The rating itself stays in `outputs.rating` (the existing
review store); this module adds the prompt/recipe/model/LoRA/seed it was given for, plus replaced values."""
import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS rating_context(
  image_name TEXT NOT NULL, subfolder TEXT NOT NULL, recipe_id TEXT, prompt TEXT, negative TEXT, profile TEXT,
  checkpoint TEXT, model_b TEXT, loras_json TEXT, seed TEXT, note TEXT, created_at TEXT, updated_at TEXT,
  PRIMARY KEY(subfolder,image_name));
CREATE TABLE IF NOT EXISTS rating_history(
  id INTEGER PRIMARY KEY, image_name TEXT NOT NULL, subfolder TEXT NOT NULL, rating INTEGER, replaced_at TEXT);
"""
FIELDS = ("recipe_id", "prompt", "negative", "profile", "checkpoint", "model_b", "loras_json", "seed")
RECIPE_ID = re.compile("[0-9a-f]{32}")


class RatingError(ValueError):
    """The request is malformed or the score is outside 1-10."""


class UnknownImage(LookupError):
    """No saved image matches the request."""


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _score(value):
    if value is not None and (type(value) is not int or not 1 <= value <= 10):
        raise RatingError("Use a rating from 1 to 10.")
    return value


def _text(value, limit=100_000):
    if value is not None and (not isinstance(value, str) or len(value) > limit):
        raise RatingError("Text fields must be strings of reasonable length.")
    return value


def _split(file):
    folder, _, name = file.rpartition("/")
    return name, folder


def _join(name, subfolder):
    return f"{subfolder}/{name}" if subfolder else name


def _recipe_context(recipe, model_b=None):
    second = model_b or recipe.get("second_model")
    if isinstance(second, dict):
        second = second.get("model")
    seed = recipe.get("seed")
    return {"recipe_id": recipe.get("id"), "prompt": recipe.get("positive"), "negative": recipe.get("negative"),
            "profile": recipe.get("profile_id"), "checkpoint": recipe.get("checkpoint"), "model_b": second or None,
            "loras_json": json.dumps(recipe.get("stack", [])), "seed": None if seed is None else str(seed)}


def _read_recipe(recipes_dir, identity):
    if recipes_dir is None or not isinstance(identity, str) or not RECIPE_ID.fullmatch(identity):
        return None
    try:
        return json.loads((recipes_dir/f"{identity}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _run_context(db, run, recipes_dir):
    """What the routing run knows. Facts it does not hold stay None."""
    row = db.execute("SELECT profile,checkpoint,original,effective,stack,seed FROM runs WHERE id=?", (run,)).fetchone()
    if row is None:
        return {}
    recipe = _read_recipe(recipes_dir, run)
    context = {"recipe_id": run if recipe else None, "prompt": row[3] or row[2], "negative": None,
               "profile": row[0], "checkpoint": row[1], "model_b": None, "loras_json": row[4],
               "seed": None if row[5] is None else str(row[5])}
    if recipe:
        context.update({key: value for key, value in _recipe_context(recipe).items() if value is not None})
    return context


def _upsert_context(db, name, subfolder, context, note, now):
    existing = db.execute("SELECT 1 FROM rating_context WHERE subfolder=? AND image_name=?", (subfolder, name)).fetchone()
    if existing is None:
        db.execute("INSERT INTO rating_context(image_name,subfolder,note,created_at,updated_at) VALUES(?,?,?,?,?)",
                   (name, subfolder, note, now, now))
    sets = {key: value for key, value in context.items() if value is not None}
    if note is not None:
        sets["note"] = note
    sets["updated_at"] = now
    db.execute(f"UPDATE rating_context SET {','.join(f'{key}=?' for key in sets)} WHERE subfolder=? AND image_name=?",
               (*sets.values(), subfolder, name))


def apply_rating(db, rating, recipes_dir=None):
    """Store one rating on an open routing connection. Returns the stored score (None clears it)."""
    if not isinstance(rating, dict):
        raise RatingError("Send a JSON object.")
    if "rating" not in rating:
        raise RatingError("Missing rating.")
    score = _score(rating["rating"])
    note, model_b = _text(rating.get("note"), 1500), _text(rating.get("model_b"), 500)
    if "image_name" in rating:
        name, subfolder = rating["image_name"], (rating.get("subfolder") or "")
        if not isinstance(name, str) or not isinstance(subfolder, str) or not name or "/" in name or "\\" in name:
            raise RatingError("Send the image file name without a folder, and the folder as subfolder.")
        subfolder = subfolder.replace("\\", "/").strip("/")
        row = db.execute("SELECT run,node,batch,rating FROM outputs WHERE file=?", (_join(name, subfolder),)).fetchone()
    else:
        try:
            keys = (rating["run"], rating["node"], rating["batch"])
        except KeyError as exc:
            raise RatingError("Send image_name or run, node and batch.") from exc
        if not (isinstance(keys[0], str) and isinstance(keys[1], str) and type(keys[2]) is int):
            raise RatingError("run and node are text, batch is a whole number.")
        row = db.execute("SELECT run,node,batch,rating,file FROM outputs WHERE run=? AND node=? AND batch=?", keys).fetchone()
        name, subfolder = _split(row["file"]) if row else (None, None)
    if row is None:
        raise UnknownImage("No saved image matches.")
    now = _now()
    old = row["rating"]
    if old is not None and old != score:
        db.execute("INSERT INTO rating_history(image_name,subfolder,rating,replaced_at) VALUES(?,?,?,?)",
                   (name, subfolder, old, now))
    db.execute("UPDATE outputs SET rating=? WHERE run=? AND node=? AND batch=?", (score, row["run"], row["node"], row["batch"]))
    recipe = _read_recipe(recipes_dir, rating.get("recipe_id"))
    context = _recipe_context(recipe, model_b) if recipe else _run_context(db, row["run"], recipes_dir)
    if model_b and not recipe:
        context["model_b"] = model_b
    _upsert_context(db, name, subfolder, context, note, now)
    return score


def record_rating(db_path, rating, recipes_dir=None):
    """Upsert the rating of `image_name` (or an old-style run/node/batch). The replaced value moves to history."""
    with closing(sqlite3.connect(db_path, timeout=30)) as db:
        db.row_factory = sqlite3.Row
        db.executescript(SCHEMA)
        with db:
            return apply_rating(db, rating, recipes_dir)


def migrate(db, recipes_dir=None):
    """Give every rating made before this module a context row from its run. Returns how many were added."""
    rows = db.execute("""SELECT o.run,o.file FROM outputs o WHERE o.rating IS NOT NULL AND NOT EXISTS(
        SELECT 1 FROM rating_context c WHERE o.file = CASE WHEN c.subfolder='' THEN c.image_name
        ELSE c.subfolder||'/'||c.image_name END)""").fetchall()
    for row in rows:
        name, subfolder = _split(row["file"])
        _upsert_context(db, name, subfolder, _run_context(db, row["run"], recipes_dir), None, _now())
    return len(rows)


def list_ratings(db, low, high, limit):
    """Rated images with their context, newest first, for the Teacher."""
    rows = db.execute("""SELECT o.rating,c.* FROM outputs o JOIN rating_context c
        ON o.file = CASE WHEN c.subfolder='' THEN c.image_name ELSE c.subfolder||'/'||c.image_name END
        WHERE o.rating BETWEEN ? AND ? ORDER BY o.rowid DESC LIMIT ?""", (low, high, limit)).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        try:
            item["loras"] = json.loads(item.pop("loras_json") or "null") or []
        except ValueError:
            item["loras"] = []
        result.append(item)
    return result

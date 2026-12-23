"""Local response archive and conservative, deterministic scene annotation."""

import hashlib
import json
import re
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from . import limits


PROFILES = ["General still", "Anima", "Krea 2", "MOSS-Image", "Wan 2.2", "Other video"]
ALIASES = {
    "location": "setting", "place": "setting", "environment": "setting", "posture": "pose",
    "camera_framing": "framing", "shot_size": "framing", "shot": "framing",
    "color_palette": "palette", "colour_palette": "palette", "light": "lighting",
    "costume": "outfit", "clothing": "outfit", "wardrobe": "outfit", "subject": "character",
    "accessories": "accessory", "jewellery": "jewelry", "headwear": "hat", "glasses": "eyewear",
    "character_name": "identity", "eye_color": "eyes", "occupation": "role",
    "background_props": "set_dressing", "background_prop": "set_dressing", "held_object": "handheld_prop",
    "hand_occupancy": "hand_placement", "hand_use": "hand_placement", "gesture": "hand_placement",
    "wardrobe_set": "outfit", "costume_set": "outfit", "camera_movement": "camera_motion",
    "time_of_day": "time", "art_style": "medium", "camera_angle": "angle",
}
# Only label whole, short, comma-delimited tags with reasonably specific cues.
TAG_RULES = [(key, re.compile(pattern, re.I)) for key, pattern in [
    ("framing", r"(close[- ]up|cowboy shot|wide shot|medium shot|full body|upper body)"),
    ("angle", r"(dutch angle|from above|from below|eye level|overhead view)"),
    ("pose", r"(sitting|seated|standing|kneeling|crouching|lying|leaning)(?: (?:on|against|beside) .+)?"),
    ("lighting", r"(?:(?:soft|warm|cool|neon|natural|window|studio|dim|volumetric|side|rim) )+(?:light|lighting)|backlighting|chiaroscuro|golden hour"),
    ("setting", r"(?:beach|concert stage|office|ferry cabin|train station|bedroom|city street|park|studio|workshop)"),
    ("hair", r"(?:(?:long|short|wavy|straight|curly|black|blonde|silver|red|brown|blue|purple) )+hair"),
    ("time", r"(?:dawn|dusk|daytime|night|sunset|sunrise)"),
    ("weather", r"(?:rain|fog|snow|overcast|drizzle|clear sky)"),
    ("outerwear", r"(?:[\w-]+ ){0,5}(?:coat|raincoat|jacket|blazer|cardigan|parka)"),
    ("shoes", r"(?:[\w-]+ ){0,5}(?:boots|shoes|loafers|sneakers|sandals)"),
    ("eyewear", r"(?:[\w-]+ ){0,4}(?:glasses|spectacles|sunglasses)"),
    ("jewelry", r"(?:[\w-]+ ){0,4}(?:earrings|necklace|bracelet|brooch|pendant)"),
    ("hat", r"(?:[\w-]+ ){0,4}(?:hat|beret|beanie|cap)"),
]]
MARKERS = ("{{", "{%", "{#", "```")
SETTING_TYPES = ("office","workshop","home","cafe","shops","event","street","transit","waterfront","outdoors",
                 "sports","historical","fantasy","spacecraft","other")
WARDROBE_TYPES = ("casual","business","workwear","formal","protective","athletic","outdoor","historical","fantasy",
                  "space gear","other")


def norm(value):
    return " ".join(value.casefold().split())


def key_name(value):
    key = re.sub(r"[^\w]+", "_", value.casefold()).strip("_")
    return ALIASES.get(key, key)


def clean_aspects(mapping):
    result = {}
    if isinstance(mapping, list):
        pairs = ((item.get("category"), item.get("excerpt")) for item in mapping if isinstance(item, dict))
    elif isinstance(mapping, dict):
        pairs = mapping.items()
    else:
        pairs = ()
    for label, values in pairs:
        if not isinstance(label, str):
            continue
        key = key_name(label)
        if not key or len(key) > 64:
            continue
        for value in values if isinstance(values, list) else [values]:
            if isinstance(value, str) and value.strip():
                items = result.setdefault(key, [])
                if norm(value) not in {norm(item) for item in items}:
                    items.append(value.strip())
    return result


def annotate_tags(prompt, aspects=None):
    result = {key: list(values) for key, values in (aspects or {}).items()}
    existing = [norm(v) for values in result.values() for v in values]
    for piece in re.split(r"[,\n]", prompt):
        tag = piece.strip().rstrip(".")
        if len(tag) <= 64 and not any(norm(tag) in v or v in norm(tag) for v in existing):
            for key, rule in TAG_RULES:
                if rule.fullmatch(tag):
                    result.setdefault(key, []).append(tag)
                    break
    return clean_aspects(result)


def literal_spans(scene):
    prompt = scene['prompt']
    spans = []
    for category, values in scene['aspects'].items():
        for value in values:
            occurrences = list(re.finditer(r'(?<!\w)' + re.escape(value) + r'(?!\w)', prompt))
            if len(occurrences) == 1:
                start,end = occurrences[0].span()
                spans.append({'category':category,'start':start,'end':end})
    return sorted(spans,key=lambda row:(row['start'],row['end'],row['category']))


def _joined(tags, sentences):
    """The tags and the writer's "sentences" as one prompt; a sentence cut at the length cap is dropped."""
    text = sentences.strip()
    text = text[0].upper() + text[1:]
    ends = [found.end() for found in limits.FINISHED.finditer(text)]
    if ends and len(sentences) >= limits.SENTENCES_CAP:
        text = text[:ends[-1]]
    elif not ends or ends[-1] != len(text):
        text += "."
    return limits.trim_capped(tags).rstrip(" .,") + ". " + text


def parse_response(raw):
    body = re.sub(r"^\s*<think>.*?</think>\s*", "", raw, flags=re.S).strip()
    fenced = re.fullmatch(r"```(?:json)?\s*\n(.*?)\n?```", body, re.S | re.I)
    if fenced:
        body = fenced.group(1).strip()
    if not body or body.startswith("<think>"):
        return None, "Empty response, unfinished reasoning, or template syntax."
    if body.startswith(("{", "[")):
        try:
            doc = json.loads(body)
        except (ValueError, RecursionError):
            return None, "The response looks like JSON but could not be parsed."
        if not isinstance(doc, dict) or not isinstance(doc.get("prompt"), str) or not doc["prompt"].strip():
            return None, "Expected one object with a nonempty prompt string."
        prompt = doc["prompt"].strip()
        sentences = doc.get("sentences")
        if isinstance(sentences, str) and sentences.strip():
            prompt = _joined(prompt, sentences)
        summary = doc.get("scene")
        contexts = doc.get("contexts", [])
        if not isinstance(contexts, list):
            contexts = []
        contexts = sorted({norm(c) for c in contexts if isinstance(c, str) and 1 < len(c.strip()) <= 80})
        compatibility = {}
        for key, allowed in (("setting_type", SETTING_TYPES), ("wardrobe_type", WARDROBE_TYPES)):
            value = doc.get(key)
            if isinstance(value, str) and norm(value) in allowed:
                compatibility[key] = norm(value)
        return dict(prompt=prompt, scene=summary.strip() if isinstance(summary, str) else "",
                    aspects=annotate_tags(prompt, clean_aspects(doc.get("aspects"))),
                    contexts=contexts, compatibility=compatibility), "Structured scene."
    if any(token in body for token in MARKERS):
        return None, "Use structured JSON for literal template delimiters in a scene."
    return dict(prompt=body, scene="", aspects=annotate_tags(body), contexts=[]), "Plain prompt. Only recognized tags were indexed."


SCHEMA = """
CREATE TABLE IF NOT EXISTS scenes (
    id INTEGER PRIMARY KEY, profile TEXT NOT NULL, fingerprint TEXT NOT NULL, data TEXT NOT NULL,
    state TEXT NOT NULL, UNIQUE(profile, fingerprint)
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY, created TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    profile TEXT NOT NULL, raw TEXT NOT NULL, brief TEXT NOT NULL, scene_id INTEGER REFERENCES scenes(id),
    note TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS event_scene ON events(scene_id);
CREATE INDEX IF NOT EXISTS scene_profile_state ON scenes(profile,state,id);
CREATE TABLE IF NOT EXISTS last_writer_batch (
    profile TEXT PRIMARY KEY, receipts TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS batch_receipts (
    work_key TEXT PRIMARY KEY, event_id INTEGER NOT NULL REFERENCES events(id)
);
CREATE TABLE IF NOT EXISTS scene_render_profiles (
    scene_id INTEGER NOT NULL REFERENCES scenes(id), render_profile TEXT NOT NULL,
    PRIMARY KEY(scene_id, render_profile)
);
"""


class Library:
    def __init__(self, path):
        self.path = Path(path)

    @contextmanager
    def connection(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=30)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.executescript(SCHEMA)
            with db:
                yield db

    def record(self, raw, profile, automatic, brief="", validate=None, work_key=None, render_profile=None):
        scene, note = parse_response(raw)
        if scene and validate:
            try:
                validate(scene["prompt"])
            except ValueError as exc:
                scene, note = None, str(exc)
        if scene:
            scene['literal_spans'] = literal_spans(scene)
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if work_key:
                existing = db.execute("""SELECT e.id,e.scene_id,e.note FROM batch_receipts b
                    JOIN events e ON e.id=b.event_id WHERE b.work_key=?""", (work_key,)).fetchone()
                if existing:
                    return existing['id'], scene if existing['scene_id'] is not None else None, existing['note']
            sid = None
            if scene:
                digest = hashlib.sha256(norm(scene["prompt"]).encode()).hexdigest()
                db.execute("INSERT OR IGNORE INTO scenes(profile,fingerprint,data,state) VALUES(?,?,?,?)",
                           (profile, digest, json.dumps(scene), "approved" if automatic else "held"))
                old = db.execute("SELECT id,data FROM scenes WHERE profile=? AND fingerprint=?", (profile, digest)).fetchone()
                sid = old["id"]
                if render_profile:
                    db.execute('INSERT OR IGNORE INTO scene_render_profiles VALUES(?,?)', (sid,render_profile))
                # A later structured annotation can enrich an identical plain capture.
                previous = json.loads(old["data"])
                if not previous["scene"] and scene["scene"] and previous["prompt"] == scene["prompt"]:
                    db.execute("UPDATE scenes SET data=? WHERE id=?", (json.dumps(scene), sid))
            event = db.execute("INSERT INTO events(profile,raw,brief,scene_id,note) VALUES(?,?,?,?,?)",
                               (profile, raw, brief, sid, note)).lastrowid
            if work_key:
                db.execute('INSERT INTO batch_receipts VALUES(?,?)', (work_key, event))
        return event, scene, note

    def approved_records(self, profile=None, render_profile=None):
        sql = "SELECT id,profile,data FROM scenes WHERE state='approved'"
        parameters = []
        if profile:
            sql += ' AND profile=?'
            parameters.append(profile)
        if render_profile:
            sql += ''' AND (NOT EXISTS (SELECT 1 FROM scene_render_profiles p WHERE p.scene_id=scenes.id)
                        OR EXISTS (SELECT 1 FROM scene_render_profiles p WHERE p.scene_id=scenes.id AND p.render_profile=?))'''
            parameters.append(render_profile)
        with self.connection() as db:
            return tuple(tuple(row) for row in db.execute(sql + ' ORDER BY id',parameters))

    def has_approved(self, profile):
        with self.connection() as db:
            return db.execute("SELECT 1 FROM scenes WHERE profile=? AND state='approved' LIMIT 1", (profile,)).fetchone() is not None

    def approved(self, profile=None):
        return unpack_records(self.approved_records(profile))

    def save_writer_batch(self, profile, receipts):
        if receipts:
            with self.connection() as db:
                db.execute("INSERT OR REPLACE INTO last_writer_batch VALUES(?,?)", (profile, json.dumps(receipts)))

    def last_writer_batch(self, profile):
        with self.connection() as db:
            row = db.execute("SELECT receipts FROM last_writer_batch WHERE profile=?", (profile,)).fetchone()
            if row is None:
                return []
            receipts = json.loads(row["receipts"])
            available = {r[0] for r in db.execute(
                """SELECT e.id FROM events e JOIN scenes s ON s.id=e.scene_id
                   WHERE e.profile=? AND s.state!='excluded' AND e.id IN ("""
                + ",".join("?" for _ in receipts) + ")", (profile, *receipts))}
        return [receipt for receipt in receipts if receipt in available]

    def saved_prompt(self, receipt, profile):
        with self.connection() as db:
            row = db.execute("""SELECT e.raw FROM events e JOIN scenes s ON s.id=e.scene_id
                                WHERE e.id=? AND e.profile=? AND s.state!='excluded'""", (receipt, profile)).fetchone()
        scene, _ = parse_response(row["raw"]) if row else (None, "")
        if scene is None:
            raise ValueError(f"Saved scene {receipt} is unavailable for {profile}.")
        return scene["prompt"]

    def review(self, event_id, action):
        with self.connection() as db:
            if event_id:
                row = db.execute("SELECT e.*,s.state,s.data FROM events e LEFT JOIN scenes s ON s.id=e.scene_id WHERE e.id=?", (event_id,)).fetchone()
                if not row:
                    raise ValueError(f"No recorded response with ID {event_id}.")
                if action != "inspect":
                    if row["scene_id"] is None:
                        raise ValueError("This receipt has no usable prompt. Its original response is archived.")
                    state = {"approve": "approved", "exclude": "excluded"}[action]
                    db.execute("UPDATE scenes SET state=? WHERE id=?", (state, row["scene_id"]))
                else:
                    state = row["state"]
                info = dict(receipt=event_id, created=row["created"], scene_id=row["scene_id"], profile=row["profile"],
                            state=state, note=row["note"], annotation=json.loads(row["data"]) if row["data"] else None,
                            writer_brief=row["brief"])
                return json.dumps(info, ensure_ascii=False, indent=2), row["raw"]
            if action != "inspect":
                raise ValueError("Select a response ID greater than zero to review a scene.")
            total = db.execute("SELECT count(*) FROM events").fetchone()[0]
            states = dict(db.execute("SELECT state,count(*) FROM scenes GROUP BY state"))
            latest = [dict(r) for r in db.execute("SELECT id,created,profile,scene_id,note FROM events ORDER BY id DESC LIMIT 20")]
            return json.dumps(dict(recorded_responses=total, unique_scenes=states, latest=latest), indent=2), ""


def unpack_records(records, ordered=False):
    hook = lambda pairs: dict(sorted(pairs))
    return [dict(id=scene_id, profile=profile, **json.loads(data, object_pairs_hook=hook if ordered else None))
            for scene_id, profile, data in records]

"""Persist card evidence, stable model identities and human revisions."""
from collections import Counter
import json
from pathlib import Path
import re
import sqlite3

from .knowledge import Knowledge

TYPES = ("style","character","concept","pose","unknown")
FAMILIES = ("anime","chibi","comic","realistic","cartoony","painterly","flat","pixel","line_art","unknown")
TRAITS = ("linework","flat_color","soft_shading","high_contrast","saturated_color","muted_color",
          "brush_texture","fine_detail","large_eyes","simplified_shapes","realistic_lighting",
          "dynamic_pose","detailed_background","clean_edges","grain","texture")
EDITABLE = ("description","type","style_family","trained_words","tags","base_model")
SUBDIRS = ("previews","vision","ab")


def field(value, tier, confidence, evidence=()):
    return {"value":value,"tier":tier,"confidence":confidence,"evidence":list(evidence)}


def validate_vision(value):
    if (not isinstance(value,dict) or value.get("type") not in TYPES or value.get("style_family") not in FAMILIES
            or not isinstance(value.get("traits"),list)
            or any(not isinstance(item,str) or item not in TRAITS for item in value["traits"])
            or any(not isinstance(value.get(key),str) or len(value[key])>900 for key in ("observations","uncertainty"))):
        raise ValueError("The preview observation did not match the card vocabulary.")
    return value


def consensus(rows):
    if len(rows)<2:
        return {}
    result = {}
    for key in ("type","style_family"):
        values = Counter(row[key] for row in rows)
        value, count = values.most_common(1)[0]
        if value != "unknown" and count * 2 > len(rows):
            result[key] = value
    traits = Counter(item for row in rows for item in set(row["traits"]))
    result["traits"] = sorted(item for item,count in traits.items() if count*2>len(rows))
    return result


def apply_consensus(fields, role_hint, signals):
    observed = signals.get("type")
    conflict = bool(observed and role_hint not in ("unknown",observed))
    if conflict:
        fields["type"] = field(role_hint,"pilot_candidate",.45,["pilot selection","preview disagreement"])
    elif observed:
        fields["type"] = field(observed,"preview_consensus",.65,["previews","vision"])
    family = signals.get("style_family")
    # One image cannot show a LoRA's role, so a role disagreement lowers confidence in the family.
    if family and fields["type"]["value"]=="style":
        fields["style_family"] = field(family,"preview_consensus",.45 if conflict else .65,["previews","vision"])
    if signals.get("traits"):
        fields["preview_traits"] = field(signals["traits"],"preview_consensus",.65,["vision"])
    return conflict


def write_file(path, content):
    temp = path.with_suffix(path.suffix+".tmp")
    temp.write_bytes(content)
    temp.replace(path)


def write_json(path, payload):
    write_file(path,(json.dumps(payload,ensure_ascii=False,indent=2)+"\n").encode("utf-8"))


IDENTITY_SCHEMA = """
CREATE TABLE IF NOT EXISTS writer_model_ids (
    id INTEGER PRIMARY KEY AUTOINCREMENT, category TEXT NOT NULL, name TEXT NOT NULL,
    UNIQUE(category,name));
CREATE TABLE IF NOT EXISTS model_card_hashes (
    id INTEGER PRIMARY KEY, namespace TEXT NOT NULL, sha256 TEXT NOT NULL,
    UNIQUE(namespace,sha256));
CREATE TABLE IF NOT EXISTS model_card_locations (
    category TEXT NOT NULL, name TEXT NOT NULL, id INTEGER NOT NULL,
    PRIMARY KEY(category,name));
"""


class CardStore:
    def __init__(self, root):
        self.store = Knowledge(root)
        self.root = Path(root)/"assets"/"model_cards"
        with self.store.connection() as db:
            db.executescript(IDENTITY_SCHEMA+"""
                CREATE TABLE IF NOT EXISTS model_cards(
                    id INTEGER PRIMARY KEY, data TEXT NOT NULL, status TEXT NOT NULL,
                    review_revision INTEGER NOT NULL DEFAULT 0, overrides TEXT NOT NULL DEFAULT '{}');
            """)

    def asset_id(self, category, name, digest):
        if category not in ("checkpoints","diffusion_models","loras") or not re.fullmatch("[0-9a-f]{64}",digest):
            raise ValueError("Invalid model card identity.")
        namespace = "lora" if category=="loras" else "checkpoint"
        with self.store.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            location = db.execute("SELECT id FROM model_card_locations WHERE category=? AND name=?",(category,name)).fetchone()
            legacy = db.execute("SELECT id FROM writer_model_ids WHERE category=? AND name=?",(category,name)).fetchone()
            matched = db.execute("SELECT id FROM model_card_hashes WHERE namespace=? AND sha256=?",(namespace,digest)).fetchone()
            if matched:
                key = matched["id"]
            elif (candidate := location or legacy) and not db.execute("SELECT 1 FROM model_card_hashes WHERE id=?",(candidate["id"],)).fetchone():
                key = candidate["id"]
            else:
                # Keep prior IDs and recipes addressable when the bytes at a path change.
                if legacy:
                    db.execute("UPDATE writer_model_ids SET name=? WHERE id=?",(f'@retired/{legacy["id"]}/{name}',legacy["id"]))
                key = db.execute("INSERT INTO writer_model_ids(category,name) VALUES(?,?)",(category,name)).lastrowid
            db.execute("INSERT OR IGNORE INTO model_card_hashes VALUES(?,?,?)",(key,namespace,digest))
            db.execute("INSERT INTO model_card_locations VALUES(?,?,?) ON CONFLICT(category,name) DO UPDATE SET id=excluded.id",
                       (category,name,key))
        return key

    def known_id(self, category, name):
        with self.store.connection() as db:
            row = db.execute("SELECT id FROM model_card_locations WHERE category=? AND name=?",(category,name)).fetchone()
        return row["id"] if row else None

    def folder(self, key):
        if type(key) is not int or key<1:
            raise ValueError("Invalid card number.")
        location = self.root/str(key)
        location.mkdir(parents=True,exist_ok=True)
        for name in SUBDIRS:
            (location/name).mkdir(exist_ok=True)
        return location

    @staticmethod
    def decode(row):
        result = json.loads(row["data"])
        generated = result.get("fields",{})
        human = json.loads(row["overrides"])
        return {**result,"id":row["id"],"status":row["status"],"review_revision":row["review_revision"],
                "generated":generated,"fields":{**generated,**human}}

    def get(self, key):
        with self.store.connection() as db:
            row = db.execute("SELECT * FROM model_cards WHERE id=?",(key,)).fetchone()
            return self.decode(row) if row else None

    def cards(self):
        with self.store.connection() as db:
            return [self.decode(row) for row in db.execute("SELECT * FROM model_cards ORDER BY id")]

    def recover(self):
        with self.store.connection() as db:
            db.execute("UPDATE model_cards SET status='queued' WHERE status='running'")

    def update(self, key, values, state=None):
        with self.store.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT data,status FROM model_cards WHERE id=?",(key,)).fetchone()
            data = json.loads(row["data"]) if row else {}
            if values.get("pipeline_revision",data.get("pipeline_revision")) != data.get("pipeline_revision"):
                # A new pipeline regenerates its evidence. Human edits live in their own column.
                data = {name:value for name,value in data.items() if name not in ("fields","consensus","pairs")}
            fields = {**data.get("fields",{}),**values.get("fields",{})}
            combined = {**data,**values,"fields":fields}
            status = state or (row["status"] if row else "queued")
            db.execute("INSERT INTO model_cards(id,data,status) VALUES(?,?,?) "
                       "ON CONFLICT(id) DO UPDATE SET data=excluded.data,status=excluded.status",
                       (key,json.dumps(combined),status))
        return self.export(key)

    def review(self, key, expected, edits):
        if type(expected) is not int or not isinstance(edits,dict) or not edits.keys() <= set(EDITABLE) or not edits:
            raise ValueError("Supply valid card edits.")
        for name,value in edits.items():
            if name in ("trained_words","tags"):
                if not isinstance(value,list) or len(value)>100 or any(not isinstance(x,str) or len(x)>200 for x in value):
                    raise ValueError(f"Invalid {name} list.")
            elif not isinstance(value,str) or len(value)>4000 or (name=="type" and value not in TYPES) or (
                    name=="style_family" and value not in FAMILIES):
                raise ValueError(f"Invalid card field {name}.")
        with self.store.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT review_revision,overrides FROM model_cards WHERE id=?",(key,)).fetchone()
            if not row or row["review_revision"] != expected:
                raise ValueError("This card changed. Reload before saving a human edit.")
            overrides = {**json.loads(row["overrides"]),
                         **{name:field(value,"human",1,["review"]) for name,value in edits.items()}}
            db.execute("UPDATE model_cards SET overrides=?,review_revision=review_revision+1 WHERE id=?",
                       (json.dumps(overrides),key))
        return self.export(key)

    def export(self, key):
        # Hold the database lock while materializing the latest version so older updates
        # cannot overwrite a newer human review on disk.
        with self.store.lock:
            card = self.get(key)
            folder = self.folder(key)
            write_json(folder/"card.json",card)
            title = card.get("name",f"Model {key}")
            fields = card["fields"]
            lines = [f"# {title}","",f"Stable ID {key}",""]
            for name,entry in fields.items():
                value = ", ".join(entry["value"]) if isinstance(entry["value"],list) else str(entry["value"])
                lines += [f"## {name.replace('_',' ').title()}","",value or "(unavailable)","",
                          f"Source {entry['tier']} · confidence {entry['confidence']:.2f}",""]
            write_file(folder/"description.md","\n".join(lines).encode("utf-8"))
            if not (folder/"page.txt").exists():
                write_file(folder/"page.txt",b"")
            if not (folder/"log.txt").exists():
                write_file(folder/"log.txt",b"")
            return card


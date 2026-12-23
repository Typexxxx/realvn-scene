"""Versioned reference imports, independent of scene receipts and render ratings."""
import json
import sqlite3
import threading
import uuid
from contextlib import closing, contextmanager
from pathlib import Path


class Knowledge:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / "knowledge.sqlite3"
        self.lock = threading.RLock()
        with self.connection() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > 5:
                raise RuntimeError("Reference database requires a newer Scene Memory version.")
            if version == 0:
                if db.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0]:
                    with closing(sqlite3.connect(str(self.path) + ".before-v1.bak")) as backup:
                        db.backup(backup)
                db.executescript("""
                    BEGIN IMMEDIATE;
                    CREATE TABLE reference_imports (
                        id TEXT PRIMARY KEY, source TEXT NOT NULL UNIQUE,
                        source_url TEXT, source_image_id TEXT, asset_sha256 TEXT,
                        asset_extension TEXT, raw_metadata TEXT NOT NULL DEFAULT '{}',
                        normalized TEXT NOT NULL DEFAULT '{}', provenance TEXT NOT NULL DEFAULT '{}',
                        duplicate_group TEXT, status TEXT NOT NULL, error TEXT,
                        created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        updated TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
                    CREATE TABLE import_items (
                        id TEXT PRIMARY KEY, batch_id TEXT NOT NULL, source TEXT NOT NULL,
                        status TEXT NOT NULL, reference_id TEXT, error TEXT,
                        created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
                    CREATE INDEX import_batch ON import_items(batch_id);
                    PRAGMA user_version=1;
                    COMMIT;
                """)
            if version < 2:
                with closing(sqlite3.connect(str(self.path) + '.before-v2.bak')) as backup:
                    db.backup(backup)
                db.executescript("""
                    BEGIN IMMEDIATE;
                    CREATE TABLE inventory_files(path TEXT PRIMARY KEY, data TEXT NOT NULL);
                    CREATE TABLE inventory_state(id INTEGER PRIMARY KEY CHECK(id=1), revision TEXT, warnings TEXT);
                    CREATE TABLE resource_hashes(path TEXT PRIMARY KEY, stamp TEXT NOT NULL, sha256 TEXT NOT NULL);
                    CREATE TABLE resource_aliases(alias TEXT PRIMARY KEY, sha256 TEXT NOT NULL);
                    PRAGMA user_version=2;
                    COMMIT;
                """)
            if version < 3:
                with closing(sqlite3.connect(str(self.path) + '.before-v3.bak')) as backup:
                    db.backup(backup)
                db.executescript("""
                    BEGIN IMMEDIATE;
                    CREATE TABLE writer_drafts(id TEXT PRIMARY KEY,parent_id TEXT,profile TEXT,
                        checkpoint TEXT,idea TEXT,prompt TEXT,raw TEXT,context TEXT,settings TEXT,
                        created TEXT DEFAULT CURRENT_TIMESTAMP);
                    CREATE TABLE writer_feedback(id TEXT PRIMARY KEY,previous_id TEXT,group_id TEXT,
                        draft_id TEXT,reference_id TEXT,scope TEXT,scope_id TEXT,rating INTEGER,
                        critique TEXT,corrected_prompt TEXT,active INTEGER,source TEXT,
                        created TEXT DEFAULT CURRENT_TIMESTAMP);
                    CREATE TABLE writer_settings(profile TEXT PRIMARY KEY,data TEXT);
                    CREATE TABLE legacy_imports(path TEXT PRIMARY KEY,digest TEXT);
                    PRAGMA user_version=3;
                    COMMIT;
                """)
            if version < 4:
                with closing(sqlite3.connect(str(self.path) + '.before-v4.bak')) as backup:
                    db.backup(backup)
                db.executescript("""
                    BEGIN IMMEDIATE;
                    CREATE TABLE vision_cache(id TEXT PRIMARY KEY,asset TEXT,model TEXT,digest TEXT,
                        settings TEXT,status TEXT,observations TEXT,error TEXT,seconds REAL,raw_response TEXT,
                        created TEXT DEFAULT CURRENT_TIMESTAMP);
                    CREATE TABLE observation_reviews(id INTEGER PRIMARY KEY,reference_id TEXT,
                        cache_id TEXT,notes TEXT,accepted INTEGER,created TEXT DEFAULT CURRENT_TIMESTAMP);
                    CREATE INDEX observation_reference ON observation_reviews(reference_id,id);
                    PRAGMA user_version=4;
                    COMMIT;
                """)
            if version < 5:
                with closing(sqlite3.connect(str(self.path) + '.before-v5.bak')) as backup:
                    db.backup(backup)
                db.executescript("""
                    BEGIN IMMEDIATE;
                    CREATE TABLE render_batches(id TEXT PRIMARY KEY, config TEXT NOT NULL,
                        intent TEXT NOT NULL, message TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP);
                    CREATE TABLE render_slots(batch_id TEXT NOT NULL REFERENCES render_batches(id),
                        number INTEGER NOT NULL, seed INTEGER NOT NULL, state TEXT NOT NULL,
                        write_attempt INTEGER NOT NULL DEFAULT 0, response TEXT, receipt INTEGER,
                        frozen TEXT, attempt_id TEXT, error TEXT, PRIMARY KEY(batch_id,number));
                    CREATE TABLE render_attempts(id TEXT PRIMARY KEY, batch_id TEXT NOT NULL,
                        number INTEGER NOT NULL, state TEXT NOT NULL, error TEXT,
                        created TEXT DEFAULT CURRENT_TIMESTAMP);
                    CREATE INDEX render_slots_state ON render_slots(state);
                    PRAGMA user_version=5;
                    COMMIT;
                """)

    @contextmanager
    def connection(self):
        with self.lock:
            db = sqlite3.connect(self.path, timeout=30)
            db.row_factory = sqlite3.Row
            try:
                with db:
                    yield db
            finally:
                db.close()

    def recover(self):
        with self.connection() as db:
            db.execute("UPDATE import_items SET status='failed', error='Import interrupted. Retry this item.' "
                       "WHERE status IN ('queued','importing')")

    def enqueue(self, sources):
        batch = uuid.uuid4().hex
        with self.connection() as db:
            for source in sources:
                db.execute("INSERT INTO import_items(id,batch_id,source,status) VALUES(?,?,?,'queued')",
                           (uuid.uuid4().hex, batch, source))
        return batch

    def items(self, batch):
        with self.connection() as db:
            return [dict(row) for row in db.execute(
                "SELECT * FROM import_items WHERE batch_id=? ORDER BY rowid", (batch,))]

    def item_state(self, item, status, reference=None, error=None):
        with self.connection() as db:
            db.execute("UPDATE import_items SET status=?,reference_id=?,error=? WHERE id=?",
                       (status, reference, error, item))

    @staticmethod
    def decode(row):
        if row is None:
            return None
        value = dict(row)
        for key in ("normalized", "raw_metadata", "provenance"):
            value[key] = json.loads(value[key])
        return value

    def find(self, source):
        with self.connection() as db:
            return self.decode(db.execute("SELECT * FROM reference_imports WHERE source=?", (source,)).fetchone())

    def get(self, identity):
        with self.connection() as db:
            return self.decode(db.execute("SELECT * FROM reference_imports WHERE id=?", (identity,)).fetchone())

    def recent(self, limit=100):
        with self.connection() as db:
            return [self.decode(row) for row in db.execute(
                "SELECT * FROM reference_imports ORDER BY updated DESC,rowid DESC LIMIT ?", (limit,))]

    def reference_requirements(self):
        with self.connection() as db:
            return [json.loads(row[0]).get("resource_requirements", []) for row in db.execute(
                "SELECT normalized FROM reference_imports")]

    def save(self, source, url, image_id, asset, extension, raw, normalized, provenance, status, error):
        existing = self.find(source)
        identity = existing['id'] if existing else uuid.uuid4().hex
        # Exact-asset groups are a starting point for later near-duplicate review.
        group = asset or identity
        with self.connection() as db:
            db.execute("""INSERT INTO reference_imports
                (id,source,source_url,source_image_id,asset_sha256,asset_extension,
                 raw_metadata,normalized,provenance,duplicate_group,status,error)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(source) DO UPDATE SET
                source_url=excluded.source_url,source_image_id=excluded.source_image_id,
                asset_sha256=excluded.asset_sha256,asset_extension=excluded.asset_extension,
                raw_metadata=excluded.raw_metadata,normalized=excluded.normalized,
                provenance=excluded.provenance,duplicate_group=excluded.duplicate_group,
                status=excluded.status,error=excluded.error,updated=CURRENT_TIMESTAMP""",
                (identity, source, url, image_id, asset, extension, json.dumps(raw),
                 json.dumps(normalized), json.dumps(provenance), group, status, error))
        return self.find(source)

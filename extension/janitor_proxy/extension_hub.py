"""Small SQLite store for hub data beside the bridge's chat state."""
import json
import sqlite3
from contextlib import closing, contextmanager, nullcontext
from datetime import datetime, timezone
from pathlib import Path


def confirmed_receipt(body: object) -> dict:
    if not isinstance(body, dict):
        raise ValueError("Expected an import receipt")
    revision, assets, failures = (body.get(k) for k in ("revision", "assets", "failedParts"))
    if body.get("cardImported") is not True or not isinstance(revision, str) or not revision.strip():
        raise ValueError("Expected a confirmed card import and its revision")
    if not isinstance(assets, dict) or not isinstance(failures, list) or not all(isinstance(x, str) for x in failures):
        raise ValueError("Expected asset counts and failed parts")
    done, total = assets.get("done"), assets.get("total")
    if type(done) is not int or type(total) is not int or not 0 <= done <= total:
        raise ValueError("Invalid asset counts")
    return {"revision": revision, "cardImported": True, "assets": {"done": done, "total": total},
            "failedParts": failures}


def _quality(receipt: dict) -> tuple:
    assets = receipt["assets"]
    return (assets["done"] == assets["total"] and not receipt["failedParts"],
            assets["done"], -len(receipt["failedParts"]))


class ExtensionHub:
    def __init__(self, path: Path | None):
        self.path = path
        self.memory = None

    def close(self):
        if self.memory is not None:
            self.memory.close()
            self.memory = None

    def _exists(self) -> bool:
        return self.memory is not None or (self.path is not None and self.path.is_file())

    @contextmanager
    def _connect(self):
        if self.path is None:
            if self.memory is None:
                self.memory = sqlite3.connect(":memory:")
            connection = nullcontext(self.memory)
        else:
            connection = closing(sqlite3.connect(self.path, timeout=1))
        with connection as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS receipts (
                bundle TEXT NOT NULL, revision TEXT NOT NULL, imported_at TEXT NOT NULL,
                payload TEXT NOT NULL, PRIMARY KEY (bundle, revision)
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS frames (
                frame INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, url TEXT NOT NULL,
                layer TEXT NOT NULL, room TEXT NOT NULL, UNIQUE (url, layer, room)
            )""")
            yield db

    def record_receipt(self, bundle_id: str, body: dict) -> dict:
        data = confirmed_receipt(body)
        revision = data["revision"]
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT payload FROM receipts WHERE bundle=? AND revision=?", (bundle_id, revision)).fetchone()
            if row:
                previous = json.loads(row[0])
                if _quality(previous) >= _quality(data):
                    return previous
            when = datetime.now(timezone.utc).isoformat()
            result = {**data, "bundleId": bundle_id, "importedAt": when}
            db.execute("INSERT OR REPLACE INTO receipts VALUES (?, ?, ?, ?)",
                       (bundle_id, revision, when, json.dumps(result)))
            return result

    def with_receipts(self, bundle: dict) -> dict:
        current = prior = None
        if self._exists():
            revision = bundle.get("revision") or bundle["created"]
            with self._connect() as db:
                rows = db.execute("""SELECT revision, payload FROM receipts WHERE bundle=?
                    ORDER BY imported_at DESC, revision DESC""", (bundle["id"],))
                for row_revision, payload in rows:
                    if row_revision == revision:
                        current = json.loads(payload)
                    elif prior is None:
                        prior = json.loads(payload)
                    if current and prior:
                        break
        return {**bundle, "receipt": current, "priorReceipt": prior}

    def record_shot(self, at: float, url: str, layer: str, room: str) -> None:
        with self._connect() as db:
            db.execute("""INSERT INTO frames (at, url, layer, room)
                SELECT ?, ?, ?, ? WHERE NOT EXISTS (
                    SELECT 1 FROM frames WHERE url=? AND layer=? AND room=?
                )""", (at, url, layer, room, url, layer, room))
            db.execute("""DELETE FROM frames WHERE frame IN (
                SELECT frame FROM frames ORDER BY frame DESC LIMIT -1 OFFSET 32
            )""")

    def recent(self, base: str) -> list[dict]:
        if not self._exists():
            return []
        with self._connect() as db:
            rows = db.execute("SELECT frame, at, url, layer, room FROM frames ORDER BY frame DESC")
            return [{"frame": frame, "at": at, "url": base + url, "layer": layer,
                     **({"room": base + room} if room else {})} for frame, at, url, layer, room in rows]

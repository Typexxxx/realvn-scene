"""Heartmorrow identities for the bridge's date dialogue."""

import base64
import hashlib
import json
import logging
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from aiohttp import web

import story
from cards import FIELD_MAX, CharacterCard, read_card

log = logging.getLogger(__name__)

DATE_HEADER = "X-Heartmorrow-Date-Id"
PLAYER_HEADER = "X-Heartmorrow-Player-Message-Id"
REQUEST_HEADER = "X-Heartmorrow-Request-Id"
COMPANION_HEADER = "X-Heartmorrow-Companion"  # base64 of UTF-8 JSON {name, appearance, personality}
BASE_PATH = "/v1/scene/heartmorrow/dates/{dateId}"


def date_chat_key(date_id: str) -> str:
    return f"heartmorrow:{date_id}"


TOWN_PREFIX = "hmtown:"  # not "heartmorrow:", so a town is never taken for a date
TOWN_ROAM_PATH = "/v1/scene/heartmorrow/town/{worldId}/roam"


def town_chat_key(world_id: str) -> str:
    return f"{TOWN_PREFIX}{world_id}"


def is_date(key: str) -> bool:
    return key.startswith("heartmorrow:")


def companion_card(request: web.Request, messages: list) -> CharacterCard | None:
    """The companion this date call names, else what its own prompt says. Never another chat's stored card."""
    try:
        data = json.loads(base64.b64decode(request.headers.get(COMPANION_HEADER, ""), validate=True))
        name, looks, traits = (data[k] for k in ("name", "appearance", "personality"))
        if all(isinstance(v, str) for v in (name, looks, traits)) and name.strip():
            return CharacterCard(name=name.strip()[:200], appearance=looks[:FIELD_MAX], outfit="",
                                 traits=traits[:FIELD_MAX])
    except (ValueError, KeyError, TypeError):
        pass
    log.warning("No readable Heartmorrow companion in this call; using the date prompt")
    return read_card(messages)


def render_key(*parts: str) -> str:
    return hashlib.sha256(json.dumps(parts).encode("utf-8")).hexdigest()[:32]


def parent_marks(states, key: str, player_id: str, marks: set[str]) -> set[str]:
    """Pin the original parent from assistant-only marks or the date's last scene."""
    data = states.story(key)
    parents = data.setdefault("heartmorrow_parents", {})
    if player_id not in parents:
        scene = story.current_scene(data, marks)
        if scene is None:
            scene = next((s for s in reversed(data["scenes"]) if s["id"] == data.get("last")), None)
        parents[player_id] = {"id": scene["id"], "mark": scene["mark"]} if scene else None
        states.save()
    parent = parents[player_id]
    if parent is None:
        return set()
    # Rewriting a scene opener changes its mark, but keeps the scene in the same position.
    scene = next((s for s in data["scenes"] if s["id"] == parent["id"]), None)
    return {scene["mark"]} if scene else {parent["mark"]}

class TurnIndex:
    """Durable reply and image association. Each operation owns its connection."""

    def __init__(self, state_file: Path | None):
        self.path = state_file.with_name("heartmorrow-turns.sqlite3") if state_file else None
        self.initialized = False
        self.latest: dict[str, str] = {}
        self.layers: dict[str, str] = {}

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            if not self.initialized:
                db.execute("""CREATE TABLE IF NOT EXISTS turns (
                    date_id TEXT NOT NULL,
                    request_id TEXT NOT NULL,
                    messages TEXT NOT NULL,
                    reply TEXT,
                    message_id TEXT,
                    state TEXT NOT NULL DEFAULT 'pending',
                    layer TEXT,
                    image_file TEXT,
                    room_file TEXT,
                    image_link TEXT,
                    room_link TEXT,
                    PRIMARY KEY (date_id, request_id),
                    UNIQUE (date_id, message_id)
                )""")
                # This process can't resume the previous process's render queue.
                db.execute("UPDATE turns SET state = 'none' WHERE state = 'pending'")
                db.commit()
                self.initialized = True
            yield db

    def bind(self, date_id: str, request_id: str, message_id: str) -> int:
        if self.path is None:
            return 404
        try:
            with self.connect() as db:
                updated = db.execute("""
                    UPDATE turns SET message_id = ?
                    WHERE date_id = ? AND request_id = ? AND (message_id IS NULL OR message_id = ?)
                """, (message_id, date_id, request_id, message_id))
                if updated.rowcount:
                    return 204
                exists = db.execute("SELECT 1 FROM turns WHERE date_id = ? AND request_id = ?",
                                    (date_id, request_id)).fetchone()
                return 409 if exists else 404
        except sqlite3.IntegrityError:
            return 409

    def lookup(self, date_id: str, message_id: str, base: str, find, register) -> dict | None:
        if self.path is None:
            return None
        with self.connect() as db:
            row = db.execute("SELECT * FROM turns WHERE date_id = ? AND message_id = ?", (date_id, message_id)).fetchone()
            if row is None:
                return None
            result = {"dateId": date_id, "requestId": row["request_id"], "messageId": message_id, "state": row["state"]}
            if row["state"] != "ready":
                return result
            image = live_link(row["image_file"], row["image_link"], find, register)
            room = live_link(row["room_file"], row["room_link"], find, register) if row["room_file"] else None
            if not image or (row["room_file"] and not room):
                return {**result, "state": "none"}
            if image != row["image_link"] or room != row["room_link"]:
                db.execute("UPDATE turns SET image_link = ?, room_link = ? WHERE date_id = ? AND message_id = ?",
                           (image, room, date_id, message_id))
            return {**result, "url": base + image, "layer": row["layer"], **({"room": base + room} if room else {})}


def live_link(filename: str, link: str | None, find, register) -> str | None:
    path = find(link.removeprefix("/img/")) if link else None
    return link if path and path.is_file() else register(filename)


class Turn:
    """An immutable date/request identity with a request-local render lifecycle."""

    def __init__(self, index: TurnIndex, date_id: str, request_id: str):
        self.index = index
        self.ids = (date_id, request_id)
        self.queued = False
        self.recorded = False
        self.duplicate = False

    @property
    def current(self) -> bool:
        date_id, request_id = self.ids
        return not self.duplicate and self.index.latest.get(date_id, request_id) == request_id

    @property
    def render_key(self) -> str:
        return render_key("heartmorrow-attempt", *self.ids)

    def capture(self, messages: list) -> None:
        if self.index.path is None:
            return
        try:
            with self.index.connect() as db:
                self.recorded = bool(db.execute("""
                    INSERT INTO turns (date_id, request_id, messages) VALUES (?, ?, ?)
                    ON CONFLICT (date_id, request_id) DO NOTHING
                """, (*self.ids, json.dumps(messages, ensure_ascii=False))).rowcount)
            self.duplicate = not self.recorded
            if self.recorded:
                self.index.latest[self.ids[0]] = self.ids[1]
        except sqlite3.Error:
            self.recorded = False
            log.warning("Could not capture Heartmorrow reply", exc_info=True)

    def complete(self, text: str) -> None:
        self.write("UPDATE turns SET reply = ? WHERE date_id = ? AND request_id = ?", text)

    def finish(self, state: str, *, shot=None, root: Path | None = None, find=None,
               room_file: str | None = None) -> None:
        image = room = None
        if shot:
            image = relative_image(shot.url, root, find)
            room = (relative_image(shot.room, root, find) or room_file) if shot.room else None
            if not image or (shot.room and not room):
                state, shot = "none", None
        self.write("""
            UPDATE turns SET state = ?, layer = ?, image_file = ?, room_file = ?, image_link = ?, room_link = ?
            WHERE date_id = ? AND request_id = ? AND state = 'pending'
        """, state, shot.layer if shot else None, image if shot else None, room if shot else None,
            shot.url if shot else None, (shot.room or None) if shot else None)

    def write(self, statement: str, *args) -> None:
        if not self.recorded:
            return
        try:
            with self.index.connect() as db:
                db.execute(statement, (*args, *self.ids))
        except sqlite3.Error:
            log.warning("Could not update Heartmorrow reply", exc_info=True)


def relative_image(link: str, root: Path, find) -> str | None:
    path = find(link.removeprefix("/img/"))
    return path.relative_to(root).as_posix() if path and path.is_relative_to(root) else None

async def bind_message(request: web.Request, index: TurnIndex) -> web.Response:
    try:
        body = await request.json()
    except ValueError:
        raise web.HTTPBadRequest() from None
    message = body.get("messageId") if isinstance(body, dict) else None
    if not isinstance(message, str) or not message:
        raise web.HTTPBadRequest()
    date, attempt = request.match_info["dateId"], request.match_info["requestId"]
    return web.Response(status=index.bind(date, attempt, message))


def message_art(request: web.Request, index: TurnIndex, base: str, find, register) -> web.Response:
    date, message = request.match_info["dateId"], request.match_info["messageId"]
    result = index.lookup(date, message, base, find, register)
    if result is None:
        raise web.HTTPNotFound()
    return web.json_response(result)

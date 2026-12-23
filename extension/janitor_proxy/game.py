"""The story game in the bridge: the rules run in one Node child (engine/cli.js, JSON lines); this file owns the saved
state, cuts the [[game: ...]] tag out of replies and sends the game's own small requests to the AI. Nothing here may
delay or break a reply: every child call has a time limit, and on any error the chat goes on without the game."""
import asyncio
import json
import logging
import random
import re
import shutil
import sqlite3
import subprocess
import time
from pathlib import Path
from typing import NamedTuple

import story

log = logging.getLogger("game")
HERE = Path(__file__).resolve().parent
CLI = HERE.parent / "engine" / "cli.js"
SNAPSHOTS_MAX = 400
NOTICES_MAX = 20
ASKS_PER_HOUR = 6
ASK_TRIES = 2
MENU_KINDS = {"setting", "preset", "stat", "goal", "recap"}  # acts that also hold for a reply written again

# the writer also puts a risk in a block of its own; its body keeps the word "risk"
_OPEN = re.compile(r"\[\[\s*(?:game\s*:|(?=risk\s*#?\s*\d))", re.IGNORECASE)
# where a tag that was never closed ends: the next block, a blank line, or a line that starts another hidden block
_BOUNDARY = re.compile(r"\[\[|\r?\n[ \t]*\r?\n|\r?\n(?=[ \t]*(?:\[|```|state:|scene[ \t]*[=:]|picture[ \t]*[=:]))",
                       re.IGNORECASE)


class GameStripper:
    """Removes [[game: ...]] from a stream of text pieces. body: what the tags said."""

    def __init__(self) -> None:
        self._held = ""
        self._bodies: list[str] = []
        self._eat = False  # a tag just closed: the newline after it may arrive with the next piece

    @property
    def body(self) -> str:
        return " | ".join(self._bodies)

    def feed(self, piece: str) -> str:
        if self._eat and piece not in ("", "\r"):
            piece, self._eat = re.sub(r"^\r?\n", "", piece), False
        return self._scan(self._held + piece, False)

    def flush(self) -> str:
        return self._scan(self._held, True)

    def _scan(self, text: str, final: bool) -> str:
        self._held, out = "", ""
        while m := _OPEN.search(text):
            close, edge = text.find("]]", m.end()), _BOUNDARY.search(text, m.end())
            if close >= 0 and (not edge or close < edge.start()):
                end, rest = close, text[close + 2:]
                self._eat = not rest
                rest = re.sub(r"^\r?\n", "", rest)
            elif edge:
                end, rest = edge.start(), text[edge.start():]
            elif final:
                end, rest = len(text), ""
            else:
                self._held = text[m.start():]
                return out + text[:m.start()]
            if body := text[m.end():end].strip(" \r\n]`"):
                self._bodies.append(body)
            out, text = out + text[:m.start()], rest
        for start in (text.rfind("[["), text.rfind("[")):  # the start of a tag, split across pieces
            flat = re.sub(r"\s+", "", text[start:]).lower() if start >= 0 else "-"
            if "[[game:".startswith(flat) or "[[risk".startswith(flat):
                if not final:
                    self._held, text = text[start:], text[:start]
                elif flat.startswith(("[[g", "[[r")):  # cut off inside the opener: still not shown
                    text = text[:start]
                break
        return out + text


class GameError(Exception):
    pass


def engine_command() -> list[str] | None:
    """Node from PATH; None without Node or the engine."""
    node = shutil.which("node")
    return [node, str(CLI)] if node and CLI.is_file() else None


class Child:
    """The engine process: started on first use, restarted at most once a minute, one request at a time."""

    def __init__(self, cmd: list[str], clock=time.monotonic) -> None:
        self.cmd, self.clock, self.limit = cmd, clock, 1.5
        self._proc = None
        self._started: float | None = None
        self._lock = asyncio.Lock()
        self._id = self._slow = 0

    async def call(self, fn: str, *args):
        try:
            value = await asyncio.wait_for(self._call(fn, args), self.limit)
        except asyncio.TimeoutError:
            self._slow += 1
            if self._slow >= 3:  # hung: the next start replaces it
                self._kill()
            raise GameError(f"{fn} took too long") from None
        except (OSError, ValueError) as exc:
            self._kill()
            raise GameError(f"{fn}: {type(exc).__name__}") from None
        self._slow = 0
        return value

    async def _call(self, fn: str, args: tuple):
        async with self._lock:
            if not self._proc or self._proc.returncode is not None:
                if self._started is not None and self.clock() - self._started < 60:
                    raise GameError("the engine stopped; it starts again after a minute")
                self._started = self.clock()
                self._proc = await asyncio.create_subprocess_exec(
                    *self.cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    limit=16 * 1024 * 1024, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            proc = self._proc
            self._id += 1
            proc.stdin.write((json.dumps({"id": self._id, "fn": fn, "args": args}) + "\n").encode("utf-8"))
            await proc.stdin.drain()
            while True:
                line = await proc.stdout.readline()
                if not line:
                    await proc.wait()
                    raise GameError("the engine stopped")
                data = json.loads(line.decode("utf-8"))
                if data.get("id") == self._id:  # an older, late answer is skipped
                    break
        if not data.get("ok"):
            raise GameError(f"{fn}: {str(data.get('error'))[:200]}")
        return data.get("value")

    def _kill(self) -> None:
        if self._proc and self._proc.returncode is None:
            try:
                self._proc.kill()
            except OSError:
                pass

    async def close(self) -> None:
        proc, self._proc = self._proc, None
        if not proc:
            return
        proc.stdin.close()
        try:
            await asyncio.wait_for(proc.wait(), 2)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()


class Turn(NamedTuple):
    chat: str
    base: str  # fingerprint of the reply the note was made from; "" = the chat's start
    seen: int  # the last saved act the note knew
    events: list  # acts and answers replayed on the base before this reply
    carried: list  # those taken over from the reply this one replaces
    note: str
    idle_h: float
    card: str
    persona: str


class Game:
    """ask: async (system, prompt, max) -> the answer's text, or None when the request failed."""

    def __init__(self, cmd: list[str], path: Path | None, ask, idle_h: float = 8, clock=time.time) -> None:
        self.child = Child(cmd)
        self.ask, self.idle_after, self.clock = ask, idle_h, clock
        self.tasks: set = set()
        self._asked: dict[str, list] = {}  # chat -> times of its requests in the last hour
        self._locks: dict[str, asyncio.Lock] = {}
        self._ask_lock = asyncio.Lock()
        self._settings: list | None = None
        self.db = sqlite3.connect(path or ":memory:")
        with self.db:
            self.db.executescript(
                "CREATE TABLE IF NOT EXISTS snap(chat TEXT, fp TEXT, parent TEXT, state TEXT, t REAL, card TEXT,"
                " PRIMARY KEY(chat, fp));"
                "CREATE TABLE IF NOT EXISTS actions(n INTEGER PRIMARY KEY AUTOINCREMENT, chat TEXT, base_fp TEXT, event TEXT);"
                "CREATE TABLE IF NOT EXISTS notices(n INTEGER PRIMARY KEY AUTOINCREMENT, chat TEXT, fp TEXT, body TEXT);"
                "CREATE TABLE IF NOT EXISTS revs(chat TEXT PRIMARY KEY, rev INTEGER);")

    async def close(self) -> None:
        for task in list(self.tasks):
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        await self.child.close()
        self.db.close()

    def _lock(self, chat: str) -> asyncio.Lock:
        return self._locks.setdefault(chat, asyncio.Lock())

    # ---- saved state

    def _acts(self, chat: str, fp: str) -> list[tuple[int, dict]]:
        return [(n, json.loads(e)) for n, e in self.db.execute(
            "SELECT n, event FROM actions WHERE chat=? AND base_fp=? ORDER BY n", (chat, fp))]

    async def _replay(self, st: dict, events) -> dict:
        for event in events:
            if event.get("fix"):  # the engine names a player only once
                st = {**st, "player": ""}
            st = (await self.child.call("step", st, event))["state"]
        return st

    def _saved(self, chat: str, fp: str) -> tuple[dict, str | None, str] | None:
        """(state, parent, card name) of one snapshot."""
        row = self.db.execute("SELECT state, parent, card FROM snap WHERE chat=? AND fp=?", (chat, fp)).fetchone()
        return (json.loads(row[0]), row[1], row[2]) if row else None

    async def _load(self, chat: str, fp: str) -> dict | None:
        """A snapshot with the acts made on it. Carried ones are already inside it."""
        row = self._saved(chat, fp)
        return None if row is None else await self._replay(
            row[0], [e for _, e in self._acts(chat, fp) if not e.get("carried")])

    def _rows(self, fps) -> list[tuple[str, str, str]]:
        fps = [f for f in fps if f]
        return self.db.execute(f"SELECT chat, fp, card FROM snap WHERE fp IN ({','.join('?' * len(fps))}) ORDER BY t DESC",
                               fps).fetchall() if fps else []

    def _base(self, key: str, messages: list, main: str) -> tuple[str, str] | None:
        """The newest assistant message with a snapshot. Another chat key is taken only for a long enough reply of the
        same card: trimmed old messages change the key."""
        for msg in reversed(messages):
            if not (isinstance(msg, dict) and msg.get("role") == "assistant" and isinstance(msg.get("content"), str)):
                continue
            rows = self._rows(story.request_marks(msg["content"]))
            if found := next((r for r in rows if r[0] == key), None) or next(
                    (r for r in rows if r[2] == main and len(r[1].split()) >= 6), None):
                return found[0], found[1]
        return None

    def _rev(self, chat: str) -> int:
        row = self.db.execute("SELECT rev FROM revs WHERE chat=?", (chat,)).fetchone()
        return row[0] if row else 0

    def _bump(self, chat: str, fp: str, notices) -> None:
        self.db.execute("INSERT OR REPLACE INTO revs VALUES(?, ?)", (chat, self._rev(chat) + 1))
        for notice in notices or []:
            self.db.execute("INSERT INTO notices(chat, fp, body) VALUES(?, ?, ?)", (chat, fp, json.dumps(notice)))

    def _add_act(self, chat: str, fp: str, event: dict) -> None:
        self.db.execute("INSERT INTO actions(chat, base_fp, event) VALUES(?, ?, ?)", (chat, fp, json.dumps(event)))

    def _trim(self, chat: str) -> None:
        old = self.db.execute("SELECT fp FROM snap WHERE chat=? AND fp!='' ORDER BY t DESC, rowid DESC LIMIT -1 OFFSET ?",
                              (chat, SNAPSHOTS_MAX)).fetchall()
        for (fp,) in old:
            for table, column in (("snap", "fp"), ("actions", "base_fp"), ("notices", "fp")):
                self.db.execute(f"DELETE FROM {table} WHERE chat=? AND {column}=?", (chat, fp))

    def _carried(self, chat: str, base: str) -> list[dict]:
        """Menu choices and answers saved on the replies made from base before: a reply written again keeps them."""
        kept: dict[str, dict] = {}
        for (raw,) in self.db.execute("SELECT a.event FROM actions a JOIN snap s ON s.chat=a.chat AND s.fp=a.base_fp"
                                      " WHERE s.chat=? AND s.parent=? ORDER BY a.n", (chat, base)):
            event = {k: v for k, v in json.loads(raw).items() if k != "carried"}
            if event.get("type") == "answer" or event.get("act") in MENU_KINDS:
                same = json.dumps(event, sort_keys=True)
                kept.pop(same, None)
                kept[same] = event
        return list(kept.values())

    # ---- one chat turn

    async def prepare(self, key: str, messages: list, main: str, player: str = "", card: str = "", persona: str = "",
                      present=(), last=(), ideas: bool = True) -> Turn | None:
        """The note for this request and what commit needs; None = this turn goes without the game."""
        try:
            chat, base = self._base(key, messages, main) or (key, "")
            async with self._lock(chat):
                row = self._saved(chat, base)
                if row is None:
                    st = await self.child.call("newGame", {"seed": random.randrange(1, 2 ** 31), "main": main,
                                                           "player": player, "card": card, "persona": persona})
                    with self.db:
                        self.db.execute("INSERT OR REPLACE INTO snap VALUES(?, '', NULL, ?, ?, ?)",
                                        (chat, json.dumps(st), self.clock(), main))
                else:
                    st = row[0]
                acts = self._acts(chat, base)
                carried = self._carried(chat, base)
                events = [e for _, e in acts if not e.get("carried")] + carried
                old = st.get("player")  # none: also a chat saved before the name was known
                sure = player and re.search(rf"(?<!\w){re.escape(player)}(?!\w)", persona)
                if player and (not old or (sure and old != player)):  # the persona corrects a wrong stored name
                    events.append({"type": "player", "name": player, **({"fix": True} if old else {})})
                st = await self._replay(st, events)
                note = await self.child.call("note", st, {"present": list(present), "last": list(last),
                                                          "missing": bool(st.get("missing")), "ideas": ideas})
                newest = self.db.execute("SELECT MAX(t) FROM snap WHERE chat=? AND fp!=''", (chat,)).fetchone()[0]
            idle = (self.clock() - newest) / 3600 if newest else 0
            return Turn(chat, base, max((n for n, _ in acts), default=0), events, carried, note or "", idle, card, persona)
        except (GameError, sqlite3.Error, KeyError, TypeError) as exc:
            log.warning("game skipped this turn: %s", exc)
            return None

    async def commit(self, turn: Turn, reply: str, body: str, present=(), place: str = "", when: str = "",
                     user: str = "") -> None:
        """The finished reply: step the state, save it under the reply's fingerprint, start the requests."""
        fp = story.fingerprint(reply)
        if not fp:
            return
        try:
            async with self._lock(turn.chat):
                base = self._saved(turn.chat, turn.base)
                if base is None:
                    return
                st = await self._replay(base[0], turn.events)
                # the engine recaps from 8 hours on; game_idle_h moves that point
                idle = max(turn.idle_h, 8) if turn.idle_h >= self.idle_after else 0
                got = await self.child.call("step", st, {
                    "type": "reply", "facts": await self.child.call("readTag", body), "present": list(present),
                    "place": place, "time": when, "user": user, "reply": reply, "card": turn.card,
                    "persona": turn.persona, "idle_h": idle})
                # an answer to a request this reply made again is already here
                st = await self._replay(got["state"], [e for e in turn.carried if e.get("type") == "answer"])
                asks = [a for a in got.get("asks") or [] if a["id"] in (st.get("pending") or {})]
                st["missing"] = bool(turn.note) and not body  # the next note reminds once
                # acts made while this reply was being written move on top of it
                later = [e for n, e in self._acts(turn.chat, turn.base) if n > turn.seen and not e.get("carried")]
                parent = base[1] if fp == turn.base else turn.base
                with self.db:
                    self.db.execute("DELETE FROM actions WHERE chat=? AND base_fp=?", (turn.chat, fp))
                    self.db.execute("DELETE FROM notices WHERE chat=? AND fp=?", (turn.chat, fp))
                    self.db.execute("INSERT OR REPLACE INTO snap VALUES(?, ?, ?, ?, ?, ?)",
                                    (turn.chat, fp, parent, json.dumps(st), self.clock(), base[2]))
                    for event in turn.carried:
                        self._add_act(turn.chat, fp, {**event, "carried": True})
                    for event in later:
                        self._add_act(turn.chat, fp, event)
                    self._bump(turn.chat, fp, got.get("notices"))
                    self._trim(turn.chat)
            self._start_asks(turn.chat, fp, asks)
        except (GameError, sqlite3.Error, KeyError, TypeError) as exc:
            log.warning("game did not take the reply: %s", exc)

    # ---- the game's own requests

    def _start_asks(self, chat: str, fp: str, asks) -> None:
        if not asks:
            return
        task = asyncio.create_task(self._run_asks(chat, fp, list(asks)))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def _run_asks(self, chat: str, fp: str, asks: list) -> None:
        try:
            while asks:
                ask = asks.pop(0)
                async with self._ask_lock:
                    text = None
                    for _ in range(ASK_TRIES):
                        recent = self._asked[chat] = [t for t in self._asked.get(chat, []) if self.clock() - t < 3600]
                        if len(recent) >= ASKS_PER_HOUR:
                            break
                        recent.append(self.clock())
                        if (text := await self.ask(ask["system"], ask["prompt"], ask["max"])) is not None:
                            break
                if text is not None:
                    asks += await self._answer(chat, fp, {"type": "answer", "ask": ask["id"], "text": text})
        except Exception as exc:  # a background job: never loud, never the chat's problem
            log.warning("game request dropped: %s", type(exc).__name__)

    async def _answer(self, chat: str, fp: str, event: dict) -> list:
        """Apply an answer to the reply that asked, the replies written after it and the newest one."""
        async with self._lock(chat):
            targets = [fp]
            for parent in targets:
                targets += [f for (f,) in self.db.execute("SELECT fp FROM snap WHERE chat=? AND parent=?", (chat, parent))
                            if f not in targets]
            newest = self.db.execute("SELECT fp FROM snap WHERE chat=? ORDER BY t DESC, rowid DESC", (chat,)).fetchone()
            if newest and newest[0] not in targets:
                targets.append(newest[0])
            more: dict[str, dict] = {}
            for target in targets:
                st = await self._load(chat, target)
                if st is None:
                    continue
                got = await self.child.call("step", st, event)
                if got["state"] != st:
                    with self.db:
                        self._add_act(chat, target, event)
                        self._bump(chat, target, got.get("notices") if target == fp else None)
                    more.update({a["id"]: a for a in got.get("asks") or []})  # unreadable: asked once more
            return list(more.values())

    # ---- the menu

    def _find(self, marks: list) -> tuple[str, str] | None:
        """(chat, the reply on screen) for the page's markers, newest first: the chat with the most of them, and its
        first marker that has a snapshot."""
        each = [{m, *story.request_marks(m)} for m in marks]
        rows = self._rows(set().union(*each))
        if not rows:
            return None
        chats = [r[0] for r in rows]
        chat = max(dict.fromkeys(chats), key=chats.count)  # rows are newest first: a tie goes to the newer chat
        own = [r[1] for r in rows if r[0] == chat]
        return chat, next(fp for group in each for fp in own if fp in group)

    async def _page(self, chat: str, fp: str, st: dict) -> dict:
        view = await self.child.call("view", st)
        if self._settings is None:
            self._settings = await self.child.call("SETTINGS")
        values = st.get("settings") or {}
        settings = [{**{k: d[k] for k in ("key", "label", "group", "kind", "harsh") if k in d},
                     "value": values.get(d["key"], d.get("def"))} for d in self._settings]
        line, parents = [fp], dict(self.db.execute("SELECT fp, parent FROM snap WHERE chat=?", (chat,)))
        while (up := parents.get(line[-1])) is not None and up not in line:
            line.append(up)
        notices = [{**json.loads(body), "id": n} for n, at, body in self.db.execute(
            "SELECT n, fp, body FROM notices WHERE chat=? ORDER BY n DESC", (chat,)) if at in line]
        return {"on": bool(values.get("game", True)), "rev": self._rev(chat), "view": view, "settings": settings,
                "notices": notices[:NOTICES_MAX][::-1], "odds": view.pop("odds", None) or {}}

    async def page(self, marks: list) -> dict:
        """GameError when the engine cannot answer."""
        if not (found := self._find(marks)):
            return {"on": True, "view": None}
        async with self._lock(found[0]):
            return await self._page(*found, await self._load(*found))

    async def act(self, marks: list, body: dict) -> dict:
        if not (found := self._find(marks)):
            return {"on": True, "view": None}
        chat, fp = found
        async with self._lock(chat):
            st = await self._load(chat, fp)
            event = {**body, "type": "act"}
            got = await self.child.call("step", st, event)
            if got["state"] != st:
                with self.db:
                    self._add_act(chat, fp, event)
                    self._bump(chat, fp, got.get("notices"))
            page = await self._page(chat, fp, got["state"])
        self._start_asks(chat, fp, got.get("asks"))
        return {**page, **{k: got[k] for k in ("roll", "line") if got.get(k)}}

"""Play page: the /play routes. Turns run through the bridge's own chat(); the story folder is the save."""
import asyncio
import copy
import datetime
import json
import logging
import re
import secrets
import sys
import time
from pathlib import Path

from aiohttp import web

import lore
import play_store
from cards import FIELD_MAX, CharacterCard
from heartmorrow_turns import live_link, relative_image
from play_store import StoryError

HERE = Path(__file__).resolve().parent
PAGE_DIR = HERE / "play"  # index.html, home.js, play.css
CORE_DIR = HERE.parent / "scene_core"  # core.js and roam.js are served from here, so there is no copy to keep in sync
STORIES_DIR = HERE.parent / "story_import" / "stories"
FILE_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")
TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css"}
IMPORT_MAX = 20 * 1024 * 1024
log = logging.getLogger("play")


def _error(message: str, status: int) -> web.Response:
    return web.json_response({"error": {"message": message}}, status=status)


def _status(exc: StoryError) -> int:
    text = str(exc)
    return 404 if text == "no such story" else 400 if text == "nothing to redo" else 500


def _when() -> str:
    now = datetime.datetime.now()
    return f"{now:%B} {now.day}, {now.year} {now.hour % 12 or 12}:{now.minute:02d}{'am' if now.hour < 12 else 'pm'}"


class PlayTurn:
    """The picture hook of one Play attempt (what heartmorrow_turns.Turn is for a date): the newest attempt of its story
    is current; finish() keeps the picture and writes it into the saved reply, now or as soon as the reply is saved."""

    def __init__(self, latest: dict, key: str, folder: Path, player_index: int, writer):
        self._latest, self._key, self.folder, self._writer = latest, key, folder, writer
        self.story_id = f"{key}:{player_index}"
        self.render_key = secrets.token_hex(16)
        self.queued = False
        self.reply = None
        self.state = None  # None while pending, then "ready", "failed" or "none"
        self.picture = None  # {"layer", "file", "room"} of a ready picture
        self.reply_index = None  # message index of the saved reply
        self.written = False

    @property
    def current(self) -> bool:
        return self._latest.get(self._key) is self

    def complete(self, text: str) -> None:
        self.reply = text

    def finish(self, state: str, *, shot=None, root=None, find=None, room_file=None) -> None:
        if self.state is not None:
            return
        picture = None
        if shot and root is not None:
            image = relative_image(shot.url, root, find)
            room = (relative_image(shot.room, root, find) or room_file) if shot.room else None
            if image and not (shot.room and not room):
                picture = {"layer": shot.layer, "file": image, "room": room}
        if state == "ready" and picture is None:
            state = "none"
        self.state, self.picture = state, picture if state == "ready" else None
        self.flush()

    def saved(self, index: int) -> None:
        self.reply_index = index
        self.flush()

    def flush(self) -> None:
        if self.picture and self.reply_index is not None and not self.written:
            self._writer(self)


def add_routes(app: web.Application, *, cfg, chat, states, check_auth, find, register, story_marks, last_render, slot,
               regen, view, public_base, output_root) -> None:
    stories_dir = Path(cfg.get("stories_dir") or STORIES_DIR)
    history_chars = int(cfg.get("play_history_chars", 30000))
    lore_chars = int(cfg.get("play_lore_chars", 20000))
    latest: dict = {}  # chat key -> the newest PlayTurn of that story
    busy: set = set()  # folder names with a turn running
    links: dict = {}  # output-relative file -> its /img/ link

    def auth(request):
        check_auth(request, cfg)

    def folder_of(request) -> Path:
        return play_store.story_folder(stories_dir, request.match_info["folder"])

    def restore(story, key: str) -> None:
        """The bridge copy goes back into the bridge when it does not know this story (another PC, a reset state file)."""
        meta = story.header.get("chat_metadata", {}).get("scene_memory", {})
        bridge = meta.get("bridge") if isinstance(meta, dict) else None
        if isinstance(bridge, dict) and bridge and not states.data.get(key):
            states.data[key] = copy.deepcopy(bridge)
            states.save()

    async def body_of(request) -> dict:
        try:
            body = await request.json()
        except ValueError:
            return {}
        return body if isinstance(body, dict) else {}

    # ---- page --------------------------------------------------------------
    def send_file(path: Path, data: bytes | None = None) -> web.Response:
        try:
            data = path.read_bytes() if data is None else data
        except OSError:
            raise web.HTTPNotFound()
        return web.Response(body=data, content_type=TYPES.get(path.suffix, "application/octet-stream"),
                            charset="utf-8", headers={"Cache-Control": "no-cache"})

    async def page(request):
        return send_file(PAGE_DIR / "index.html")

    async def files(request):
        name = request.match_info["name"]
        if name == "core.js":
            try:
                core = (CORE_DIR / "core.js").read_text(encoding="utf-8").replace("\r\n", "\n").rstrip("\n") + "\n"
                roam = (CORE_DIR / "roam.js").read_text(encoding="utf-8").replace("\r\n", "\n").rstrip("\n") + "\n"
            except OSError:
                raise web.HTTPNotFound()
            return send_file(CORE_DIR / "core.js", (core + roam).encode("utf-8"))
        if not FILE_NAME.match(name) or Path(name).suffix not in TYPES:
            raise web.HTTPNotFound()
        return send_file(PAGE_DIR / name)

    # ---- stories -----------------------------------------------------------
    async def list_(request):
        auth(request)
        entries = play_store.list_stories(stories_dir)
        for entry in entries:
            try:
                story = play_store.load(stories_dir / entry["folder"])
            except StoryError:
                entry.update(cover=None, people=[], chapter="")
                continue
            meta = story.header.get("chat_metadata", {}).get("scene_memory", {})
            play_id = meta.get("play_id") if isinstance(meta, dict) else None
            pic = shown(play_store.newest_picture(story))
            entry["cover"] = (pic.get("room") or pic["url"]) if pic else None
            key = "play:" + play_id if isinstance(play_id, str) and play_id else None
            people = []
            if key:
                outfits = states.data.get(key, {}).get("outfits", {})
                if isinstance(outfits, dict):
                    people = list(outfits)[:3]
            entry["people"] = people
            chapter = ""
            if key and key in states.data:
                chapters = states.story(key).get("chapters")
                if isinstance(chapters, list) and chapters and isinstance(chapters[-1], dict):
                    name = chapters[-1].get("name")
                    if isinstance(name, str):
                        chapter = name
            entry["chapter"] = chapter
        return web.json_response(entries)

    def open_answer(story):
        fresh = "play_id" not in story.header.get("chat_metadata", {}).get("scene_memory", {})
        play_id = play_store.ensure_play_id(story)
        restore(story, "play:" + play_id)
        if fresh:
            play_store.save(story)
        view["mode"] = "vn"  # the VN picture size and the sprite over a room depend on it
        states.set_view_mode("vn")
        return {"name": play_store.char_name(story), "user_name": play_store.user_name(story),
                "play_id": play_id, "messages": play_store.visible(story)}

    async def open_(request):
        auth(request)
        try:
            folder = folder_of(request)
            answer = open_answer(play_store.load(folder))
        except StoryError as exc:
            return _error(str(exc), _status(exc))
        return web.json_response(answer)

    def card_of(story) -> CharacterCard:
        char, user = play_store.char_name(story), play_store.user_name(story)

        def field(name):
            value = story.card.get(name)
            return play_store.macros(value, char, user)[:FIELD_MAX] if isinstance(value, str) else ""
        return CharacterCard(name=char[:200], appearance=field("description"), outfit="", traits=field("personality"))

    def write_picture(turn: PlayTurn) -> None:
        """Add a finished picture to its reply in the story file, unless a redo or a newer turn replaced that reply."""
        if not turn.current:
            return
        try:
            story = play_store.load(turn.folder)
            index = turn.reply_index
            if index >= len(story.messages) or story.messages[index].get("mes") != turn.reply:
                return
            play_store.set_picture(story, index, turn.picture)
            play_store.save(story)
            turn.written = True
        except StoryError as exc:
            log.warning("could not save a picture: %s", exc)

    async def run_turn(request, redo: bool) -> web.Response:
        auth(request)
        try:
            folder = folder_of(request)
        except StoryError as exc:
            return _error(str(exc), _status(exc))
        text = None
        if not redo:
            text = (await body_of(request)).get("text")
            if not isinstance(text, str) or not text.strip():
                return _error("Say something first.", 400)
        name = folder.name
        if name in busy:
            return _error("a turn is still running", 409)
        busy.add(name)
        try:
            return await turn_locked(request, folder, text, redo)
        finally:
            busy.discard(name)

    async def turn_locked(request, folder: Path, text, redo: bool) -> web.Response:
        try:
            story = play_store.load(folder)
            play_id = play_store.ensure_play_id(story)
            key = "play:" + play_id
            char, user = play_store.char_name(story), play_store.user_name(story)
            if redo:
                index, text = play_store.redo_target(story)
                text = play_store.macros(text, char, user)
                upto = index - 1
            else:
                upto = len(story.messages)
            messages, active = play_store.build_messages(story, upto, text, history_chars=history_chars,
                                                           lore_chars=lore_chars)
        except StoryError as exc:
            return _error(str(exc), _status(exc))
        if active.left_out:
            log.info("play: %d world entries left out of the prompt", active.left_out)
        restore(story, key)
        replies = [{"role": "assistant", "content": play_store.macros(m.get("mes", ""), char, user)}
                   for m in story.messages[:upto] if not m.get("is_user") and m.get("is_system") is not True]
        previous = latest.get(key)
        turn = PlayTurn(latest, key, folder, upto, write_picture)
        latest[key] = turn
        saved = False
        try:
            try:
                resp = await chat(request, False, turn, body={"messages": messages}, chat_key=key, card=card_of(story),
                                  marks=story_marks(replies))
            finally:
                if not turn.queued:
                    turn.finish("none")
            if resp.status != 200 or turn.reply is None:
                return _error(f"The AI did not answer (status {resp.status}). Your line was not sent.", 502)
            try:
                fresh = play_store.load(folder)  # a picture may have been written meanwhile
                meta = fresh.header.setdefault("chat_metadata", {}).setdefault("scene_memory", {})
                meta.setdefault("play_id", play_id)
                meta["lore_log"] = lore.record(meta.get("lore_log"), upto + 1, active.fired)
                meta["lore_last"] = {"at": upto + 1, "used": active.used, "left_out": active.left_out}
                when = _when()
                if redo:
                    index, _ = play_store.redo_target(fresh)
                    play_store.replace_reply(fresh, index, turn.reply, when)
                else:
                    play_store.add_turn(fresh, text, turn.reply, when)
                    index = len(fresh.messages) - 1
                meta["bridge"] = play_store.bridge_copy(states.data.get(key, {}))
                play_store.save(fresh)
            except StoryError as exc:
                return _error(str(exc), _status(exc))
            saved = True
            turn.saved(index)
            shown = play_store.visible(fresh)
            item = next(v for v in shown if v["id"] == f"m{index}s{fresh.messages[index].get('swipe_id') or 0}")
            if redo:
                return web.json_response({"reply": item})
            player = next(v for v in shown if v["id"].startswith(f"m{index - 1}s"))
            return web.json_response({"player": player, "reply": item})
        finally:
            if not saved and latest.get(key) is turn:  # a failed line must not hide the story's earlier picture
                if previous is None:
                    latest.pop(key, None)
                else:
                    latest[key] = previous

    async def turn(request):
        return await run_turn(request, False)

    async def redo(request):
        return await run_turn(request, True)

    # ---- lore --------------------------------------------------------------
    def lore_answer(story):
        meta = story.header.get("chat_metadata")
        meta = meta.get("scene_memory") if isinstance(meta, dict) else None
        last = meta.get("lore_last") if isinstance(meta, dict) else None
        fired = last.get("used", []) if isinstance(last, dict) and last.get("at") == len(story.messages) - 1 else []
        return {**lore.book_view(story.card.get("character_book")), "budget_chars": lore_chars, "fired": fired}

    async def lore_get(request):
        auth(request)
        try:
            folder = folder_of(request)
            story = play_store.load(folder)
        except StoryError as exc:
            return _error(str(exc), _status(exc))
        return web.json_response(lore_answer(story))

    async def lore_post(request):
        auth(request)
        try:
            folder = folder_of(request)
        except StoryError as exc:
            return _error(str(exc), _status(exc))
        try:
            body = json.loads(await request.text())
        except ValueError as exc:
            return _error(str(exc), 400)
        if folder.name in busy:  # checked after the body is read: no await from here to the save
            return _error("a turn is still running", 409)
        try:
            story = play_store.load(folder)
            new_book = lore.apply_edit(story.card.get("character_book"), body)
            play_store.save_book(folder, new_book)
            story = play_store.load(folder)
        except lore.LoreError as exc:
            return _error(str(exc), 400)
        except StoryError as exc:
            return _error(str(exc), _status(exc))
        return web.json_response(lore_answer(story))

    # ---- pictures ----------------------------------------------------------
    def link(file: str) -> str | None:
        found = live_link(file, links.get(file), find, register)
        if found:
            links[file] = found
        return found

    def shown(record) -> dict | None:
        if not isinstance(record, dict) or not isinstance(record.get("file"), str):
            return None
        image = link(record["file"])
        room = link(record["room"]) if isinstance(record.get("room"), str) and record["room"] else None
        if not image or (record.get("room") and not room):
            return None
        return {"url": image, "layer": record.get("layer") or "full", **({"room": room} if room else {})}

    async def picture(request):
        auth(request)
        try:
            folder = folder_of(request)
            story = play_store.load(folder)
        except StoryError as exc:
            return _error(str(exc), _status(exc))
        meta = story.header.get("chat_metadata", {}).get("scene_memory", {})
        play_id = meta.get("play_id") if isinstance(meta, dict) else None
        key = "play:" + play_id if play_id else None
        attempt = latest.get(key)
        if attempt and attempt.state is None:
            return web.json_response({"state": "none", "reason": "",
                                      "step": (slot.status() or "waiting") if slot.busy(key) else "waiting"})
        if attempt and attempt.state == "failed":
            return web.json_response({"state": "failed", "reason": "the picture could not be drawn"})
        record = play_store.newest_picture(story)
        if attempt and attempt.state == "ready" and not attempt.written and attempt.picture:
            record = attempt.picture  # finished, the reply is saved but the picture is not written yet
        found = shown(record)
        if not found:
            return web.json_response({"state": "kept", "reason": "", "step": ""})
        return web.json_response({"state": "ok", "reason": "", "step": "", **found})

    async def redraw(request):
        auth(request)
        message = "Play a turn first: PIC redraws this story's last scene."
        try:
            folder = folder_of(request)
            story = play_store.load(folder)
        except StoryError as exc:
            return _error(str(exc), _status(exc))
        meta = story.header.get("chat_metadata", {}).get("scene_memory", {})
        play_id = meta.get("play_id") if isinstance(meta, dict) else None
        if not play_id or last_render.get("key") != "play:" + play_id:
            return _error(message, 404)
        resp = await regen(request)
        if resp.status != 200:
            return resp
        try:
            data = json.loads(resp.text)
            base = public_base(request)
            strip = lambda url: url.removeprefix(base) if isinstance(url, str) else None
            image = relative_image(strip(data.get("url")) or "", output_root, find)
            room = relative_image(strip(data.get("room")), output_root, find) if data.get("room") else None
            story = play_store.load(folder)
            index = next((i for i in range(len(story.messages) - 1, -1, -1) if not story.messages[i].get("is_user")), None)
            if image and index is not None:
                play_store.set_picture(story, index, {"layer": data.get("layer") or "full", "file": image, "room": room})
                play_store.save(story)
        except (StoryError, ValueError) as exc:
            log.warning("could not save the redrawn picture: %s", exc)
        return resp

    # ---- saves, rewind and album -------------------------------------------
    async def saves_list(request):
        auth(request)
        try:
            folder = folder_of(request)
        except StoryError as exc:
            return _error(str(exc), _status(exc))
        return web.json_response([{**meta, "picture": shown(meta.get("picture"))}
                                  for meta in play_store.list_slots(folder)])

    async def save_make(request):
        auth(request)
        try:
            folder = folder_of(request)
        except StoryError as exc:
            return _error(str(exc), _status(exc))
        name = (await body_of(request)).get("name")
        if folder.name in busy:
            return _error("A turn is still running.", 409)
        try:
            meta = play_store.save_slot(play_store.load(folder), name, time.time())
        except StoryError as exc:
            return _error(str(exc), _status(exc))
        return web.json_response({**meta, "picture": shown(meta.get("picture"))})

    async def save_load(request):
        auth(request)
        try:
            folder = folder_of(request)
        except StoryError as exc:
            return _error(str(exc), _status(exc))
        if folder.name in busy:
            return _error("A turn is still running.", 409)
        try:
            answer = open_answer(play_store.load_slot(folder, request.match_info["slot"], time.time()))
        except StoryError as exc:
            return _error(str(exc), _status(exc))
        return web.json_response(answer)

    async def branch_(request):
        auth(request)
        try:
            folder = folder_of(request)
        except StoryError as exc:
            return _error(str(exc), _status(exc))
        if folder.name in busy:
            return _error("A turn is still running.", 409)
        try:
            name = play_store.branch_slot(stories_dir, folder, request.match_info["slot"])
        except StoryError as exc:
            return _error(str(exc), _status(exc))
        return web.json_response({"folder": name})

    async def rewind_(request):
        auth(request)
        try:
            folder = folder_of(request)
        except StoryError as exc:
            return _error(str(exc), _status(exc))
        index = (await body_of(request)).get("index")
        if folder.name in busy:
            return _error("A turn is still running.", 409)
        if not isinstance(index, int) or isinstance(index, bool):
            return _error("index must be a number", 400)
        try:
            story = play_store.load(folder)
            play_store.rewind(story, index, time.time())
            answer = open_answer(story)
        except StoryError as exc:
            return _error(str(exc), _status(exc))
        return web.json_response(answer)

    async def album_(request):
        auth(request)
        try:
            folder = folder_of(request)
            story = play_store.load(folder)
        except StoryError as exc:
            return _error(str(exc), _status(exc))
        return web.json_response([p for p in (shown(r) for r in play_store.album(story)) if p])

    # ---- import ------------------------------------------------------------
    async def import_(request):
        auth(request)
        too_big = _error("The file is too big (20 MB at most).", 413)
        if request.content_length is not None and request.content_length > IMPORT_MAX:
            return too_big
        chunks, size = [], 0
        while True:
            chunk = await request.content.read(65536)
            if not chunk:
                break
            size += len(chunk)
            if size > IMPORT_MAX:
                return too_big
            chunks.append(chunk)
        data = b"".join(chunks)
        if not data:
            return _error("empty upload", 400)
        filename = request.query.get("filename") or "upload"
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-I", str(HERE / "play_import.py"), str(stories_dir), filename,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        try:
            out, _ = await asyncio.wait_for(proc.communicate(data), 60)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            return _error("The import took too long.", 504)
        try:
            answer = json.loads(out.decode("utf-8", "replace"))
        except ValueError:
            answer = None
        if proc.returncode == 0 and isinstance(answer, dict) and "error" not in answer:
            return web.json_response(answer)
        message = answer.get("error") if isinstance(answer, dict) else None
        return _error(message if isinstance(message, str) and message else "The import failed.", 400)

    app.router.add_get("/play", page)
    app.router.add_get("/play/files/{name}", files)
    app.router.add_get("/play/api/stories", list_)
    app.router.add_post("/play/api/import", import_)
    app.router.add_post("/play/api/stories/{folder}/open", open_)
    app.router.add_post("/play/api/stories/{folder}/turn", turn)
    app.router.add_post("/play/api/stories/{folder}/redo", redo)
    app.router.add_get("/play/api/stories/{folder}/lore", lore_get)
    app.router.add_post("/play/api/stories/{folder}/lore", lore_post)
    app.router.add_get("/play/api/stories/{folder}/picture", picture)
    app.router.add_post("/play/api/stories/{folder}/redraw", redraw)
    app.router.add_get("/play/api/stories/{folder}/saves", saves_list)
    app.router.add_post("/play/api/stories/{folder}/saves", save_make)
    app.router.add_post("/play/api/stories/{folder}/saves/{slot}/load", save_load)
    app.router.add_post("/play/api/stories/{folder}/saves/{slot}/branch", branch_)
    app.router.add_post("/play/api/stories/{folder}/rewind", rewind_)
    app.router.add_get("/play/api/stories/{folder}/album", album_)

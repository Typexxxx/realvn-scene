"""Janitor AI bridge: authenticated OpenAI-style proxy to OpenRouter."""
import argparse
import asyncio
import base64
import binascii
import copy
import functools
import hashlib
import hmac
import json
import logging
import random
import re
import secrets
import sqlite3
import sys
import time
import urllib.request
from contextlib import asynccontextmanager
from pathlib import Path
from typing import NamedTuple
from urllib.parse import quote, urlparse

import aiohttp
from aiohttp import web

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:  # embedded Python's ._pth never adds the script folder
    sys.path.insert(0, str(HERE))

from card_files import read_card_bytes
from cards import FIELD_MAX, PERSONA, READ_MAX, CharacterCard, card_from_text, look_of, read_card, same_person, sync_character
import game
import heartmorrow_turns as heartmorrow
import play
from extension_hub import ExtensionHub
from face import INSTRUCTION, PHRASES, FaceTag, TagStripper, parse_tag
from scene import SceneTrigger, extract_lora_tag
from prepaint import wanted
from scheduler import Dropped, GpuSlot
import roam
import st_export
import state
import story
from state import ChatStates, StateStripper, parse_states
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)
DEFAULT_OUTPUT_DIR = str(Path.home() / "ComfyUI" / "output")  # config "comfy_output_dir" overrides it
LOOPBACK_HOSTS = {"127.0.0.1", "localhost"}
IDEA_MAX = 3900  # under the node's 4000; the card lines, state line and view line are never cut, the scene is
CARD_LINE_MAX = 600
WIDE_SIZE = {"width": 1216, "height": 832}  # picture size in VN mode
_now = time.monotonic  # the clock for the room-failure memory (tests replace it)
ROOM_RETRY_S = 600  # a failed room is not tried again for this long
ROOM_IDEA = ("An empty {place}{time}, seen from where a visitor stands, as a wide visual-novel background. "
             "No people at all: write no humans and scenery, and no character, body or clothing tags.")
ROAM_MODEL = "qwen3:4b-instruct-2507-q4_K_M"
_roam_rng = random.Random()  # picks who calls out when the player walks in; tests patch it
FOLLOWERS_MAX = 3
FOLLOWER_NAME_MAX = 80
TOWN_CONTEXT_MAX, TOWN_NAME_MAX, TOWN_LOOK_MAX, TOWN_ID_MAX = 2000, 80, 300, 200  # POST .../town/{worldId}/roam input caps
GO_AREA_MAX = 80  # longest area id the roam route accepts in `go`
BANGS_MAX = 200  # cached `!` lines per chat, oldest dropped
BANG_WRITES_MAX = 8  # lines written per painter pass
ROOM_LINE_MAX = 500  # idea space kept free for the "Room: ..." line of a saved room
POSE_LINE_MAX = 200  # and for the line that names a posed picture's pose, outfit and place
VIEW_LINE_MAX = 400  # and for the "View: ..." line of a whole picture
PEOPLE_MAX = 3  # people given a look line in one idea
CLOTHING = re.compile(r"\b(?:t-?shirts?|shirts?|tank tops?|crop tops?|tops|blouses?|shorts|jeans|pants|trousers|skirts?|dress(?:es)?"
                      r"|(?<!over )heels|shoes|boots?|socks?|stockings?|thigh-?highs?|lingerie|bras?|panties|underwear|bikinis?"
                      r"|swimsuits?|jackets?|hoodies?|sweaters?|robes?|gowns?|leggings|tights|aprons?|outfits?|clothes)\b"
                      r"|^\W*(?:wears?|wearing|dressed in)\b", re.I)
VIEWER = state.VIEWER
SPEAKER = re.compile(r"^[\W_]*([A-Z][\w' ]{0,30}?)\s*:", re.MULTILINE)
EMPTY_ROOM_TAGS = {"no humans", "scenery", "solo", "no people", "empty", "empty room"}
# saved room tags about the rendering or the camera, not the place: they fight the scene that is drawn in the room
ROOM_NOISE = re.compile(
    r"masterpiece|(?:best|good|high) quality|score_\d.*|highres|absurdres|newest|safe|sensitive|nsfw|explicit|general|"
    r"visual[- ]novel.*|.*\bshot|close[- ]?up|(?:wide|full|medium)[- ](?:view|angle)|viewed from.*|.*\b(?:perspective|"
    r"composition|framing|camera|angle)\b.*|(?:standing|sitting) height|eye[- ]level|from (?:above|below|the side)|pov|"
    r".*\b\d{1,2}(?::\d{2})? ?[ap]\.?m\b.*|.*\b\d{1,2}:\d{2}\b.*", re.IGNORECASE)
RESTART_COMFY = "Restart ComfyUI to see this pose: it still runs the version from before the update."
SPRITE_SCENE = "{who} stands alone, full body, facing the viewer, relaxed neutral pose, plain white background, visual-novel character sprite."
DONE = b"data: [DONE]"
log = logging.getLogger("proxy")


def load_config(path: Path) -> dict:
    cfg = json.loads(Path(path).read_text(encoding="utf-8"))
    if not cfg.get("model"):
        raise SystemExit("config.json: 'model' is empty. Set an OpenRouter model id.")
    if not cfg.get("openrouter_key"):
        raise SystemExit("config.json: 'openrouter_key' is empty. Paste your OpenRouter key.")
    if not cfg.get("proxy_key"):
        cfg["proxy_key"] = secrets.token_urlsafe(32)
        Path(path).write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    return cfg


def check_auth(request: web.Request, cfg: dict) -> None:
    header = request.headers.get("Authorization", "")
    token = header[7:] if header.startswith("Bearer ") else ""
    if not hmac.compare_digest(token.encode(), cfg["proxy_key"].encode()):
        raise web.HTTPUnauthorized(text="unauthorized")


def _ollama_ask(cfg: dict, prompt: str) -> str:
    """Blocking: ask the local Ollama model for JSON; keep_alive 0 frees the GPU for ComfyUI at once."""
    url = (cfg.get("ollama_url") or "http://127.0.0.1:11434").rstrip("/") + "/api/generate"
    body = json.dumps({"model": cfg.get("roam_model", ROAM_MODEL), "prompt": prompt, "stream": False,
                       "format": "json", "keep_alive": 0}).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=float(cfg.get("writer_timeout_s", 300))) as resp:
        return json.loads(resp.read().decode("utf-8")).get("response", "")


REF_IMAGES_MAX = 8
REF_IMAGE_BYTES = 10 * 1024 * 1024
REF_BODY_MAX = REF_IMAGES_MAX * (REF_IMAGE_BYTES * 4 // 3 + 4096)  # base64 JSON of the largest allowed upload
REF_MAGIC = {"image/png": (b"\x89PNG\r\n\x1a\n",), "image/jpeg": (b"\xff\xd8\xff",), "image/webp": (b"RIFF",)}


class BadUpload(Exception):
    pass


def check_reference_body(body) -> dict:
    """The upload body the node route takes, with junk refused here so it is never forwarded."""
    images = body.get("images") if isinstance(body, dict) else None
    if not isinstance(images, list) or not 0 < len(images) <= REF_IMAGES_MAX:
        raise BadUpload(f"send 1-{REF_IMAGES_MAX} images")
    for item in images:
        try:
            magic = REF_MAGIC[item["mime"]]
            data = base64.b64decode(item["b64"], validate=True)
        except (KeyError, TypeError, binascii.Error, ValueError):
            raise BadUpload("each image needs b64 and a png, jpeg or webp mime") from None
        if len(data) > REF_IMAGE_BYTES or not data.startswith(magic) or (magic[0] == b"RIFF" and data[8:12] != b"WEBP"):
            raise BadUpload("image too large or not the type it claims")
    return body


async def _read_limited(request: web.Request, limit: int = REF_BODY_MAX) -> bytes:
    data = bytearray()
    async for chunk in request.content.iter_chunked(65536):
        data.extend(chunk)
        if len(data) > limit:
            raise BadUpload("upload too large")
    return bytes(data)


async def read_reference_upload(request: web.Request):
    """JSON body, or a multipart PNG card file turned into the same body."""
    if not request.content_type.startswith("multipart/"):
        try:
            return json.loads(await _read_limited(request))
        except ValueError:
            raise BadUpload("invalid JSON") from None
    field = await aiohttp.MultipartReader(request.headers, request.content).next()
    if field is None or field.name != "card":
        raise BadUpload("send the card file in the field card")
    png = bytearray()
    while chunk := await field.read_chunk(65536):
        png.extend(chunk)
        if len(png) > REF_IMAGE_BYTES:
            raise BadUpload("card file too large")
    card = await asyncio.to_thread(read_card_bytes, bytes(png))
    if card is None:
        raise BadUpload("not a character card PNG")
    text = "\n".join(card[k] for k in ("description", "personality", "scenario") if card[k].strip())
    return {"source": "sillytavern", "source_url": "", "character": card["name"] or None, "card_text": text,
            "images": [{"b64": base64.b64encode(bytes(png)).decode(), "mime": "image/png", "nearby_text": "", "url": ""}]}


def _strip_think(body: dict) -> dict:
    for choice in body.get("choices") or []:
        msg = choice.get("message") or {}
        if isinstance(msg.get("content"), str):
            msg["content"] = THINK_RE.sub("", msg["content"]).lstrip()
    return body


def real_upstream(cfg: dict):
    async def upstream(payload: dict, stream: bool):
        headers = {"Authorization": f"Bearer {cfg['openrouter_key']}"}
        session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=120))
        try:
            resp = await session.post(OPENROUTER_URL, json=payload, headers=headers)
        except Exception as exc:
            await session.close()
            why = "timed out" if isinstance(exc, asyncio.TimeoutError) else "unreachable"
            return 502, {"error": {"message": "upstream " + why}}
        if not stream or resp.status != 200:
            try:
                async with session, resp:
                    try:
                        return resp.status, await resp.json(content_type=None)
                    except ValueError:
                        return resp.status, {"error": {"message": "upstream returned non-JSON"}}
            except aiohttp.ClientError:
                return 502, {"error": {"message": "upstream read failed"}}

        async def chunks():
            async with session, resp:
                async for chunk in resp.content.iter_any():
                    yield chunk
        return chunks()
    return upstream


def model_why(status: int, data) -> str:
    """'' for an answered chat request, else a short code for the screen's light. Never carries the error text."""
    error = data.get("error") if isinstance(data, dict) else None
    if status == 200:
        if not error or data.get("choices"):
            return ""
        status = error.get("code") if isinstance(error, dict) else None
        status = status if isinstance(status, int) else 0
    if status in (401, 403):
        return "key"
    if status in (402, 429):
        return "credit" if status == 402 else "limit"
    if status in (408, 504) or isinstance(error, dict) and error.get("message") == "upstream timed out":
        return "timeout"
    return "down" if status >= 500 else "other"


def _health(why: str) -> dict:
    return {"state": "failed" if why else "ok", "why": why}


class ImageStore:
    """Maps random tokens to files registered by the proxy. ttl_s 0 = never expire. With a path, tokens
    survive restarts (only files that still exist inside root are loaded)."""

    def __init__(self, ttl_s: int, clock=time.time, path: Path | None = None, root: Path | None = None):
        self.ttl_s = ttl_s
        self._clock = clock
        self.last_render = {"state": "unknown", "why": ""}  # for the screen's Pictures light; memory only
        self.old_node = False  # a pose was asked of a ComfyUI that must restart
        self._path = Path(path) if path else None
        self._items: dict[str, tuple[Path, float, str]] = {}
        if self._path and self._path.is_file():
            try:
                for token, e in json.loads(self._path.read_text(encoding="utf-8")).items():
                    p = Path(e["path"]).resolve()
                    if p.is_file() and (root is None or p.is_relative_to(Path(root).resolve())):
                        self._items[token] = (p, float(e["added"]), str(e.get("character", "")))
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                log.warning("image token file unreadable, starting empty: %s", type(exc).__name__)
                self._items = {}

    def _save(self) -> None:
        if not self._path:
            return
        data = {t: {"path": str(p), "added": a, "character": c} for t, (p, a, c) in self._items.items()}
        tmp = self._path.with_name(self._path.name + ".tmp")
        try:
            tmp.write_text(json.dumps(data), encoding="utf-8")
            tmp.replace(self._path)
        except OSError as exc:
            log.warning("could not save image tokens: %s", type(exc).__name__)

    def add(self, path: Path, character: str = "") -> str:
        token = secrets.token_urlsafe(24)
        self._items[token] = (Path(path).resolve(), self._clock(), character)
        self._save()
        return token

    def get(self, token: str) -> Path | None:
        item = self._items.get(token)
        if item is None:
            return None
        path, added, _ = item
        if self.ttl_s > 0 and self._clock() - added >= self.ttl_s:
            del self._items[token]
            return None
        return path


IMAGES = web.AppKey("images", ImageStore)
GAME = web.AppKey("game", object)  # the story game, None without it
LORA_ALIAS = web.RequestKey("lora_alias", str | None)  # for the make body (Task 6)


def strip_lora_tag(messages: list) -> tuple[list, str | None]:
    """Remove a #lora tag from the last user message only; return (messages, alias)."""
    for i in range(len(messages) - 1, -1, -1):
        msg = messages[i]
        if not isinstance(msg, dict) or msg.get("role") != "user":
            continue
        if not isinstance(msg.get("content"), str):
            break
        text, alias = extract_lora_tag(msg["content"])
        if alias is None:
            break
        return messages[:i] + [{**msg, "content": text}] + messages[i + 1:], alias
    return messages, None


class ComfyError(Exception):
    def __init__(self, status: int, reason: str = ""):
        super().__init__(f"scene memory answered {status}")
        self.status = status
        self.reason = " ".join(reason.split())[:200]  # the node's own message, for the log


def comfy_timeout(cfg: dict, path: str) -> float:
    """Seconds allowed for one ComfyUI call: the writer call loads Ollama models, so config writer_timeout_s (default 300) rules it."""
    return float(cfg.get("writer_timeout_s", 300)) if path.endswith("/writer/make") else 120.0


def real_comfy(cfg: dict):
    base = cfg["comfy_url"].rstrip("/")

    async def comfy(method: str, path: str, body: dict | None) -> dict:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=comfy_timeout(cfg, path))) as session:
            async with session.request(method, base + path, json=body) as resp:
                if resp.status >= 400:
                    raise ComfyError(resp.status, await resp.text())
                return await resp.json(content_type=None)
    return comfy


def messages_hash(messages: list, alias: str | None = None) -> str:
    """Request id: the chat's role/content pairs (tag already stripped) plus the lock, so a changed lock re-renders."""
    pairs = [[m.get("role"), m.get("content")] for m in messages if isinstance(m, dict)]
    if alias:
        pairs.append(["lora", alias])
    blob = json.dumps(pairs, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:32]


IMAGE_FORMATS = {  # config "image_format"; "all" appends every one, numbered (to find what Janitor shows)
    "markdown": "![scene]({url})",
    "markdown_png": "![scene]({url}.png)",
    "html": '<img src="{url}.png" alt="scene">',
    "html_float": '<img src="{url}.png" alt="scene" style="float:right;width:45%;margin:0 0 8px 12px;border-radius:8px">',
}


def append_image(reply: str, image_url: str, fmt: str = "markdown") -> str:
    if fmt == "all":
        body = "\n\n".join(f"{n}. " + t.format(url=image_url) for n, t in enumerate(IMAGE_FORMATS.values(), 1))
    else:
        body = IMAGE_FORMATS[fmt].format(url=image_url)
    return reply + "\n\n" + body


def _register(cfg: dict, store: ImageStore, name: str, character: str = "") -> str | None:
    # The status route returns output-relative names (comfy_batch.outputs joins them to the output folder).
    out = Path(cfg.get("comfy_output_dir") or DEFAULT_OUTPUT_DIR).resolve()
    path = (out / name).resolve()
    if not path.is_relative_to(out) or not path.is_file():
        return None
    return "/img/" + store.add(path, character)


class Made(NamedTuple):
    """One writer render: /img/ path (None when it failed), recipe id, failure reason, output-relative picture name,
    the node's moment ('talk' or 'event', only asked for with a room), its picture prompt and busy (the node stayed
    busy with another render until we gave up: not a real failure)."""
    url: str | None
    recipe_id: str | None
    why: str
    name: str = ""
    moment: str = "talk"
    prompt: str = ""
    busy: bool = False
    takes_moment: bool = False  # a talk's answer: this node knows vn.moment (an older one ignores it)


class Shot(NamedTuple):
    """What the screen shows: an /img/ path, its layer ('full' picture or cut-out 'sprite') and, for a sprite, the
    /img/ path of the room behind it."""
    url: str
    layer: str = "full"
    room: str = ""


async def _poll(cfg: dict, comfy, route: str, store: ImageStore, character: str = "") -> tuple[str | None, str]:
    """(/img/ path or None, output-relative name of the finished picture)."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + float(cfg.get("wait_limit_s", 60)) * 10
    while loop.time() < deadline:
        status = await comfy("GET", route, None)
        if status.get("state") == "complete":
            name = status["images"][0]
            return _register(cfg, store, name, character), name
        if status.get("state") == "failed":
            return None, ""
        await asyncio.sleep(float(cfg.get("poll_s", 2)))
    return None, ""


@asynccontextmanager
async def _open(label: str, keep_if_stale: bool = False):
    """The gate used outside the scene queue: takes no slot."""
    yield


async def _render(cfg: dict, comfy, idea: str, mhash: str, store: ImageStore, alias: str | None,
                  character: str = "", wide: bool = False, room: str = "", skip_talk: bool = False, gate=_open,
                  label: str = "scene", moment: str = "", looks: dict | None = None,
                  states: ChatStates | None = None, key: str = "", person: bool = True) -> Made:
    """One writer render, as one "scene" step of the GPU slot (gate). With room (an output-relative picture name) the
    node draws on that room: a portrait for a talk, a wide picture for an event, and says which in Made.moment.
    With skip_talk a talk is not drawn at all: Made(None, None, "", moment="talk"). moment ("talk" or "event") is
    forced on the node instead of its word rule. label names the GPU step.
    Raises Dropped, before anything is drawn, when a newer turn made this job stale."""
    async with gate(label):
        recipe_id = None
        try:
            body = {"idea": idea, "tier": "quick", "request_id": mhash}
            if alias:
                body["pinned_loras"] = [alias]
            same_look = states is not None and states.view_options()["same_look"]
            held = states.look(key) if same_look else None
            pressed = states.look_epoch.get(key, 0) if same_look else 0
            if held:
                body["look_lock"] = held
            if looks:  # the card's look lines in the idea: a person with a look from a picture gets that look instead
                body["card_looks"] = dict(looks)
            if room:
                body["vn"] = {"room": room, **({"skip_talk": True} if skip_talk else {}), **({"moment": moment} if moment else {})}
            elif wide:
                body["render_selection"] = {"writer_auto": True, "render_settings": dict(WIDE_SIZE)}
            loop = asyncio.get_running_loop()
            give_up = loop.time() + float(cfg.get("busy_wait_s", 240))
            released = False
            while True:
                try:
                    made = await comfy("POST", "/scene-memory/writer/make", body)
                    break
                except ComfyError as exc:
                    if exc.status != 409:
                        raise
                    # A Writer stopped mid-write (ComfyUI killed) leaves the node's GPU marker, and every make then gets
                    # this 409 until a release; ask the node to verify the unload itself, once per picture.
                    if not released and "release is unconfirmed" in exc.reason:
                        released = True
                        try:
                            await comfy("POST", "/scene-memory/writer/release-gpu", None)
                            log.info("writer GPU release confirmed by the node")
                            continue
                        except (ComfyError, aiohttp.ClientError, asyncio.TimeoutError) as rel:
                            log.warning("writer GPU release failed: %s", getattr(rel, "reason", "") or type(rel).__name__)
                    # 409: the node is busy with another render (queue not empty). Wait; never fail the room for it.
                    if loop.time() >= give_up:
                        log.warning("render failed: ComfyError 409 node still busy after %ss: %s",
                                    cfg.get("busy_wait_s", 240), exc.reason or "no reason given")
                        store.last_render = _health("busy")
                        return Made(None, None, exc.reason or "busy", busy=True)
                    await asyncio.sleep(float(cfg.get("busy_poll_s", 3)))
            if made.get("takes_moment") is True:
                store.old_node = False
            if made.get("recipe_id") is None and skip_talk and made.get("moment") == "talk":
                return Made(None, None, "", moment="talk", takes_moment=made.get("takes_moment") is True)
            recipe_id = str(made["recipe_id"])
            route = f"/scene-memory/writer/recipes/{quote(recipe_id, safe='')}/render"
            url, name = await _poll(cfg, comfy, route, store, character)
            store.last_render = _health("" if url else "failed")
            look = made.get("look")
            if same_look and url and look and states.look_epoch.get(key, 0) == pressed:  # no "New look" meanwhile
                if not held and person and not states.look(key):
                    states.set_look(key, look)
                elif held and made.get("look_dropped") and states.look(key) == held:  # its model or LoRA is gone
                    states.set_look(key, look if person else None)
            return Made(url, recipe_id, "" if url else "render failed or timed out", name,
                        "event" if made.get("moment") == "event" else "talk",
                        str(made.get("prompt") or ""))
        except Exception as exc:  # the chat reply must arrive whatever happens here
            log.warning("render failed: %s %s %s", type(exc).__name__, getattr(exc, "status", ""), getattr(exc, "reason", ""))
            store.last_render = _health("failed")
            return Made(None, recipe_id, getattr(exc, "reason", "") or type(exc).__name__)


async def _paint_room(cfg: dict, comfy, store: ImageStore, states: ChatStates, key: str, place: str,
                      when: str, who: str) -> Made:
    """Render an empty room and save it with the chat's rooms. No gate: the caller holds the step."""
    made = await _render(cfg, comfy, ROOM_IDEA.format(place=place, time=f" at {when}" if when else ""),
                         secrets.token_hex(16), store, None, who, wide=True,
                         states=states, key=key, person=False)
    if made.url:
        states.set_room(key, place, made.name, made.prompt)
    return made


def _town_body(body) -> tuple[str, list, str | None] | None:
    """(context, [{name, look}], here) of a town roam request, or None when the body is not within the caps."""
    if not isinstance(body, dict):
        return None
    context, places, here = body.get("context"), body.get("places"), body.get("here")
    if not isinstance(context, str) or len(context) > TOWN_CONTEXT_MAX:
        return None
    if here is not None and not (isinstance(here, str) and len(here) <= TOWN_ID_MAX):
        return None
    if not isinstance(places, list) or not 1 <= len(places) <= roam.MAX_PLACES_PER_AREA:
        return None
    clean = []
    for p in places:
        name, look = (p.get("name"), p.get("look", "")) if isinstance(p, dict) else (None, None)
        if not (isinstance(name, str) and name.strip() and len(name) <= TOWN_NAME_MAX
                and isinstance(look, str) and len(look) <= TOWN_LOOK_MAX):
            return None
        clean.append({"name": name.strip(), "look": look})
    return context, clean, here


def _roam_place(st: dict, pid: str | None) -> dict | None:
    if pid is None:
        return None
    for area in (st.get("areas") or {}).values():
        if isinstance(area, dict) and pid in (area.get("places") or {}):
            return area["places"][pid]
    return None


def _as_shot(made: Made) -> tuple[Shot | None, str, str | None]:
    """A render as one full picture: (shot or None, failure reason, recipe id)."""
    return (Shot(made.url) if made.url else None), made.why, made.recipe_id


async def _cut_out(cfg: dict, comfy, recipe_id: str, store: ImageStore, character: str = "",
                   gate=_open, expression: str = "") -> tuple[str | None, str]:
    """(/img/ path of the recipe's picture with the background removed, its output-relative name), or (None, "");
    the reason is logged. With expression the repainted face of that name is cut. One "cutting out" step of the GPU
    slot (gate); raises Dropped when a newer turn made this job stale."""
    async with gate("cutting out"):
        try:
            query = f"?expression={quote(expression, safe='')}" if expression else ""
            cut = await comfy("POST", f"/scene-memory/writer/recipes/{quote(recipe_id, safe='')}/cutout{query}", None)
            if url := _register(cfg, store, cut["image"], character):
                return url, cut["image"]
            reason = "cut file missing"
        except Exception as exc:  # the turn still shows the uncut picture
            reason = f"{type(exc).__name__} {getattr(exc, 'status', '')} {getattr(exc, 'reason', '')}"
    log.warning("cutout failed: %s", reason)
    return None, ""


async def _vn_shot(cfg: dict, comfy, store: ImageStore, states: ChatStates, key: str, cur: dict, idea: str,
                   mhash: str, alias: str | None, who: str, sprite_idea: str = "", face: str | None = None,
                   no_face: set | None = None, redraw: bool = False, gate=_open) -> tuple[Shot | None, str, str | None]:
    """The VN pictures for a chat whose state has a place: the room saved for that place (rendered empty on the
    first visit). An event is one render drawn on it. A talk is no render: it shows the chat's cached cut-out
    sprite of the character (drawn once, base pose) over the room, with the face repainted per expression; a talk
    whose sprite cannot be made is one render on the room, cut out, or left as one full picture. A talk of the main
    character in a pose other than standing is one full picture drawn on the room, kept per room, outfit, pose and
    people present (a failed one falls back to the sprite). A failed room falls back to one wide picture as before.
    Each GPU step runs through gate (the room's step is kept when the job goes stale); Dropped ends the job.
    Returns (shot or None, failure reason, recipe id); a sprite shown because ComfyUI must restart has that reason."""
    place = cur["place"]
    looks = cur.get("_looks")
    picture = cur.get("_picture")  # the reply's picture part: idea already holds every fact, so no extra lines here
    view = ("\n\n" + cur["_view"])[:VIEW_LINE_MAX] if cur.get("_view") else ""  # for a whole picture, never a talk
    fail_key = (key, state.place_key(place))

    async def one_wide() -> tuple[Shot | None, str, str | None]:
        return _as_shot(await _render(cfg, comfy, idea, mhash, store, alias, who, wide=True, gate=gate, looks=looks,
                                      states=states, key=key, person=bool(who)))

    def room_failed(why: str) -> None:
        states.room_failed[fail_key] = _now()  # memory only: a restart tries the room again
        log.warning("room render failed (%s): one wide picture instead", why)

    def room_skipped() -> bool:
        """True (and logged) when this place's room failed lately: it is not tried again for ROOM_RETRY_S."""
        failed_at = states.room_failed.get(fail_key)
        if failed_at is None or _now() - failed_at >= ROOM_RETRY_S:
            return False
        log.warning("room skipped (failed %ds ago): one wide picture", _now() - failed_at)
        return True

    if room_skipped():
        return await one_wide()
    room = states.room(key, place)
    room_url = _register(cfg, store, room["file"], who) if room else None  # a fresh link; None when the file is gone
    if not room_url:
        when = cur.get("time")
        made = None
        async with gate("room", True):  # kept when stale: the room is reused on every return to this place
            if room := states.room(key, place):  # an older turn that was dropped may have drawn it while this one waited
                room_url = _register(cfg, store, room["file"], who)
            if not room_url and not room_skipped():  # an older turn's room may have failed while this one waited
                made = await _paint_room(cfg, comfy, store, states, key, place, when or "", who)
                if made.url:
                    room, room_url = {"file": made.name, "text": made.prompt}, made.url
        if not room_url:
            if made is None:  # skipped: room_skipped() has logged it
                return await one_wide()
            if made.busy:
                return _as_shot(made)
            room_failed(made.why)
            return await one_wide()
    line = f"\n\nRoom: {_room_words(room['text'])}"[:ROOM_LINE_MAX]  # the room goes in as words, not as the start picture

    async def on_room(skip_talk: bool) -> Made:
        return await _render(cfg, comfy, idea + line + (view if skip_talk else ""), mhash, store, alias, who,
                             room=room["file"], skip_talk=skip_talk, gate=gate, looks=looks,
                             moment="talk" if picture else "", states=states, key=key, person=bool(who))

    async def finish(made: Made) -> tuple[Shot | None, str, str | None]:
        if made.busy:
            return _as_shot(made)
        if not made.url:  # e.g. the node cannot build img2img for this workflow
            room_failed(made.why)
            return await one_wide()
        if made.moment == "talk" and (sprite := (await _cut_out(cfg, comfy, made.recipe_id, store, who, gate=gate))[0]):
            return Shot(sprite, "sprite", room_url), "", made.recipe_id
        return _as_shot(made)

    async def posed_shot(outfit: str | None, pose: str) -> tuple[Shot | None, str, str | None] | None:
        """The posed picture (kept or newly drawn), or None when it failed: the caller shows the sprite."""
        look = (place, who, outfit, pose, state.others_here(cur, who))
        pic = None if redraw else states.posed(key, look)  # redraw: a regenerate wants a new picture
        url = _register(cfg, store, pic["file"], who) if pic else None  # None: none yet, or its file is gone
        if not url:
            fail = (key, states.posed_key(key, *look))
            failed_at = states.posed_failed.get(fail)
            if failed_at is not None and _now() - failed_at < ROOM_RETRY_S:
                log.warning("posed picture skipped (failed %ds ago): sprite", _now() - failed_at)
                return None
            said = "" if picture else f"\n\n{who} is {pose} in the {place}" + (f", wearing {outfit}." if outfit else ".")
            made = await _render(cfg, comfy, idea + line + said[:POSE_LINE_MAX] + view, secrets.token_hex(16), store, alias, who,
                                 room=room["file"], gate=gate, moment="event", looks=looks, states=states, key=key)
            if made.busy:
                return _as_shot(made)
            if not (made.url and made.recipe_id):
                states.posed_failed[fail] = _now()  # memory only: a restart tries it again
                log.warning("posed picture failed (%s): sprite instead", made.why)
                return None
            states.posed_failed.pop(fail, None)
            states.set_posed(key, look, made.recipe_id, made.name, face)
            return Shot(made.url), "", made.recipe_id
        recipe = pic["recipe"]
        if face and face != "neutral":
            if cached := pic["faces"].get(face):
                url = _register(cfg, store, cached, who) or url
            elif recipe not in (no_face or ()):
                painted, name = await _face(cfg, comfy, recipe, face, store, no_face, who, gate)
                if painted:
                    states.set_posed_face(key, look, face, name)
                    url = painted
        return Shot(url), "", recipe

    if picture and not who:  # nobody is seen: the empty room is the picture
        return Shot(room_url), "", None
    if picture and picture["kind"] == "scene":  # one full picture, never the kept pose picture: its facts are new
        return await finish(await _render(cfg, comfy, idea + line, mhash, store, alias, who, room=room["file"],
                                          gate=gate, moment="event", looks=looks, states=states, key=key))
    made = await on_room(True)
    if made.moment != "talk" or made.recipe_id is not None or made.why:  # an event, or a failure
        return await finish(made)
    outfit = state.current_outfit(cur, who)
    why = ""
    if state.is_posed(cur, who):
        if not made.takes_moment:  # it would ignore the pose and paint a standing portrait
            why = RESTART_COMFY
            store.old_node = True
            log.warning("posed picture skipped: %s", why)
        elif posed := await posed_shot(outfit, state.current_pose(cur, who)):
            return posed
    spr = None if redraw else states.sprite(key, who, outfit)  # redraw: a regenerate wants a new picture
    url = _register(cfg, store, spr["file"], who) if spr else None  # None: no sprite yet, or its file is gone
    if not url:
        spr = None
        sprite_fail = (key, state.sprite_key(who, outfit))
        failed_at = states.sprite_failed.get(sprite_fail)
        if failed_at is not None and _now() - failed_at < ROOM_RETRY_S:
            log.warning("sprite skipped (failed %ds ago): one render on the room", _now() - failed_at)
            return await finish(await on_room(False))
        base = await _render(cfg, comfy, sprite_idea, secrets.token_hex(16), store, alias, who, gate=gate,
                             label="character", looks=looks, states=states, key=key)
        if base.busy:
            return _as_shot(base)
        if base.recipe_id and base.url:
            url, name = await _cut_out(cfg, comfy, base.recipe_id, store, who, gate=gate)
            if url:
                states.set_sprite(key, who, outfit, base.recipe_id, name)
                states.sprite_failed.pop(sprite_fail, None)
                spr = states.sprite(key, who, outfit)
        if not spr:
            states.sprite_failed[sprite_fail] = _now()  # memory only: a restart tries the sprite again
            return await finish(await on_room(False))
    recipe = spr["recipe"]
    if face and face != "neutral":
        cached = spr["faces"].get(face)
        if cached and (cached_url := _register(cfg, store, cached, who)):
            url = cached_url
        elif recipe not in (no_face or ()) and (await _face(cfg, comfy, recipe, face, store, no_face, who, gate))[0]:
            cut, name = await _cut_out(cfg, comfy, recipe, store, who, gate=gate, expression=face)
            if cut:
                states.set_face(key, who, outfit, face, name)
                url = cut
    return Shot(url, "sprite", room_url), why, recipe


def _shot_fields(shot: Shot, base: str) -> dict:
    """url, layer and (a sprite's) room as public links, for GET /v1/scene/last and the regen reply."""
    if not shot.url:
        return {}
    return {"url": base + shot.url, "layer": shot.layer, **({"room": base + shot.room} if shot.room else {})}


async def _face(cfg: dict, comfy, recipe_id: str, face: str, store: ImageStore, no_face: set,
                character: str = "", gate=_open) -> tuple[str | None, str]:
    """Repaint only the face of the recipe's last image: (/img/ path, output-relative name), (None, "") on any failure (409 no_face_detailer included).
    One "face" step of the GPU slot (gate); raises Dropped when a newer turn made this job stale."""
    async with gate("face"):
        try:
            route = f"/scene-memory/writer/recipes/{quote(recipe_id, safe='')}/face"
            await comfy("POST", route, {"expression": face})
            return await _poll(cfg, comfy, f"{route}?expression={quote(face, safe='')}", store, character)
        except Exception as exc:
            if isinstance(exc, ComfyError) and exc.status == 409:
                no_face.add(recipe_id)  # no FaceDetailer (or no image): don't ask this recipe again
            log.warning("face repaint failed: %s %s", type(exc).__name__, getattr(exc, "status", ""))
    return None, ""


FILL_FACES = ("neutral", "joy", "embarrassment", "desire", "amusement", "surprise", "sadness", "anger")  # Emotica names


async def _fill_faces(cfg: dict, comfy, store: ImageStore, states: ChatStates, slot: GpuSlot, key: str, who: str,
                      outfit: str | None, no_face: set) -> None:
    """Background: repaint and cut out the sprite's faces in FILL_FACES one GPU step at a time, after every live turn
    (a stale job: never shown as a step, never stales a chat turn). Stops when the base recipe is in no_face or the
    sprite was redrawn. Never raises."""
    job = slot.background_job(f"{key}#faces")
    gate = lambda label: slot.step(job, label, True)  # noqa: E731
    try:
        recipe = (states.sprite(key, who, outfit) or {}).get("recipe")
        for name in FILL_FACES:
            spr = states.sprite(key, who, outfit)
            if not spr or spr["recipe"] != recipe or recipe in no_face:
                return
            if name == "neutral" or (name in spr["faces"] and _register(cfg, store, spr["faces"][name], who)):
                continue  # the base sprite is the neutral face; a cached face whose file is gone is redrawn
            if not (await _face(cfg, comfy, recipe, name, store, no_face, who, gate))[0]:
                break  # the reason is logged; the other faces would fail the same way
            cut, file = await _cut_out(cfg, comfy, recipe, store, who, gate=gate, expression=name)
            if cut and (now := states.sprite(key, who, outfit)) and now["recipe"] == recipe:
                states.set_face(key, who, outfit, name, file)
    except Dropped:
        pass
    except Exception as exc:
        log.warning("face fill failed: %s", type(exc).__name__)
    finally:
        slot.finish(job)


def _last_user_text(messages: list) -> str:
    for msg in reversed(messages):
        if isinstance(msg, dict) and msg.get("role") == "user" and isinstance(msg.get("content"), str):
            return msg["content"]
    return ""


def _chat_key(messages: list, card_name: str = "") -> str:
    """One chat: the card's name plus the chat's first user message (and a greeting before it). System messages are
    left out: SillyTavern's change from turn to turn (date, lorebook, notes) and must not start a new chat.
    Without a card name and without system messages this is the plain hash of those messages."""
    first_user = next((i for i, m in enumerate(messages) if isinstance(m, dict) and m.get("role") == "user"), 0)
    head = [m for m in messages[:first_user + 1] if not (isinstance(m, dict) and m.get("role") == "system")]
    return messages_hash(([{"role": "card", "content": card_name}] if card_name else []) + head)


def _room_words(text: str) -> str:
    """What a saved room's prompt says the place holds and how it feels: no empty-room, quality, rating or camera tags,
    no clock time, and not the sentences after the tag list. The saved text itself stays as it is."""
    head = re.split(r"\.\s+(?=[A-Z])", text, maxsplit=1)[0]
    tags = (t.strip(" .") for t in (head if head.count(",") >= 3 else text).split(","))
    return ", ".join(t for t in tags if t and t.casefold() not in EMPTY_ROOM_TAGS and not ROOM_NOISE.fullmatch(t))


def _card_lines(card, cur: dict | None, scene: str = "", seen: list | None = None, worn=()) -> dict[str, str]:
    """{name: card line} for the card's own person and the others of the card who are in the scene (named in the state
    tag or by a speaker line), at most PEOPLE_MAX. With seen (the people a picture part names) only they get a line.
    Each line holds only that person's own look; a person the card has no look for gets none (the card's own person:
    just the name), never another person's. The card's clothes are left out for a person in worn or with a state outfit."""
    if not card:
        return {}
    if seen is None:
        named = [*((cur or {}).get("outfits") or {}), *((cur or {}).get("poses") or {}), *SPEAKER.findall(scene or "")]
        names = [card.name]
        for known in getattr(card, "people", {}):
            if known not in names and not same_person(known, card.name) and any(same_person(known, n) for n in named):
                names.append(known)
    else:
        known_names = [card.name, *getattr(card, "people", {})]
        found = (next((k for k in known_names if same_person(k, n)), None) for n in seen)
        names = list(dict.fromkeys(k for k in found if k))
    lines = {}
    for name in names[:PEOPLE_MAX]:
        look = look_of(card, name)
        if not look:
            if name == card.name:
                lines[name] = name
            continue
        appearance, outfit = look
        dressed = state.current_outfit(cur, name) or any(same_person(n, name) for n in worn)
        outfit = f"; outfit: {outfit[:200]}" if outfit and not dressed else ""
        if dressed:  # her clothes come from the scene, so no clothing sentence of the card look either
            appearance = "".join(part for part in re.split(r"(?<=[.;,\n])", appearance) if not CLOTHING.search(part)).strip(" ;,")
        room = max((CARD_LINE_MAX if name == card.name else CARD_LINE_MAX // 2) - len(name) - 2 - len(outfit), 0)
        lines[name] = f"{name}: {appearance[:room]}{outfit}"
    return lines


def _card_looks(card, cur: dict | None, scene: str = "") -> dict[str, str]:
    """The card lines that hold a look (what the node may replace by a look from the person's picture)."""
    return {name: line for name, line in _card_lines(card, cur, scene).items() if line != name}


def _idea(scene: str, last_user: str, card, cur: dict | None = None) -> str:
    """The writer's request: the character line(s) of the card, then the current scene state (never trimmed),
    then the scene, trimmed to fit. A current outfit replaces the card's default one."""
    text = f"{scene}\n\n{last_user}"
    if line := state.idea_line(cur):
        text = f"{line}\n\n{text}"
    if lines := _card_lines(card, cur, scene):
        text = "\n".join(lines.values()) + f"\n\n{text}"
    return text[:IDEA_MAX]


def _reply_tag(tag: FaceTag | None, got: dict | None) -> FaceTag | None:
    """The reply's scene and face: from its block, else from the older [scene: ...; face: ...] tag."""
    got = got or {}
    if not (tag or got.get("face") or got.get("scene")):
        return None
    face = got.get("face") if got.get("face") in PHRASES else tag.face if tag else None
    return FaceTag({"new": True, "same": False}.get(got.get("scene"), tag.scene_new if tag else None), face)


def _seen(pic: dict, own: str, asked: str = "") -> tuple[list, str]:
    """(the people the picture part shows, the one the sprite and face belong to: the card's own person if seen).
    The player is not counted: the picture is from their eyes, unless their message asked for another view."""
    named = pic.get("visible")
    if named is None:  # no visible line: the people whose clothes it gives, else the card's own person
        named = [n for n in pic.get("wearing", {}) if n] or ([own] if own else [])
    seen = [n for n in named if asked or n.casefold() not in VIEWER]
    if own and any(same_person(own, name) for name in seen):
        return seen, own
    return seen, seen[0] if seen else ""


def _worn(pic: dict, cur: dict | None, seen: list, who: str) -> dict[str, str]:
    """{name: clothes} of the people seen: the picture part's words, else what the state remembers."""
    said, out = pic.get("wearing", {}), {}
    for name in seen[:PEOPLE_MAX]:
        clothes = next((v for n, v in said.items() if n and same_person(n, name)), None) \
            or (said.get("") if name == who else None) or state.current_outfit(cur, name)
        if clothes:
            out[name] = clothes
    return out


def _with_looks(lines: dict, text: str) -> str:
    return "\n".join(lines.values()) + "\n\n" + text if lines else text


def _picture_idea(pic: dict, card, cur: dict | None, seen: list, who: str, last_user: str,
                  face: str | None) -> tuple[str, dict]:
    """(the writer's request drawn from the picture part alone, the card lines in it). No story text, no player
    message and no state lines: the picture part is the one source for pose, clothes, place, light and view."""
    worn = _worn(pic, cur, seen, who)
    lines = _card_lines(card, cur, seen=seen, worn=worn)
    place = pic.get("setting") or (cur or {}).get("place")
    facts = ["The final moment of the scene. Draw exactly this:",
             "Visible: " + (", ".join(seen) or "nobody, no people in the picture"),
             f"Position: {pic['position']}" if pic.get("position") else "",
             *[f"Wearing: {name}: {clothes}" for name, clothes in worn.items()],
             f"Place: {place}" if place else "",
             f"Light: {pic['light']}" if pic.get("light") else "",
             state.picture_view(pic.get("view", ""), last_user),
             f"Expression{f' ({who})' if len(seen) > 1 else ''}: {PHRASES[face]}" if face and seen else ""]
    text = "\n".join(f for f in facts if f)
    return "\n\n".join([text, "\n".join(lines.values())] if lines else [text]), lines  # the scene first, then looks


def _picture_sprite(card, cur: dict | None, pic: dict, who: str) -> str:
    """The sprite request for the person the picture part shows: the card look and the clothes the sprite is kept by."""
    outfit = state.current_outfit(cur, who) or _worn(pic, cur, [who], who).get(who)
    text = SPRITE_SCENE.format(who=who) + (f"\nWearing: {who}: {outfit}" if outfit else "")
    return _with_looks(_card_lines(card, cur, seen=[who], worn=[who] if outfit else ()), text)


def _picture_key(pic: dict, seen: list, look: tuple, cur: dict | None, last_user: str) -> str:
    """What has to change for a new picture: a talk, who, their clothes, pose, place and time (the words of a talk
    differ every reply); a full picture, any of its facts too."""
    said = [pic["kind"], seen, look, (cur or {}).get("time"), state.asked_view(last_user, pic.get("view", ""))]
    if pic["kind"] == "scene":
        said.append(pic)
    return " ".join(json.dumps(said, sort_keys=True, ensure_ascii=False).casefold().split())


def _public_base(request: web.Request) -> str:
    proto = request.headers.get("X-Forwarded-Proto", request.scheme).split(",")[0].strip()
    host = request.headers.get("X-Forwarded-Host", request.host).split(",")[0].strip()
    return f"{proto}://{host}"


def _partial_tail(text: str, tag: str) -> str:
    """The longest end of text that is a proper start of tag (a tag may be split across deltas)."""
    for size in range(min(len(tag) - 1, len(text)), 0, -1):
        if tag.startswith(text[-size:]):
            return text[-size:]
    return ""


class ThinkStripper:
    """Removes <think>...</think> from a stream of text pieces, with state carried across pieces."""

    def __init__(self) -> None:
        self.inside = False
        self.held = ""

    def feed(self, piece: str) -> str:
        text, out = self.held + piece, []
        self.held = ""
        while text:
            tag = "</think>" if self.inside else "<think>"
            at = text.find(tag)
            if at < 0:
                self.held = _partial_tail(text, tag)
                if not self.inside:
                    out.append(text[:len(text) - len(self.held)])
                break
            if not self.inside:
                out.append(text[:at])
            text, self.inside = text[at + len(tag):], not self.inside
        return "".join(out)

    def flush(self) -> str:
        """Text held back as a possible tag start that never became one."""
        held, self.held = ("" if self.inside else self.held), ""
        return held


def _scene_time(scene: dict) -> float:
    t = scene.get("t")
    return t if isinstance(t, (int, float)) else 0.0


def _filter_line(line: bytes, strip: ThinkStripper, tags: TagStripper, states: StateStripper | None = None,
                 stories: story.StoryStripper | None = None,
                 games: game.GameStripper | None = None) -> tuple[bytes, str | None]:
    """One SSE line without its newline: (line to send, delta text for the scene trigger)."""
    body = line.strip()
    if not body.startswith(b"data:") or body[5:].strip() == b"[DONE]":
        return line, None
    try:
        data = json.loads(body[5:])
        delta = data["choices"][0]["delta"]
        content = delta["content"]
    except (ValueError, KeyError, IndexError, TypeError):
        return line, None
    if not isinstance(content, str):
        return line, None
    text = strip.feed(content)
    text = games.feed(text) if games else text
    text = states.feed(text) if states else text
    clean = tags.feed(stories.feed(text) if stories else text)
    if clean == content:
        return line, content
    delta["content"] = clean
    return b"data: " + json.dumps(data).encode("utf-8") + line[len(line.rstrip()):], clean


def _text_chunk(text: str) -> bytes:
    chunk = {"object": "chat.completion.chunk",
             "choices": [{"index": 0, "delta": {"content": text}, "finish_reason": None}]}
    return b"data: " + json.dumps(chunk).encode("utf-8") + b"\n\n"


def _image_chunk(url: str, fmt: str = "markdown") -> bytes:
    return _text_chunk(append_image("", url, fmt))


async def _cancel_all(tasks: list) -> None:
    for task in tasks:
        task.cancel()


CARD_MAX = 64 * 1024
STORY_MARKS_MAX = 50  # marks read from POST /v1/scene/story
STORY_MARK_MAX = 2000  # longest mark accepted (24 long or CJK words can pass 400 characters)
ST_PATHS = frozenset({"/v1/scene/setup", "/v1/scene/card", "/v1/scene/last", "/v1/scene/regen", "/v1/scene/reference",
                      "/v1/scene/view", "/v1/scene/story", "/v1/scene/look", "/v1/scene/roam", "/v1/export",
                      "/v1/scene/game", "/v1/scene/game/act", "/v1/scene/think"})
HIDDEN_TOKENS = 500  # added to the client's reply cap when hidden tags are asked for; the tags are stripped, so the
# visible reply keeps its length (seen live: ST's 300-token cap cut the story tag off or left it out)
GAME_TOKENS = 250  # more room when the story game asks for its tag too
THINK_TOKENS = 2000  # room for the reasoning of a "think harder" turn, which counts against the reply cap
THINK_LINE = "Think longer before you answer."
USER_PERSONA = re.compile(r"<UserPersona>(.*?)</UserPersona>", re.IGNORECASE | re.DOTALL)
SAID_BY = re.compile(r"([^\W\d_][^:\n\[\]*]{0,39}):\s")  # "Name: text"
OWN_NAME = re.compile(r"^[ \t]*name[ \t]*:[ \t]*([^\n<]+)", re.IGNORECASE | re.MULTILINE)
NOT_NAMES = frozenset({"ooc", "note", "me", "action", "narrator", "system"})  # "OOC: ..." is not a speaker
ST_PREFIXES = ("/v1/export/",)  # ST-origin CORS also for /v1/export/{id} and /v1/export/{id}/file/{n} (add-on import)


def _with_hidden_line(messages: list, line: str, labelled: bool = False) -> list:
    """Keep the instructions with the latest user turn, even when a provider lifts system messages. labelled: the
    player's own words are marked as theirs, ahead of the labelled parts in line."""
    for i in range(len(messages) - 1, -1, -1):
        msg = messages[i]
        if not isinstance(msg, dict) or msg.get("role") != "user":
            continue
        content = msg.get("content")
        if isinstance(content, str):
            content = ("[Player message]\n" if labelled else "") + content + "\n\n" + line
        elif isinstance(content, list):
            content = [*content, {"type": "text", "text": line}]
        else:
            break
        return messages[:i] + [{**msg, "content": content}] + messages[i + 1:]
    return messages + [{"role": "system", "content": line}]


def _player_name(messages: list, card_name: str = "") -> str:
    """The player's name, '' when unsure. Janitor writes "Name: text": such a prefix counts when the persona or
    <UserPersona> names it too, or two messages start with it ("Note: ..." is not a name)."""
    said = [m for m in messages if isinstance(m, dict) and m.get("role") == "user"]
    if named := next((m["name"] for m in reversed(said) if isinstance(m.get("name"), str) and m["name"].strip()), ""):
        return named
    system = next((m.get("content") for m in messages if isinstance(m, dict) and m.get("role") == "system"), None)
    system = system[:READ_MAX] if isinstance(system, str) else ""
    own = USER_PERSONA.search(system)
    own = own.group(1) if own else ""
    block = PERSONA.search(system)
    described = own + "\n" + (block.group(2) if block else "")
    prefixes = [p.group(1).strip() for m in said if isinstance(m.get("content"), str)
                if (p := SAID_BY.match(m["content"]))]
    for name in reversed(prefixes):
        if name.casefold() in NOT_NAMES or (card_name and same_person(card_name, name)):
            continue
        if prefixes.count(name) >= 2 or re.search(rf"(?<!\w){re.escape(name)}(?!\w)", described):
            return name
    stated = OWN_NAME.search(own)
    return stated.group(1).strip()[:40] if stated else ""


def _game_card(messages: list, card: CharacterCard | None) -> tuple[str, str]:
    """(the character's text, the player's persona) as the game reads them."""
    text = next((m.get("content") for m in messages if isinstance(m, dict) and m.get("role") == "system"), None)
    text = text[:READ_MAX] if isinstance(text, str) else ""
    persona = USER_PERSONA.search(text)
    block = PERSONA.search(text)
    own = block.group(2) if block else "\n".join(filter(None, (card.appearance, card.traits))) if card else text
    return own.strip(), persona.group(1).strip() if persona else ""


async def reachable(url: str, timeout: float = 2.0) -> bool:
    """True when GET url answers 200 within the timeout; never raises, returns no data."""
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as session:
            async with session.get(url) as r:
                return r.status == 200
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
        return False


def make_app(cfg: dict, upstream=None, comfy=None, probe=None) -> web.Application:
    if urlparse(cfg.get("comfy_url", "")).hostname not in LOOPBACK_HOSTS:
        raise ValueError("comfy_url must be 127.0.0.1 or localhost")
    upstream = upstream or real_upstream(cfg)
    comfy = comfy or real_comfy(cfg)
    wait_limit = float(cfg.get("wait_limit_s", 60))
    renders: dict = {}  # messages hash -> (task, started)
    no_face: set = set()  # recipe ids the face route refused with 409
    last: dict = {}  # chat key (hash of the first message) -> (recipe id, face) of its last shown image
    shown_look: dict = {}  # chat key -> (outfit, pose, place) of its last shown picture; memory only
    shown_picture: dict = {}  # chat key -> _picture_key of it, None when it came from story text; memory only
    new_look: dict = {}  # chat key -> marker, while a turn that changes that look is still being painted
    tag_missing: set = set()  # chat keys whose last VN reply left the state tag out; the next request asks once more
    seen_cards: dict = {}  # name: hash of the card last synced under it
    use_state = cfg.get("scene_state", True)
    use_story = use_state and cfg.get("story_map", True)  # the map is built from the scene state's places
    room_links: dict[str, str] = {}  # output-relative room file -> its /img/ path, for the map; memory only
    states = ChatStates(cfg["state_file"] if "state_file" in cfg else Path(__file__).resolve().parent / "chat_state.json")
    extension_hub = ExtensionHub(states.path.with_suffix(".extension_hub.sqlite3") if states.path else None)
    gallery_failed = False
    picture = {"shot": Shot("")}  # last finished picture (url, layer, room), served by GET /v1/scene/last
    outcome = {"state": "none", "reason": "", "at": 0}  # last render result, for GET /v1/scene/last
    last_render: dict = {}  # last full render params for POST /v1/scene/regen
    view = {"mode": states.view_mode()}  # screen mode set by POST /v1/scene/view; "vn" renders wide; kept in the state file

    def note(state: str, reason: str = "", shot: Shot | None = None) -> None:
        nonlocal gallery_failed
        outcome.update(state=state, reason=reason, at=time.time())
        if shot or state not in ("kept", "failed"):
            picture["shot"] = shot or Shot("")
        if state == "ok" and shot and shot.url:
            try:
                extension_hub.record_shot(outcome["at"], shot.url, shot.layer, shot.room)
                gallery_failed = False
            except sqlite3.Error:
                gallery_failed = True
                log.warning("Could not index a recent picture", exc_info=True)

    def in_vn(key: str) -> bool:
        """Heartmorrow dates always play in the VN; the posted view mode is for the Janitor and SillyTavern screens."""
        return heartmorrow.is_date(key) or view["mode"] == "vn"

    def tag_seen(key: str, got: dict | None, attempt) -> None:
        """Note whether a reply in VN mode had a state tag; without one, the next request asks for it once more."""
        if in_vn(key) and (not attempt or attempt.current):
            (tag_missing.discard if got else tag_missing.add)(key)

    def vn_place(cur: dict | None, key: str) -> bool:
        """VN mode in a chat whose state has a place: a room with a sprite or event picture, not one wide picture."""
        return in_vn(key) and bool((cur or {}).get("place", "").strip())

    async def shoot(idea: str, mhash: str, alias: str | None, who: str, key: str,
                    cur: dict | None, gate=_open, sprite_idea: str = "", face: str | None = None,
                    redraw: bool = False) -> tuple[Shot | None, str, str | None]:
        """The picture(s) for this idea in the screen's current mode: (shot or None, failure reason, recipe id)."""
        if vn_place(cur, key):
            return await _vn_shot(cfg, comfy, app[IMAGES], states, key, cur, idea, mhash, alias, who, sprite_idea, face,
                                  no_face, redraw, gate)
        return _as_shot(await _render(cfg, comfy, idea, mhash, app[IMAGES], alias, who, wide=in_vn(key),
                                      gate=gate, looks=(cur or {}).get("_looks"), states=states, key=key,
                                      person=bool(who)))
    fmt = cfg.get("image_format") or "markdown"
    if fmt != "all" and fmt not in IMAGE_FORMATS:
        raise ValueError(f"image_format must be one of {[*IMAGE_FORMATS, 'all']}")
    test_image = cfg.get("test_image") or ""  # smoke test: this file goes on every reply, no render
    if test_image and not Path(test_image).is_file():
        raise ValueError("test_image file not found: " + test_image)
    record_dir = cfg.get("record_dir") or ""  # first Janitor check: save the first request bodies
    recorded = 0
    background: set = set()
    slot = GpuSlot(background=bool(cfg.get("background_jobs", True)))  # one GPU step at a time, newest turn first
    skip_logged: set = set()
    filling: dict = {}  # (chat key, sprite key) -> its running face filler
    turns: dict = {}  # chat key -> number of its newest request; painting ahead for an older one is dropped
    roaming: set = set()  # chat keys with a roam task running
    roam_go: dict[str, list] = {}  # chat key -> [(area id, exit index)] area writes waiting or running
    roam_go_failed: set = set()  # (chat key, area id, exit index) whose last write failed
    roam_cur: dict[str, dict] = {}  # chat key -> the scene the page is on (its branch), for people and `!` lines
    roam_reset_at: dict[str, float] = {}  # chat key -> clock time its failed rooms were last reset
    st_card: CharacterCard | None = None  # card posted by the SillyTavern add-on; memory only, lost on restart
    use_game = bool(cfg.get("game", True))
    think_armed: dict[str, float] = {}  # reply marker -> when "think harder" was pressed; memory only

    async def game_ask(system: str, prompt: str, max_tokens: int) -> str | None:
        """One of the game's own requests: the chat's model, nothing hidden added, and the model light is left alone."""
        payload = {"messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
                   "max_tokens": max_tokens, "reasoning": {"enabled": False}, "model": cfg["model"]}
        try:
            result = await upstream(payload, False)
            status, data = result
            text = _strip_think(data)["choices"][0]["message"]["content"] if status == 200 else None
        except Exception as exc:
            log.warning("game request failed: %s", type(exc).__name__)
            return None
        return text if isinstance(text, str) else None

    stories_game = None
    command = (cfg.get("game_cmd") or game.engine_command()) if use_game else None
    if command:
        try:
            stories_game = game.Game(command, states.path.with_name("game_state.sqlite3") if states.path else None,
                                     game_ask, float(cfg.get("game_idle_h", 8)))
        except (sqlite3.Error, OSError, ValueError) as exc:
            log.warning("story game off: %s", type(exc).__name__)

    def card_of(messages: list) -> CharacterCard | None:
        """Janitor persona block, else the stored ST card, else a labelled read."""
        card = read_card(messages)
        if st_card is None or card is None:
            return card or st_card
        system = next((m for m in messages if isinstance(m, dict) and m.get("role") == "system"), None)
        text = system.get("content") if system else None
        return card if isinstance(text, str) and PERSONA.search(text[:READ_MAX]) else st_card

    model = {"state": "unknown", "why": ""}  # the last real chat request, for the screen's light; memory only

    async def watched(chunks):
        try:
            async for chunk in chunks:
                yield chunk
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            model.update(_health("timeout" if isinstance(exc, asyncio.TimeoutError) else "down"))
            raise

    async def call(payload: dict, stream: bool):
        result = await upstream({**payload, "model": cfg["model"]}, stream)
        failed = isinstance(result, tuple) and (result[0] in (404, 429) or result[0] >= 500)
        if failed and cfg.get("fallback_model"):
            result = await upstream({**payload, "model": cfg["fallback_model"]}, stream)
        if isinstance(result, tuple):
            model.update(_health(model_why(*result)))
            return result
        model.update(_health(""))
        return watched(result)

    async def scene_for(ready, tag, mhash: str, messages: list, key: str, alias: str | None, card: CharacterCard | None,
                        fresh: dict | None = None, attempt: heartmorrow.Turn | None = None) -> asyncio.Task | None:
        """The image task for this reply, or None when it needs none. ready: the scene trigger, tag: the face tag,
        fresh: the state tag of this reply if it has arrived (it wins over the stored state)."""
        if attempt and not attempt.current:
            return None

        def publish(result: str, shot: Shot | None = None) -> None:
            if shot and attempt:
                turn_index.layers[key] = shot.layer
            if attempt:
                root = Path(cfg.get("comfy_output_dir") or DEFAULT_OUTPUT_DIR).resolve() if shot else None
                # A room's token can expire while the sprite is still drawing.
                room = states.room(key, cur["place"]) if shot and shot.room and cur and cur.get("place") else None
                attempt.finish(result, shot=shot, root=root, find=app[IMAGES].get,
                               room_file=room["file"] if room else None)

        pic = state.good_picture(fresh) if use_state else None
        if pic and "visible" not in pic and not (card or any(pic.get("wearing", {}))):
            pic = None  # nobody can be named: the story says who is there
        if pic:  # another answer to the same message is another picture; the same facts are not painted twice
            mhash = hashlib.sha256((mhash + json.dumps([pic, tag and tag.face], sort_keys=True)).encode("utf-8")).hexdigest()[:32]
        loop = asyncio.get_running_loop()
        ttl = float(cfg.get("image_ttl_s", 0))  # 0: links never expire, so a finished render stays reusable
        entry = renders.get(mhash)
        if entry:
            task, started = entry
            age = loop.time() - started
            # A failed or timed-out result is reused only inside the wait window, then a regenerate retries;
            # an image older than its token's lifetime is dead, so it renders again.
            if (not task.done() or (task.result() is None and age < wait_limit)
                    or (task.result() is not None and (not ttl or age < ttl))):
                log.info("scene reused: this exact request was already rendered or is rendering")
                return task
        cur = state.merge(states.get(key), fresh) if use_state else None
        cur = {k: v for k, v in cur.items() if k not in state.PER_REPLY} if cur else cur
        if cur and "shot" in cur and not (fresh or {}).get("shot"):
            cur = {k: v for k, v in cur.items() if k != "shot"}  # a shot is what this reply shows, never an older one
        if cur and not states.view_options()["posed_pictures"]:
            cur = state.without_poses(cur)
        who = card.name if card else ""
        last_user = _last_user_text(messages)
        seen, who = _seen(pic, who, state.asked_view(last_user, pic.get("view", ""))) if pic else ([], who)
        if pic and who and not state.current_outfit(cur, who) and (worn := _worn(pic, cur, [who], who).get(who)):
            cur = {**cur, "outfits": {**cur.get("outfits", {}), who: worn}}  # the sprite is kept under what it shows
        look = (state.current_outfit(cur, who), state.current_pose(cur, who) or "standing",
                state.place_key((cur or {}).get("place", "")))
        changed = vn_place(cur, key) and shown_look.get(key, look) != look  # the screen shows her in another look
        prev, face = last.get(key), tag.face if tag else None
        # "same" in the tag only speaks of place and time of day: new clothes or another pose need a picture too
        picture_key = _picture_key(pic, seen, look, cur, last_user) if pic else None
        if pic:  # the block's facts say what changed
            same = bool(prev) and not changed and shown_picture.get(key) == picture_key and not (tag and tag.scene_new)
        else:
            same = bool(tag and tag.scene_new is False and prev) and not changed
        repaint = same and face is not None and face != prev[1] and bool(prev[0])
        if same and not repaint:
            log.info("scene kept: the reply says the scene is the same")
            note("kept")
            return None
        if ready is None and not repaint and not pic:
            if mhash not in skip_logged:  # a stream asks once per chunk; say it once per request
                if len(skip_logged) > 500:
                    skip_logged.clear()
                skip_logged.add(mhash)
                log.info("scene skipped: no scene paragraph in the reply")
            return None

        async def job() -> Shot | None:
            if attempt and not attempt.current:
                publish("none")
                return None
            chat_job = slot.chat_job(key)  # the node refuses a writer call while another render runs: one step at a time
            marker = object()
            if changed:  # hide the old look meanwhile
                new_look[key] = marker
            try:
                return await render_job(chat_job)
            except Dropped:  # a newer turn of this chat came: no note(), the newer turn's outcome must stand
                log.info("scene dropped: a newer turn came")
                publish("none")
                return None
            except Exception as exc:  # a failed scene must say so, not vanish with the task
                log.warning("scene job failed: %s", type(exc).__name__)
                if attempt and (chat_job.stale or not attempt.current):
                    publish("none")
                else:
                    note("failed", type(exc).__name__)
                    publish("failed")
                return None
            finally:
                slot.finish(chat_job)
                if new_look.get(key) is marker:
                    del new_look[key]

        def from_story() -> tuple[str, str, dict | None]:
            """(idea, sprite idea, state for the pictures) of a reply without a usable picture part."""
            extra = f"\n\nExpression: {PHRASES[face]}" if face else ""
            idea = _idea(ready.idea if ready else "", last_user, card, cur)
            room_line = (ROOM_LINE_MAX + VIEW_LINE_MAX + (POSE_LINE_MAX if state.is_posed(cur, who) else 0)
                         if vn_place(cur, key) else 0)
            shown = cur  # the node's look lines and the player's view travel with the state to every picture of this turn
            if card:
                shown = {**(cur or {}), "_looks": _card_looks(card, cur, ready.idea if ready else ""),
                         **({"_view": state.view_line(cur, who, last_user)} if vn_place(cur, key) else {})}
            return (idea[:IDEA_MAX - len(extra) - room_line] + extra,
                    _idea(SPRITE_SCENE.format(who=who), "", card, cur)[:IDEA_MAX], shown)

        def from_picture() -> tuple[str, str, dict]:
            idea, lines = _picture_idea(pic, card, cur, seen, who, last_user, face)
            idea = idea[:IDEA_MAX - ROOM_LINE_MAX]
            place = (cur or {}).get("place")
            if place and not vn_place(cur, key) and (room := states.room(key, place)):  # VN pictures add it themselves
                idea += f"\n\nRoom: {_room_words(room['text'])}"[:ROOM_LINE_MAX]
            shown = {**(cur or {}), "_picture": {"kind": pic["kind"]},
                     "_looks": {name: line for name, line in lines.items() if line != name}}
            return idea, _picture_sprite(card, cur, pic, who)[:IDEA_MAX], shown

        async def render_job(chat_job) -> Shot | None:
            gate = functools.partial(slot.step, chat_job)
            # A repainted sprite portrait would come back uncut, so a sprite is drawn again instead.
            previous_layer = turn_index.layers.get(key) if attempt else picture["shot"].layer
            if repaint and prev[0] not in no_face and previous_layer != "sprite":
                url = (await _face(cfg, comfy, prev[0], face, app[IMAGES], no_face, who, gate))[0]
                if chat_job.stale or (attempt and not attempt.current):  # a newer turn's outcome must stand
                    raise Dropped()
                if url:
                    last[key] = (prev[0], face)
                    shot = Shot(url)
                    note("ok", shot=shot)
                    publish("ready", shot)
                    return shot
            full_idea, sprite_idea, shown = from_picture() if pic else from_story()
            shot, why, recipe_id = await shoot(full_idea, mhash, alias, who, key, shown, gate, sprite_idea, face)
            if chat_job.stale or (attempt and not attempt.current):  # no note(), last or last_render
                raise Dropped()
            if shot:
                last[key] = (recipe_id, face)
                # a sprite stands: when it stands in for a pose, that pose is still to be painted
                shown_look[key] = (look[0], "standing", look[2]) if shot.layer == "sprite" else look
                shown_picture[key] = picture_key
                last_render.update(idea=full_idea, alias=alias, who=who, key=key, cur=shown, sprite_idea=sprite_idea, face=face)
                if shot.layer == "sprite" and FILL_FACES:
                    fill_in_background(key, who, state.current_outfit(cur, who))
            note("ok" if shot else "failed", why, shot)
            publish("ready" if shot else "failed" if why else "none", shot)
            return shot
        if attempt:
            attempt.queued = True
        task = asyncio.create_task(job())
        for k in [k for k, (t, at) in renders.items() if ttl and t.done() and loop.time() - at > ttl]:
            del renders[k]
        renders[mhash] = (task, loop.time())
        return task

    def fill_in_background(key: str, who: str, outfit: str | None) -> None:
        fk = (key, state.sprite_key(who, outfit))
        if fk in filling or not states.sprite(key, who, outfit):
            return
        task = filling[fk] = asyncio.create_task(
            _fill_faces(cfg, comfy, app[IMAGES], states, slot, key, who, outfit, no_face))
        background.add(task)
        task.add_done_callback(lambda t: (background.discard(t), filling.pop(fk, None)))

    def ahead_on(key: str) -> bool:
        """Rooms and sprites are only used on the VN screen."""
        return bool(cfg.get("background_jobs", True) and use_story and not test_image and in_vn(key)
                    and states.view_options()["paint_ahead"])

    def paint_ahead(key: str, turn: int, items: dict | None, card: CharacterCard | None, alias: str | None,
                    picture_task: asyncio.Task | None) -> None:
        """After this reply's own picture and faces: one background job for the others on stage without a sprite,
        then the place or outfit its note expects."""
        if not ahead_on(key):
            return
        task = asyncio.create_task(run_ahead(key, turn, items, card, alias, picture_task))
        background.add(task)
        task.add_done_callback(background.discard)

    async def run_ahead(key: str, turn: int, items: dict, card: CharacterCard | None, alias: str | None,
                        picture_task: asyncio.Task | None) -> None:
        """Never raises. A newer request of the chat (a turn, swipe or edit) drops what has not started."""
        job = None
        try:
            if picture_task:
                await asyncio.wait([picture_task])
            if fills := [t for (chat, _), t in filling.items() if chat == key]:
                await asyncio.wait(fills)
            who = card.name if card else ""

            def room_there(place: str) -> bool:
                rooms = states.get(key).get("rooms", {})
                return room_ready(key, place) or any(
                    roam.place_key(story.plain(n)) == roam.place_key(place) and room_link(r["file"]) for n, r in rooms.items())

            def drawn(name: str, outfit: str | None) -> bool:
                spr = states.sprite(key, name, outfit)
                return bool(spr and room_link(spr["file"]))

            def sprite_there(outfit: str) -> bool:
                return not who or drawn(who, outfit)  # no card: nobody to draw

            async def paint_sprite(name: str, outfit: str | None, idea: str, looks: dict, lora: str | None) -> Made:
                made = await _render(cfg, comfy, idea[:IDEA_MAX], secrets.token_hex(16), app[IMAGES], lora, name,
                                     label="character", looks=looks, states=states, key=key)
                if made.url and made.recipe_id:
                    url, file = await _cut_out(cfg, comfy, made.recipe_id, app[IMAGES], name)
                    if url and not drawn(name, outfit):
                        states.set_sprite(key, name, outfit, made.recipe_id, file)
                return made

            job = slot.background_job(f"{key}#ahead")
            cur = states.get(key)
            player = states.story(key).get("player") or ""
            others = [row for row in state.stage_cast(cur, who, player=player)  # only people the card gives a look
                      if not same_person(who, row[0]) and look_of(card, row[0])][:2] \
                if who and vn_place(cur, key) else []  # no card: nobody to draw
            for name, outfit in others:
                async with slot.step(job, "ahead", True):
                    if turns.get(key) != turn or not ahead_on(key):
                        return
                    failed_at = states.sprite_failed.get((key, state.sprite_key(name, outfit)))
                    if drawn(name, outfit) or (failed_at is not None and _now() - failed_at < ROOM_RETRY_S):
                        continue
                    idea = _picture_sprite(card, states.get(key), {}, name)
                    lines = _card_lines(card, cur, seen=[name])
                    made = await paint_sprite(name, outfit, idea, {n: t for n, t in lines.items() if t != n}, None)
                    if made.busy:
                        return
                    if not drawn(name, outfit):
                        states.sprite_failed[(key, state.sprite_key(name, outfit))] = _now()
            for kind, what in wanted(states.get(key), items or {}, room_there, sprite_there):
                async with slot.step(job, "ahead", True):  # one step: a turn that needs this picture waits for it
                    if turns.get(key) != turn or not ahead_on(key):
                        return
                    if kind == "room":
                        if room_there(what):
                            continue
                        made = await _paint_room(cfg, comfy, app[IMAGES], states, key, what,
                                                 states.get(key).get("time", ""), who)
                    else:
                        if sprite_there(what):
                            continue
                        cur = state.without_poses(state.merge(states.get(key), {"outfits": {who: what}}))
                        made = await paint_sprite(who, what, _idea(SPRITE_SCENE.format(who=who), "", card, cur),
                                                  _card_looks(card, cur), alias)
                    if made.busy:
                        return
        except Dropped:
            pass
        except Exception as exc:
            log.warning("painting ahead failed: %s", type(exc).__name__)
        finally:
            if job:
                slot.finish(job)

    def sync_card(card: CharacterCard | None) -> None:
        """Save the character card when it changes; a failure is logged (no card text) and never touches the reply.
        Two apps can hold different characters of the same name, so the one speaking now is saved again."""
        key = hashlib.sha256(repr(card).encode("utf-8")).hexdigest() if card else None
        if key is None or seen_cards.get(card.name) == key:
            return
        seen_cards[card.name] = key

        async def run() -> None:
            try:
                await sync_character(comfy, card)
            except Exception as exc:
                if seen_cards.get(card.name) == key:
                    del seen_cards[card.name]
                log.warning("character sync failed: %s", type(exc).__name__)
        task = asyncio.create_task(run())
        background.add(task)
        task.add_done_callback(background.discard)

    def static_url(request: web.Request) -> str:
        return _public_base(request) + "/img/" + app[IMAGES].add(Path(test_image).resolve())

    def record(body: dict) -> None:
        nonlocal recorded
        if not record_dir or recorded >= 3:
            return
        recorded += 1
        name = f"janitor_{recorded}.json"
        try:
            Path(record_dir).mkdir(parents=True, exist_ok=True)
            (Path(record_dir) / name).write_text(json.dumps(body, indent=1, ensure_ascii=False), encoding="utf-8")
            log.info("recorded %s", name)
        except OSError as exc:
            log.warning("could not record %s: %s", name, type(exc).__name__)

    async def reference(request: web.Request) -> web.Response:
        check_auth(request, cfg)
        try:
            body = await asyncio.to_thread(check_reference_body, await read_reference_upload(request))
        except BadUpload as exc:
            return web.json_response({"error": {"message": str(exc)}}, status=400)
        try:
            return web.json_response(await comfy("POST", "/scene-memory/characters/reference", body))
        except ComfyError as exc:
            return web.json_response({"error": {"message": "scene memory refused the upload"}}, status=exc.status)
        except aiohttp.ClientError:
            return web.json_response({"error": {"message": "scene memory unreachable"}}, status=502)

    async def scene_last(request: web.Request) -> web.Response:
        check_auth(request, cfg)
        base = _public_base(request)
        data = {**outcome, "step": slot.status(), "new_look": bool(new_look), **_shot_fields(picture["shot"], base)}
        if request.query.get("hub") == "1":
            data["queue"] = slot.snapshot()
            try:
                data["recent"] = None if gallery_failed else extension_hub.recent(base)
            except sqlite3.Error:
                log.warning("Could not read recent pictures", exc_info=True)
                data["recent"] = None
        return web.json_response(data)

    async def scene_regen(request: web.Request) -> web.Response:
        check_auth(request, cfg)
        if not last_render.get("idea"):
            return web.json_response({"error": {"message": "no scene to regenerate"}}, status=404)
        new_mhash = secrets.token_hex(16)  # the writer accepts only 32 lowercase hex chars
        key = last_render.get("key", "")
        if slot.busy(key):  # a regenerate must never make a newer turn stale
            return web.json_response({"error": {"message": "a picture is still drawing"}}, status=409)
        chat_job = slot.chat_job(key)  # waits its turn in the same queue as a chat turn (other chats)
        try:
            shot, why, _ = await asyncio.wait_for(
                shoot(last_render["idea"], new_mhash, last_render.get("alias"), last_render.get("who", ""),
                      key, last_render.get("cur"), functools.partial(slot.step, chat_job),
                      last_render.get("sprite_idea", ""), last_render.get("face"), True),
                timeout=float(cfg.get("writer_timeout_s", 300)))  # queue wait + writer + render, not the chat-reply wait
            if chat_job.stale:  # a newer turn came during its last step
                raise Dropped()
        except asyncio.TimeoutError:
            return web.json_response({"error": {"message": "render timed out"}}, status=504)
        except Dropped:
            return web.json_response({"error": {"message": "replaced by a newer turn"}}, status=409)
        finally:
            slot.finish(chat_job)
        if shot:
            note("ok", shot=shot)
            if shot.layer == "sprite" and FILL_FACES:
                fill_in_background(key, last_render.get("who", ""), state.current_outfit(last_render.get("cur"), last_render.get("who", "")))
            return web.json_response(_shot_fields(shot, _public_base(request)))
        return web.json_response({"error": {"message": why or "render failed"}}, status=500)

    async def scene_view(request: web.Request) -> web.Response:
        check_auth(request, cfg)
        try:
            body = await request.json()
        except ValueError:
            body = None
        mode = body.get("mode") if isinstance(body, dict) else None
        if mode not in ("vn", "chat"):
            return web.json_response({"error": {"message": "mode must be vn or chat"}}, status=400)
        options = {}
        if isinstance(body, dict) and "choices" in body:
            choices = body["choices"]
            if choices not in ("every", "scenes", "off"):
                return web.json_response({"error": {"message": "choices must be every, scenes or off"}}, status=400)
            options["choices"] = choices
        if isinstance(body, dict) and "hint" in body:
            hint = body["hint"]
            if not isinstance(hint, bool):
                return web.json_response({"error": {"message": "hint must be true or false"}}, status=400)
            options["hint"] = hint
        if isinstance(body, dict) and "roam_painting" in body:
            painting = body["roam_painting"]
            if not isinstance(painting, bool):
                return web.json_response({"error": {"message": "roam_painting must be true or false"}}, status=400)
            options["roam_painting"] = painting
        if isinstance(body, dict) and "posed_pictures" in body:
            posed = body["posed_pictures"]
            if not isinstance(posed, bool):
                return web.json_response({"error": {"message": "posed_pictures must be true or false"}}, status=400)
            options["posed_pictures"] = posed
        if isinstance(body, dict) and "paint_ahead" in body:
            if not isinstance(body["paint_ahead"], bool):
                return web.json_response({"error": {"message": "paint_ahead must be true or false"}}, status=400)
            options["paint_ahead"] = body["paint_ahead"]
        if isinstance(body, dict) and "same_look" in body:
            if not isinstance(body["same_look"], bool):
                return web.json_response({"error": {"message": "same_look must be true or false"}}, status=400)
            options["same_look"] = body["same_look"]
        view["mode"] = mode
        states.set_view_mode(mode)
        if options:
            states.set_view_options(**options)
        return web.json_response({"mode": mode, **options})

    def story_marks(messages: list) -> set[str]:
        """Only bot replies can open scenes. A user can quote one verbatim."""
        return {mark for m in messages if isinstance(m, dict) and m.get("role") == "assistant"
                and isinstance(m.get("content"), str) for mark in story.request_marks(m["content"])}

    def story_matches(marks: set[str], *, opening_key: str | None = None, card_name: str | None = None):
        """Rank the visible lines by distinct matching openers. A later one-scene fragment can share the page."""
        hits = []
        for chat, entry in states.data.items():
            data = entry.get("story") if isinstance(entry, dict) else None
            if not isinstance(data, dict) or (card_name is not None and data.get("card", card_name) != card_name):
                continue
            try:
                scene = story.current_scene(data, marks)
                if scene:
                    openers = {s["mark"] for s in story.line(data, scene)}
                    known_opening = opening_key is not None and data.get("opening_key") == opening_key
                    rank = (known_opening, len(marks & openers), chat == opening_key, _scene_time(scene))
                    hits.append((rank, chat, data, scene))
            except Exception:  # a broken story must not hide other chats
                log.exception("story map: chat %s skipped", str(chat)[:8])
        return sorted(reversed(hits), key=lambda hit: hit[0], reverse=True)

    def st_story_key(messages: list, key: str, marks: set[str], card_name: str) -> tuple[str, str | None]:
        """ST drops the greeting, then older turns. An intact head identifies its chat directly."""
        first = next((i for i, m in enumerate(messages) if isinstance(m, dict) and m.get("role") == "user"), None)
        if first is None:
            return key, None
        opening_key = _chat_key([messages[first]], card_name)
        if key != opening_key and key in states.data:
            return key, opening_key
        # A stock greeting alone is shared by new chats. Recover an older owner only for a continuing exchange.
        if marks and any(isinstance(m, dict) and m.get("role") == "assistant" for m in messages[first + 1:]):
            hits = story_matches(marks, opening_key=opening_key, card_name=card_name)
            if hits:
                return hits[0][1], opening_key
        return key, opening_key

    def story_text(messages: list, key: str, marks: set[str]) -> str:
        """The hidden story text for this request. When the line's current scene is not the one the chat's state was last
        written on (a branch, swipe or delete), the scene state goes back to that scene's first: call before state.instruction.
        Whatever goes wrong here, the turn goes on without story text. Logs ids and counts, never chat text."""
        try:
            data = states.story(key)
            cur = story.current_scene(data, marks)
            log.info("story: %d request marks, %s", len(marks), f"scene {cur['id']}" if cur else "no match")
            if cur and data.get("last") != cur["id"]:
                last_bot = next((m["content"] for m in reversed(messages) if isinstance(m, dict) and m.get("role") == "assistant"
                                 and isinstance(m.get("content"), str)), "")
                states.set_scene_state(key, cur["state_start"] if cur["mark"] in story.request_marks(last_bot) else cur["state_end"])
                log.info("story: scene state back to %s (was %s)", cur["id"], data.get("last"))
                data["last"] = cur["id"]
                states.save()
            opts = states.view_options()
            dated = heartmorrow.is_date(key)
            return story.instruction(data, cur, every=not dated and opts["choices"] == "every",
                                     hint=not dated and opts["hint"], ahead=ahead_on(key))
        except Exception:
            log.exception("story line failed: this turn goes without it")
            return ""

    def story_record(key: str, request_id: str, marks: set[str], reply: str, scene_new: bool | None,
                     items: dict | None, opening_key: str | None, card_name: str) -> None:
        """Add one finished reply to the chat's story (the chat's scene state is already updated). Whatever goes wrong
        here, the reply and its picture go on and the reply is just not added."""
        try:
            log.info("story tag fields: %s", ",".join(sorted(items)) if items else "none")  # names only, no values
            now, data = states.get(key), states.story(key)
            snapshot = {"outfits": dict(now.get("outfits", {})), "place": now.get("place", ""), "time": now.get("time", ""),
                        **({"poses": dict(now["poses"])} if now.get("poses") else {}),
                        **({"present": now["present"]} if now.get("present") else {})}
            scene = story.record(data, request_id=request_id, marks=marks, reply=reply, scene_new=scene_new, snapshot=snapshot,
                                 items=items, same_place=state.same_place)
            if scene:  # None: nothing to mark the reply by, or its scene is gone
                data["last"] = scene["id"]
                if opening_key:
                    data.setdefault("opening_key", opening_key)
                    data["card"] = card_name
                states.save()
        except Exception:
            log.exception("story record failed: the reply is not added")

    def room_link(file: str, who: str = "") -> str | None:
        """The /img/ path of a room picture or sprite. One token per file for good: opening the map again must not add tokens."""
        link = room_links.get(file)
        if link and app[IMAGES].get(link.removeprefix("/img/")):
            return link
        if link := _register(cfg, app[IMAGES], file, who):
            room_links[file] = link
        return link

    def room_urls(chat: str, base: str):
        def room_url(place: str) -> str | None:
            room = states.room(chat, place)
            link = room and room_link(room["file"])
            return base + link if link else None
        return room_url

    def sprite_urls(chat: str, base: str):
        def sprite_url(name: str, outfit: str | None) -> str | None:
            spr = states.sprite(chat, name, outfit)
            link = spr and room_link(spr["file"])
            return base + link if link else None
        return sprite_url

    def room_ready(chat: str, place: str) -> bool:
        room = states.room(chat, place)
        return bool(room and room_link(room["file"]))

    def roam_people(chat: str, st: dict, cur: dict | None = None):
        """With cur (the scene the page is on), its branch line; else every scene. (the chat's people [(name, outfit)], name -> place id in the area holding here, names with you, that area)."""
        seen: dict = {}
        data = states.story(chat)
        scenes = [s for s in (story.line(data, cur) if cur else data["scenes"]) if isinstance(s, dict)]
        for scene in scenes:
            outfits = (scene.get("state_end") or {}).get("outfits")
            for name, outfit in (outfits.items() if isinstance(outfits, dict) else ()):
                if isinstance(name, str) and name.strip():
                    old = seen.get(name.strip().casefold())
                    seen[name.strip().casefold()] = [old[0] if old else name.strip(), outfit if isinstance(outfit, str) else None]
        known = list(seen.values())[:roam.MAX_PEOPLE]
        last_scene = scenes[-1] if scenes else {}
        last = (last_scene.get("state_end") or {}) if scenes else {}
        outfits = last.get("outfits") if isinstance(last.get("outfits"), dict) else {}
        # state_start already holds the scene's opening reply, so compare with the parent scene's end
        parent = next((s for s in data["scenes"] if isinstance(s, dict) and s.get("id") == last_scene.get("parent")
                       and last_scene.get("parent") is not None), None)
        before = ((parent.get("state_end") or {}).get("outfits") if parent else {}) if scenes else {}
        before_cf = {k.strip().casefold(): v for k, v in before.items()
                     if isinstance(k, str)} if isinstance(before, dict) else {}
        followers = st.get("followers") if isinstance(st.get("followers"), list) else []
        wanted = {n.strip().casefold() for n, o in outfits.items()
                  if isinstance(n, str) and n.strip()
                  and before_cf.get(n.strip().casefold()) != o}
        wanted |= {f.strip().casefold() for f in followers if isinstance(f, str)}
        card = data.get("card") if isinstance(data, dict) and isinstance(data.get("card"), str) else ""
        card_keys = {card.strip().casefold(), card.split()[0].casefold()} - {""} if card.strip() else set()
        for name, _ in known:
            if name.strip().casefold() in card_keys:
                wanted.add(name.strip().casefold())
        with_you = [name for name, _ in known if name.casefold() in wanted]
        areas = [a for a in (st.get("areas") or {}).values() if isinstance(a, dict)]
        area = next((a for a in areas if st.get("here") in (a.get("places") or {})), areas[0] if areas else None)
        time_text = last.get("time") if isinstance(last.get("time"), str) else ""
        where = roam.who_is_where([n for n, _ in known], area, st.get("here"), time_text, with_you) if area else {}
        return known, where, with_you, area

    def roam_context(key: str, data: dict, scene) -> tuple[str, str, dict]:
        """(context text, current place name, known visited places) for a layout prompt; empty without a story scene."""
        if scene is None:
            return "", "", {}
        v = story.view(data, scene, lambda p: None)
        card = data.get("card") if isinstance(data.get("card"), str) else ""
        people = [p["name"] for p in v.get("people", []) if isinstance(p, dict) and p.get("name")]
        visited = [p["name"] for p in v.get("places", []) if isinstance(p, dict) and p.get("name")]
        sums = [s.get("summary") for s in v.get("scenes", [])
                if isinstance(s, dict) and s.get("summary")][-3:]
        current_place = v.get("place") or ""
        parts = []
        if card:
            parts.append(f"Card: {card}")
        if current_place or v.get("time"):
            parts.append(f"Current place: {current_place}; time: {v.get('time') or ''}")
        if people:
            parts.append("People: " + ", ".join(people))
        if visited:
            parts.append("Visited places: " + ", ".join(visited))
        if sums:
            parts.append("Recent scenes: " + " | ".join(sums))
        known = {roam.place_key(n): {"name": n, "picture": "ready" if room_ready(key, n) else "none"}
                 for n in visited}
        return "\n".join(parts), current_place, known

    def tracked_ask():
        """(flags, ask): ask calls the local model; flags["failed"] is set when the first answer never came."""
        flags = {"failed": False, "answered": False}
        def ask(p):
            try:
                text = _ollama_ask(cfg, p)
            except Exception:
                flags["failed"] = not flags["answered"]  # a failed retry keeps the first layout
                raise
            flags["answered"] = True
            return text
        return flags, ask

    async def write_exit_area(key: str, st: dict, job, data: dict, scene, area_id: str, index: int) -> bool:
        """Write the area behind one exit and link it both ways. False when it failed (the exit shows "failed")."""
        origin = st["areas"].get(area_id)
        exits = origin.get("exits") if isinstance(origin, dict) else None
        if not isinstance(exits, list) or not 0 <= index < len(exits) or exits[index].get("to") is not None:
            return True  # nothing to write any more
        left = roam.places_left(st)
        if left < roam.MIN_PLACES:
            log.warning("roam: fewer than %d places left in this chat, area not written", roam.MIN_PLACES)
            return True
        areas = [a for a in st["areas"].values() if isinstance(a, dict)]
        taken = {roam.place_key(p.get("name", "")) for a in areas for p in (a.get("places") or {}).values()
                 if isinstance(p, dict)}
        context, _, known = roam_context(key, data, scene)
        known = {k: v for k, v in known.items() if k not in taken}
        context = "\n".join(filter(None, [
            context, f"Write this area: {exits[index].get('name')}, reached from {origin.get('name')}",
            "Existing areas: " + ", ".join(str(a.get("name")) for a in areas)]))
        max_places = min(roam.MAX_PLACES_PER_AREA, left)
        flags, ask = tracked_ask()
        new_id = roam.next_area_id(st)
        async with slot.step(job, "layout", True):
            area = await asyncio.to_thread(roam.write_area, new_id, context, known, ask, max_places, taken)
        if flags["failed"]:
            log.warning("roam layout: local model unavailable, retry later")
            return False
        if set(area.get("places", {})) == set(roam.default_house(new_id)["places"]):
            log.warning("roam: layout was the fallback house, not added")
            return False
        names = [roam.place_key(p.get("name", "")) for p in area.get("places", {}).values()]
        if len(names) > max_places or any(n in taken for n in names):
            log.warning("roam: layout unusable for a new area, not added")
            return False
        if not roam.add_exit_area(st, area_id, index, area):
            log.warning("roam: chat place cap reached, area not added")
            return False
        st["going"] = area["entrance"]
        states.save()
        return True

    async def write_exit_areas(key: str, st: dict, job, data: dict, scene) -> None:
        """Handle every waiting `go` request, one layout step each; a request stays queued only if background jobs stop."""
        queue = roam_go.get(key) or []
        while queue:
            item = queue[0]
            try:
                if not await write_exit_area(key, st, job, data, scene, *item):
                    roam_go_failed.add((key, *item))
            except Dropped:
                roam_go_failed.add((key, *item))  # background jobs are off: show "failed", not "writing" forever
                queue.remove(item)
                raise
            except Exception as exc:
                log.warning("roam area failed: %s", type(exc).__name__)
                roam_go_failed.add((key, *item))
            queue.remove(item)

    async def write_bangs(key: str, st: dict, job, cur: dict | None = None) -> None:
        """One `!` line per person whose place has none cached, at most BANG_WRITES_MAX, each one background step."""
        known, where, _, area = roam_people(key, st, cur)
        if not isinstance(st.get("bangs"), dict):
            st["bangs"] = {}
        bangs = st["bangs"]
        todo = [(n, pid) for n, _ in known if (pid := where.get(n)) and f"{n.casefold()}|{pid}" not in bangs]
        for name, pid in todo[:BANG_WRITES_MAX]:
            place_name = area["places"][pid].get("name", "") if isinstance(area["places"].get(pid), dict) else ""
            async with slot.step(job, "line", True):
                line = await asyncio.to_thread(roam.bang_line, name, place_name, lambda p: _ollama_ask(cfg, p))
            bangs[f"{name.casefold()}|{pid}"] = line
            while len(bangs) > BANGS_MAX:
                del bangs[next(iter(bangs))]
            states.save()

    def start_roam(key: str) -> None:
        if key in roaming:
            return
        roaming.add(key)
        task = asyncio.create_task(run_roam(key))
        background.add(task)
        task.add_done_callback(lambda t: (background.discard(t), roaming.discard(key)))

    async def run_roam(key: str) -> None:
        job = slot.background_job(f"{key}#roam")
        pending = None
        try:
            st = states.roam(key)
            changed = False
            for area in st["areas"].values():
                for place in (area.get("places") or {}).values() if isinstance(area, dict) else ():
                    if isinstance(place, dict) and place.get("picture") == "queued":
                        place["picture"] = "none"
                        changed = True
            now_t = _now()
            if key not in roam_reset_at or now_t - roam_reset_at[key] >= ROOM_RETRY_S:
                roam_reset_at[key] = now_t
                for area in st["areas"].values():
                    for place in (area.get("places") or {}).values() if isinstance(area, dict) else ():
                        if isinstance(place, dict) and place.get("picture") == "failed":
                            place["picture"] = "none"
                            changed = True
            if changed:
                states.save()
            data, scene = states.story(key), None
            try:
                marks = {s.get("mark") for s in data["scenes"] if isinstance(s, dict) and isinstance(s.get("mark"), str)}
                hit = next((h for h in story_matches(marks, card_name=data.get("card")) if h[1] == key), None)
                if hit:
                    data, scene = hit[2], hit[3]
            except Exception as exc:
                log.warning("roam story match failed: %s", type(exc).__name__)
                scene = None
            who = data.get("card") if isinstance(data, dict) and isinstance(data.get("card"), str) else ""
            town = st.get("town") if isinstance(st.get("town"), dict) else None
            if not st["areas"]:
                if town is not None:  # Heartmorrow: the places are the world's, the model only links them
                    names = [p["name"] for p in town["places"]]
                    context, current_place = town["context"], ""
                    known = {roam.place_key(n): {"name": n, "picture": "ready" if room_ready(key, n) else "none"}
                             for n in names}
                else:
                    context, current_place, known = roam_context(key, data, scene)
                flags, ask = tracked_ask()
                async with slot.step(job, "layout", True):
                    if town is not None:
                        area = await asyncio.to_thread(roam.write_town, "a1", context, names, known, ask)
                    else:
                        area = await asyncio.to_thread(roam.write_area, "a1", context, known, ask)
                if flags["failed"]:
                    if town is None:
                        log.warning("roam layout: local model unavailable, retry later")
                        return
                    log.warning("roam layout: local model unavailable, the town becomes a street")
                    area = await asyncio.to_thread(roam.write_town, "a1", context, names, known, lambda _p: "")
                if town is not None:
                    now = st.get("town")
                    if not isinstance(now, dict) or {roam.place_key(p["name"]) for p in now["places"]} != {
                            roam.place_key(p["name"]) for p in town["places"]}:
                        log.info("roam: the world's places changed during the layout, layout dropped")
                        return
                    looks = {roam.place_key(p["name"]): p["look"] for p in town["places"] if p["look"]}
                    for p in area["places"].values():
                        p["look"] = looks.get(roam.place_key(p["name"]), p["look"])
                if not roam.add_area(st, area):
                    log.warning("roam: chat place cap reached, area not added")
                    return
                places = area.get("places", {})
                here = None
                if current_place:
                    here = next((pid for pid, p in places.items()
                                 if roam.place_key(p.get("name", "")) == roam.place_key(current_place)), None)
                if here is None:
                    here = area.get("entrance")
                st["here"] = here
                if here in places:
                    places[here]["seen"] = True
                states.save()
            while True:
                await write_exit_areas(key, st, job, data, roam_cur.get(key) or scene)
                while states.view_options()["roam_painting"]:
                    await write_exit_areas(key, st, job, data, roam_cur.get(key) or scene)  # a `go` that came in between two rooms
                    cur = roam_cur.get(key)  # the page's branch, read every pass so a branch switch is picked up
                    try:
                        people_at = set(roam_people(key, st, cur)[1].values())
                    except Exception as exc:
                        log.warning("roam people failed: %s", type(exc).__name__)
                        people_at = set()
                    order = roam.painter_order(st["areas"], st.get("here"), people_at, st.get("going"))
                    if not order:
                        try:
                            await write_bangs(key, st, job, cur)
                        except Dropped:
                            raise
                        except Exception as exc:
                            log.warning("roam lines failed: %s", type(exc).__name__)
                        break
                    place = _roam_place(st, order[0])
                    if place is None:
                        break
                    place["picture"] = "queued"
                    pending = place
                    states.save()
                    name = place.get("name", "")
                    if room_ready(key, name):
                        place["picture"] = "ready"
                        states.save()
                        continue
                    async with slot.step(job, "room", True):
                        if room_ready(key, name):
                            place["picture"] = "ready"
                            states.save()
                            continue
                        made = await _paint_room(cfg, comfy, app[IMAGES], states, key, name, "", who)
                    if made.url:
                        place["picture"] = "ready"
                    elif made.busy:
                        place["picture"] = "none"
                        states.save()
                        break
                    else:
                        place["picture"] = "failed"
                    states.save()
                if not roam_go.get(key):  # a `go` that came in while the task was finishing is not lost
                    break
        except Dropped:
            log.info("roam painting stopped: background jobs are off")
        except Exception as exc:
            log.warning("roam failed: %s", type(exc).__name__)
        finally:
            if pending is not None and pending.get("picture") == "queued":
                pending["picture"] = "none"
                states.save()
            slot.finish(job)

    def sync_rooms(chat: str, st: dict) -> None:
        """A place is ready exactly when its room file exists."""
        synced = False
        for area in st.get("areas", {}).values():
            for p in (area.get("places") or {}).values() if isinstance(area, dict) else ():
                if not isinstance(p, dict):
                    continue
                has_room = room_ready(chat, p.get("name", ""))
                if has_room and p.get("picture") != "ready":
                    p["picture"] = "ready"
                    synced = True
                elif p.get("picture") == "ready" and not has_room:
                    p["picture"] = "none"
                    synced = True
        if synced:
            states.save()

    async def scene_roam_town(request: web.Request) -> web.Response:
        """Heartmorrow's town: the world's places (names given by the app) laid out and painted like a chat's rooms. No story, no people."""
        check_auth(request, cfg)
        world = request.match_info["worldId"]
        try:
            body = await request.json()
        except ValueError:
            body = None
        parsed = _town_body(body) if 0 < len(world) <= TOWN_ID_MAX else None
        if parsed is None:
            return web.json_response({"error": {"message": (
                f"body must be {{context: text (at most {TOWN_CONTEXT_MAX} characters), places: 1 to {roam.MAX_PLACES_PER_AREA} of "
                f"{{name: 1-{TOWN_NAME_MAX} characters, look: at most {TOWN_LOOK_MAX} characters}}, here: a place id or null}}")}},
                status=400)
        context, places, here = parsed
        key = heartmorrow.town_chat_key(world)
        st = states.roam(key)
        town = {"context": context, "places": places}
        if st.get("town") != town:
            old = st.get("town")
            if isinstance(old, dict) and {roam.place_key(p["name"]) for p in old.get("places", ())} != {
                    roam.place_key(p["name"]) for p in places}:
                st["areas"], st["here"] = {}, None  # the world's places changed: lay them out again, kept rooms are reused by name
            st["town"] = town
            states.save()
        sync_rooms(key, st)
        place = _roam_place(st, here)
        if place is not None:
            st["here"] = here
            place["seen"] = True
            states.save()
        start_roam(key)
        room_url = room_urls(key, _public_base(request))
        areas = copy.deepcopy(st.get("areas") or {})
        for area in areas.values():
            for p in (area.get("places") or {}).values():
                p["url"] = room_url(p.get("name", "")) if p.get("picture") == "ready" else None
        current = st.get("here")
        area = next((a for a in (st.get("areas") or {}).values() if current in (a.get("places") or {})), None)
        ready = area is not None and roam.explore_ready(area, current)
        log.info("roam town: world %s, %d places, %d areas", world[:8], len(places), len(areas))
        return web.json_response({"areas": areas, "here": current, "people": [], "ready": ready,
                                  "painting": states.view_options()["roam_painting"]})

    async def scene_roam(request: web.Request) -> web.Response:
        check_auth(request, cfg)
        if not use_story:
            return web.json_response({"on": False})
        try:
            body = await request.json()
        except ValueError:
            body = None
        marks = body.get("marks") if isinstance(body, dict) else None
        if not isinstance(marks, list) or not all(isinstance(m, str) and len(m) <= STORY_MARK_MAX for m in marks[:STORY_MARKS_MAX]):
            return web.json_response({"error": {"message": f"marks must be a list of strings (each at most {STORY_MARK_MAX} characters)"}},
                                     status=400)
        here = body.get("here") if isinstance(body, dict) else None
        if here is not None and not isinstance(here, str):
            return web.json_response({"error": {"message": "here must be a place id or null"}}, status=400)
        followers = body.get("followers") if isinstance(body, dict) else None
        if followers is not None and not (isinstance(followers, list) and all(
                isinstance(f, str) and len(f) <= FOLLOWER_NAME_MAX for f in followers[:FOLLOWERS_MAX])):
            return web.json_response({"error": {"message": f"followers must be a list of at most {FOLLOWERS_MAX} names "
                                                           f"(each at most {FOLLOWER_NAME_MAX} characters)"}}, status=400)
        go = body.get("go") if isinstance(body, dict) else None
        if go is not None and not (isinstance(go, dict) and isinstance(go.get("area"), str)
                                   and len(go["area"]) <= GO_AREA_MAX and type(go.get("exit")) is int
                                   and 0 <= go["exit"] < roam.MAX_EXITS):
            return web.json_response({"error": {"message": f"go must be {{area: an area id (text, at most {GO_AREA_MAX} "
                                                           f"characters), exit: a whole number from 0 to {roam.MAX_EXITS - 1}}}"}},
                                     status=400)
        only = body.get("chat") if isinstance(body, dict) else None
        if only is not None and not isinstance(only, str):
            return web.json_response({"error": {"message": "chat must be a chat key (text)"}}, status=400)
        wanted = set(marks[:STORY_MARKS_MAX])
        hits = [hit for hit in story_matches(wanted) if only is None or hit[1] == only]
        if not hits:
            return web.json_response({"areas": {}, "here": None, "people": [], "ready": False})
        _, chat, _, cur = hits[0]
        st = states.roam(chat)
        for area in st.get("areas", {}).values():
            roam.ensure_exits(area)  # areas saved before exits existed get "Outside"
        if go is not None:
            origin = st.get("areas", {}).get(go["area"])
            if not isinstance(origin, dict) or go["exit"] >= len(origin["exits"]) or not isinstance(origin["exits"][go["exit"]], dict):
                return web.json_response({"error": {"message": "go names an area or exit this chat does not have"}}, status=400)
        sync_rooms(chat, st)
        place = _roam_place(st, here)
        moved = place is not None and st.get("here") != here
        if place is not None:
            st["here"] = here
            place["seen"] = True
            states.save()
        if followers is not None:
            names = {n.casefold(): n for n, _ in roam_people(chat, st, cur)[0]}
            st["followers"] = list(dict.fromkeys(names[f.strip().casefold()] for f in followers[:FOLLOWERS_MAX]
                                                 if f.strip().casefold() in names))
            states.save()
        if go is not None and origin["exits"][go["exit"]].get("to") is None and roam.places_left(st) >= roam.MIN_PLACES:
            item = (go["area"], go["exit"])
            roam_go_failed.discard((chat, *item))
            if item not in roam_go.setdefault(chat, []):
                roam_go[chat].append(item)
        roam_cur[chat] = cur
        start_roam(chat)
        base = _public_base(request)
        room_url = room_urls(chat, base)
        areas = copy.deepcopy(st.get("areas") or {})
        waiting = roam_go.get(chat) or []
        for aid, area in areas.items():
            if not isinstance(area, dict):
                continue
            for p in (area.get("places") or {}).values():
                if isinstance(p, dict):
                    p["url"] = room_url(p.get("name", "")) if p.get("picture") == "ready" else None
            for i, ex in enumerate(area.get("exits") or ()):
                if isinstance(ex, dict):
                    ex["state"] = roam.exit_state(st, st["areas"][aid], ex, (aid, i) in waiting,
                                                  (chat, aid, i) in roam_go_failed)
        current = st.get("here")
        ready = False
        if current is not None:
            area = next((a for a in (st.get("areas") or {}).values()
                         if isinstance(a, dict) and current in (a.get("places") or {})), None)
            if area is not None:
                ready = roam.explore_ready(area, current)
        known, where, with_you, _ = roam_people(chat, st, cur)
        followed = {f.casefold() for f in st["followers"] if isinstance(f, str)}
        bangs = st.get("bangs") if isinstance(st.get("bangs"), dict) else {}
        call = None
        if moved:
            here_names = [n for n, _ in known if where.get(n) == current and n not in with_you]
            call = roam.pick_bang(here_names, _roam_rng)
        people = []
        for name, outfit in known:
            if name not in where:
                continue
            spr = states.sprite(chat, name, outfit)
            link = spr and room_link(spr["file"], name)
            line = bangs.get(f"{name.casefold()}|{where[name]}") if name == call else None
            people.append({"name": name, "place": where[name], "sprite": base + link if link else None,
                           "bang": line or None, "follows": name.casefold() in followed})
        log.info("roam: chat %s, %d marks, %d areas, %d people", str(chat)[:8], len(wanted),
                 len(st.get("areas") or {}), len(people))
        return web.json_response({"areas": areas, "here": current, "people": people, "ready": ready})

    async def scene_look(request: web.Request) -> web.Response:
        """"New look": forget the art style of the chat holding these marks (else of the last painted chat)."""
        check_auth(request, cfg)
        try:
            body = await request.json()
        except ValueError:
            body = None
        marks = body.get("marks") if isinstance(body, dict) else None
        if not isinstance(marks, list) or not all(isinstance(m, str) and len(m) <= STORY_MARK_MAX for m in marks[:STORY_MARKS_MAX]):
            return web.json_response({"error": {"message": "marks must be a list of strings"}}, status=400)
        chat = next((c for _, c, _, _ in story_matches(set(marks[:STORY_MARKS_MAX]))), None) if marks else None
        chat = chat or last_render.get("key")
        if chat:
            states.clear_look(chat)
        return web.json_response({"forgotten": bool(chat)})

    async def scene_story(request: web.Request) -> web.Response:
        check_auth(request, cfg)
        if not use_story:
            return web.json_response({"on": False})
        try:
            body = await request.json()
        except ValueError:
            body = None
        marks = body.get("marks") if isinstance(body, dict) else None
        if not isinstance(marks, list) or not all(isinstance(m, str) and len(m) <= STORY_MARK_MAX for m in marks[:STORY_MARKS_MAX]):
            return web.json_response({"error": {"message": f"marks must be a list of strings (each at most {STORY_MARK_MAX} characters)"}},
                                     status=400)
        only = body.get("chat") if isinstance(body, dict) else None
        if only is not None and not isinstance(only, str):
            return web.json_response({"error": {"message": "chat must be a chat key (text)"}}, status=400)
        wanted = set(marks[:STORY_MARKS_MAX])
        base = _public_base(request)
        for _, chat, data, scene in story_matches(wanted):
            if only is not None and chat != only:
                continue
            try:
                response = web.json_response(story.view(data, scene, room_urls(chat, base), sprite_urls(chat, base)))
            except Exception:
                log.exception("story map: chat %s skipped", str(chat)[:8])
                continue
            log.info("story map: chat %s, scene %s, %d marks", str(chat)[:8], scene.get("id"), len(wanted))
            return response
        log.info("story map: no match (%d marks)", len(wanted))
        return web.json_response(story.view(story.empty(), None, lambda place: None))

    async def game_marks(request: web.Request) -> tuple[list | None, dict]:
        check_auth(request, cfg)
        try:
            body = await request.json()
        except ValueError:
            body = None
        marks = body.get("marks") if isinstance(body, dict) else None
        if not isinstance(marks, list) or not all(isinstance(m, str) and len(m) <= STORY_MARK_MAX for m in marks):
            return None, {}
        return marks[:STORY_MARKS_MAX], {k: v for k, v in body.items() if k != "marks"}

    def bad_marks() -> web.Response:
        return web.json_response({"error": {"message": "marks must be a list of short strings"}}, status=400)

    async def scene_game(request: web.Request) -> web.Response:
        marks, body = await game_marks(request)
        if marks is None:
            return bad_marks()
        if not stories_game:
            return web.json_response({"on": False})
        acting = request.path.endswith("/act")
        if acting and not isinstance(body.get("act"), str):
            return web.json_response({"error": {"message": "act is missing"}}, status=400)
        try:
            return web.json_response(await (stories_game.act(marks, body) if acting else stories_game.page(marks)))
        except (game.GameError, sqlite3.Error, KeyError, TypeError) as exc:
            log.warning("game menu failed: %s", exc)
            return web.json_response({"error": {"message": "the story game is not answering"}}, status=503)

    async def scene_think(request: web.Request) -> web.Response:
        marks, _ = await game_marks(request)
        if marks is None:
            return bad_marks()
        think_armed.clear()
        think_armed.update(dict.fromkeys(marks, time.time()))
        return web.json_response({"on": bool(marks)})

    export_dir = HERE / "characters"
    legacy_export_dir = HERE / "exports"

    def export_chat(marks: list, chat_id: str | None, character_id: str, name: str) -> tuple[str | None, str | None]:
        matches = story_matches(set(marks[:STORY_MARKS_MAX]))

        def identity(chat, data):
            entry = states.data[chat]
            owner = data.get("character_id") or entry.get("character_id")
            if owner and owner != character_id:
                return 0
            if chat_id and chat_id in (chat, data.get("chat_id"), entry.get("chat_id")):
                return 3
            if owner == character_id:
                return 2
            card = data.get("card")
            if isinstance(card, str):
                return int(card.strip().casefold() == name)
            return int(any(key.partition("|")[0] == name for key in entry.get("sprites", {})))

        ranked = []
        for rank, chat, data, _ in matches:
            if (known := identity(chat, data)):
                ranked.append(((known, rank[1]), chat))
        ranked.sort(reverse=True)
        if ranked and (len(ranked) == 1 or ranked[0][0] > ranked[1][0]):
            return ranked[0][1], None
        if len(matches) > 1:
            return None, "Skipped sprites and backgrounds because the matching chats were ambiguous."
        if matches:
            return None, "Skipped sprites and backgrounds because the matching chat could not be identified."
        return None, None

    async def post_export(request: web.Request) -> web.Response:
        check_auth(request, cfg)
        try:
            body = await request.json()
        except ValueError:
            body = None
        if not isinstance(body, dict) or body.get("source") != "janitor":
            return web.json_response({"error": {"message": "expected a Janitor export"}}, status=400)

        character_id = body.get("character_id")
        chat_id = body.get("chat_id")
        character = body.get("character")
        script = body.get("script")
        avatar_b64 = body.get("avatar_b64")
        marks = body.get("marks")
        name = character.get("name") if isinstance(character, dict) else None
        if (not isinstance(character_id, str) or not character_id.strip()
                or not isinstance(name, str) or not name.strip()
                or not isinstance(character.get("description") or "", str)
                or (script is not None and not isinstance(script, dict))
                or not isinstance(avatar_b64, str)
                or not isinstance(marks, list) or not all(isinstance(mark, str) for mark in marks)):
            return web.json_response({"error": {"message": "invalid export body"}}, status=400)

        definition_hidden = st_export._hidden(character)
        try:
            st_export.validate_script(script)
        except (AttributeError, TypeError, ValueError):
            return web.json_response({"error": {"message": "invalid Janitor script"}}, status=400)

        try:
            avatar = base64.b64decode(avatar_b64, validate=True) if avatar_b64 else None
            card = st_export.card_from_janitor(character, script)
        except (AttributeError, TypeError, ValueError):
            return web.json_response({"error": {"message": "invalid character, script or avatar"}}, status=400)

        chat, asset_notice = export_chat(marks, chat_id, character_id, name.strip().casefold())
        sprites, rooms = [], []
        if chat is not None:
            sprites, rooms = st_export.assets_for_chat(states, chat, name)
            output = Path(cfg.get("comfy_output_dir") or DEFAULT_OUTPUT_DIR)
            sprites = [(label, output / path) for label, path in sprites]
            rooms = [(label, output / path) for label, path in rooms]
        try:
            bundle = st_export.save_export(export_dir, character_id, card, character, script, avatar, sprites, rooms,
                                           messages=body.get("chat_messages"))
        except st_export.InvalidAvatar:
            return web.json_response({"error": {"message": "invalid avatar image"}}, status=400)
        kinds = [file["kind"] for file in bundle["files"]]
        result = {"ok": True, "id": bundle["id"], "name": bundle["name"],
                  "sprites": kinds.count("sprite"), "backgrounds": kinds.count("background"), "lorebook": bundle["lorebook"],
                  "definition_hidden": definition_hidden}
        notices = ([asset_notice] if asset_notice else []) + bundle.get("notices", [])
        if notices:
            result["notices"] = notices
        return web.json_response(result)

    async def get_exports(request: web.Request) -> web.Response:
        check_auth(request, cfg)
        bundles = {bundle["id"]: bundle for root in (legacy_export_dir, export_dir)
                   for bundle in st_export.list_exports(root)}
        ordered = sorted(bundles.values(), key=lambda bundle: bundle["created"], reverse=True)
        return web.json_response({"exports": [receipt_details(bundle) for bundle in ordered]})

    def receipt_details(bundle: dict) -> dict:
        try:
            return extension_hub.with_receipts(bundle)
        except sqlite3.Error:
            log.warning("Could not read import receipts", exc_info=True)
            return {**bundle, "receipt": None, "priorReceipt": None, "receiptUnavailable": True}

    async def get_export(request: web.Request) -> web.Response:
        check_auth(request, cfg)
        export_id = request.match_info["id"]
        bundle = st_export.load_bundle(export_dir, export_id) or st_export.load_bundle(legacy_export_dir, export_id)
        if bundle is None:
            raise web.HTTPNotFound()
        return web.json_response(receipt_details(bundle))

    async def post_import_receipt(request: web.Request) -> web.Response:
        check_auth(request, cfg)
        export_id = request.match_info["id"]
        if not (st_export.load_bundle(export_dir, export_id) or st_export.load_bundle(legacy_export_dir, export_id)):
            raise web.HTTPNotFound()
        try:
            receipt = extension_hub.record_receipt(export_id, await request.json())
        except ValueError as error:
            return web.json_response({"error": {"message": str(error)}}, status=400)
        except sqlite3.Error:
            log.warning("Could not save import receipt", exc_info=True)
            raise web.HTTPServiceUnavailable()
        return web.json_response({"ok": True, "receipt": receipt})

    async def get_export_file(request: web.Request) -> web.StreamResponse:
        from mimetypes import guess_type

        check_auth(request, cfg)
        try:
            index = int(request.match_info["n"])
        except ValueError:
            raise web.HTTPNotFound() from None
        export_id = request.match_info["id"]
        revision = request.query.get("revision")
        root = export_dir if st_export.load_bundle(export_dir, export_id) else legacy_export_dir
        path = st_export.export_file(root, export_id, index, revision=revision)
        if path is None:
            raise web.HTTPNotFound()
        if revision is None:
            return web.FileResponse(path)
        # Open before yielding so a re-export cannot replace the checked file before it is read.
        try:
            content = path.read_bytes()
        except FileNotFoundError:
            raise web.HTTPNotFound() from None
        return web.Response(body=content, content_type=guess_type(path.name)[0] or "application/octet-stream")

    async def image_url(task: asyncio.Task, request: web.Request) -> str | None:
        """Link for the chat text: full pictures only. A sprite is transparent, so the screen takes it from /last."""
        try:
            shot = await asyncio.wait_for(asyncio.shield(task), wait_limit)
        except asyncio.TimeoutError:
            return None
        return _public_base(request) + shot.url if shot and shot.layer == "full" else None

    async def scene_setup(request: web.Request) -> web.Response:
        check_auth(request, cfg)
        urls = (cfg["comfy_url"].rstrip("/") + "/system_stats",
                (cfg.get("ollama_url") or "http://127.0.0.1:11434").rstrip("/") + "/api/version")

        async def ok(url: str) -> bool:
            try:
                return bool(await (probe or reachable)(url))
            except Exception:
                return False
        comfyui, ollama = await asyncio.gather(*(ok(u) for u in urls))
        store = app[IMAGES]
        pictures = _health("restart") if store.old_node else store.last_render
        return web.json_response({"comfyui": comfyui, "ollama": ollama, "model": model, "pictures": pictures})

    async def scene_card(request: web.Request) -> web.Response:
        nonlocal st_card
        check_auth(request, cfg)
        raw = await request.content.read(CARD_MAX + 1)
        try:
            body = json.loads(raw) if len(raw) <= CARD_MAX else None
        except ValueError:
            body = None
        fields = [body.get(k, "") for k in ("name", "description", "personality")] if isinstance(body, dict) else []
        if len(fields) != 3 or not all(isinstance(f, str) for f in fields) or not fields[0].strip():
            return web.json_response({"error": {"message": "invalid card"}}, status=400)
        name, description, personality = fields
        st_card = card_from_text(name, description, personality)
        return web.json_response({"ok": True})

    async def st_chat(request: web.Request) -> web.StreamResponse:
        date_id = request.headers.get(heartmorrow.DATE_HEADER)
        request_id = request.headers.get(heartmorrow.REQUEST_HEADER)
        if not (date_id and request_id and request.headers.get(heartmorrow.PLAYER_HEADER)):
            return await chat(request, inline_image=False)
        attempt = heartmorrow.Turn(turn_index, date_id, request_id)
        try:
            return await chat(request, inline_image=False, attempt=attempt)
        finally:
            if not attempt.queued:
                attempt.finish("none")

    async def chat(request: web.Request, inline_image: bool = True,
                   attempt: heartmorrow.Turn | None = None, *, body: dict | None = None,
                   chat_key: str | None = None, card: CharacterCard | None = None,
                   marks: set[str] | None = None) -> web.StreamResponse:
        """chat_key, body, card and marks are for a Play turn (play.py): its own chat key, request body, character
        and story marks, with a turn object as attempt (story_id, render_key, current, queued, complete, finish)."""
        check_auth(request, cfg)
        if body is None:
            try:
                body = await request.json()
            except ValueError:
                return web.json_response({"error": {"message": "invalid JSON"}}, status=400)
        if not isinstance(body, dict):
            return web.json_response({"error": {"message": "invalid request"}}, status=400)
        if chat_key is None:
            record(body)
        stream = bool(body.get("stream"))
        # reasoning is off here; a client's reasoning_effort ("auto" from SillyTavern) makes some models answer 400
        payload = {**{k: v for k, v in body.items() if k not in ("reasoning_effort", "include_reasoning")},
                   "reasoning": {"enabled": False}}
        original = body["messages"] if isinstance(body.get("messages"), list) else []
        payload["messages"], alias = strip_lora_tag(original)
        request[LORA_ALIAS] = alias
        msgs = payload["messages"]
        mhash = messages_hash(msgs, alias)
        date_id = request.headers.get(heartmorrow.DATE_HEADER) if not inline_image else None
        player_id = request.headers.get(heartmorrow.PLAYER_HEADER) if date_id else None
        dated = bool(date_id and player_id)
        card = card or (heartmorrow.companion_card(request, msgs) if dated else card_of(msgs))
        card_name = card.name if card else ""
        key = chat_key or _chat_key(msgs, card_name)
        if marks is None:
            marks = story_marks(msgs) if use_story else set()
        opening_key = chat_key  # a Play story keeps its card with the chat, so free roam knows who is present
        story_id = mhash
        if chat_key and attempt:  # Play: one story id per player line, one render key per attempt
            story_id, mhash = attempt.story_id, attempt.render_key
        if dated:
            key = heartmorrow.date_chat_key(date_id)
            story_id = player_id
            mhash = attempt.render_key if attempt else heartmorrow.render_key(date_id, player_id, mhash)
            if attempt:
                attempt.capture(original)
            log.info("heartmorrow chat key: %s", key)
            if use_story and (not attempt or attempt.current):
                date_story = states.story(key)
                marks = heartmorrow.parent_marks(states, key, player_id, marks)
                if not marks and player_id in date_story["done"]:
                    states.set_scene_state(key, {})
        elif use_story and not inline_image and chat_key is None:
            key, opening_key = st_story_key(msgs, key, marks, card_name)
        turn = turns[key] = turns.get(key, 0) + 1
        if use_story and (player := _player_name(msgs, card_name)):
            states.story(key)["player"] = player  # the stage never shows the player
        # Story restoration precedes the state instruction.
        story_line = story_text(msgs, key, marks) if use_story and (not attempt or attempt.current) else ""
        # after the hash, so the line never changes the request id
        faces = cfg.get("faces", True)
        lines = ([state.instruction(states.get(key), states.view_options()["posed_pictures"], key in tag_missing, faces)]
                 if use_state else [INSTRUCTION] if faces else []) + ([story_line] if story_line else [])
        tag_missing.discard(key)  # asked once
        in_game = stories_game is not None and not dated and chat_key is None  # no game for dates and Play turns yet
        game_turn = None
        if in_game:
            now = states.get(key)
            present = [n for n in dict.fromkeys(state.known_names(now)) if n.casefold() not in VIEWER]
            said = [m["content"] for m in msgs if isinstance(m, dict) and m.get("role") in ("user", "assistant")
                    and isinstance(m.get("content"), str)][-3:]
            game_turn = await stories_game.prepare(key, msgs, card_name, _player_name(msgs, card_name),
                                                   *_game_card(msgs, card), present, said, bool(story_line))
            if game_turn and game_turn.note:
                lines.append(game_turn.note)
        game_strips = use_game and not dated and chat_key is None  # also without an engine: a tag never shows
        armed = []
        if think_armed and chat_key is None:
            seen_marks = {m for msg in msgs if isinstance(msg, dict) and msg.get("role") == "assistant"
                          and isinstance(msg.get("content"), str) for m in story.request_marks(msg["content"])}
            armed = [m for m, at in think_armed.items() if m in seen_marks and time.time() - at < 600]
        if armed:
            think_armed.clear()
            payload["reasoning"] = {"effort": "high", "exclude": True}
            lines.append(THINK_LINE)
        extra = (HIDDEN_TOKENS if lines else 0) + (GAME_TOKENS if game_turn and game_turn.note else 0) \
            + (THINK_TOKENS if armed else 0)
        if lines:
            payload["messages"] = _with_hidden_line(msgs, "\n".join(lines), use_state)
            for field in ("max_tokens", "max_completion_tokens"):
                if isinstance(payload.get(field), int) and payload[field] > 0:
                    payload[field] += extra
        sync_card(card if dated or chat_key else card_of(original))
        result = await call(payload, stream)

        async def game_commit(text: str, stripper: game.GameStripper) -> None:
            if not game_turn:
                return
            now = states.get(key)
            present = [n for n in dict.fromkeys(state.known_names(now)) if n.casefold() not in VIEWER]
            await stories_game.commit(game_turn, text, stripper.body, present, now.get("place", ""),
                                      now.get("time", ""), _last_user_text(original))
        if isinstance(result, tuple):
            status, data = result
            if status != 200 and armed:
                think_armed.update(dict.fromkeys(armed, time.time()))  # not used: the next try still thinks
            if status != 200:  # the client gets the upstream status and error; the log gets the status only
                log.warning("upstream answered %s", status)
                if attempt:
                    attempt.finish("failed")
            if status == 200:
                data = _strip_think(data)
                choices = data.get("choices") or [{}]
                message = choices[0].get("message") or {}
                content = message.get("content")
                new = None
                games = game.GameStripper() if game_strips else None
                if isinstance(content, str) and games:
                    content = games.feed(content) + games.flush()
                    if games.body:
                        content = content.rstrip()
                    message["content"] = content
                if isinstance(content, str) and use_state:
                    content, new = parse_states(content, state.known_names(states.get(key)))
                    tag_seen(key, new, attempt)
                    if new:
                        content = content.rstrip()
                        if not attempt or attempt.current:
                            states.update(key, new)
                items = None
                if isinstance(content, str) and use_story:  # the stripper also hides a tag that never closed
                    stripper = story.StoryStripper()
                    content, items = stripper.feed(content) + stripper.flush(), stripper.items
                if isinstance(content, str):
                    content, tag = parse_tag(content)
                    tag = _reply_tag(tag, new)
                    message["content"] = content
                    if attempt:
                        attempt.complete(content)
                    if use_story and (not attempt or attempt.current):  # before any picture is waited for or appended
                        story_record(key, story_id, marks, content, tag.scene_new if tag else None, items, opening_key, card_name)
                    if games:
                        await game_commit(content, games)
                if isinstance(content, str) and test_image and inline_image:
                    message["content"] = append_image(content, static_url(request), fmt)
                elif isinstance(content, str):
                    trigger = SceneTrigger()
                    ready = trigger.feed(content) or trigger.feed("\n\n")
                    task = await scene_for(ready, tag, mhash, msgs, key, alias, card, new, attempt)
                    if not attempt or attempt.current:
                        paint_ahead(key, turn, items, card, alias, task)
                    if task and inline_image and (url := await image_url(task, request)):
                        message["content"] = append_image(content, url, fmt)
            return web.json_response(data, status=status)
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream",
                                           "Cache-Control": "no-cache"})
        await resp.prepare(request)
        trigger, strip, tags, buf, task, sent = SceneTrigger(), ThinkStripper(), TagStripper(), b"", None, False
        state_strip = StateStripper(state.known_names(states.get(key))) if use_state else None
        story_strip = story.StoryStripper() if use_story else None
        game_strip = game.GameStripper() if game_strips else None
        clean_parts: list[str] = []  # the reply's visible text, for the story marker
        decided = False  # the image decision (maybe "no image") has been made
        first_scene = None  # the first scene paragraph, for a reply that ends without a picture part

        async def image_chunk() -> bytes:
            nonlocal task, sent, decided
            sent = True
            text = strip.flush()
            if game_strip:
                text = game_strip.feed(text) + game_strip.flush()
            if state_strip:
                text = state_strip.feed(text) + state_strip.flush()
                tag_seen(key, state_strip.state, attempt)
                if not attempt or attempt.current:
                    states.update(key, state_strip.state)
            if story_strip:
                text = story_strip.feed(text) + story_strip.flush()
            held = tags.feed(text) + tags.flush()
            if attempt or story_strip or game_strip:
                clean_parts.append(held)
            if attempt:
                attempt.complete("".join(clean_parts))
            tag = _reply_tag(tags.tag, state_strip.state if state_strip else None)
            if story_strip and (not attempt or attempt.current):  # before any picture is waited for
                story_record(key, story_id, marks, "".join(clean_parts), tag.scene_new if tag else None,
                             story_strip.items, opening_key, card_name)
            if held:  # the text goes out before any picture is waited for
                await resp.write(_text_chunk(held))
            if game_strip:
                await game_commit("".join(clean_parts), game_strip)
            if test_image and inline_image:
                return _image_chunk(static_url(request), fmt)
            if not decided:
                task = await scene_for(first_scene or trigger.feed(held + "\n\n"), tag, mhash, msgs, key, alias, card,
                                       state_strip.state if state_strip else None, attempt)
            if story_strip and (not attempt or attempt.current):
                paint_ahead(key, turn, story_strip.items, card, alias, task)
            url = await image_url(task, request) if task and inline_image else None
            return _image_chunk(url, fmt) if url else b""

        async def handle(line: bytes, end: bytes) -> bytes:
            nonlocal task, decided, first_scene
            if line.strip() == DONE:
                return await image_chunk() + line + end
            sendable, text = _filter_line(line, strip, tags, state_strip, story_strip, game_strip)
            if text:
                clean_parts.append(text)
            if use_state:  # the block comes last: only remember the first scene paragraph for now
                first_scene = first_scene or (trigger.feed(text) if text else None)
            elif not (test_image and inline_image) and not decided:
                ready = trigger.feed(text) if text else None
                if ready or (tags.tag and tags.tag.scene_new is False):
                    task = await scene_for(ready, tags.tag, mhash, msgs, key, alias, card, None, attempt)
                    decided = bool(task or ready)
            return sendable + end

        async for chunk in result:
            buf += chunk
            *lines, buf = buf.split(b"\n")
            out = []
            for line in lines:
                if line.strip() == DONE and out:  # text first, then wait for the image
                    await resp.write(b"".join(out))
                    out = []
                out.append(await handle(line, b"\n"))
            if out:
                await resp.write(b"".join(out))
        if buf:
            await resp.write(await handle(buf, b""))
        if not sent:
            await resp.write(await image_chunk())
        await resp.write_eof()
        return resp

    async def image(request: web.Request) -> web.StreamResponse:
        path = request.app[IMAGES].get(request.match_info["token"].removesuffix(".png"))
        if path is None or not path.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(path)

    origins = set(cfg.get("cors_origins", ["https://janitorai.com", "https://www.janitorai.com"]))

    st_origins = set(cfg.get("st_origins", ["http://127.0.0.1:8000", "http://localhost:8000"]))

    async def preflight(request: web.Request) -> web.Response:
        return web.Response(status=204)  # browser permission check; carries no key, does nothing

    async def on_prepare(request: web.Request, response: web.StreamResponse) -> None:
        origin = request.headers.get("Origin", "")
        st = origin in st_origins and (request.path in ST_PATHS or request.path.startswith(ST_PREFIXES))
        if origin in origins or st:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Vary"] = "Origin"
            if request.method == "OPTIONS":
                response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS" if st else "POST, OPTIONS"
                response.headers["Access-Control-Allow-Headers"] = request.headers.get(
                    "Access-Control-Request-Headers", "authorization, content-type")
                response.headers["Access-Control-Max-Age"] = "600"
        path = "/img/<token>" if request.path.startswith("/img/") else request.path
        log.info("%s %s %s", request.method, path, response.status)

    app = web.Application(client_max_size=16 * 1024 * 1024)
    app[IMAGES] = ImageStore(
        int(cfg.get("image_ttl_s", 0)), path=cfg.get("image_tokens_file"),
        root=Path(cfg.get("comfy_output_dir") or DEFAULT_OUTPUT_DIR))
    async def cleanup(_app: web.Application) -> None:
        try:
            await _cancel_all([*(t for t, _ in renders.values()), *background])
            if stories_game:
                await stories_game.close()
        finally:
            extension_hub.close()

    turn_index = heartmorrow.TurnIndex(states.path)
    app[GAME] = stories_game

    async def bind_heartmorrow_message(request: web.Request) -> web.Response:
        check_auth(request, cfg)
        return await heartmorrow.bind_message(request, turn_index)

    async def heartmorrow_message_art(request: web.Request) -> web.Response:
        check_auth(request, cfg)
        find = app[IMAGES].get
        register = functools.partial(_register, cfg, app[IMAGES])
        return heartmorrow.message_art(request, turn_index, _public_base(request), find, register)

    app.on_cleanup.append(cleanup)
    app.on_response_prepare.append(on_prepare)
    app.router.add_route("OPTIONS", "/v1/chat/completions", preflight)
    app.router.add_post("/v1/chat/completions", chat)
    app.router.add_post("/st/v1/chat/completions", st_chat)  # bearer; no CORS (ST's server calls it); never waits, no image text
    for path in ST_PATHS:
        app.router.add_route("OPTIONS", path, preflight)  # CORS for the SillyTavern origins, these paths only
    for path in ("/v1/export/{id}", "/v1/export/{id}/file/{n}"):
        app.router.add_route("OPTIONS", path, preflight)  # ST_PREFIXES: the add-on downloads an export from the ST page
    app.router.add_get("/v1/scene/setup", scene_setup)  # bearer; reachability, last model request, last render
    app.router.add_post("/v1/scene/card", scene_card)  # bearer; 64 KB; the active ST character card
    app.router.add_post("/v1/scene/reference", reference)  # no CORS: the userscript posts through GM_xmlhttpRequest
    app.router.add_get("/v1/scene/last", scene_last)  # bearer; no CORS: the userscript reads it through GM_xmlhttpRequest
    app.router.add_put(heartmorrow.BASE_PATH + "/requests/{requestId}/message", bind_heartmorrow_message)
    app.router.add_get(heartmorrow.BASE_PATH + "/messages/{messageId}", heartmorrow_message_art)
    app.router.add_post("/v1/scene/regen", scene_regen)  # bearer; no CORS: GM_xmlhttpRequest only
    app.router.add_post("/v1/scene/view", scene_view)  # bearer; {"mode": "vn"|"chat"}; vn renders 1216x832
    app.router.add_post("/v1/scene/look", scene_look)  # bearer; {"marks": [...]}; "New look" for that chat
    app.router.add_post("/v1/scene/story", scene_story)  # bearer; {"marks": [...]}; the story map of the chat holding them
    app.router.add_post("/v1/scene/game", scene_game)  # bearer; {"marks": [...]}; the story game's menu
    app.router.add_post("/v1/scene/game/act", scene_game)  # bearer; {"marks": [...], "act": ...}
    app.router.add_post("/v1/scene/think", scene_think)  # bearer; {"marks": [...]}; the chat's next reply thinks longer
    app.router.add_post(heartmorrow.TOWN_ROAM_PATH, scene_roam_town)  # bearer; the Heartmorrow server relays it: {"context", "places": [{name, look}], "here"}
    app.router.add_post("/v1/scene/roam", scene_roam)  # bearer; {"marks": [...], "here": id|null}; the roam map of the chat
    app.router.add_post("/v1/export", post_export)
    app.router.add_get("/v1/export", get_exports)
    app.router.add_get("/v1/export/{id}", get_export)
    app.router.add_post("/v1/export/{id}", post_import_receipt)
    app.router.add_get("/v1/export/{id}/file/{n}", get_export_file)
    app.router.add_get("/img/{token}", image)
    play.add_routes(app, cfg=cfg, chat=chat, states=states, check_auth=check_auth, find=app[IMAGES].get,
                    register=functools.partial(_register, cfg, app[IMAGES]), story_marks=story_marks,
                    last_render=last_render, slot=slot, regen=scene_regen, view=view, public_base=_public_base,
                    output_root=Path(cfg.get("comfy_output_dir") or DEFAULT_OUTPUT_DIR).resolve())
    return app


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default=str(HERE / "config.json"))
    args = parser.parse_args()
    cfg = load_config(Path(args.config))
    cfg.setdefault("image_tokens_file", str(HERE / "image_tokens.json"))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    web.run_app(make_app(cfg), host="127.0.0.1", port=int(cfg["port"]), print=None, access_log=None)


if __name__ == "__main__":
    main()

import copy
import json
import os
import random
import re
import secrets
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

import lore

DEFAULT_SYSTEM = "Write {{char}}'s next reply in this roleplay with {{user}}. Stay in character and keep the story moving."
START_LINE = "The story has not begun. Say something to start it."
SLOT_ID = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{4}$")


class StoryError(Exception):
    pass


@dataclass
class Story:
    folder: Path
    card: dict
    header: dict
    messages: list


def _card_body(obj):
    if isinstance(obj, dict) and isinstance(obj.get("data"), dict):
        return obj["data"]
    return obj


def _read_card(folder):
    try:
        with open(folder / "card.json", "r", encoding="utf-8") as f:
            obj = json.load(f)
    except (OSError, ValueError):
        raise StoryError("card.json has no name")
    if not isinstance(obj, dict):
        raise StoryError("card.json has no name")
    return _card_body(obj)


def list_stories(stories_dir):
    stories_dir = Path(stories_dir)
    if not stories_dir.is_dir():
        return []
    result = []
    for folder in stories_dir.iterdir():
        if not folder.is_dir():
            continue
        try:
            with open(folder / "card.json", "r", encoding="utf-8") as f:
                obj = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(obj, dict):
            continue
        card = _card_body(obj)
        name = card.get("name") if isinstance(card, dict) else None
        if not isinstance(name, str) or not name:
            continue
        chat = folder / "chat.jsonl"
        count = 0
        if chat.is_file():
            try:
                with open(chat, "r", encoding="utf-8", errors="replace") as f:
                    for line in f:
                        try:
                            m = json.loads(line)
                        except ValueError:
                            continue
                        if isinstance(m, dict) and "mes" in m:
                            count += 1
            except OSError:
                count = 0
        if chat.is_file():
            played = os.path.getmtime(chat)
        else:
            played = os.path.getmtime(folder / "card.json")
        result.append({"folder": folder.name, "name": name, "messages": count,
                       "played": float(played)})
    result.sort(key=lambda s: s["played"], reverse=True)
    return result


def story_folder(stories_dir, name):
    stories_dir = Path(stories_dir)
    if not isinstance(name, str) or not name or name in (".", ".."):
        raise StoryError("no such story")
    if any(c in name for c in ("/", "\\", ":")):
        raise StoryError("no such story")
    folder = stories_dir / name
    if not (folder.is_dir() and (folder / "card.json").is_file()):
        raise StoryError("no such story")
    if folder.resolve().parent != stories_dir.resolve():
        raise StoryError("no such story")
    return folder


def load(folder):
    folder = Path(folder)
    card = _read_card(folder)
    name = card.get("name")
    if not isinstance(name, str) or not name:
        raise StoryError("card.json has no name")
    header = {}
    messages = []
    chat = folder / "chat.jsonl"
    try:
        f = open(chat, "r", encoding="utf-8")
    except FileNotFoundError:
        return Story(folder, card, header, messages)
    except OSError:
        raise StoryError("chat.jsonl could not be read")
    with f:
        try:
            first = True
            for n, line in enumerate(f, start=1):
                if not line.strip():
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    raise StoryError(f"line {n} of chat.jsonl is broken")
                if not isinstance(obj, dict):
                    raise StoryError(f"line {n} of chat.jsonl is broken")
                if first:
                    first = False
                    if "mes" in obj:
                        if not isinstance(obj["mes"], str):
                            raise StoryError(f"line {n} of chat.jsonl is broken")
                        messages.append(obj)
                    else:
                        header = obj
                else:
                    if not isinstance(obj.get("mes"), str):
                        raise StoryError(f"line {n} of chat.jsonl is broken")
                    messages.append(obj)
        except UnicodeDecodeError:
            raise StoryError("chat.jsonl could not be read")
    return Story(folder, card, header, messages)


def save(story, *, attempts=5, wait_s=0.1):
    tmp = story.folder / "chat.jsonl.tmp"
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(story.header, ensure_ascii=False) + "\n")
            for m in story.messages:
                f.write(json.dumps(m, ensure_ascii=False) + "\n")
    except OSError:
        try:
            if tmp.is_file():
                tmp.unlink()
        except OSError:
            pass
        raise StoryError("could not save the story")
    for i in range(attempts):
        try:
            os.replace(tmp, story.folder / "chat.jsonl")
            return
        except PermissionError:
            if i < attempts - 1:
                time.sleep(wait_s)
    try:
        tmp.unlink()
    except OSError:
        pass
    raise StoryError("could not save the story")


def save_book(folder, book, *, attempts=5, wait_s=0.1):
    folder = Path(folder)
    path = folder / "card.json"
    tmp = folder / "card.json.tmp"
    try:
        with open(path, "r", encoding="utf-8") as f:
            obj = json.load(f)
        if not isinstance(obj, dict):
            raise ValueError("card.json is not an object")
        if isinstance(obj.get("data"), dict):
            obj["data"]["character_book"] = book
        else:
            obj["character_book"] = book
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False))
        for i in range(attempts):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if i < attempts - 1:
                    time.sleep(wait_s)
        raise PermissionError("locked")
    except (OSError, ValueError):
        try:
            if tmp.is_file():
                tmp.unlink()
        except OSError:
            pass
        raise StoryError("could not save the lore")


def ensure_play_id(story):
    meta = story.header.setdefault("chat_metadata", {}).setdefault("scene_memory", {})
    if "play_id" not in meta:
        meta["play_id"] = secrets.token_hex(8)
    return meta["play_id"]


def user_name(story):
    name = story.header.get("user_name")
    return name if isinstance(name, str) and name else "You"


def char_name(story):
    return story.card.get("name")


def add_turn(story, player_text, reply_text, when):
    story.messages.append({"name": user_name(story), "is_user": True, "is_system": False,
                           "send_date": when, "mes": player_text, "extra": {}})
    story.messages.append({"name": char_name(story), "is_user": False, "is_system": False,
                           "send_date": when, "mes": reply_text, "extra": {}})


def redo_target(story):
    msgs = story.messages
    if len(msgs) < 2:
        raise StoryError("nothing to redo")
    reply = msgs[-1]
    player = msgs[-2]
    if reply.get("is_user") or reply.get("is_system") is True:
        raise StoryError("nothing to redo")
    if not player.get("is_user"):
        raise StoryError("nothing to redo")
    return len(msgs) - 1, player.get("mes")


def replace_reply(story, index, reply_text, when):
    msg = story.messages[index]
    swipes = msg.get("swipes")
    if not isinstance(swipes, list):
        swipes = [msg.get("mes")]
    swipes.append(reply_text)
    msg["swipes"] = swipes
    msg["swipe_id"] = len(swipes) - 1
    msg["mes"] = reply_text
    msg["send_date"] = when
    swipe_info = msg.get("swipe_info")
    if isinstance(swipe_info, list):
        swipe_info.append({"send_date": when, "extra": {}})
    extra = msg.get("extra")
    if isinstance(extra, dict):
        sm = extra.get("scene_memory")
        if isinstance(sm, dict):
            sm.pop("picture", None)


def macros(text, char, user):
    if not isinstance(text, str):
        return text
    text = re.sub(r"\{\{char\}\}", lambda _: str(char), text, flags=re.IGNORECASE)
    text = re.sub(r"\{\{user\}\}", lambda _: str(user), text, flags=re.IGNORECASE)
    return text


def visible(story):
    char = char_name(story)
    user = user_name(story)
    out = []
    for i, m in enumerate(story.messages):
        if m.get("is_system") is True:
            continue
        swipe_id = m.get("swipe_id") or 0
        out.append({"id": f"m{i}s{swipe_id}", "name": m.get("name"),
                    "is_user": bool(m.get("is_user")),
                    "mes": macros(m.get("mes", ""), char, user)})
    return out


def build_messages(story, upto, player_text, *, history_chars=30000, lore_chars=20000, rng=random.random):
    card = story.card
    char = char_name(story)
    user = user_name(story)

    texts = []
    for m in story.messages[:upto]:
        if m.get("is_system") is True:
            continue
        texts.append(macros(m.get("mes", ""), char, user))
    texts.append(player_text)
    header = story.header if isinstance(story.header, dict) else {}
    meta = header.get("chat_metadata")
    meta = meta.get("scene_memory") if isinstance(meta, dict) else None
    log = meta.get("lore_log") if isinstance(meta, dict) else None
    log = log if isinstance(log, dict) else None
    active = lore.activate(card.get("character_book"), texts, upto + 1, log, char=char, user=user,
                           budget_chars=lore_chars, rng=rng)

    parts = []
    sp = card.get("system_prompt")
    if not isinstance(sp, str) or not sp.strip():
        sp = DEFAULT_SYSTEM
    parts.append(sp)
    parts.extend(active.before)
    for key in ("description", "personality", "scenario"):
        val = card.get(key)
        if isinstance(val, str):
            parts.append(val)
    parts.extend(active.after)

    ex = card.get("mes_example")
    if isinstance(ex, str):
        parts.append(ex)

    system_parts = []
    for p in parts:
        p = macros(p, char, user)
        if isinstance(p, str) and p.strip():
            system_parts.append(p)
    messages = [{"role": "system", "content": "\n\n".join(system_parts)}]

    chat = []
    for m in story.messages[:upto]:
        if m.get("is_system") is True:
            continue
        chat.append({"role": "user" if m.get("is_user") else "assistant",
                     "content": macros(m.get("mes", ""), char, user)})

    greeting = None
    others = chat
    if chat and not chat[0]["role"] == "user":
        greeting = chat[0]
        others = chat[1:]

    kept = []
    total = 0
    for m in reversed(others):
        ln = len(m["content"])
        if total + ln <= history_chars:
            kept.append(m)
            total += ln
        else:
            break
    kept.reverse()
    if greeting is not None:
        kept.insert(0, greeting)
    chat = kept + [{"role": "user", "content": player_text}]
    messages.extend(chat)

    insertions = []
    for order, (depth, role, text) in enumerate(active.depth):
        index = max(0, len(chat) - depth)
        insertions.append((index, order, {"role": role, "content": text}))
    if insertions:
        insertions.sort(key=lambda item: (item[0], item[1]))
        merged = []
        pos = 0
        for index, _, msg in insertions:
            merged.extend(chat[pos:index])
            merged.append(msg)
            pos = index
        merged.extend(chat[pos:])
        messages = [messages[0]] + merged

    ph = card.get("post_history_instructions")
    if isinstance(ph, str) and ph.strip():
        messages.append({"role": "system", "content": macros(ph, char, user)})
    return messages, active


def bridge_copy(entry):
    dup = copy.deepcopy(entry)
    if isinstance(dup, dict):
        dup.pop("rooms", None)
        dup.pop("sprites", None)
    return dup


def set_picture(story, index, picture):
    msg = story.messages[index]
    extra = msg.setdefault("extra", {})
    sm = extra.setdefault("scene_memory", {})
    sm["picture"] = picture


def newest_picture(story):
    for m in reversed(story.messages):
        extra = m.get("extra")
        if isinstance(extra, dict):
            sm = extra.get("scene_memory")
            if isinstance(sm, dict) and sm.get("picture") is not None:
                return sm["picture"]
    return None


def _bridge_of(story):
    meta = story.header.get("chat_metadata", {}).get("scene_memory", {})
    bridge = meta.get("bridge") if isinstance(meta, dict) else None
    return bridge if isinstance(bridge, dict) else {}


def save_slot(story, name, now):
    try:
        folder = Path(story.folder)
        saves = folder / "saves"
        saves.mkdir(parents=True, exist_ok=True)
        slot_id = time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + "-" + secrets.token_hex(2)
        chat = folder / "chat.jsonl"
        if chat.is_file():
            data = chat.read_bytes()
        else:
            data = (json.dumps(story.header, ensure_ascii=False) + "\n" + "".join(
                json.dumps(m, ensure_ascii=False) + "\n" for m in story.messages)).encode("utf-8")
        (saves / (slot_id + ".jsonl")).write_bytes(data)
        bridge = _bridge_of(story)
        label = name.strip()[:60] if isinstance(name, str) else ""
        meta = {"id": slot_id, "name": label or "Quick save", "at": now, "messages": len(story.messages),
                "picture": newest_picture(story), "place": bridge.get("place") or "",
                "time": bridge.get("time") or ""}
        (saves / (slot_id + ".json")).write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    except OSError:
        raise StoryError("could not save the story")
    return meta


def list_slots(folder):
    saves = Path(folder) / "saves"
    if not saves.is_dir():
        return []
    out = []
    for meta_file in saves.glob("*.json"):
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(meta, dict):
            continue
        slot_id = meta.get("id")
        if not isinstance(slot_id, str) or not SLOT_ID.match(slot_id):
            continue
        if not (saves / (slot_id + ".jsonl")).is_file():
            continue
        out.append(meta)
    out.sort(key=lambda m: m["at"] if isinstance(m.get("at"), (int, float)) else 0, reverse=True)
    return out


def slot_path(folder, slot_id):
    if not isinstance(slot_id, str) or not SLOT_ID.match(slot_id):
        raise StoryError("no such save")
    path = Path(folder) / "saves" / (slot_id + ".jsonl")
    if not path.is_file():
        raise StoryError("no such save")
    return path


def load_slot(folder, slot_id, now):
    folder = Path(folder)
    path = slot_path(folder, slot_id)
    save_slot(load(folder), "Before load", now)
    tmp = folder / "chat.jsonl.tmp"
    try:
        tmp.write_bytes(path.read_bytes())
    except OSError:
        raise StoryError("could not save the story")
    for i in range(5):
        try:
            os.replace(tmp, folder / "chat.jsonl")
            return load(folder)
        except PermissionError:
            if i < 4:
                time.sleep(0.1)
    try:
        if tmp.is_file():
            tmp.unlink()
    except OSError:
        pass
    raise StoryError("could not save the story")


def branch_slot(stories_dir, folder, slot_id):
    folder = Path(folder)
    path = slot_path(folder, slot_id)
    stories_dir = Path(stories_dir)
    n = 1
    while (stories_dir / f"{folder.name} (branch {n})").exists():
        n += 1
    new_folder = stories_dir / f"{folder.name} (branch {n})"
    new_folder.mkdir()
    try:
        (new_folder / "card.json").write_bytes((folder / "card.json").read_bytes())
        (new_folder / "chat.jsonl").write_bytes(path.read_bytes())
        story = load(new_folder)
        meta = story.header.get("chat_metadata", {}).get("scene_memory")
        if isinstance(meta, dict):
            meta.pop("play_id", None)
        save(story)
    except StoryError:
        shutil.rmtree(new_folder, ignore_errors=True)
        raise
    except OSError:
        shutil.rmtree(new_folder, ignore_errors=True)
        raise StoryError("could not make the branch")
    return new_folder.name


def rewind(story, index, now):
    if (not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < len(story.messages) - 1
            or story.messages[index].get("is_user") or story.messages[index].get("is_system") is True):
        raise StoryError("pick a reply to go back to")
    save_slot(story, "Before rewind", now)
    story.messages = story.messages[:index + 1]
    save(story)


def album(story):
    seen = set()
    out = []
    for m in reversed(story.messages):
        extra = m.get("extra")
        if not isinstance(extra, dict):
            continue
        sm = extra.get("scene_memory")
        if not isinstance(sm, dict):
            continue
        pic = sm.get("picture")
        if isinstance(pic, dict) and isinstance(pic.get("file"), str) and pic["file"] not in seen:
            seen.add(pic["file"])
            out.append(pic)
    return out

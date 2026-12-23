import copy
import datetime
import json
from pathlib import Path

from cards import CardError, new_state, new_story_folder, read_card, to_v3, write_chat


class ChatError(Exception):
    pass


def read_chat(path):
    try:
        data = Path(path).read_bytes()
    except OSError:
        raise ChatError(f"cannot read file: {path}")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ChatError("chat is not valid UTF-8")
    objs = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except Exception:
            raise ChatError("chat line is not valid JSON")
        if not isinstance(obj, dict):
            raise ChatError("chat line is not an object")
        objs.append(obj)
    if not objs:
        raise ChatError("chat has no messages")
    if "mes" in objs[0]:
        header, messages = {}, objs
    else:
        header, messages = objs[0], objs[1:]
    if not messages:
        raise ChatError("chat has no messages")
    for msg in messages:
        if not isinstance(msg.get("mes"), str):
            raise ChatError("message has no text")
    return header, messages


def _character_name(header, messages):
    name = header.get("character_name")
    if isinstance(name, str) and name.strip():
        return name.strip()
    for msg in messages:
        if not msg.get("is_user") and not msg.get("is_system"):
            value = msg.get("name")
            if isinstance(value, str) and value.strip():
                return value.strip()
    return "Imported chat"


def _card_name(card):
    data = card.get("data") if isinstance(card.get("data"), dict) else card
    name = data.get("name")
    return name if isinstance(name, str) and name.strip() else None


def _default_messages(messages, user_name, character_name):
    out = []
    for msg in messages:
        new = dict(msg)
        new.setdefault("is_user", False)
        new.setdefault("is_system", False)
        new.setdefault("send_date", "")
        new.setdefault("extra", {})
        if "name" not in new:
            new["name"] = user_name if new["is_user"] else character_name
        out.append(new)
    return out


def _read_card_json(path):
    try:
        return read_card(path)
    except CardError:
        raise ChatError(f"no readable card.json in {path}")


def _old_header(folder):
    chat_path = folder / "chat.jsonl"
    if not chat_path.exists():
        return {}
    try:
        text = chat_path.read_text(encoding="utf-8-sig")
    except OSError:
        return {}
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except Exception:
            return {}
        return obj if isinstance(obj, dict) else {}
    return {}


def import_chat(path, story_folder):
    imported_header, messages = read_chat(path)
    folder = Path(story_folder)
    card = _read_card_json(folder / "card.json")
    card_name = _card_name(card)
    if not card_name:
        raise ChatError("card has no name")
    old_header = _old_header(folder)
    old_chat = folder / "chat.jsonl"
    if old_chat.exists():
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = folder / f"chat.before-{stamp}.jsonl"
        n = 1
        while backup.exists():
            n += 1
            backup = folder / f"chat.before-{stamp}-{n}.jsonl"
        old_chat.rename(backup)
    now = datetime.datetime.now().isoformat()
    user_name = imported_header.get("user_name") or old_header.get("user_name") or "You"
    create_date = imported_header.get("create_date") or now
    imported_meta = imported_header.get("chat_metadata")
    meta = copy.deepcopy(imported_meta) if isinstance(imported_meta, dict) else {}
    old_meta = old_header.get("chat_metadata")
    old_sm = old_meta.get("scene_memory") if isinstance(old_meta, dict) else None
    if isinstance(old_sm, dict):
        scene_memory = copy.deepcopy(old_sm)
        scene_memory.pop("play_id", None)
        scene_memory.pop("bridge", None)
    else:
        scene_memory = {"state": new_state()}
    scene_memory["source"] = "chat file"
    meta["scene_memory"] = scene_memory
    header = {
        "user_name": user_name,
        "character_name": card_name,
        "create_date": create_date,
        "chat_metadata": meta,
    }
    write_chat(folder, header, _default_messages(messages, user_name, card_name))
    with open(folder / "source.txt", "a", encoding="utf-8", newline="\n") as f:
        f.write(f"chat added: {now}, from file: {Path(path).name}, {len(messages)} messages\n")
    return folder


def import_chat_as_story(path, stories_dir):
    header, messages = read_chat(path)
    name = _character_name(header, messages)
    folder = new_story_folder(stories_dir, name)
    card = to_v3({"name": name})
    (folder / "card.json").write_text(json.dumps(card, ensure_ascii=False, indent=2), encoding="utf-8")
    now = datetime.datetime.now().isoformat()
    user_name = header.get("user_name") or "You"
    imported_meta = header.get("chat_metadata")
    meta = copy.deepcopy(imported_meta) if isinstance(imported_meta, dict) else {}
    meta["scene_memory"] = {"state": new_state(), "source": "chat file"}
    new_header = {
        "user_name": user_name,
        "character_name": name,
        "create_date": header.get("create_date") or now,
        "chat_metadata": meta,
    }
    write_chat(folder, new_header, _default_messages(messages, user_name, name))
    source = (
        f"imported: {now}\n"
        f"from file: {Path(path).name}\n"
        "made from a chat (no card)\n"
        "importer: story_import chats.py\n"
    )
    (folder / "source.txt").write_text(source, encoding="utf-8")
    return folder


def find_story(stories_dir, character_name):
    if not isinstance(character_name, str) or not character_name.strip():
        return None
    stories = Path(stories_dir)
    if not stories.is_dir():
        return None
    target = character_name.strip().casefold()
    best = None
    best_mtime = None
    for sub in stories.iterdir():
        if not sub.is_dir():
            continue
        card_path = sub / "card.json"
        try:
            card = read_card(card_path)
        except CardError:
            continue
        name = _card_name(card)
        if not name or name.strip().casefold() != target:
            continue
        try:
            mtime = card_path.stat().st_mtime
        except OSError:
            continue
        if best is None or mtime > best_mtime:
            best = sub
            best_mtime = mtime
    return best


def import_chat_auto(path, stories_dir):
    header, messages = read_chat(path)
    name = _character_name(header, messages)
    found = find_story(stories_dir, name)
    if found is not None:
        return import_chat(path, found), True
    return import_chat_as_story(path, stories_dir), False

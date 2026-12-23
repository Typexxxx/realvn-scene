"""Build and store SillyTavern export bundles without using the running proxy."""
import base64
import io
import json
import re
import shutil
import tempfile
from datetime import datetime, timezone
from hashlib import sha256
from itertools import groupby
from pathlib import Path
from uuid import uuid4

from PIL import Image, PngImagePlugin

from state import ChatStates


_Assets = list[tuple[str, Path]]
_RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL"} | {
    f"{prefix}{digit}" for prefix in ("COM", "LPT") for digit in "123456789¹²³"
}


class InvalidAvatar(ValueError):
    """The exported avatar could not be decoded by Pillow."""


def _strings(values: str | list[str]) -> list[str]:
    if isinstance(values, str):
        values = [values]
    return [value.strip() for value in values if value.strip()]


def _script_records(script: dict | None) -> list[dict]:
    if script is None:
        return []
    records = script.get("script")
    if isinstance(records, str):
        records = json.loads(records)
    if not isinstance(records, list) or not all(isinstance(record, dict) for record in records):
        raise ValueError("invalid Janitor script records")
    return records


def _book_entries(script: dict | None) -> list[dict]:
    entries = []
    for record in _script_records(script):
        content = record.get("content") or record.get("entry") or record.get("text") or ""
        if not content.strip():
            continue
        keys = _strings(record.get("keys") or record.get("key") or record.get("keywords") or [])
        secondary = _strings(record.get("secondary_keys") or [])
        if not keys:
            keys, secondary = secondary, []
        entries.append({
            "keys": keys,
            "secondary_keys": secondary,
            "content": content,
            "comment": record.get("name") or record.get("comment") or record.get("title") or "",
            "enabled": True,
            "insertion_order": len(entries),
            "constant": bool(record.get("constant")),
            "selective": bool(record.get("selective")),
            "extensions": {},
        })
    return entries


def validate_script(script: dict | None) -> None:
    """Raise when the supplied payload cannot be converted into lore entries."""
    _book_entries(script)


def _hidden(character: dict) -> bool:
    if "showdefinition" in character:
        return not character["showdefinition"]
    return not any(character.get(field) for field in ("personality", "scenario", "example_dialogs"))


def card_from_janitor(character: dict, script: dict | None) -> dict:
    """Map Janitor's character and lorebook responses to Character Card V2."""
    # Mapping ported from jai-card-extractor (MIT).
    # https://github.com/erpocalypse/jai-card-extractor/blob/76e188d8f8666c054e211fee3afb88c7633b4562/src/exporters.js#L101-L139
    name = character.get("name") or ""
    description = character.get("description") or ""
    greetings = character.get("first_messages") or []
    if isinstance(greetings, list):
        greetings = [greeting for greeting in greetings if greeting is not None]
    greetings = list(dict.fromkeys(_strings(greetings)))
    first_message = character.get("first_message") or next(iter(greetings), "")
    raw_tags = (character.get("tags") or []) + (character.get("custom_tags") or [])
    tags = [tag.get("name") if isinstance(tag, dict) else tag for tag in raw_tags]

    extensions = {"janitor": {"id": character.get("id")}}
    if avatar := character.get("avatar"):
        extensions["avatar"] = avatar
    data = {
        "name": name,
        "description": description,
        "personality": character.get("personality") or "",
        "scenario": character.get("scenario") or "",
        "first_mes": first_message,
        "mes_example": character.get("example_dialogs") or "",
        "creator_notes": "",
        "system_prompt": "",
        "post_history_instructions": "",
        "alternate_greetings": [greeting for greeting in greetings if greeting != first_message.strip()],
        "tags": list(dict.fromkeys(_strings([tag for tag in tags if tag is not None]))),
        "creator": character.get("creator_name") or "",
        "character_version": "",
        "extensions": extensions,
    }
    if entries := _book_entries(script):
        data["character_book"] = {"name": name, "entries": entries}
        extensions["world"] = name
    return {"spec": "chara_card_v2", "spec_version": "2.0", "data": data}


def world_from_book(book: dict) -> dict:
    """Convert the embedded book to SillyTavern's world-info format."""
    entries = {}
    for uid, entry in enumerate(book["entries"]):
        entries[str(uid)] = {
            "uid": uid,
            "key": entry["keys"],
            "keysecondary": entry.get("secondary_keys", []),
            "comment": entry.get("comment", ""),
            "content": entry["content"],
            "constant": entry.get("constant", False),
            "selective": entry.get("selective", False),
            "order": entry.get("insertion_order", uid),
            "position": int(entry.get("position") == "after_char"),
            "disable": not entry.get("enabled", True),
        }
    return {"entries": entries}


def png_with_card(image: bytes | None, card: dict) -> bytes:
    """Encode the avatar (or a grey placeholder) with a PNG chara text chunk."""
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("chara", base64.b64encode(json.dumps(card).encode("utf-8")).decode("ascii"))
    output = io.BytesIO()
    try:
        picture = Image.new("RGB", (400, 600), "grey") if image is None else Image.open(io.BytesIO(image))
        with picture, picture.convert("RGBA") as png:
            png.save(output, format="PNG", pnginfo=metadata)
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as error:
        raise InvalidAvatar("undecodable avatar") from error
    return output.getvalue()


def safe_name(name: str) -> str:
    """Make a Windows-compatible folder name from a character or asset label."""
    cleaned = "".join(char for char in name if char.isalnum() or char in " -_")
    cleaned = cleaned[:40].strip()
    if cleaned.upper() in _RESERVED_NAMES:
        cleaned = f"_{cleaned}"
    return cleaned or "character"


def _words(name: str) -> set[str]:
    return set(re.findall(r"[^\W_]+", name.casefold()))


def assets_for_chat(states: ChatStates, key: str, card_name: str) -> tuple[_Assets, _Assets]:
    """Find faces and rooms as paths relative to the proxy's output directory."""
    chat = states.get(key)
    sprites = chat.get("sprites", {})
    card_words = _words(card_name)

    def rank(item: tuple[str, dict]) -> tuple[int, int]:
        sprite_key, sprite = item
        who = sprite_key.partition("|")[0]
        return len(card_words & _words(who)), len(sprite.get("faces", {}))

    _, sprite = max(sprites.items(), key=rank, default=("", {}))
    faces = [(expression, Path(file)) for expression, file in sprite.get("faces", {}).items()]
    rooms = [(place, Path(room["file"])) for place, room in chat.get("rooms", {}).items()]
    return faces, rooms


def _write_json(path: Path, data: dict | list) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _copy_assets(
    folder: Path, assets: _Assets, kind: str, prefix: str, files: list[dict], notices: list[str]
) -> None:
    folder.mkdir()
    names_in_use = {file["name"].casefold() for file in files}
    for label, source in assets:
        stem = prefix + safe_name(label)
        extension = source.suffix
        name = stem + extension
        number = 2
        while name.casefold() in names_in_use:
            name = f"{stem}-{number}{extension}"
            number += 1
        try:
            shutil.copyfile(source, folder / name)
        except FileNotFoundError:
            notices.append(f"Missing {kind}: {label}")
            continue
        names_in_use.add(name.casefold())
        files.append({"kind": kind, "name": name, "label": label if kind == "sprite" else None,
                      "path": f"{folder.name}/{name}"})


def chat_jsonl(messages: list | None, name: str) -> str | None:
    """Turn Janitor's chatMessages into a SillyTavern chat file; None when there is nothing to carry."""
    rows = [row for row in messages if isinstance(row, dict) and isinstance(row.get("message"), str)
            and row["message"].strip()] if isinstance(messages, list) else []
    rows.sort(key=lambda row: str(row.get("created_at") or ""))
    lines = [{"chat_metadata": {}, "user_name": "unused", "character_name": "unused"}]

    def add(row: dict, is_user: bool) -> dict:
        line = {"name": "User" if is_user else name, "is_user": is_user, "is_system": False,
                "send_date": str(row.get("created_at") or ""), "mes": row["message"]}
        lines.append(line)
        return line

    # Replies in a row are one turn's versions: is_main false marks one the player did not keep.
    for is_bot, run in groupby(rows, key=lambda row: bool(row.get("is_bot"))):
        run = list(run)
        if not is_bot:
            for row in run:
                if row.get("is_main") is not False:
                    add(row, True)
            continue
        kept = [n for n, row in enumerate(run) if row.get("is_main") is not False] or [len(run) - 1]
        start = 0
        for n in kept:
            end = len(run) if n == kept[-1] else n + 1
            versions = run[start:end]
            line = add(run[n], False)
            if len(versions) > 1:
                line["swipes"] = [row["message"] for row in versions]
                line["swipe_id"] = n - start
            start = end
    if len(lines) == 1:
        return None
    return "\n".join(json.dumps(line) for line in lines)


def save_export(
    root: Path,
    character_id: str,
    card: dict,
    raw: dict,
    script: dict | None,
    avatar: bytes | None,
    sprites: _Assets,
    rooms: _Assets,
    messages: list | None = None,
) -> dict:
    """Write a complete bundle, replacing the previous one after staging succeeds."""
    data = card["data"]
    name = data["name"]
    stem = safe_name(name)
    identity = sha256(character_id.encode("utf-8")).hexdigest()
    export_id = f"{stem}-{safe_name(character_id[:8])}"
    existing = _read_bundle(root / export_id)
    if existing and existing.get("character_id", character_id) != character_id:
        export_id = f"{stem}-{identity}"
    target = root / export_id
    book = data.get("character_book")
    description = raw.get("description") or ""
    files = [{"kind": "card", "name": "card.png", "label": None}]
    bundle = {
        "id": export_id,
        "character_id": character_id,
        "name": name,
        "created": datetime.now(timezone.utc).isoformat(),
        "revision": uuid4().hex,
        "lorebook": book is not None,
        "files": files,
    }

    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as temp:
        staged = Path(temp) / "staged"
        previous = Path(temp) / "previous"
        staged.mkdir()
        if book is not None:
            world = f"{stem}-{identity}"
            data = {**data, "extensions": {**data["extensions"], "world": world}}
            card = {**card, "data": data}
            _write_json(staged / "lorebook.json", world_from_book(book))
            files.append({"kind": "lorebook", "name": f"{world}.json", "label": None, "path": "lorebook.json"})
        (staged / "card.png").write_bytes(png_with_card(avatar, card))
        (staged / "creator_page.html").write_text(description, encoding="utf-8", newline="")
        _write_json(staged / "raw.json", raw)
        if chat := chat_jsonl(messages, name):
            (staged / "chat.jsonl").write_text(chat, encoding="utf-8", newline="")
            files.append({"kind": "chat", "name": "chat.jsonl", "label": None})
        if script is not None:
            _write_json(staged / "script.json", script)
        notices = []
        _copy_assets(staged / "sprites", sprites, "sprite", "sprite-", files, notices)
        _copy_assets(staged / "backgrounds", rooms, "background", f"{stem} - ", files, notices)
        if notices:
            bundle["notices"] = notices
        _write_json(staged / "bundle.json", bundle)

        replaced = target.exists()
        if replaced:
            target.rename(previous)
        try:
            staged.rename(target)
        except OSError:
            if replaced:
                previous.rename(target)
            raise
    return bundle


def _read_bundle(folder: Path) -> dict | None:
    try:
        bundle = json.loads((folder / "bundle.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if (isinstance(bundle, dict) and bundle.get("id") == folder.name
            and isinstance(bundle.get("created"), str) and isinstance(bundle.get("files"), list)):
        return bundle
    return None


def list_exports(root: Path) -> list[dict]:
    """Return readable export bundles newest first."""
    bundles = [bundle for folder in root.glob("*") if (bundle := _read_bundle(folder)) is not None]
    return sorted(bundles, key=lambda bundle: bundle["created"], reverse=True)


def load_bundle(root: Path, export_id: str) -> dict | None:
    folder = next((folder for folder in root.glob("*") if folder.name == export_id), None)
    return _read_bundle(folder) if folder is not None else None


def export_file(root: Path, export_id: str, n: int, revision: str | None = None) -> Path | None:
    bundle = load_bundle(root, export_id)
    if bundle is None or not 0 <= n < len(bundle["files"]):
        return None
    if revision is not None and revision != bundle.get("revision", bundle["created"]):
        return None
    entry = bundle["files"][n]
    file = root / export_id / entry.get("path", entry["name"])
    return file if file.is_file() else None

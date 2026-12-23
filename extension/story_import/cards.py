import argparse
import base64
import copy
import datetime
import io
import json
import re
import struct
import sys
import zipfile
import zlib
from pathlib import Path

PNG_SIG = b"\x89PNG\r\n\x1a\n"

TEXT_FIELDS = [
    "name", "description", "personality", "scenario", "first_mes", "mes_example",
    "creator_notes", "system_prompt", "post_history_instructions", "creator",
    "character_version",
]
LIST_FIELDS = ["alternate_greetings", "tags", "group_only_greetings"]
ENTRY_DEFAULTS = {
    "keys": [],
    "content": "",
    "enabled": True,
    "insertion_order": 0,
    "use_regex": False,
    "extensions": {},
}
RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}


class CardError(Exception):
    pass


def _decode_value(text):
    compact = "".join(text.split())
    padded = compact + "=" * (-len(compact) % 4)
    try:
        raw = base64.b64decode(padded, validate=True)
        obj = json.loads(raw.decode("utf-8"))
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    try:
        obj = json.loads(text)
    except Exception:
        raise CardError("card value is not valid base64 or JSON")
    if not isinstance(obj, dict):
        raise CardError("card JSON is not an object")
    return obj


def _png_chunks(data):
    pos = len(PNG_SIG)
    found = {}
    n = len(data)
    while pos < n:
        if pos + 8 > n:
            raise CardError("truncated PNG")
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        kind = data[pos + 4:pos + 8]
        if pos + 12 + length > n:
            raise CardError("truncated PNG chunk")
        chunk = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if kind == b"IEND":
            break
        if kind == b"tEXt":
            if b"\x00" not in chunk:
                raise CardError("bad tEXt chunk")
            key, value = chunk.split(b"\x00", 1)
            found[key.decode("latin-1")] = value.decode("latin-1")
        elif kind == b"zTXt":
            if b"\x00" not in chunk:
                raise CardError("bad zTXt chunk")
            key, rest = chunk.split(b"\x00", 1)
            if not rest:
                raise CardError("bad zTXt chunk")
            try:
                value = zlib.decompress(rest[1:]).decode("latin-1")
            except Exception:
                raise CardError("bad zTXt data")
            found[key.decode("latin-1")] = value
        elif kind == b"iTXt":
            if b"\x00" not in chunk:
                raise CardError("bad iTXt chunk")
            key, rest = chunk.split(b"\x00", 1)
            if len(rest) < 2:
                raise CardError("bad iTXt chunk")
            flag = rest[0]
            body = rest[2:]
            if b"\x00" not in body:
                raise CardError("bad iTXt chunk")
            _lang, body = body.split(b"\x00", 1)
            if b"\x00" not in body:
                raise CardError("bad iTXt chunk")
            _tkey, payload = body.split(b"\x00", 1)
            try:
                if flag == 1:
                    payload = zlib.decompress(payload)
                value = payload.decode("utf-8")
            except Exception:
                raise CardError("bad iTXt data")
            found[key.decode("latin-1")] = value
    if "ccv3" in found:
        return _decode_value(found["ccv3"])
    if "chara" in found:
        return _decode_value(found["chara"])
    raise CardError("no card chunk in PNG")


def read_card(path):
    try:
        data = Path(path).read_bytes()
    except OSError:
        raise CardError(f"cannot read file: {path}")
    if data.startswith(PNG_SIG):
        return _png_chunks(data)
    if data.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                raw = z.read("card.json")
        except KeyError:
            raise CardError("no card.json in archive")
        except Exception:
            raise CardError("bad zip archive")
        try:
            obj = json.loads(raw.decode("utf-8-sig"))
        except Exception:
            raise CardError("bad card.json")
        if not isinstance(obj, dict):
            raise CardError("card JSON is not an object")
        return obj
    try:
        obj = json.loads(data.decode("utf-8-sig"))
    except Exception:
        raise CardError("not a card file")
    if not isinstance(obj, dict):
        raise CardError("card JSON is not an object")
    return obj


def detect_version(raw):
    if "spec" in raw:
        spec = raw["spec"]
        if spec == "chara_card_v3":
            return "v3"
        if spec == "chara_card_v2":
            return "v2"
        raise CardError(f"unknown card spec: {spec!r}")
    if "data" in raw:
        if isinstance(raw["data"], dict):
            return "v2"
        raise CardError("card data is not an object")
    return "v1"


def to_v3(raw):
    version = detect_version(raw)
    data = copy.deepcopy(raw["data"] if version in ("v2", "v3") else raw)
    for key in TEXT_FIELDS:
        if data.get(key) is None:
            data[key] = ""
    for key in LIST_FIELDS:
        if data.get(key) is None:
            data[key] = []
    if data.get("extensions") is None:
        data["extensions"] = {}
    if "character_book" in data:
        book = data["character_book"]
        if book is None:
            del data["character_book"]
        elif isinstance(book, dict):
            if book.get("entries") is None:
                book["entries"] = []
            if book.get("extensions") is None:
                book["extensions"] = {}
            for entry in book.get("entries") or []:
                if isinstance(entry, dict):
                    for key, default in ENTRY_DEFAULTS.items():
                        if key not in entry:
                            entry[key] = copy.deepcopy(default)
    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        raise CardError("card has no name")
    return {"spec": "chara_card_v3", "spec_version": "3.0", "data": data}


def safe_name(name):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name)
    name = re.sub(r" +", " ", name)
    name = name.strip(" .")
    name = name[:60].strip(" .")
    if not name:
        return "story"
    if name.upper() in RESERVED:
        name += "_"
    return name


def new_state():
    return {"location": "", "inventory": [], "day": 0, "time_of_day": "", "stats": {}, "flags": {}}


def new_story_folder(stories_dir, name):
    stories = Path(stories_dir)
    base = safe_name(name)
    folder = stories / base
    n = 1
    while folder.exists():
        n += 1
        folder = stories / f"{base} ({n})"
    folder.mkdir(parents=True, exist_ok=False)
    return folder


def write_chat(folder, header, messages):
    path = Path(folder) / "chat.jsonl"
    lines = [json.dumps(header, ensure_ascii=False)]
    lines.extend(json.dumps(msg, ensure_ascii=False) for msg in messages)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for line in lines:
            f.write(line + "\n")


def import_card(path, stories_dir):
    raw = read_card(path)
    card = to_v3(raw)
    version = detect_version(raw)
    name = card["data"]["name"]
    folder = new_story_folder(stories_dir, name)
    (folder / "card.json").write_text(json.dumps(card, ensure_ascii=False, indent=2), encoding="utf-8")
    now = datetime.datetime.now().isoformat()
    header = {
        "user_name": "You",
        "character_name": name,
        "create_date": now,
        "chat_metadata": {"scene_memory": {"state": new_state(), "source": "card file"}},
    }
    messages = []
    first = card["data"].get("first_mes") or ""
    if first:
        messages.append({"name": name, "is_user": False, "is_system": False, "send_date": now,
                         "mes": first, "extra": {}})
    write_chat(folder, header, messages)
    source = (
        f"imported: {now}\n"
        f"from file: {Path(path).name}\n"
        f"card version: {version}\n"
        "importer: story_import cards.py\n"
    )
    (folder / "source.txt").write_text(source, encoding="utf-8")
    return folder


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("file")
    parser.add_argument("--out", default=str(Path(__file__).resolve().parent / "stories"))
    args = parser.parse_args(argv)
    try:
        folder = import_card(args.file, args.out)
    except CardError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(folder)
    return 0


if __name__ == "__main__":
    sys.exit(main())

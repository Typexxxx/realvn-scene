"""Read character card metadata embedded in a PNG."""

import base64
import json
import struct
import zlib
from pathlib import Path


_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_CHUNK_HEADER = struct.Struct(">I4s")


def _find_card_chunk(png: bytes) -> tuple[str, bytes, bytes] | None:
    if not png.startswith(_PNG_SIGNATURE):
        return None

    cards = {}
    offset = len(_PNG_SIGNATURE)
    while offset + _CHUNK_HEADER.size + 4 <= len(png):
        length, kind = _CHUNK_HEADER.unpack_from(png, offset)
        start = offset + _CHUNK_HEADER.size
        end = start + length
        offset = end + 4  # Skip the chunk CRC.
        if offset > len(png):
            return None

        if kind == b"IEND":
            for keyword, spec in ((b"ccv3", "v3"), (b"chara", "v2")):
                if keyword in cards:
                    chunk_type, text = cards[keyword]
                    return spec, chunk_type, text
            return None

        if kind in (b"tEXt", b"iTXt"):
            keyword, separator, text = png[start:end].partition(b"\x00")
            if separator and keyword in (b"ccv3", b"chara"):
                cards.setdefault(keyword, (kind, text))

    return None


def _international_text(text: bytes) -> bytes:
    # The compression flag and method precede the language and translated keyword.
    _, _, value = text[2:].split(b"\x00", 2)
    if text[:1] == b"\x00":
        return value
    if text[:2] == b"\x01\x00":
        return zlib.decompress(value)
    raise ValueError("Invalid iTXt compression fields")


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"Invalid JSON constant: {value}")


def read_card_file(path: str | Path) -> dict | None:
    """Return the preferred card in a PNG file, or None if it cannot be read."""
    try:
        return read_card_bytes(Path(path).read_bytes())
    except OSError:
        return None


def read_card_bytes(png: bytes) -> dict | None:
    """Return the preferred card in PNG bytes, or None if it cannot be read."""
    try:
        chunk = _find_card_chunk(png)
        if chunk is None:
            return None
        spec, kind, payload = chunk
        if kind == b"iTXt":
            payload = _international_text(payload)
        decoded = base64.b64decode(payload, validate=True)
        raw = json.loads(decoded, parse_constant=_reject_json_constant)
    except (OSError, TypeError, ValueError, RecursionError, zlib.error):
        return None

    if not isinstance(raw, dict):
        return None
    data = raw.get("data")
    if not isinstance(data, dict):
        data = raw

    card = {"spec": spec}
    for field in ("name", "description", "personality", "scenario", "first_mes"):
        value = data.get(field)
        card[field] = value if isinstance(value, str) else ""

    greetings = data.get("alternate_greetings")
    card["alternate_greetings"] = greetings if isinstance(greetings, list) else []
    assets = data.get("assets")
    card["assets"] = assets if spec == "v3" and isinstance(assets, list) else []
    card["raw"] = raw
    return card

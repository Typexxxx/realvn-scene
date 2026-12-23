"""Find and sync reference images supplied in the manual folder."""

import hashlib
from pathlib import Path


def find_manual(refs_dir: Path, names: list[str]) -> Path | None:
    """Return the most recently changed matching image (ties: file name, case-insensitive)."""
    if not refs_dir.is_dir():
        return None

    stems = {name.casefold() for name in names}
    extensions = {".png", ".webp", ".jpg", ".jpeg"}
    found = [path for path in refs_dir.iterdir()
             if path.stem.casefold() in stems and path.suffix.lower() in extensions and path.is_file()]
    return min(found, key=lambda path: (-path.stat().st_mtime_ns, path.name.casefold()), default=None)


def sync_manual(refs_dir: Path, characters: dict, store_asset, set_reference, seen: dict) -> list[str]:
    """Import new or changed manual references and return their character names."""
    synced = []
    for name, entry in characters.items():
        if not isinstance(entry, dict):
            continue
        aliases = entry.get("aliases")
        path = find_manual(refs_dir, [name, *(aliases if isinstance(aliases, list) else [])])
        if path is None:
            continue

        previous_sha = seen.get(name)
        if previous_sha is not None:
            with path.open("rb") as image:
                if hashlib.file_digest(image, "sha256").hexdigest() == previous_sha:
                    continue

        sha = store_asset(path)
        if sha == previous_sha:
            continue
        result = set_reference(name, {
            "sha256": sha,
            "source": "manual",
            "source_url": "",
            "description": "",
            "art_style": "",
            "model": "",
        })
        if result == "saved":
            seen[name] = sha
            synced.append(name)
    return synced

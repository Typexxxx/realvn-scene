"""Materialize the scene library as a standalone Jinja template."""

import os
import tempfile
from functools import lru_cache
from pathlib import Path

import folder_paths

from .remix import compile_rows, template_text
from .library import unpack_records


@lru_cache(maxsize=4)
def compiled(records, chance, limit):
    rows = compile_rows(unpack_records(records, ordered=True), "coherent", 1)
    return rows, template_text(rows, chance, limit) if rows else ""


def live_catalog(archive, profile, chance=70, limit=2, render_profile=None):
    records = archive.approved_records(profile, render_profile) if render_profile else archive.approved_records(profile)
    rows, code = compiled(records, chance, limit)
    if not rows:
        return rows, None
    name = render_profile or profile.replace(' ', '_')
    path = Path(folder_paths.get_output_directory()) / "scene_memory" / f"{name}.catalog.jinja"
    try:
        if path.read_text(encoding="utf-8") == code:
            return rows, path
    except FileNotFoundError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temp = Path(file.name)
    try:
        temp.write_text(code, encoding="utf-8")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    return rows, path

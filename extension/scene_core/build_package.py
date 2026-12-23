"""Build the folder dist/REALVN Scene (and the same files as a zip) from roleplay_pc_package/ plus the add-on,
theme and browser extension. Idempotent.

    python scene_core/build_package.py
"""
import subprocess
import sys
import zipfile
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
PKG = PROJECT / "roleplay_pc_package"
OUT = PROJECT / "dist" / "scene-memory-roleplay-pc.zip"
FOLDER = PROJECT / "dist" / "REALVN Scene"
ADDON = ("manifest.json", "index.js", "adapter.js", "setup.js", "scene_core.js", "style.css")
THEME = ("scene-memory-janitor.json", "janitor-style.css")
EXTENSION = (
    "manifest.json", "worker.js", "platform.js", "viewer.js", "library.js",
    "frame.html", "frame.js", "transport.js", "bridge.js", "window.js", "panels.js",
    "hub.css", "icons.svg", "fonts/DejaVuSerif.ttf", "fonts/DejaVuSansMono.ttf",
    "fonts/LICENSE_DEJAVU",
)


def sources() -> dict:
    files = {name: PKG / name for name in ("README.md", "Install REALVN Scene.cmd", "install_sillytavern.ps1")}
    files.update({f"addon/{n}": PROJECT / "sillytavern_addon" / n for n in ADDON})
    files.update({f"theme/{n}": PROJECT / "sillytavern_theme" / n for n in THEME})
    files.update({f"janitor_extension/{n}": PROJECT / "janitor_extension" / n for n in EXTENSION})
    return files


def main() -> None:
    subprocess.run([sys.executable, str(Path(__file__).with_name("build.py"))], check=True)  # add-on core is current
    OUT.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        for name, path in sorted(sources().items()):
            info = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))  # fixed date: same bytes every run
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, path.read_bytes())
    write_folder()
    print("built", FOLDER, "and", OUT)


def write_folder() -> None:
    files = sources()
    for name, path in files.items():
        (FOLDER / name).parent.mkdir(parents=True, exist_ok=True)
        (FOLDER / name).write_bytes(path.read_bytes())
    for old in FOLDER.rglob("*"):  # this folder is only ever written here: drop what is no longer listed
        if old.is_file() and old.relative_to(FOLDER).as_posix() not in files:
            old.unlink()


if __name__ == "__main__":
    main()

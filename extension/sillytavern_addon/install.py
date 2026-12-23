"""Copy the add-on into a SillyTavern folder.   python install.py <SillyTavern folder>"""
import shutil
import sys
from pathlib import Path

FILES = ("manifest.json", "index.js", "adapter.js", "setup.js", "scene_core.js", "style.css")


def main(st_root: str) -> None:
    here = Path(__file__).resolve().parent
    target = Path(st_root) / "public" / "scripts" / "extensions" / "third-party" / "scene-memory"
    target.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        shutil.copyfile(here / name, target / name)
    print("installed to", target)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: python install.py <SillyTavern folder>")
    main(sys.argv[1])

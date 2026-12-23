"""Copy core.js into the Janitor viewer and the SillyTavern add-on. Idempotent.

    python scene_core/build.py
"""
import json
import re
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
CORE = Path(__file__).resolve().with_name("core.js")
ROAM = Path(__file__).resolve().with_name("roam.js")
GAME = Path(__file__).resolve().with_name("game_ui.js")
SCRIPT = PROJECT / "janitor_extension" / "viewer.js"
PANELS = PROJECT / "janitor_extension" / "panels.js"
ADDON = PROJECT / "sillytavern_addon" / "scene_core.js"
BLOCK = re.compile(r"// <scene_core>.*?// </scene_core>", re.S)
HELP = re.compile(r"// <help>(.*?)// </help>", re.S)


def help_object(core: str) -> dict:
    blocks = HELP.findall(core)
    if len(blocks) != 1:
        raise SystemExit("core needs exactly one // <help> ... // </help> block")
    content = blocks[0]
    try:
        return json.loads(content[content.index("{"):content.rindex("}") + 1])
    except ValueError as exc:
        raise SystemExit(f"core help block is not valid JSON: {exc}")


def main() -> None:
    core = CORE.read_text(encoding="utf-8").replace("\r\n", "\n").rstrip("\n") + "\n"
    roam = ROAM.read_text(encoding="utf-8").replace("\r\n", "\n").rstrip("\n") + "\n"
    game = GAME.read_text(encoding="utf-8").replace("\r\n", "\n").rstrip("\n") + "\n"
    core = core + roam + game
    raw = SCRIPT.read_bytes().decode("utf-8")
    eol = "\r\n" if "\r\n" in raw else "\n"
    block = "// <scene_core>" + eol + core.replace("\n", eol) + "// </scene_core>"
    text, n = BLOCK.subn(lambda _: block, raw)
    if n != 1:
        raise SystemExit("viewer needs exactly one // <scene_core> ... // </scene_core> block")
    if text != raw:
        SCRIPT.write_bytes(text.encode("utf-8"))
    raw_panels = PANELS.read_bytes().decode("utf-8")
    peol = "\r\n" if "\r\n" in raw_panels else "\n"
    help_json = json.dumps(help_object(core), ensure_ascii=False, separators=(",", ":"))
    help_block = "// <help>" + peol + "const smHelp = " + help_json + ";" + peol + "// </help>"
    panels_text, pn = HELP.subn(lambda _: help_block, raw_panels)
    if pn != 1:
        raise SystemExit("panels needs exactly one // <help> ... // </help> block")
    if panels_text != raw_panels:
        PANELS.write_bytes(panels_text.encode("utf-8"))
    addon = (core + "export { createSceneCore };\n").encode("utf-8")
    if not ADDON.exists() or ADDON.read_bytes() != addon:
        ADDON.parent.mkdir(exist_ok=True)
        ADDON.write_bytes(addon)


if __name__ == "__main__":
    main()

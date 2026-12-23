"""Build or refresh the style index (user/scene_memory/style_index.json) from model_settings.json and the preview
pictures next to the LoRA and checkpoint files (and the Krea / MOSS LoRAs on disk that the sheet does not list, from their
.metadata.json sidecar). Run it outside ComfyUI, on the CPU:

    python_embeded\\python.exe ComfyUI\\custom_nodes\\comfyui_scene_memory\\build_style_index.py [--fresh]

Unchanged previews are skipped, so a repeat is quick. --fresh deletes the old index first (do that once the style
embedder is available, so every entry gets a style vector).
"""
import argparse
import sys
import time
import types
from pathlib import Path

NODE = Path(__file__).resolve().parent
COMFY = NODE.parents[1]


def load_style_wire():
    """The style_wire module, loaded as a throwaway package so this runs without ComfyUI (model_settings only needs
    a folder_paths with a user directory)."""
    folder_paths = types.ModuleType("folder_paths")
    folder_paths.get_user_directory = lambda: str(COMFY / "user")
    sys.modules.setdefault("folder_paths", folder_paths)
    package = types.ModuleType("smstyle_cli")
    package.__path__ = [str(NODE)]
    sys.modules["smstyle_cli"] = package
    from smstyle_cli import style_wire
    return style_wire


def parse(argv):
    parser = argparse.ArgumentParser(description="Build or refresh the style index.")
    parser.add_argument("--user-dir", type=Path, default=COMFY / "user")
    parser.add_argument("--loras-dir", type=Path, default=COMFY / "models" / "loras")
    parser.add_argument("--models-dir", type=Path, default=COMFY / "models" / "diffusion_models")
    parser.add_argument("--fresh", action="store_true", help="delete the old index first")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse(argv)
    index_path = args.user_dir / "scene_memory" / "style_index.json"
    if args.fresh:
        index_path.unlink(missing_ok=True)
    started = time.monotonic()
    try:
        wire = load_style_wire()
        index = wire.build_index(args.user_dir, args.loras_dir, args.models_dir)
        imported = wire.import_samples(args.user_dir)
    except (FileNotFoundError, OSError, ValueError, RuntimeError) as exc:
        print(f"Style index not built: {exc}", file=sys.stderr)
        return 1
    entries = index["entries"].values()
    vectors = sum(1 for entry in entries if entry["style_vec"] is not None)
    print(f"Style index: {len(entries)} entries, {vectors} with a style vector, {time.monotonic() - started:.0f} s -> {index_path}")
    print(f"Samples: {imported['added']} added, {imported['skipped']} already imported, "
          f"{len(imported['unknown'])} folders without a model (style_samples\\README.txt lists the names)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

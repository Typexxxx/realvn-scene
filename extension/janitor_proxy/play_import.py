import json
import os
import sys
from pathlib import Path


def find_importer():
    here = Path(__file__).resolve()
    candidates = []
    env = os.environ.get("SMP_STORY_IMPORT")
    if env:
        candidates.append(Path(env))
    for depth in (3, 1):
        if len(here.parents) > depth:
            candidates.append(here.parents[depth] / "story_import")
    for folder in candidates:
        if (folder / "app.py").is_file():
            return folder
    return None


def main():
    stories_dir, filename = sys.argv[1], sys.argv[2]
    folder = find_importer()
    if folder is None:
        print(json.dumps({"error": "story importer not found"}))
        return 1
    sys.path.insert(0, str(folder))
    try:
        from app import import_file
        result = import_file(sys.stdin.buffer.read(), filename, Path(stories_dir))
    except Exception as exc:
        print(json.dumps({"error": str(exc) or exc.__class__.__name__}))
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())

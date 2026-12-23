"""Worked examples for the writer: the training examples nearest to a request, shown in its brief.

Reads an optional train.jsonl in ComfyUI's user/scene_memory folder at call time, re-reading only
when the file's size or modification time changed. Each row is a chat-format example (system, user, assistant) with
meta {kind: "write" | "plan", idea, family_key, source}. A missing, empty or damaged file means no examples.
"""
import json
import re
from pathlib import Path

from .family_guides import family_key as key_of

TRAIN_PATH = None  # set to read another file; None = <ComfyUI user>/scene_memory/train.jsonl


def train_path():
    if TRAIN_PATH:
        return Path(TRAIN_PATH)
    import folder_paths
    return Path(folder_paths.get_user_directory()) / "scene_memory" / "train.jsonl"
KINDS = ("write", "plan")
BLOCK_LIMIT = 2500  # characters, header included
STOP = {"the", "and", "with", "her", "his", "she", "him", "for", "while", "from", "into", "that", "this", "its", "their",
        "are", "was", "has", "have", "woman", "girl", "adult", "scene", "image", "one", "two", "who", "what", "which"}
WORKED_MARK = "\x00worked-examples\x00"  # where a brief under construction will take the block
_cache = {}  # path -> ((size, mtime_ns), rows)


def tokens(text):
    return {word for word in re.findall(r"[a-z0-9]+", str(text).casefold()) if len(word) >= 3 and word not in STOP}


def _rows(path):
    try:
        stat = path.stat()
        stamp = (stat.st_size, stat.st_mtime_ns)
        if _cache.get(path, (None,))[0] == stamp:
            return _cache[path][1]
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    rows = []
    for number, line in enumerate(text.splitlines()):
        try:
            value = json.loads(line)
            meta, answer = value["meta"], value["messages"][-1]
            if meta["kind"] in KINDS and answer["role"] == "assistant" and isinstance(meta["idea"], str) and isinstance(answer["content"], str):
                rows.append({"id": number, "kind": meta["kind"], "family_key": meta.get("family_key"), "idea": meta["idea"],
                             "answer": answer["content"], "source": meta.get("source", ""),
                             "_idea_tokens": tokens(meta["idea"]), "_answer_tokens": tokens(answer["content"])})
        except (ValueError, KeyError, IndexError, TypeError):
            continue  # a damaged or half-written line
    _cache[path] = (stamp, rows)
    return rows


def nearest(idea, family_key, kind, k=3, path=None):
    """Up to k examples of this kind and family, most overlapping words first (idea counts double, the answer's
    character, pose and LoRA words once); ties go to the earlier line."""
    wanted = tokens(idea)
    pool = [row for row in _rows(Path(path) if path else train_path()) if row["kind"] == kind and row["family_key"] == family_key]
    pool.sort(key=lambda row: (-(2 * len(wanted & row["_idea_tokens"]) + len(wanted & row["_answer_tokens"])), row["id"]))
    return [{name: value for name, value in row.items() if not name.startswith("_")} for row in pool[:max(k, 0)]]


def block(idea, family, kind, k=3, path=None, limit=BLOCK_LIMIT):
    """The "Worked examples" text for a brief, or '' when there are none or the family is unknown."""
    try:
        key = key_of(family)
    except ValueError:
        return ""
    found = nearest(idea, key, kind, k, path)
    if not found:
        return ""
    header = "\nWorked examples (past requests with the answer that was kept; copy their format and care, never their content):\n"
    share = (limit - len(header)) // len(found)
    parts = []
    for row in found:
        request = "Request: " + row["idea"][:200].strip() + "\nAnswer: "
        room = max(share - len(request) - 2, 0)
        answer = row["answer"] if len(row["answer"]) <= room else row["answer"][:max(room - 3, 0)] + "..."
        parts.append(request + answer)
    return header + "\n\n".join(parts) + "\n"


def examples_enabled(selection):
    """The render_selection switch {"examples": false}; on unless it says false."""
    if not isinstance(selection, dict) or "examples" not in selection:
        return True
    if not isinstance(selection["examples"], bool):
        raise ValueError("render_selection examples must be true or false.")
    return selection["examples"]

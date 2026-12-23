import copy
import logging
import math
import random
import re
from dataclasses import dataclass

DEFAULT_SCAN_DEPTH = 2
MAX_RECURSION = 3
LOG_KEEP = 200


class LoreError(Exception):
    pass


@dataclass
class ActiveLore:
    before: list[str]
    after: list[str]
    depth: list[tuple[int, str, str]]
    fired: list[str]
    used: list[str]
    left_out: int


def _bool(value, default):
    return value if isinstance(value, bool) else default


def _int(value, default):
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else default


def _number(value, default):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    if isinstance(value, float) and not math.isfinite(value):
        return default
    return value


def _str_list(value):
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]


def _logic(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 3 else 0


def _probability(value):
    prob = _number(value, 100)
    return max(0, min(100, prob))


def _ext(raw):
    ext = raw.get("extensions")
    return ext if isinstance(ext, dict) else {}


def _valid_id(raw):
    raw_id = raw.get("id")
    if isinstance(raw_id, int) and not isinstance(raw_id, bool):
        return raw_id
    if isinstance(raw_id, str) and raw_id:
        return raw_id
    return None


def _book_ids(entries):
    real = {}
    for index, raw in enumerate(entries):
        if not isinstance(raw, dict):
            continue
        raw_id = _valid_id(raw)
        if raw_id is not None:
            real[index] = str(raw_id)
    used = set(real.values())
    ids = []
    for index in range(len(entries)):
        if index in real:
            ids.append(real[index])
        else:
            candidate = str(index)
            ids.append("#" + candidate if candidate in used else candidate)
    return ids


def _view(raw, index, entry_id=None):
    if not isinstance(raw, dict):
        raw = {}
    ext = _ext(raw)
    keys = _str_list(raw.get("keys"))
    comment = raw.get("comment")
    name = raw.get("name")
    if isinstance(comment, str) and comment:
        label = comment
    elif isinstance(name, str) and name:
        label = name
    elif keys:
        label = keys[0]
    else:
        label = ""
    if entry_id is None:
        raw_id = _valid_id(raw)
        entry_id = str(raw_id) if raw_id is not None else str(index)
    ext_position = ext.get("position")
    if isinstance(ext_position, int) and not isinstance(ext_position, bool):
        position = "before" if ext_position == 0 else "depth" if ext_position == 4 else "after"
    else:
        position = "before" if raw.get("position") == "before_char" else "after"
    role_value = ext.get("role")
    if isinstance(role_value, int) and not isinstance(role_value, bool):
        role = "user" if role_value == 1 else "assistant" if role_value == 2 else "system"
    else:
        role = "system"
    case_sensitive = raw.get("case_sensitive")
    if not isinstance(case_sensitive, bool):
        case_sensitive = _bool(ext.get("case_sensitive"), False)
    return {
        "id": entry_id,
        "label": label,
        "keys": keys,
        "secondary_keys": _str_list(raw.get("secondary_keys")),
        "logic": _logic(ext.get("selectiveLogic")),
        "content": raw.get("content") if isinstance(raw.get("content"), str) else "",
        "enabled": _bool(raw.get("enabled"), True),
        "constant": _bool(raw.get("constant"), False),
        "order": _number(raw.get("insertion_order"), 0),
        "position": position,
        "depth": _int(ext.get("depth"), 4),
        "role": role,
        "sticky": _int(ext.get("sticky"), 0),
        "cooldown": _int(ext.get("cooldown"), 0),
        "delay": _int(ext.get("delay"), 0),
        "probability": _probability(ext.get("probability")),
        "use_probability": _bool(ext.get("useProbability"), True),
        "case_sensitive": case_sensitive,
        "whole_words": _bool(ext.get("match_whole_words"), True),
        "regex": raw.get("use_regex") is True,
        "scan_depth": _int(ext.get("scan_depth"), None),
        "exclude_recursion": _bool(ext.get("exclude_recursion"), False),
        "prevent_recursion": _bool(ext.get("prevent_recursion"), False),
    }


def view(raw, index):
    try:
        return _view(raw, index)
    except Exception:
        logging.getLogger(__name__).exception("lore: view failed")
        return _view({}, index)


def book_view(book):
    try:
        if not isinstance(book, dict):
            book = {}
        entries = book.get("entries")
        if not isinstance(entries, list):
            entries = []
        ids = _book_ids(entries)
        token_budget = book.get("token_budget")
        if not (isinstance(token_budget, int) and not isinstance(token_budget, bool) and token_budget > 0):
            token_budget = None
        return {
            "scan_depth": _int(book.get("scan_depth"), DEFAULT_SCAN_DEPTH),
            "recursive": _bool(book.get("recursive_scanning"), True),
            "token_budget": token_budget,
            "entries": [_view(raw, index, ids[index]) for index, raw in enumerate(entries) if isinstance(raw, dict)],
        }
    except Exception:
        logging.getLogger(__name__).exception("lore: book_view failed")
        return {"scan_depth": DEFAULT_SCAN_DEPTH, "recursive": True, "token_budget": None, "entries": []}


def _macro(text, char, user):
    if not isinstance(text, str):
        return ""
    return re.sub(r"\{\{(char|user)\}\}", lambda match: char if match.group(1).lower() == "char" else user, text, flags=re.IGNORECASE)


def _clean_content(text, char, user):
    text = _macro(text, char, user)
    lines = text.splitlines()
    start = 0
    while start < len(lines) and lines[start].startswith("@@"):
        start += 1
    return "\n".join(lines[start:]).strip()


def _scan_text(entry, book_depth, texts):
    depth = entry["scan_depth"] if entry["scan_depth"] is not None else book_depth
    if depth <= 0:
        return ""
    return "\n".join(texts[-depth:])


def _key_match(key, text, entry):
    if not isinstance(key, str) or not key.strip():
        return False
    case_sensitive = entry["case_sensitive"]
    match = re.match(r"^/(.+)/([a-z]*)$", key, re.DOTALL)
    if match:
        flags = 0
        if "i" in match.group(2):
            flags |= re.IGNORECASE
        if "s" in match.group(2):
            flags |= re.DOTALL
        if "m" in match.group(2):
            flags |= re.MULTILINE
        try:
            return re.search(match.group(1), text, flags) is not None
        except re.error:
            return False
    if not case_sensitive:
        key = key.lower()
        text = text.lower()
    if entry["whole_words"] and not any(char.isspace() for char in key):
        try:
            return re.search(r"(?:^|\W)" + re.escape(key) + r"(?:$|\W)", text) is not None
        except re.error:
            return False
    return key in text


def _keys_pass(entry, text, keys, secondary):
    if entry["constant"]:
        return True
    if not any(_key_match(key, text, entry) for key in keys):
        return False
    if not _bool(entry.get("selective"), False):
        return True
    sec = [key for key in secondary if key.strip()]
    if not sec:
        return True
    matches = [_key_match(key, text, entry) for key in sec]
    logic = entry["logic"]
    if logic == 0:
        return any(matches)
    if logic == 1:
        return not all(matches)
    if logic == 2:
        return not any(matches)
    return all(matches)


def _roll(entry, rng):
    if entry["use_probability"] and entry["probability"] < 100:
        return rng() * 100 < entry["probability"]
    return True


def _last_log_index(log, count, entry_id):
    if not isinstance(log, dict):
        return None
    found = None
    for key, values in log.items():
        if not isinstance(key, str):
            continue
        try:
            index = int(key)
        except (TypeError, ValueError):
            continue
        if index >= count or not isinstance(values, list) or entry_id not in values:
            continue
        if found is None or index > found:
            found = index
    return found


def activate(book, texts, count, log, *, char, user, budget_chars, rng=random.random):
    try:
        return _activate(book, texts, count, log, char, user, budget_chars, rng)
    except Exception:
        logging.getLogger(__name__).exception("lore: activate failed")
        return ActiveLore([], [], [], [], [], 0)


def _activate(book, texts, count, log, char, user, budget_chars, rng):
    char = char if isinstance(char, str) else ("" if char is None else str(char))
    user = user if isinstance(user, str) else ("" if user is None else str(user))
    if not callable(rng):
        rng = random.random
    if not isinstance(book, dict):
        book = {}
    book_depth = _int(book.get("scan_depth"), DEFAULT_SCAN_DEPTH)
    recursive = _bool(book.get("recursive_scanning"), True)
    token_budget = book.get("token_budget")
    if not (isinstance(token_budget, int) and not isinstance(token_budget, bool) and token_budget > 0):
        token_budget = None
    count = count if isinstance(count, int) and not isinstance(count, bool) else 0
    if not isinstance(texts, list):
        texts = []
    texts = [text if isinstance(text, str) else "" for text in texts]
    raw_entries = book.get("entries")
    if not isinstance(raw_entries, list):
        raw_entries = []

    entries = []
    ids = _book_ids(raw_entries)
    for list_index, raw in enumerate(raw_entries):
        if not isinstance(raw, dict):
            continue
        entry = _view(raw, list_index, ids[list_index])
        entry["list_index"] = list_index
        entry["selective"] = _bool(raw.get("selective"), False)
        entry["keys"] = [_macro(key, char, user) for key in entry["keys"]]
        entry["secondary_keys"] = [_macro(key, char, user) for key in entry["secondary_keys"]]
        entry["content"] = _clean_content(entry["content"], char, user)
        entry["base_scan"] = _scan_text(entry, book_depth, texts)
        entry["active"] = False
        entry["fired"] = False
        entry["sticky_on"] = False
        entries.append(entry)

    candidates = []
    for entry in entries:
        if not entry["enabled"] or not entry["content"]:
            continue
        if count < entry["delay"]:
            continue
        last = _last_log_index(log, count, entry["id"])
        if last is not None:
            if entry["sticky"] > 0 and count <= last + entry["sticky"]:
                entry["sticky_on"] = True
            if entry["cooldown"] > 0 and last + entry["sticky"] < count <= last + entry["sticky"] + entry["cooldown"]:
                continue
        candidates.append(entry)

    failed = set()
    initial_active = []
    for entry in candidates:
        if entry["sticky_on"]:
            entry["active"] = True
            initial_active.append(entry)
            continue
        if _keys_pass(entry, entry["base_scan"], entry["keys"], entry["secondary_keys"]):
            if _roll(entry, rng):
                entry["active"] = True
                entry["fired"] = True
                initial_active.append(entry)
            else:
                failed.add(entry["list_index"])

    if recursive and initial_active:
        buffer_parts = []
        previous = initial_active
        for _step in range(MAX_RECURSION):
            added = False
            for entry in previous:
                if not entry["prevent_recursion"]:
                    buffer_parts.append(entry["content"])
                    added = True
            if not added:
                break
            buffer = "\n".join(buffer_parts)
            new_active = []
            for entry in candidates:
                if entry["active"] or entry["list_index"] in failed or entry["exclude_recursion"]:
                    continue
                text = entry["base_scan"] + "\n" + buffer
                if _keys_pass(entry, text, entry["keys"], entry["secondary_keys"]):
                    if _roll(entry, rng):
                        entry["active"] = True
                        entry["fired"] = True
                        new_active.append(entry)
                    else:
                        failed.add(entry["list_index"])
            if not new_active:
                break
            previous = new_active

    active = [entry for entry in entries if entry["active"]]
    cap = budget_chars if isinstance(budget_chars, (int, float)) and not isinstance(budget_chars, bool) else float("inf")
    if token_budget is not None:
        token_cap = token_budget * 4
        if token_cap < cap:
            cap = token_cap
    ordered = sorted(active, key=lambda entry: (0 if entry["sticky_on"] else 1, -entry["order"], entry["list_index"]))
    kept = []
    total = 0
    stopped = False
    for entry in ordered:
        size = len(entry["content"])
        if not stopped and total + size <= cap:
            kept.append(entry)
            total += size
        else:
            stopped = True
    left_out = len(active) - len(kept)
    kept_indexes = {entry["list_index"] for entry in kept}

    before_entries = sorted(
        (entry for entry in kept if entry["position"] == "before"),
        key=lambda entry: (entry["order"], entry["list_index"]),
    )
    after_entries = sorted(
        (entry for entry in kept if entry["position"] == "after"),
        key=lambda entry: (entry["order"], entry["list_index"]),
    )
    depth_groups = {}
    for entry in kept:
        if entry["position"] == "depth":
            depth_groups.setdefault((entry["depth"], entry["role"]), []).append(entry)
    role_rank = {"system": 0, "user": 1, "assistant": 2}
    depth = []
    for key in sorted(depth_groups, key=lambda item: (-item[0], role_rank.get(item[1], 3))):
        group = sorted(depth_groups[key], key=lambda entry: (entry["order"], entry["list_index"]))
        depth.append((key[0], key[1], "\n".join(entry["content"] for entry in group)))

    used = [entry["id"] for entry in entries if entry["list_index"] in kept_indexes]
    fired = [entry["id"] for entry in entries if entry["list_index"] in kept_indexes and entry["fired"]]
    return ActiveLore(
        before=[entry["content"] for entry in before_entries],
        after=[entry["content"] for entry in after_entries],
        depth=depth,
        fired=fired,
        used=used,
        left_out=left_out,
    )


def record(log, count, fired):
    try:
        count = count if isinstance(count, int) and not isinstance(count, bool) else 0
        result = {}
        if isinstance(log, dict):
            for key, value in log.items():
                if not isinstance(key, str):
                    continue
                try:
                    index = int(key)
                except (TypeError, ValueError):
                    continue
                if index < count:
                    result[key] = copy.deepcopy(value)
        try:
            fired_list = list(fired)
        except TypeError:
            fired_list = []
        if fired_list:
            result[str(count)] = fired_list
        if len(result) > LOG_KEEP:
            largest = sorted(result.items(), key=lambda item: int(item[0]))[-LOG_KEEP:]
            result = dict(largest)
        return result
    except Exception:
        logging.getLogger(__name__).exception("lore: record failed")
        return {}


def _ensure_ext(raw):
    ext = raw.get("extensions")
    if not isinstance(ext, dict):
        ext = {}
        raw["extensions"] = ext
    return ext


def _edit_position(value):
    if value == "before" or (isinstance(value, int) and not isinstance(value, bool) and value == 0):
        return "before"
    if value == "depth" or (isinstance(value, int) and not isinstance(value, bool) and value == 4):
        return "depth"
    return "after"


def _edit_role(value):
    if value in ("system", "user", "assistant"):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        if value == 1:
            return "user"
        if value == 2:
            return "assistant"
    return "system"


def apply_edit(book, edit):
    if not isinstance(edit, dict) or not isinstance(edit.get("entries"), list):
        raise LoreError("edit must be a dict with an entries list")
    if not all(isinstance(item, dict) for item in edit["entries"]):
        raise LoreError("edit entries must all be dicts")

    if isinstance(book, dict):
        new_book = copy.deepcopy(book)
    else:
        new_book = {"entries": [], "extensions": {}}
    current = book_view(book)
    if "scan_depth" in edit and isinstance(edit["scan_depth"], int) and not isinstance(edit["scan_depth"], bool) and edit["scan_depth"] >= 0 and edit["scan_depth"] != current["scan_depth"]:
        new_book["scan_depth"] = edit["scan_depth"]
    if "recursive" in edit and isinstance(edit["recursive"], bool) and edit["recursive"] != current["recursive"]:
        new_book["recursive_scanning"] = edit["recursive"]

    old_entries = book.get("entries") if isinstance(book, dict) and isinstance(book.get("entries"), list) else []
    old_ids = _book_ids(old_entries)
    existing = {}
    for old_index, old_raw in enumerate(old_entries):
        if not isinstance(old_raw, dict):
            continue
        old_view = _view(old_raw, old_index, old_ids[old_index])
        if old_view["id"] not in existing:
            existing[old_view["id"]] = (old_raw, old_view)

    new_entries = []
    for item in edit["entries"]:
        matched = None
        item_id = item.get("id")
        if isinstance(item_id, str) and item_id:
            matched = existing.get(item_id)
        elif isinstance(item_id, int) and not isinstance(item_id, bool):
            matched = existing.get(str(item_id))
        if matched is not None:
            raw = copy.deepcopy(matched[0])
            compared = matched[1]
        else:
            raw = {"keys": [], "content": "", "enabled": True, "insertion_order": 0, "use_regex": False, "extensions": {}}
            compared = _view(raw, 0)

        if "keys" in item:
            value = _str_list(item["keys"])
            if value != compared["keys"]:
                raw["keys"] = value
        if "secondary_keys" in item:
            value = _str_list(item["secondary_keys"])
            if value != compared["secondary_keys"]:
                raw["secondary_keys"] = value
                raw["selective"] = bool(value)
        if "logic" in item:
            value = _logic(item["logic"])
            if value != compared["logic"]:
                _ensure_ext(raw)["selectiveLogic"] = value
        if "label" in item:
            value = item["label"] if isinstance(item["label"], str) else ""
            if value != compared["label"]:
                raw["comment"] = value
        if "content" in item:
            value = item["content"] if isinstance(item["content"], str) else ""
            if value != compared["content"]:
                raw["content"] = value
        if "enabled" in item:
            value = _bool(item["enabled"], True)
            if value != compared["enabled"]:
                raw["enabled"] = value
        if "constant" in item:
            value = _bool(item["constant"], False)
            if value != compared["constant"]:
                raw["constant"] = value
        if "order" in item:
            value = _number(item["order"], 0)
            if value != compared["order"]:
                raw["insertion_order"] = value
        if "position" in item:
            value = _edit_position(item["position"])
            if value != compared["position"]:
                ext = _ensure_ext(raw)
                raw["position"] = "before_char" if value == "before" else "after_char"
                ext["position"] = 0 if value == "before" else 4 if value == "depth" else 1
        if "depth" in item:
            value = _int(item["depth"], 4)
            if value != compared["depth"]:
                _ensure_ext(raw)["depth"] = value
        if "role" in item:
            value = _edit_role(item["role"])
            if value != compared["role"]:
                _ensure_ext(raw)["role"] = {"system": 0, "user": 1, "assistant": 2}[value]
        for field in ("sticky", "cooldown", "delay"):
            if field in item:
                value = _int(item[field], 0)
                if value != compared[field]:
                    _ensure_ext(raw)[field] = value
        if "probability" in item:
            value = _probability(item["probability"])
            if value != compared["probability"]:
                _ensure_ext(raw)["probability"] = value
        if "use_probability" in item:
            value = _bool(item["use_probability"], True)
            if value != compared["use_probability"]:
                _ensure_ext(raw)["useProbability"] = value
        if "case_sensitive" in item:
            value = _bool(item["case_sensitive"], False)
            if value != compared["case_sensitive"]:
                raw["case_sensitive"] = value
                _ensure_ext(raw)["case_sensitive"] = value
        if "whole_words" in item:
            value = _bool(item["whole_words"], True)
            if value != compared["whole_words"]:
                _ensure_ext(raw)["match_whole_words"] = value
        for field in ("exclude_recursion", "prevent_recursion"):
            if field in item:
                value = _bool(item[field], False)
                if value != compared[field]:
                    _ensure_ext(raw)[field] = value
        new_entries.append(raw)

    max_id = -1
    used_ids = set()
    for source in (old_entries, new_entries):
        for raw in source:
            if not isinstance(raw, dict):
                continue
            raw_id = raw.get("id")
            if isinstance(raw_id, int) and not isinstance(raw_id, bool) and raw_id > max_id:
                max_id = raw_id
            valid = _valid_id(raw)
            if valid is not None:
                used_ids.add(str(valid))
    next_id = max_id + 1
    for raw in new_entries:
        if _valid_id(raw) is None:
            while str(next_id) in used_ids:
                next_id += 1
            raw["id"] = next_id
            used_ids.add(str(next_id))
            next_id += 1
    new_book["entries"] = new_entries
    return new_book

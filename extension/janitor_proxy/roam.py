"""Free roam: areas of connected places a player walks through. Standard library only."""
import hashlib
import json
import logging
import re
from collections.abc import Callable

DIRS = ("north", "east", "south", "west", "up", "down")
OPPOSITE = {"north": "south", "south": "north", "east": "west",
            "west": "east", "up": "down", "down": "up"}
MAX_PLACES_PER_AREA, MAX_PLACES_PER_CHAT, MIN_PLACES = 8, 40, 3
MIN_GOOD_PLACES = 5
MAX_EXITS = 3
DEFAULT_EXIT = "Outside"
PICTURES = ("none", "queued", "ready", "failed")
BANG_CHANCE = 1 / 3
MAX_PEOPLE = 12
BANG_MAX = 160
_BED_WORDS = ("bed", "bedroom", "sleep", "dorm", "quarters")
_QUOTES = "\"'“”‘’"
_SLUG_RE = re.compile(r"[^a-z0-9]+")
log = logging.getLogger(__name__)


def place_key(name: str) -> str:
    return " ".join(name.casefold().split())


def _slug(name: str) -> str:
    return _SLUG_RE.sub("-", name.lower()).strip("-") or "place"


def _make_place(place_id: str, name: str, look: str = "") -> dict:
    return {"id": place_id, "name": name, "look": look, "links": {},
            "out": False, "picture": "none", "seen": False}


def default_house(area_id: str) -> dict:
    specs = [("hall", "Hall"), ("living-room", "Living Room"), ("kitchen", "Kitchen"),
             ("bedroom", "Bedroom"), ("bathroom", "Bathroom"), ("garden", "Garden")]
    places = {f"{area_id}.{sid}": _make_place(f"{area_id}.{sid}", n) for sid, n in specs}
    links = [("hall", "north", "living-room"), ("hall", "east", "kitchen"),
             ("hall", "west", "bathroom"), ("hall", "up", "bedroom"),
             ("living-room", "north", "garden")]
    for src, direction, dst in links:
        a, b = f"{area_id}.{src}", f"{area_id}.{dst}"
        places[a]["links"][direction] = b
        places[b]["links"][OPPOSITE[direction]] = a
    entrance = f"{area_id}.hall"
    places[entrance]["out"] = True
    return {"id": area_id, "name": "House", "places": places, "entrance": entrance,
            "exits": [{"name": DEFAULT_EXIT, "to": None}]}


def _default_exits() -> list:
    return [{"name": DEFAULT_EXIT, "to": None}]


def _read_exits(raw, own_name: str) -> list:
    """Up to MAX_EXITS neighbour names from a layout's `exits`; "Outside" when none is usable."""
    names, seen = [], {place_key(own_name)}
    for item in (raw if isinstance(raw, list) else ()):
        if not isinstance(item, str) or not item.strip() or place_key(item) in seen:
            continue
        seen.add(place_key(item))
        names.append(item.strip())
        if len(names) >= MAX_EXITS:
            break
    return [{"name": n, "to": None} for n in names] or _default_exits()


def _raw_items(raw: dict) -> list:
    places, items = raw.get("places"), []
    if isinstance(places, list):
        for d in places:
            if isinstance(d, dict):
                rid = d.get("id")
                items.append((None if rid is None else str(rid), d))
    elif isinstance(places, dict):
        for key, d in places.items():
            if isinstance(d, dict):
                items.append((str(d["id"]) if d.get("id") is not None else str(key), d))
    return items


def _walk(places: dict, start: str) -> set:
    reached, stack = {start}, [start]
    while stack:
        cur = stack.pop()
        for target in places[cur]["links"].values():
            if target in places and target not in reached:
                reached.add(target)
                stack.append(target)
    return reached


def _apply_known(area: dict, known) -> None:
    for place in area["places"].values():
        entry = known.get(place_key(place["name"])) if isinstance(known, dict) else None
        if not isinstance(entry, dict):
            continue
        nm = entry.get("name")
        if isinstance(nm, str) and nm.strip():
            place["name"] = nm
        if entry.get("picture") in PICTURES:
            place["picture"] = entry["picture"]


def repair_area(area_id: str, raw, known, max_places: int = MAX_PLACES_PER_AREA,
                taken: frozenset | set = frozenset()) -> dict:
    if not isinstance(raw, dict):
        raw = {}
    places, raw_to_new, name_to_new = {}, {}, {}
    seen_keys, kept_ids, kept_raw = set(), [], []
    for rid, d in _raw_items(raw):
        if len(kept_ids) >= max_places:
            break
        name = d.get("name")
        if not isinstance(name, str) or not name.strip():
            continue
        name = name.strip()
        key = place_key(name)
        if key in seen_keys or key in taken or (rid is not None and rid in raw_to_new):
            continue
        base = f"{area_id}.{_slug(name)}"
        new_id, n = base, 2
        while new_id in places:
            new_id = f"{base}-{n}"
            n += 1
        look = d.get("look") if isinstance(d.get("look"), str) else ""
        places[new_id] = _make_place(new_id, name, look)
        seen_keys.add(key)
        kept_ids.append(new_id)
        kept_raw.append((new_id, d))
        name_to_new[key] = new_id
        if rid is not None:
            raw_to_new[rid] = new_id
    for new_id, d in kept_raw:
        place = places[new_id]
        raw_links = d.get("links")
        if not isinstance(raw_links, dict):
            continue
        for direction, target in raw_links.items():
            if direction not in DIRS or not isinstance(target, (str, int)):
                continue
            target = str(target)  # a model may number its places
            tid =raw_to_new.get(target) or name_to_new.get(place_key(target))
            if tid is None or tid == new_id or tid not in places:
                continue
            tp = places[tid]
            if direction in place["links"] or OPPOSITE[direction] in tp["links"]:
                continue
            place["links"][direction] = tid
            tp["links"][OPPOSITE[direction]] = new_id
    raw_entrance = raw.get("entrance")
    entrance = None
    if isinstance(raw_entrance, (str, int)):
        raw_entrance = str(raw_entrance)
        entrance = raw_to_new.get(raw_entrance) or name_to_new.get(place_key(raw_entrance))
    if entrance not in places:
        entrance = kept_ids[0] if kept_ids else None
    if entrance is not None:
        places[entrance]["out"] = True
    while len(places) >= MIN_PLACES:
        reached = _walk(places, entrance)
        orphans = [pid for pid in places if pid not in reached]
        if not orphans:
            break
        orphan = orphans[0]
        linked = False
        for rid, reachable in places.items():
            if rid not in reached:
                continue
            for direction in ("north", "east", "south", "west"):
                if direction not in reachable["links"] and OPPOSITE[direction] not in places[orphan]["links"]:
                    reachable["links"][direction] = orphan
                    places[orphan]["links"][OPPOSITE[direction]] = rid
                    linked = True
                    break
            if linked:
                break
        if not linked:
            del places[orphan]
            for p in places.values():
                p["links"] = {k: v for k, v in p["links"].items() if v != orphan}
    if len(places) < MIN_PLACES:
        log.warning("layout unusable: default house")
        area = default_house(area_id)
        _apply_known(area, known)
        return area
    raw_name = raw.get("name")
    name = raw_name.strip() if isinstance(raw_name, str) and raw_name.strip() else "Area"
    area = {"id": area_id, "name": name, "places": places, "entrance": entrance,
            "exits": _read_exits(raw.get("exits"), name)}
    _apply_known(area, known)
    return area


def _ask_layout(prompt: str, ask: Callable[[str], str]) -> dict:
    try:
        answer = ask(prompt)
    except Exception as e:
        log.warning("write_area failed: %s", type(e).__name__)
        return {}
    start, end = (answer.find("{"), answer.rfind("}")) if isinstance(answer, str) else (-1, -1)
    if start == -1 or end <= start:
        log.warning("write_area failed: %s", "ValueError" if isinstance(answer, str) else "TypeError")
        return {}
    try:
        raw = json.loads(answer[start:end + 1])
    except Exception as e:
        log.warning("write_area failed: %s", type(e).__name__)
        return {}
    return raw if isinstance(raw, dict) else {}


def _shape(area: dict) -> tuple:
    places = area["places"]
    return len(places), max((len(p["links"]) for p in places.values()), default=0)


def _weak(area: dict) -> bool:
    count, widest = _shape(area)
    return count < MIN_GOOD_PLACES or widest <= 2


def write_area(area_id: str, context: str, known: dict, ask: Callable[[str], str],
               max_places: int = MAX_PLACES_PER_AREA, taken: frozenset | set = frozenset()) -> dict:
    names = [e["name"].strip() for e in (known.values() if isinstance(known, dict) else ())
             if isinstance(e, dict) and isinstance(e.get("name"), str) and e["name"].strip()]
    prompt = (
        f"Context: {context}\n"
        f"Known place names (reuse them if they fit): {', '.join(names) if names else 'none'}\n"
        "First decide the setting from the context (a house, a flat, a shop, a street, a cave...) "
        f"and give it as many places as it really has, 3-{max_places} at most"
        + (": a house or flat 6-8 rooms (hall, living room, kitchen, bedroom, bathroom, garden...), "
           "a shop or small spot 4-5.\n" if max_places >= MAX_PLACES_PER_AREA else ".\n") +
        "Make it a map, not a straight line: the entrance leads to a hub (hall, landing, street, "
        "plaza) with 3 or more links, and some places beyond it branch again.\n"
        "Rules: links only in north, east, south, west, up, down; give each link back the opposite way. "
        "Each place has id, name, one-sentence look, and links. Exactly one entrance.\n"
        f"Also give \"exits\": up to {MAX_EXITS} names of neighbouring areas the entrance opens onto "
        "(street, park, shop...), names only.\n"
        'Example JSON: {"name":"Flat","exits":["Street","Garden Path"],"entrance":"a","places":['
        '{"id":"a","name":"Hall","look":"A narrow hall.","links":{"north":"b","east":"c","west":"d"}},'
        '{"id":"b","name":"Living Room","look":"A bright room.","links":{"east":"e"}},'
        '{"id":"c","name":"Kitchen","look":"A tidy kitchen.","links":{"north":"e"}},'
        '{"id":"d","name":"Bathroom","look":"A small bathroom.","links":{}},'
        '{"id":"e","name":"Balcony","look":"A balcony.","links":{}}]}\n'
        "Answer with JSON only")
    raw = _ask_layout(prompt, ask)
    area = repair_area(area_id, raw, known, max_places, taken)
    if raw and max_places >= MIN_GOOD_PLACES and _weak(area):
        retry = (prompt + "\nYour last answer was too small or a straight line. Answer again with a "
                 "layout that fits the setting and branches from a hub.")
        raw2 = _ask_layout(retry, ask)
        if raw2:
            better = repair_area(area_id, raw2, known, max_places, taken)
            if _shape(better) > _shape(area):
                area = better
    return area


def _town_chain(area_id: str, names: list, known) -> dict:
    """A street of exactly these places, in order, each linked east to the next."""
    places, ids = {}, []
    for name in names:
        base = f"{area_id}.{_slug(name)}"
        pid, n = base, 2
        while pid in places:
            pid = f"{base}-{n}"
            n += 1
        places[pid] = _make_place(pid, name)
        if ids:
            places[ids[-1]]["links"]["east"] = pid
            places[pid]["links"]["west"] = ids[-1]
        ids.append(pid)
    entrance = next(iter(places))
    places[entrance]["out"] = True
    area = {"id": area_id, "name": "Town", "places": places, "entrance": entrance, "exits": []}
    _apply_known(area, known)
    return area


def write_town(area_id: str, context: str, names: list, known, ask: Callable[[str], str]) -> dict:
    """The layout of a town whose places are fixed (Heartmorrow's world places, at most 8): the model only links them.
    Anything it invents is dropped, a place it forgot is added, and when that leaves a broken map the places become a street.
    Never the default house, whose rooms are not the world's places. No exits: nothing is invented behind them."""
    wanted = {}
    for n in names:
        if isinstance(n, str) and n.strip() and place_key(n) not in wanted:
            wanted[place_key(n)] = n.strip()
        if len(wanted) >= MAX_PLACES_PER_AREA:
            break
    listed = list(wanted.values())
    if len(listed) < MIN_PLACES:
        return _town_chain(area_id, listed, known)
    guided = f"{context}\nThese are the only places, add none: {', '.join(listed)}"
    area = write_area(area_id, guided, known, ask,
                      len(listed) if len(listed) < MIN_GOOD_PLACES else MAX_PLACES_PER_AREA)
    kept = {pid: p for pid, p in area["places"].items() if place_key(p["name"]) in wanted}
    if not kept:  # the model failed or invented everything
        return _town_chain(area_id, listed, known)
    items = [{"id": pid, "name": wanted[place_key(p["name"])], "look": p.get("look", ""),
              "links": {d: t for d, t in p["links"].items() if t in kept}} for pid, p in kept.items()]
    have = {place_key(i["name"]) for i in items}
    items += [{"id": f"missing-{i}", "name": n, "links": {}} for i, (k, n) in enumerate(wanted.items()) if k not in have]
    entrance = area["entrance"] if area["entrance"] in kept else None
    raw = {"name": area.get("name") or "Town", "entrance": entrance, "places": items}
    fixed = repair_area(area_id, raw, known)
    if len(fixed["places"]) != len(listed) or {place_key(p["name"]) for p in fixed["places"].values()} != set(wanted):
        return _town_chain(area_id, listed, known)
    fixed["exits"] = []
    return fixed


# Move only along a link: rule from covel clickable-map/lib/map.js travel (MIT, https://github.com/ackness/covel).
def travel(area: dict, here: str, direction: str) -> str:
    places = area.get("places", {}) if isinstance(area, dict) else {}
    if here not in places:
        raise ValueError("unknown place")
    links = places[here].get("links", {})
    if direction not in links:
        raise ValueError("no such link")
    return links[direction]


def painter_order(areas: dict, here: str | None, people_at: set[str], first: str | None = None) -> list[str]:
    areas = areas if isinstance(areas, dict) else {}
    all_places = {}
    for area in areas.values():
        if isinstance(area, dict):
            all_places.update(area.get("places", {}))
    result, seen = [], set()
    def add(pid):
        if pid not in seen:
            seen.add(pid)
            result.append(pid)
    if first is not None:
        add(first)  # unpainted places only: the final filter drops it once it is painted
    here_area = None
    if here is not None:
        here_area = next((a for a in areas.values() if isinstance(a, dict) and here in a.get("places", {})), None)
    if here_area is not None:
        places = here_area["places"]
        add(here)
        for d in DIRS:
            t = places[here].get("links", {}).get(d)
            if t in places:
                add(t)
        for pid in places:
            add(pid)
    person_ids = set(people_at) if people_at else set()
    for area in areas.values():
        if isinstance(area, dict):
            for pid in area.get("places", {}):
                if pid in person_ids:
                    add(pid)
    for area in areas.values():
        if isinstance(area, dict):
            for pid in area.get("places", {}):
                add(pid)
    return [pid for pid in result
            if pid in all_places and all_places[pid].get("picture", "none") == "none"]


def _has_word(text: str, words) -> bool:
    return any(re.search(rf"\b{re.escape(w)}\b", text) for w in words)


def _stable_int(text: str) -> int:
    return int(hashlib.sha256(text.encode("utf-8")).hexdigest(), 16)


def part_of_day(time_text: str) -> str:
    text = (time_text or "").casefold()
    if _has_word(text, ("night", "midnight", "tonight")):
        return "night"
    if _has_word(text, ("evening", "dusk", "sunset")):
        return "evening"
    if _has_word(text, ("morning", "dawn")):
        return "morning"
    return "day"


def who_is_where(people: list[str], area: dict, here: str | None, time_text: str,
                 with_you: list[str]) -> dict[str, str]:
    places = (area.get("places") or {}) if isinstance(area, dict) else {}
    if not places:
        return {}
    names, seen = [], set()
    for raw in list(with_you or []) + list(people or []):
        if not isinstance(raw, str):
            continue
        name = raw.strip()
        if not name or name.casefold() in seen:
            continue
        seen.add(name.casefold())
        names.append(name)
        if len(names) >= MAX_PEOPLE:
            break
    with_keys = {n.strip().casefold() for n in (with_you or []) if isinstance(n, str) and n.strip()}
    near = here if here in places else area.get("entrance")
    place_ids = list(places)
    night = part_of_day(time_text) == "night"
    if night:
        homes = [pid for pid, p in places.items()
                 if _has_word((p.get("name") or "").casefold(), _BED_WORDS)] or place_ids
    time_key = " ".join((time_text or "").casefold().split())
    result = {}
    for name in names:
        if name.casefold() in with_keys:
            result[name] = near
        elif night:
            result[name] = homes[_stable_int(name.casefold()) % len(homes)]
        else:
            result[name] = place_ids[_stable_int(name.casefold() + "|" + time_key) % len(place_ids)]
    return result


def pick_bang(people_here: list[str], rng) -> str | None:
    if not people_here or rng.random() >= BANG_CHANCE:
        return None
    return rng.choice(people_here)


def bang_line(person: str, place: str, ask: Callable[[str], str]) -> str:
    prompt = (
        f"Person: {person}\n"
        f"Place: {place}\n"
        "Rules: one short line the person says, in character, when the player walks into the place.\n"
        'Example JSON: {"line":"Oh, hello."}\n'
        "Answer with JSON only"
    )
    try:
        answer = ask(prompt)
        start, end = (answer.find("{"), answer.rfind("}")) if isinstance(answer, str) else (-1, -1)
        if start == -1 or end <= start:
            log.warning("bang_line: no JSON")
            return ""
        data = json.loads(answer[start:end + 1])
        line = data.get("line") if isinstance(data, dict) else None
    except Exception as e:
        log.warning("bang_line failed: %s", type(e).__name__)
        return ""
    if not isinstance(line, str):
        return ""
    first = next((s for s in line.splitlines() if s.strip()), "")
    cleaned = first.strip().strip(_QUOTES).strip()
    if len(cleaned) > BANG_MAX:
        cut = cleaned[:BANG_MAX]
        space = cut.rfind(" ")
        cleaned = cut[:space] if space != -1 else cut
    return cleaned


def explore_ready(area: dict, here: str) -> bool:
    places = area.get("places", {}) if isinstance(area, dict) else {}
    if here not in places or places[here].get("picture") != "ready":
        return False
    return sum(1 for pid, p in places.items() if pid != here and p.get("picture") == "ready") >= 3


def add_area(state_roam: dict, area: dict) -> bool:
    areas = state_roam.get("areas")
    if not isinstance(areas, dict):
        areas = {}
        state_roam["areas"] = areas
    aid = area["id"]
    total = len(area.get("places", {})) + sum(
        len(other.get("places", {})) for oid, other in areas.items()
        if oid != aid and isinstance(other, dict))
    if total > MAX_PLACES_PER_CHAT:
        return False
    areas[aid] = area
    return True


def ensure_exits(area: dict) -> None:
    """An area saved before exits existed gets the default one."""
    if isinstance(area, dict) and not isinstance(area.get("exits"), list):
        area["exits"] = _default_exits()


def _all_areas(state_roam: dict) -> dict:
    areas = state_roam.get("areas") if isinstance(state_roam, dict) else None
    return areas if isinstance(areas, dict) else {}


def places_left(state_roam: dict) -> int:
    used = sum(len(a.get("places") or {}) for a in _all_areas(state_roam).values() if isinstance(a, dict))
    return max(0, MAX_PLACES_PER_CHAT - used)


def next_area_id(state_roam: dict) -> str:
    numbers = [int(m.group(1)) for aid in _all_areas(state_roam)
               if isinstance(aid, str) and (m := re.fullmatch(r"a(\d+)", aid))]
    return f"a{max(numbers, default=0) + 1}"


def add_exit_area(state_roam: dict, origin_id: str, exit_index: int, area: dict) -> bool:
    """Add a new area behind an exit of origin, linked both ways. False (nothing changed) over the cap."""
    origin = _all_areas(state_roam).get(origin_id)
    exits = origin.get("exits") if isinstance(origin, dict) else None
    if not isinstance(exits, list) or not isinstance(exit_index, int) or not 0 <= exit_index < len(exits):
        return False
    if not add_area(state_roam, area):
        return False
    exits[exit_index]["to"] = area["id"]
    exits[exit_index]["name"] = area.get("name") or exits[exit_index].get("name") or "Area"
    back = [{"name": origin.get("name") or "Area", "to": origin_id}]
    back_key = place_key(back[0]["name"])
    rest = [e for e in (area.get("exits") if isinstance(area.get("exits"), list) else [])
            if isinstance(e, dict) and place_key(str(e.get("name", ""))) != back_key]
    area["exits"] = (back + rest)[:MAX_EXITS]
    return True


def exit_state(state_roam: dict, area: dict, exit: dict, writing: bool, failed: bool) -> str:
    if writing:
        return "writing"
    target = _all_areas(state_roam).get(exit.get("to")) if exit.get("to") else None
    if not isinstance(target, dict) and places_left(state_roam) < MIN_PLACES:
        return "full"
    if failed:
        return "failed"
    if not isinstance(target, dict):
        return "new"
    entrance = (target.get("places") or {}).get(target.get("entrance")) or {}
    return "ready" if entrance.get("picture") == "ready" else "painting"

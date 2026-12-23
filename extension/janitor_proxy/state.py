"""The hidden labelled block [[state: ...]] the chat model ends its reply with (scene, picture facts, face, state), its
older one-line form, and the per-chat memory of its state items."""
import copy
import json
import logging
import os
import re
from pathlib import Path

import story
from cards import same_person
from face import FACES

log = logging.getLogger("state")

STATE_MAX = 3000  # longest closed block read; a longer one is read line by line, so story text in it is not lost
VALUE_MAX = 200
STATE_LINE_MAX = 400
FACT_MAX = {"position": 400, "wearing": 200, "setting": 200, "light": 150, "view": 200}  # picture facts, per item
NAMES_MAX = 6
PER_REPLY = ("picture", "face", "scene")  # what only the reply that gave it may use; never saved
ITEM_RE = re.compile(r"\s*(outfit|pose|place|time|shot|scene|picture|visible|position|wearing|setting|light|view|face|present)\b"
                     r"\s*([^=:]*?)\s*[=:]\s*(.*?)\s*$", re.IGNORECASE | re.DOTALL)
_PICTURE_ITEM = re.compile(r"\s*(?:picture|visible|position|wearing|setting|light|view)\b", re.IGNORECASE)
_BULLET = re.compile(r"^[\s>*•-]+|\*\*")
_PERSON = re.compile(r"\s*([^=:]{1,60}?)\s*[=:]\s*(.*?)\s*$", re.DOTALL)  # "; NAME=..." after a person's item
# Where a block starts: its "[[state:" (a single bracket is taken too), or, when the model left the brackets out, a
# line that starts it (scene=new|same or picture=...), with a lone "state:" line before it.
OPENER = re.compile(
    r"\[{1,2}\s*state\s*:"
    r"|^[ \t]*(?:state:[ \t]*\r?\n\s*)?(?=(?:scene[ \t]*[=:][ \t]*(?:new|same)|picture[ \t]*[=:][ \t]*(?:scene|talk|full(?: scene)?))[ \t]*\r?$)",
    re.IGNORECASE | re.MULTILINE)
_HEAD_END = re.compile(r"(?:^|\n)([ \t]*(?:```[\w-]*|state:)[ \t]*\r?\n\s*)\Z", re.IGNORECASE)  # may belong to a block
_FENCE_END = re.compile(r"(?:^|\n)([ \t]*```[\w-]*[ \t]*\r?\n\s*)\Z")
_FENCE_SHUT = re.compile(r"\s*```[ \t]*(?:\r?\n|\Z)")
_NOISE = re.compile(r"[\[\]` \t\r]*")

_HOW = (
    "[How to answer]\n"
    "Write your reply as usual. Then, at the very end of your reply, after the story text, add the block below, one item "
    "per line, exactly in this form. It is removed before anyone reads the reply, so never mention it. It describes the "
    "FINAL moment of your reply in plain visible facts, what a still picture would show: no thoughts, speech or earlier "
    "events. Call the player \"the viewer\". Replace each <...> with your own words.\n"
    "[[state:\n"
    "scene=<new if the place or time of day changed since your last reply, else same>\n"
    "picture=<talk if they only talk or do something everyday, else scene>\n"
    "visible=<names of the people seen in the picture, comma separated, or none; not the viewer when seen from their eyes>\n"
    "position=<pose and place of each of them: who is on or beside what>\n"
    "wearing <name>=<what that person wears and how it sits now, one line per person seen>\n"
    "setting=<the place as it is seen>\n"
    "light=<what lights it>\n"
    "view=<how it is seen: from the viewer's own eyes unless the viewer asked for another view>\n"
    "{face}"
    "outfit <name>=<what that person wears now, one line per person>\n"
    "place=<short name of the room or area>\n"
    "time=<time of day>\n"
    "present=<names of everyone in the scene>\n"
    "]]\n"
    "The outfit, place, time and present lines are the scene after your reply: keep what did not change.")
_FACE_LINE = "face=<facial expression of the main person seen, one of: " + ", ".join(FACES) + ">\n"
INSTRUCTION = _HOW.replace("{face}", _FACE_LINE)
POSE_INSTRUCTION = (
    "Also put one line pose <name>=<standing, sitting, lying, kneeling or leaning> per person in the block, after the "
    "outfit lines; keep it unchanged unless this reply changes it.")
SHOT_WORDS = 25  # the older tag's shot= item
_VIEW_ASKED = re.compile(r"\b(?:pov|over[- ](?:the|her|his|my|their)[- ]shoulder|from behind|third[- ]person|from above|from below|side view|"
                         r"bird'?s?[- ]eye|camera|wide shot|full body shot|close[- ]?up)\b", re.IGNORECASE)
_OWN_EYES = re.compile(r"\b(?:own eyes|first[- ]person|pov|(?:viewer|user|player)(?:'s|s')? (?:own )?(?:eyes|point of view)|your (?:own )?eyes)\b",
                       re.IGNORECASE)
_VIEW_REQUEST = re.compile(r"\b(?:show|draw|picture|image|view|shot|angle|perspective|third[- ]person|bird'?s?[- ]eye)\b", re.IGNORECASE)
FIRST_PERSON = ("First-person view from the player's own eyes; the player's face is never shown, "
                "hands or arms only when they would be visible.")
MISSING = "Your last reply left out the [[state: ...]] block. This reply must end with it."
POSES = ("standing", "sitting", "lying", "kneeling", "leaning")
_POSE_WORDS = {pose: re.compile(rx, re.IGNORECASE) for pose, rx in {
    "standing": r"\b(?:stand\w*|stood|upright)\b",
    "sitting": r"\b(?:sit\w*|sat|seat\w*|couch|sofa|chair|perch\w*)\b",
    "lying": r"\b(?:lying|lies|lie|lay\w*|laid|reclin\w*|sprawl\w*|prone|supine)\b",
    "kneeling": r"\b(?:kneel\w*|knelt)\b",
    "leaning": r"\b(?:lean\w*)\b"}.items()}


def pose_word(value: str) -> str | None:
    """The pose in POSES a value names: its earliest pose word ('sits on the couch' = sitting), or None."""
    hits = [(m.start(), pose) for pose, rx in _POSE_WORDS.items() if (m := rx.search(value))]
    return min(hits)[1] if hits else None


def _names(value: str) -> list[str]:
    parts = [p.strip(" .")[:60] for p in re.split(r",|;|\band\b|&", value)]
    return [p for p in parts if p and p.casefold() not in ("none", "nobody", "no one")][:NAMES_MAX]


def _people(name: str) -> list[str]:
    """The people a wearing, outfit or pose item names: "Heather, Madeline" is both of them."""
    return _names(name) if re.search(r",|&|\band\b", name) else [name]


VIEWER = frozenset({"viewer", "the viewer", "you", "player", "the player", "user", "the user"})


def stage_cast(cur: dict, main: str = "", limit: int = 3, player: str = "") -> list[tuple[str, str | None]]:
    """(name, outfit) of the people on stage: those present (without a present line, those with clothes), the main
    person first and under their own name, never the player."""
    outfits, present = cur.get("outfits") or {}, cur.get("present")
    out: dict = {}
    player = " ".join(player.casefold().split())
    mine = {player, *player.split()[:1]} - {""}
    for name in _names(present) if present else list(outfits):
        said = name.casefold()
        if said in VIEWER or said in mine or said.split()[0] == player:
            continue
        known = next((k for k in outfits if k.casefold() == name.casefold()), None) \
            or next((k for k in outfits if same_person(k, name)), None)
        shown = main if main and same_person(main, name) else known or name
        out.setdefault(shown, outfits.get(known))
    return sorted(out.items(), key=lambda row: row[0] != main)[:limit]


def known_names(cur: dict) -> list[str]:
    """The people the remembered state names."""
    return [*cur.get("outfits", {}), *cur.get("poses", {}), *_names(cur.get("present", ""))]


def _parse_body(body: str, cut: bool = False, known=()) -> dict | None:
    """The items of a block body. cut: the reply ended inside the block, so a last picture line without its newline
    may be half written and is not read. known: names from the remembered state; with the block's own names they tell
    a next person ("; NAME=...") from a semicolon inside a value."""
    lines = body.split("\n")
    if cut and lines[-1].strip() and _PICTURE_ITEM.match(_BULLET.sub("", lines[-1])):
        lines = lines[:-1]
    out: dict = {}
    pic: dict = {}
    text_at: tuple[dict, list] | None = None  # the free text items a wrapped line or a semicolon goes on
    last = None  # the kind of person item a further "NAME=..." goes on with
    items = [_BULLET.sub("", part).strip() for line in lines for part in line.split(";")]
    names = {n.casefold() for n in known}
    for m in filter(None, map(ITEM_RE.match, items)):
        if m.group(1).lower() in ("wearing", "outfit", "pose"):
            names.update(n.casefold() for n in _people(m.group(2).strip()))
        elif m.group(1).lower() in ("visible", "present"):
            names.update(n.casefold() for n in _names(m.group(3)))
    names.discard("")
    for item in items:
        if m := ITEM_RE.match(item):
            kind, name, value = m.group(1).lower(), m.group(2).strip()[:60], m.group(3)
        elif last and (more := _PERSON.match(item)) and more.group(1).casefold() in names:
            kind, name, value = last, more.group(1), more.group(2)
        else:
            if text_at and item and item[0] not in "[]`<":
                where, keys = text_at
                for key in keys:
                    joined = f"{where[key]}; {item}"
                    where[key] = (" ".join(joined.split()[:SHOT_WORDS]) if key == "shot"
                                  else joined[:FACT_MAX.get(key, VALUE_MAX)])
            continue
        last = kind if kind in ("wearing", "outfit", "pose") else None
        text_at = None
        if value.count("]") > value.count("["):
            value = value.rstrip(" ]`")
        if not value or value.startswith("<") or name.startswith("<") or name == "NAME":  # the empty template
            continue
        if kind in ("outfit", "pose"):
            value = value[:VALUE_MAX] if kind == "outfit" else pose_word(value[:VALUE_MAX])
            people = [p for p in _people(name) if p]
            if people and value:
                out.setdefault(kind + "s", {}).update(dict.fromkeys(people, value))
                if kind == "outfit":
                    text_at = (out["outfits"], people)
        elif kind == "shot":
            out[kind] = " ".join(value.split()[:SHOT_WORDS])
            text_at = (out, [kind])
        elif kind in ("place", "time", "present"):
            out[kind] = value[:VALUE_MAX]
        elif kind == "scene":
            if (word := value.split()[0].strip(".,").lower()) in ("new", "same"):
                out[kind] = word
        elif kind == "face":
            out[kind] = value.split()[0].strip(".,").lower()[:30]
        elif kind == "picture":
            low = value.lower()
            if "talk" in low:
                pic["kind"] = "talk"
            elif "scene" in low or "full" in low:
                pic["kind"] = "scene"
        elif kind == "visible":
            pic[kind] = _names(value)
        elif kind == "wearing":
            people = _people(name) or [""]
            pic.setdefault(kind, {}).update(dict.fromkeys(people, value[:FACT_MAX[kind]]))
            text_at = (pic[kind], people)
        else:  # position, setting, light, view
            pic[kind] = value[:FACT_MAX[kind]]
            text_at = (pic, [kind])
    if pic:
        out["picture"] = pic
    return out or None


def merge(old: dict, new: dict | None) -> dict:
    """old with the items new gives replaced; everything else stays."""
    out = {**old}
    for key, value in (new or {}).items():
        out[key] = {**out.get(key, {}), **value} if key in ("outfits", "poses") else value
    if new and new.get("place") and old.get("place") and not same_place(old["place"], new["place"]):
        out.pop("poses", None)  # a new place: the poses the tag does not give again are dropped
        if new.get("poses"):
            out["poses"] = dict(new["poses"])
    return out


def good_picture(got: dict | None) -> dict | None:
    """The picture part of a reply when it is enough to draw from alone: its kind, and where everyone is (or that
    nobody is seen). Anything less and the turn's picture comes from the story text, as before."""
    pic = (got or {}).get("picture")
    return pic if pic and pic.get("kind") and (pic.get("position") or pic.get("visible") == []) else None


def parse_states(text: str, known=()) -> tuple[str, dict | None]:
    """(text without any hidden block, the blocks' items merged in order or None), for a whole reply."""
    stripper = StateStripper(known)
    return stripper.feed(text) + stripper.flush(), stripper.state


def _split_unclosed(body: str) -> tuple[str, str]:
    """(label lines, story) of a block that was never closed: the story starts at the first line that is neither a
    label nor the rest of a wrapped value."""
    lines = body.split("\n")
    labelled = blank = False
    for i, line in enumerate(lines):
        text = line.strip()
        if not text:
            blank = True
        elif ITEM_RE.match(_BULLET.sub("", text)) or _NOISE.fullmatch(text):
            labelled, blank = True, False
        elif i and not (labelled and not blank and (line[0] in " \t" or text[0].islower())):
            return "\n".join(lines[:i]), "\n".join(lines[i:])
    return body, ""


def _hold_from(text: str) -> int:
    """Where the end of text may be the start of a block (split across pieces); len(text) when it cannot be."""
    at = len(text)
    for start in (text.rfind("[["), text.rfind("[")):
        flat = re.sub(r"\s+", "", text[start:]).lower() if start >= 0 and len(text) - start <= 40 else "-"
        if "[[state:".startswith(flat) or "[state:".startswith(flat):
            at = start
            break
    line = text.rfind("\n") + 1
    tail = text[line:].lower().lstrip(" \t")
    if tail and (any(w.startswith(tail) for w in ("scene", "picture", "state:")) or tail[0] == "`"
                 or re.fullmatch(r"(?:scene|picture|state)[ \t]*(?:[=:][ \t]*[a-z ]{0,12})?\r?", tail)):
        at = min(at, line)
    if m := _HEAD_END.search(text[:at]):
        at = m.start(1)
    return at


class StateStripper:
    """Removes hidden blocks from a stream of text pieces. Holds text only while a block may still be arriving."""

    def __init__(self, known=()) -> None:
        self.state: dict | None = None
        self._known = known
        self._held = ""
        self._mid_line = False  # the text already let through ends inside a line

    def _add(self, got: dict | None) -> None:
        if got:
            self.state = merge(self.state or {}, got)

    def _scan(self, text: str, final: bool) -> str:
        """text without its blocks; what may still grow into one is kept in _held (not when final)."""
        self._held, out = "", ""
        while True:
            pre = "\0" if (self._mid_line if not out else not out.endswith("\n")) else ""  # no bare start mid-line
            if not (m := OPENER.search(pre + text)):
                break
            start, body_at = m.start() - len(pre), m.end() - len(pre)
            fence = _FENCE_END.search(text[:start])
            fence_at = fence.start(1) if fence else start
            close, other = text.find("]]", body_at), text.find("[[", body_at)
            short = close < 0 or close - body_at <= STATE_MAX
            if m.group().startswith("[") and close >= 0 and short and not 0 <= other < close:  # closed: all hidden
                end, keep = close + 2, start
                if fence:
                    if shut := _FENCE_SHUT.match(text, end):
                        end, keep = shut.end(), fence_at
                    elif not final and re.fullmatch(r"\s*`{0,3}[ \t]*", text[end:]):
                        self._held, text = text[fence_at:], text[:fence_at]  # the closing fence may still come
                        return out + text
                if end == close + 2 and text.startswith("\n", end):
                    end += 1
                self._add(_parse_body(text[body_at:close], known=self._known))
                out, text = out + text[:keep], text[end:]
                continue
            if not final and other < 0 and short:  # not closed yet
                self._held = text[fence_at:]
                return out + text[:fence_at]
            stop = other if other >= 0 else len(text)
            labels, rest = _split_unclosed(text[body_at:stop])
            self._add(_parse_body(labels, cut=stop == len(text) and not rest, known=self._known))
            out, text = out + text[:fence_at if "```" in labels else start], rest + text[stop:]
        if final:
            at = text.rfind("[[")
            if at >= 0 and "[[state:".startswith(re.sub(r"\s+", "", text[at:]).lower()):
                text = text[:at]  # a block cut off at its first letters
            text = re.sub(r"(?m)^[ \t]*(?:scene|picture)[ \t]*=.*\Z", "", pre + text)[len(pre):]  # or its first line
        else:
            at = max(_hold_from(pre + text) - len(pre), 0)
            self._held, text = text[at:], text[:at]
        return out + text

    def feed(self, piece: str) -> str:
        out = self._scan(self._held + piece, False)
        if out:
            self._mid_line = not out.endswith("\n")
        return out

    def flush(self) -> str:
        return self._scan(self._held, True)


def describe(cur: dict, poses: bool = False) -> str:
    """The state in the block's own format; poses: with the pose items."""
    items = [f"outfit {n}={o}" for n, o in cur.get("outfits", {}).items()]
    if poses:
        items += [f"pose {n}={p}" for n, p in cur.get("poses", {}).items()]
    items += [f"{k}={cur[k]}" for k in ("place", "time", "present") if cur.get(k)]
    return "; ".join(items)


def instruction(cur: dict, poses: bool = False, missing: bool = False, faces: bool = True) -> str:
    """What goes out under the player's message: the scene now, then how to answer. poses: the block asks for poses
    too, missing: the last reply left it out, faces: it asks for the expression."""
    now = describe(cur, poses)
    return ((f"[Scene now]\nCurrent scene state: {now}.\n\n" if now else "") + _HOW.replace("{face}", _FACE_LINE if faces else "")
            + (" " + POSE_INSTRUCTION if poses else "") + (" " + MISSING if missing else ""))


def _named(items: dict, name: str):
    """The value of the person called name (full name or one of its words) in a name -> value dict, or None."""
    words = {name.casefold(), *name.casefold().split()}
    return next((v for n, v in items.items() if n.casefold() in words), None)


def current_outfit(cur: dict | None, name: str) -> str | None:
    """The outfit the state gives for the character called name (full name or one of its words)."""
    return _named((cur or {}).get("outfits", {}), name)


def current_pose(cur: dict | None, name: str) -> str | None:
    return _named((cur or {}).get("poses", {}), name)


def is_posed(cur: dict | None, name: str) -> bool:
    """True when the character called name is in a pose other than standing."""
    return bool(name) and current_pose(cur, name) not in (None, "standing")


def without_poses(cur: dict | None) -> dict | None:
    return {k: v for k, v in cur.items() if k != "poses"} if cur else cur


def others_here(cur: dict | None, name: str) -> str:
    """The people in the state besides the character called name, as one sorted key."""
    words = {name.casefold(), *name.casefold().split()}
    return ",".join(sorted(place_key(n) for n in (cur or {}).get("outfits", {}) if n.casefold() not in words))


def idea_line(cur: dict | None) -> str:
    """'Currently: Odette wears ...; place ...; time ...' for the writer, or ''."""
    if not cur:
        return ""
    items = [f"{n} wears {o}" for n, o in cur.get("outfits", {}).items()]
    items += [f"{k} {cur[k]}" for k in ("place", "time") if cur.get(k)]
    return ("Currently: " + "; ".join(items))[:STATE_LINE_MAX] if items else ""


def asked_view(last_user: str, view: str = "") -> str:
    """The view the player's message asks for, or ''. With the reply's own view the message must ask for a picture:
    "I hug her from behind" is the story, "show it from behind" is a request. POV is the default, so never another view."""
    m = _VIEW_ASKED.search(last_user or "")
    if not m or _OWN_EYES.search(m.group(0)):
        return ""
    if view and (not _VIEW_REQUEST.search(last_user) or m.group(0).lower().startswith("close")):
        return ""  # the chat model read the message too: its view stands
    return m.group(0)


def picture_view(view: str, last_user: str = "") -> str:
    """The 'View:' line from the picture part's own view; a view the player's message asks for replaces it."""
    if asked := asked_view(last_user, view):
        return f"View: {asked}. Use the view the player's message asks for: {asked}."
    view = (view or "").rstrip(" .")
    if not view:
        return f"View: {FIRST_PERSON}"
    return f"View: {view}." + (f" {FIRST_PERSON}" if _OWN_EYES.search(view) else "")


def view_line(cur: dict | None, who: str, last_user: str = "") -> str:
    """The 'View:' line for a whole picture: the reply's shot (or one built from pose and place, close), first person from
    the player's eyes unless the player's own message asks for another view."""
    cur = cur or {}
    pose, place = current_pose(cur, who), cur.get("place")
    shot = cur.get("shot") or (f"{who} is {pose} in the {place}, close to the viewer" if pose and pose != "standing" and place
                               else f"{who} close to the viewer" + (f" in the {place}" if place else "")) + ", filling the frame"
    if asked := _VIEW_ASKED.search(last_user or ""):
        return f"View: {shot}. Use the view the player's message asks for: {asked.group(0)}."
    return f"View: {shot}. {FIRST_PERSON}"


def place_key(place: str) -> str:
    """The room's name in the state file: 'Tavern' and '  tavern ' are the same place."""
    return " ".join(place.casefold().split())


def sprite_key(who: str, outfit: str | None) -> str:
    """One sprite per character and outfit; outfit None or '' is the card's default."""
    return place_key(who) + "|" + place_key(outfit or "")


SAME_MIN = 0.75  # word-set overlap at which two reworded keys are the same place or outfit
_TIME_RE = re.compile(r"\b(?:(?:at|in the|during the)\s+)?(?:night|evening|morning|afternoon|day|dawn|dusk|noon|midnight)\b"
                      r"|\btonight\b")


def _words(text: str) -> frozenset:
    return frozenset(re.findall(r"\w+", text.casefold()))


def _place_words(place: str) -> frozenset:
    """The words of a place without its time-of-day phrases ('quiet lounge at night' = 'quiet lounge')."""
    return _words(_TIME_RE.sub(" ", place.casefold())) or _words(place)


def _find(entries: dict, exact: str, words, of) -> str | None:
    """The stored key for exact, else the one whose words (of(stored key)) overlap words most (Jaccard >= SAME_MIN)."""
    if exact in entries:
        return exact
    best, best_score = None, SAME_MIN
    for stored in entries:
        other = of(stored)
        score = len(words & other) / len(words | other) if words | other else 0.0
        if score >= best_score and (best is None or score > best_score):
            best, best_score = stored, score
    return best


def same_place(a: str, b: str) -> bool:
    """True when a and b name one place: the same key, or reworded with most words shared."""
    if place_key(a) == place_key(b):
        return True
    words_a, words_b = _place_words(a), _place_words(b)
    return bool(words_a | words_b) and len(words_a & words_b) / len(words_a | words_b) >= SAME_MIN


VIEW_KEY = "_view"  # beside the chat entries (those are 32 hex characters)


class ChatStates:
    """Latest state per chat key, kept in a JSON file (path '' = memory only). Also keeps each chat's rooms:
    rooms[place_key] = {file: output-relative picture name, text: the writer's room prompt}."""

    def __init__(self, path) -> None:
        self.path = Path(path) if path else None
        self.data: dict = {}
        self.room_failed: dict[tuple[str, str], float] = {}  # (chat key, place key) -> clock time; never saved
        self.sprite_failed: dict[tuple[str, str], float] = {}  # (chat key, sprite key) -> clock time; never saved
        self.posed_failed: dict[tuple[str, str], float] = {}  # (chat key, posed key) -> clock time; never saved
        self.look_epoch: dict[str, int] = {}  # chat key -> how often "New look" was pressed; never saved
        if self.path and self.path.is_file():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(data, dict):
                    raise ValueError("not an object")
                self.data = data
            except (OSError, ValueError) as exc:
                log.warning("chat state file unreadable, starting empty: %s", type(exc).__name__)

    def get(self, key: str) -> dict:
        return self.data.get(key, {})

    def update(self, key: str, new: dict | None) -> None:
        new = {k: v for k, v in (new or {}).items() if k not in PER_REPLY}
        if not new:
            return
        if not new.get("present"):  # no present line: the people of this block are the ones in the scene
            if named := list(dict.fromkeys([*new.get("outfits", {}), *new.get("poses", {})])):
                new["present"] = ", ".join(named)
        self.data[key] = merge(self.get(key), new)
        self.save()

    def _room_key(self, key: str, place: str) -> str:
        """The stored name of the room for place: an exact or reworded match, else place's own key."""
        rooms = self.get(key).get("rooms", {})
        return _find(rooms, place_key(place), _place_words(place), _place_words) or place_key(place)

    def room(self, key: str, place: str) -> dict | None:
        return self.get(key).get("rooms", {}).get(self._room_key(key, place))

    def set_room(self, key: str, place: str, file: str, text: str) -> None:
        name = self._room_key(key, place)
        self.data.setdefault(key, {}).setdefault("rooms", {})[name] = {"file": file, "text": text}
        self.save()

    def _sprite_key(self, key: str, who: str, outfit: str | None) -> str:
        """The stored sprite key: same character exactly, outfit exact or reworded; else the new key."""
        new = sprite_key(who, outfit)
        head = place_key(who) + "|"
        sprites = {k: v for k, v in self.get(key).get("sprites", {}).items() if k.startswith(head)}
        return _find(sprites, new, _words(outfit or ""), lambda k: _words(k[len(head):])) or new

    def look(self, key: str) -> dict | None:
        """The chat's art style, as the node reported it for the first picture with a person."""
        found = self.get(key).get("look")
        return found if isinstance(found, dict) else None

    def set_look(self, key: str, look: dict | None) -> None:
        self.data.setdefault(key, {})["look"] = look
        self.save()

    def clear_look(self, key: str) -> None:
        self.look_epoch[key] = self.look_epoch.get(key, 0) + 1  # pictures already on their way must not set a look
        if self.data.get(key, {}).pop("look", None) is not None:
            self.save()

    def sprite(self, key: str, who: str, outfit: str | None) -> dict | None:
        """{recipe, file, faces: {expression: file}} of the cached sprite, or None."""
        return self.get(key).get("sprites", {}).get(self._sprite_key(key, who, outfit))

    def set_sprite(self, key: str, who: str, outfit: str | None, recipe: str, file: str) -> None:
        sprites = self.data.setdefault(key, {}).setdefault("sprites", {})
        sprites[self._sprite_key(key, who, outfit)] = {"recipe": recipe, "file": file, "faces": {}}
        self.save()

    def set_face(self, key: str, who: str, outfit: str | None, expression: str, file: str) -> None:
        if spr := self.sprite(key, who, outfit):
            spr["faces"][expression] = file
            self.save()

    def posed_key(self, key: str, place: str, who: str, outfit: str | None, pose: str, others: str) -> str:
        """The stored key of a posed picture: room, person, pose and people present as sprites and rooms are matched
        (reworded room or outfit = the same), else the new key."""
        head = "|".join([self._room_key(key, place), place_key(who), pose, others]) + "|"
        mine = {k: v for k, v in self.get(key).get("posed", {}).items() if k.startswith(head)}
        return _find(mine, head + place_key(outfit or ""), _words(outfit or ""), lambda k: _words(k[len(head):])) \
            or head + place_key(outfit or "")

    def posed(self, key: str, look: tuple) -> dict | None:
        """{recipe, file, faces: {expression: file}} of the kept picture for look (place, who, outfit, pose, others)."""
        return self.get(key).get("posed", {}).get(self.posed_key(key, *look))

    def set_posed(self, key: str, look: tuple, recipe: str, file: str, face: str | None) -> None:
        faces = {face: file} if face and face != "neutral" else {}
        self.data.setdefault(key, {}).setdefault("posed", {})[self.posed_key(key, *look)] = {
            "recipe": recipe, "file": file, "faces": faces}
        self.save()

    def set_posed_face(self, key: str, look: tuple, expression: str, file: str) -> None:
        if pic := self.posed(key, look):
            pic["faces"][expression] = file
            self.save()

    def story(self, key: str) -> dict:
        """The chat's story map data (see story.py), created empty when missing. A stored value of the wrong shape is
        replaced by an empty one (logged); an older file's list of request ids is dropped and the scenes kept."""
        entry = self.data.setdefault(key, {})
        data = entry.get("story")
        if isinstance(data, dict) and isinstance(data.get("done"), list):
            data["done"] = {}
        if not (isinstance(data, dict) and isinstance(data.get("scenes"), list) and isinstance(data.get("chapters"), list)
                and isinstance(data.get("done"), dict)):
            if "story" in entry:
                log.warning("story data of a chat is unusable (%s), starting it empty", type(data).__name__)
            data = entry["story"] = story.empty()
        return data

    def set_scene_state(self, key: str, snap: dict) -> None:
        """Put the chat's outfits, poses, place and time back to exactly snap's (an item snap lacks is removed). Not saved."""
        entry = self.data.setdefault(key, {})
        for item in ("outfits", "poses", "place", "time", "present"):
            if item in snap:
                entry[item] = copy.deepcopy(snap[item])
            else:
                entry.pop(item, None)

    def roam(self, key: str) -> dict:
        """The chat's roam state, created empty when missing; a stored value of the wrong shape is replaced (logged)."""
        entry = self.data.setdefault(key, {})
        data = entry.get("roam")
        if not (isinstance(data, dict) and isinstance(data.get("areas"), dict)
                and "here" in data and (data.get("here") is None or isinstance(data.get("here"), str))
                and isinstance(data.get("followers"), list)):
            if "roam" in entry:
                log.warning("roam data of a chat is unusable (%s), starting it empty", type(data).__name__)
            data = entry["roam"] = {"areas": {}, "here": None, "followers": []}
        return data

    def view_mode(self) -> str:
        """The screen mode ('vn' or 'chat') kept by the last POST /v1/scene/view; 'chat' when none."""
        mode = (self.data.get(VIEW_KEY) or {}).get("mode") if isinstance(self.data.get(VIEW_KEY), dict) else None
        return mode if mode in ("vn", "chat") else "chat"

    def set_view_mode(self, mode: str) -> None:
        stored = self.data.get(VIEW_KEY)
        stored = dict(stored) if isinstance(stored, dict) else {}
        stored["mode"] = mode
        self.data[VIEW_KEY] = stored
        self.save()

    def view_options(self) -> dict:
        """The player's choices and hint settings; any bad or missing value gives the default."""
        stored = self.data.get(VIEW_KEY)
        stored = stored if isinstance(stored, dict) else {}
        choices, hint = stored.get("choices"), stored.get("hint")
        painting, posed = stored.get("roam_painting"), stored.get("posed_pictures")
        ahead = stored.get("paint_ahead")
        return {"choices": choices if choices in ("every", "scenes", "off") else "every",
                "hint": hint if isinstance(hint, bool) else True,
                "roam_painting": painting if isinstance(painting, bool) else True,
                "posed_pictures": posed if isinstance(posed, bool) else True,
                "paint_ahead": ahead if isinstance(ahead, bool) else True,
                "same_look": stored.get("same_look") is not False}

    def set_view_options(self, choices: str | None = None, hint: bool | None = None,
                         roam_painting: bool | None = None, posed_pictures: bool | None = None,
                         paint_ahead: bool | None = None, same_look: bool | None = None) -> None:
        stored = self.data.get(VIEW_KEY)
        stored = dict(stored) if isinstance(stored, dict) else {}
        if choices is not None:
            stored["choices"] = choices
        if hint is not None:
            stored["hint"] = hint
        if roam_painting is not None:
            stored["roam_painting"] = roam_painting
        if posed_pictures is not None:
            stored["posed_pictures"] = posed_pictures
        if paint_ahead is not None:
            stored["paint_ahead"] = paint_ahead
        if same_look is not None:
            stored["same_look"] = same_look
        self.data[VIEW_KEY] = stored
        self.save()

    def save(self) -> None:
        if not self.path:
            return
        tmp = self.path.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as exc:
            log.warning("could not save chat state: %s", type(exc).__name__)

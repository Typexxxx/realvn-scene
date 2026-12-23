"""Story map: the hidden [[story: ...]] tag the chat model ends a reply with, the per-chat tree of scenes built from it,
and the hidden instruction asking for it. Pure functions, no I/O."""
import copy
import logging
import re
import time
import unicodedata
from typing import Callable, Iterable

log = logging.getLogger("story")
STORY_MAX = 1600  # longest tag body read (the item limits add up to about 1,400), and longest text held while a tag may still be arriving
SCENES_MAX = 300
DONE_MAX = 100
NEXT_AGAIN_TURNS = 6
PEOPLE_MAX = 6
PLACES_MAX = 30
HINT = (" If it fits, let a character point out somewhere to go or something to decide. "
        "Never mention buttons, maps or menus.")
OPEN = "[[story:"
CHAPTER_LINE = re.compile(r"\*\*Chapter \d+ [—–-] (?P<chapter>[^\r\n]+?)\*\*", re.IGNORECASE)
ARC_LINE = re.compile(r"\*Arc: (?P<arc>[^\r\n]+?)\*", re.IGNORECASE)
PLAN_DIVIDER = "\n---\n\n"
PLAN_START_RE = re.compile(r"\*\*|\*\Z")
TAG_RE = re.compile(
    rf"\[\[\s*story\s*:(?P<body>.{{0,{STORY_MAX}}}?)\]\](?:\r?\n)?|"
    rf"{CHAPTER_LINE.pattern}\r?\n{ARC_LINE.pattern}\r?\n" + PLAN_DIVIDER.replace("\n", r"\r?\n"),
    re.IGNORECASE | re.DOTALL,
)
ITEM_RE = re.compile(r"\s*(title|ended|next[ _]+place|next[ _]+outfit|next|beat|chapter|arc)\s*[=:]\s*(.*)", re.IGNORECASE | re.DOTALL)
LIMITS = {"title": 60, "ended": 200, "chapter": 50}
LISTS = {"next": (3, 80), "arc": (7, 120)}  # item count, item length

RULE = ("For a new scene (including a change of place or time), write a full scene-setting paragraph. "
        "Its tag needs title (up to 6 words), ended (prior scene, up to 25 words), and next.{beat}")
BEAT = " For that scene include beat (step reached, or off if the story left the plan)."
FIRST = " Include title and next on this first reply even if the scene stays the same."
NEXT_AGAIN = " Include fresh next ideas even if the scene stays the same."
ARC = (" Include chapter (up to 5 words) and arc (5-7 planned steps, up to 12 words each) this turn, "
       "grounded in the story and characters.")
AHEAD = (" Only when this reply makes it likely that the story moves to another place soon, or that the main character "
         "changes clothes soon, also put next place=<short place name> or next outfit=<what they will wear> in that tag, "
         "adding the tag even when the scene stays the same. Otherwise leave both out.")
AHEAD_MAX = {"next_place": 60, "next_outfit": 100}
_NO_VALUE = {"none", "no", "n/a", "na", "same", "unknown", "unchanged", "nowhere", "nothing"}
_STORY_OPEN = re.compile(r"\[\[\s*story\s*:", re.IGNORECASE)
_LABEL = re.compile(r"\[\[([A-Za-z][A-Za-z '-]{0,20})\]\]")
_ARTICLE = re.compile(r"^(?:a|an|the)\s+", re.IGNORECASE)
PLAN = 'Move toward the hidden step "{step}" only if it fits the user\'s choices.'
TONE_RULE = " Start each next idea with one tone in square brackets: [kind], [bold], [flirty], [funny], [shy] or [sly]."

_TAG_TEMPLATE = {
    "title": "<short scene title>",
    "ended": "<what just ended>",
    "next": "<idea> | <idea>",
    "beat": "<step number or off>",
    "chapter": "<chapter title>",
    "arc": " | ".join(["<planned step>"] * 5),
}
# Replies can copy this template or the concrete examples from older prompts.
_SAMPLE_VALUES = {part for value in _TAG_TEMPLATE.values() for part in value.split(" | ")} | {
    "Rain at the Gate", "They agreed to meet at dawn", "I ring the bell", "I look for shelter",
    "The Missing Letter", "Meet the guard", "Find the letter", "Read the seal", "Follow the courier", "Reach the inn",
}

_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_WORD_RE = re.compile(r"[^\W_]+")


def _words(text: str) -> list[str]:
    return _WORD_RE.findall(unicodedata.normalize("NFC", _IMAGE_RE.sub("", text)).lower())


def fingerprint(text: str) -> str:
    """A reply's marker: the first 24 words of its visible text, so the proxy and the page compute the same value."""
    return " ".join(_words(text)[:24])


def request_marks(text: str) -> set[str]:
    """The markers a message of a request may carry: its own, and the same text after a short name prefix
    ("Seraphina: She smiles...", up to 4 words) that the stored marker lacks."""
    words = _words(text)
    return {mark for k in range(5) if (mark := " ".join(words[k:k + 24]))}


def _idea(part: str) -> str | None:
    """One idea without copied template brackets, or None when it is only the template."""
    part = part.strip()
    inner = part[1:-1].strip() if part.startswith("<") and part.endswith(">") else part
    if not inner or inner.lower() == "[tone] idea" or {part, inner} & _SAMPLE_VALUES:
        return None
    return inner


def _ideas(scene: dict | None) -> list[str]:
    """A scene's saved next ideas, cleaned like new replies (older saves kept the brackets)."""
    return [idea for idea in map(_idea, (scene or {}).get("next") or []) if idea]


def plain(value: str) -> str:
    """A place or outfit name without quotes, closing dot or leading article."""
    return _ARTICLE.sub("", value.strip(" .\"'"))


def _parse_items(fields: Iterable[tuple[str, str]]) -> dict | None:
    out: dict = {}
    for key, value in fields:
        key, value = re.sub(r"[ _]+", "_", key.lower()), value.strip()
        if not value or value in _SAMPLE_VALUES:
            continue
        if key in AHEAD_MAX:  # an odd value is dropped, never cut short
            value = plain(value)
            if (len(value) <= AHEAD_MAX[key] and any(c.isalpha() for c in value) and not set(value) & set("<>[]{}|")
                    and value.lower() not in _NO_VALUE):
                out[key] = value
        elif key in LIMITS:
            out[key] = value[:LIMITS[key]]
        elif key in LISTS:
            count, size = LISTS[key]
            items = [idea[:size] for idea in map(_idea, value.split("|")) if idea]
            if items:
                out[key] = items[:count]
        elif value.lower() == "off":
            out["beat"] = "off"
        elif value.isascii() and value.isdigit():
            out["beat"] = int(value)
    return out or None


def _parse_body(body: str) -> dict | None:
    return _parse_items(m.groups() for part in re.split(r"[;\n]", body[:STORY_MAX]) if (m := ITEM_RE.match(part)))


def _plain_labels(text: str) -> str:
    """Inside a story tag [[kind]] becomes [kind]: its brackets must not close the tag."""
    if not (m := _STORY_OPEN.search(text)):
        return text
    return text[:m.end()] + _LABEL.sub(r"[\1]", text[m.end():])


def parse_story(text: str) -> tuple[str, dict | None]:
    """Remove story tags and Markdown chapter plans, merging their items in reply order."""
    got: dict | None = None
    text = _plain_labels(text)
    for m in TAG_RE.finditer(text):
        if m["body"] is not None:
            parsed = _parse_body(m["body"])
        else:
            parsed = _parse_items((("chapter", m["chapter"]), ("arc", m["arc"])))
        if parsed:
            got = {**(got or {}), **parsed}
    return TAG_RE.sub("", text), got


def _may_grow(s: str) -> bool:
    t = re.sub(r"\s+", "", s).lower()
    return len(s) <= STORY_MAX + 20 and (OPEN.startswith(t) or t.startswith(OPEN))


def _may_grow_plan(text: str) -> bool:
    """Whether a streamed Markdown chapter plan still needs its arc line or divider."""
    chapter, newline, rest = text.partition("\n")
    if not newline:
        start = chapter.lower()
        return "**chapter ".startswith(start) or start.startswith("**chapter ")
    if not CHAPTER_LINE.fullmatch(chapter.rstrip("\r")):
        return False
    arc, newline, rest = rest.partition("\n")
    if not newline:
        start = arc.lower()
        return "*arc: ".startswith(start) or start.startswith("*arc: ")
    return bool(ARC_LINE.fullmatch(arc.rstrip("\r"))) and PLAN_DIVIDER.startswith(rest.replace("\r", ""))


class StoryStripper:
    """Remove story metadata from streamed text while retaining incomplete tags and plans between pieces."""

    def __init__(self) -> None:
        self.items: dict | None = None
        self._held = ""

    def _take(self, text: str) -> str:
        text, got = parse_story(text)
        if got:
            self.items = {**(self.items or {}), **got}
        return text

    def feed(self, piece: str) -> str:
        text = self._take(self._held + piece)
        hold_at = len(text)
        opened = _STORY_OPEN.search(text)  # an open tag is held whole, brackets inside it or not
        for start in (opened.start() if opened else -1, text.rfind("[["), text.rfind("[")):
            if start >= 0 and _may_grow(text[start:]):
                hold_at = start
                break
        for match in PLAN_START_RE.finditer(text):
            if match.start() >= hold_at:
                break
            if _may_grow_plan(text[match.start():]):
                hold_at = match.start()
                break
        self._held = text[hold_at:]
        return text[:hold_at]

    def flush(self) -> str:
        held, self._held = self._held, ""
        if re.sub(r"\s+", "", held).lower().startswith(OPEN):  # a tag that never closed: read it, don't show it
            log.warning("story tag never closed: %d characters not shown", len(held))
            if parsed := _parse_body(held.split(":", 1)[1]):
                self.items = {**(self.items or {}), **parsed}
            return ""
        return held


def empty() -> dict:
    return {"scenes": [], "chapters": [], "done": {}, "seq": 0}  # done: request id -> the id of the scene it made or fed


def current_scene(story: dict, marks: set[str]) -> dict | None:
    """The newest scene whose opening reply is among the request's messages."""
    return next((s for s in reversed(story["scenes"]) if s["mark"] in marks), None)


def line(story: dict, scene: dict | None) -> list[dict]:
    """The scenes from the first to scene, following parents; stops where a parent is gone."""
    by_id = {s["id"]: s for s in story["scenes"]}
    out: list[dict] = []
    while scene is not None and scene["id"] not in {s["id"] for s in out}:  # the second test guards a hand-edited loop
        out.append(scene)
        scene = by_id.get(scene["parent"])
    return out[::-1]


def chapter_of(story: dict, scene: dict | None) -> dict | None:
    wanted = scene["chapter"] if scene else None
    return next((c for c in story["chapters"] if c["id"] == wanted), None) if wanted else None


def instruction(story: dict, cur: dict | None, *, every: bool = False, hint: bool = False,
                ahead: bool = False) -> str:
    """The hidden story text for this turn."""
    chapter = chapter_of(story, cur)
    arc = chapter["arc"] if chapter else []
    text = RULE.format(beat=BEAT if arc else "")
    fields = ["title"]
    if cur is not None:
        fields.append("ended")
    fields.append("next")
    text += " Give 2-3 first-person user actions for next, up to 10 words each."
    text += TONE_RULE
    if arc:
        fields.append("beat")
    refresh_next = every or cur is None or not _ideas(cur) or cur["turns"] - cur["next_at"] >= NEXT_AGAIN_TURNS
    if cur is None:
        text += FIRST
    elif refresh_next:
        text += NEXT_AGAIN
    beat = cur["beat"] if cur else None
    replan = not arc or beat == "off" or (isinstance(beat, int) and beat >= len(arc))
    if replan:
        text += ARC
        if hint:
            text += HINT
        fields.extend(["chapter", "arc"])
    else:
        text = f"{PLAN.format(step=arc[beat or 0])}\n{text}"
    if ahead:
        text += AHEAD
    cue = "This reply must end with" if refresh_next or replan else "On a scene change, end with"
    template = "; ".join(f"{key}={_TAG_TEMPLATE[key]}" for key in fields)
    return (f"{text} Keep the prose short enough to finish the tag. {cue} one hidden tag on its own line. "
            f"Replace placeholders with your own values for the applicable fields:\n[[story: {template}]]")


def _scene(sid: str, parent: dict | None, request_id: str, reply: str, snapshot: dict, items: dict, t: float) -> dict:
    """A scene opened by reply: it inherits the parent's chapter and beat."""
    place, when = snapshot.get("place") or "", snapshot.get("time") or ""
    return {"id": sid, "parent": parent["id"] if parent else None, "req": request_id, "t": t,
            "title": items.get("title") or ", ".join(p for p in (place, when) if p) or f"Scene {sid[1:]}",
            "summary": "", "place": place, "time": when, "chapter": parent["chapter"] if parent else None,
            "next": [], "next_at": 0, "turns": 1,
            "beat": items["beat"] if "beat" in items else (parent["beat"] if parent else None),
            "mark": fingerprint(reply), "state_start": copy.deepcopy(snapshot), "state_end": copy.deepcopy(snapshot)}


def _plan(story: dict, scene: dict, items: dict, request_id: str) -> None:
    """Take the next ideas and the arc of one reply into scene. A request that is recorded again (a swipe) keeps its chapter."""
    if items.get("next"):
        scene["next"], scene["next_at"] = items["next"], scene["turns"]
    if items.get("arc"):
        chapter = next((c for c in story["chapters"] if c.get("req") == request_id), None)
        if chapter is None:
            story["seq"] += 1
            chapter = {"id": f"c{story['seq']}", "req": request_id}
            story["chapters"].append(chapter)
        chapter["name"] = items.get("chapter") or f"Chapter {story['chapters'].index(chapter) + 1}"
        chapter["arc"] = items["arc"]
        scene["chapter"], scene["beat"] = chapter["id"], 0


def _again(story: dict, request_id: str, reply: str, snapshot: dict, items: dict) -> dict | None:
    """The same request answered again (a swipe, a re-roll or a lost reply sent again): the reply now on screen replaces the
    earlier one in the scene that request made or fed; no turn is counted. None when that scene is gone."""
    scenes = {s["id"]: s for s in story["scenes"]}
    scene = scenes.get(story["done"][request_id])
    if scene is None:
        return None
    if scene.get("req") == request_id:  # the request opened this scene: it is written again from the new reply
        parent = scenes.get(scene["parent"])
        scene.update(_scene(scene["id"], parent, request_id, reply, snapshot, items, scene["t"]),
                     turns=scene["turns"], summary=scene["summary"])
        if parent and items.get("ended"):
            parent["summary"] = items["ended"]
    else:
        scene["state_end"] = copy.deepcopy(snapshot)
        if "beat" in items:
            scene["beat"] = items["beat"]
        if scene.get("next_at") == scene["turns"]:
            scene["next"], scene["next_at"] = [], 0
    _plan(story, scene, items, request_id)
    return scene


def record(story: dict, *, request_id: str, marks: set[str], reply: str, scene_new: bool | None, snapshot: dict,
           items: dict | None, same_place: Callable[[str, str], bool]) -> dict | None:
    """Update the tree for one finished reply. Returns the reply's scene (None only when a request seen before lost its scene)."""
    if not fingerprint(reply):  # nothing visible to mark a scene by (a tag-only reply, or the text went into an unclosed tag)
        return None
    if not isinstance(story["done"], dict):  # an older file kept a list of ids
        story["done"] = {}
    items = items or {}
    if request_id in story["done"]:
        return _again(story, request_id, reply, snapshot, items)
    cur = current_scene(story, marks)
    place = snapshot.get("place") or ""
    if cur is None or scene_new is True or (place and cur["place"] and not same_place(place, cur["place"])):
        story["seq"] += 1
        scene = _scene(f"s{story['seq']}", cur, request_id, reply, snapshot, items, time.time())
        if cur and items.get("ended"):
            cur["summary"] = items["ended"]
        story["scenes"].append(scene)
        del story["scenes"][:-SCENES_MAX]
    else:
        scene = cur
        scene["turns"] += 1
        scene["state_end"] = copy.deepcopy(snapshot)
        if "beat" in items:
            scene["beat"] = items["beat"]
    _plan(story, scene, items, request_id)
    story["done"][request_id] = scene["id"]
    for old in list(story["done"])[:-DONE_MAX]:
        del story["done"][old]
    return scene


def view(story: dict, cur: dict | None, room_url: Callable[[str], str | None],
         sprite_url: Callable[[str, str | None], str | None] | None = None) -> dict:
    """Build the map for the current line, using recent ideas when the current scene has none."""
    scenes = line(story, cur)
    ideas = _ideas(cur)
    if cur and not ideas:
        later_turns = cur["turns"]
        for past in reversed(scenes[:-1]):
            if later_turns >= NEXT_AGAIN_TURNS:
                break
            if _ideas(past) and later_turns + past["turns"] - past["next_at"] < NEXT_AGAIN_TURNS:
                ideas = _ideas(past)
                break
            later_turns += past["turns"]
    known = {c["id"]: c for c in story["chapters"]}
    used = [known[i] for i in dict.fromkeys(s["chapter"] for s in scenes) if i in known]  # first-use order
    chapters = [{"id": c["id"], "name": c["name"], "arc": c["arc"]} for c in used]
    state_end = (cur.get("state_end") or {}) if cur else {}
    from state import stage_cast  # here: state imports this module
    people = [{"name": n, "outfit": o} if sprite_url is None else {"name": n, "outfit": o, "sprite": sprite_url(n, o)}
              for n, o in stage_cast(state_end, story.get("card") or "", player=story.get("player") or "")]
    places, seen = [], set()
    for s in scenes:
        name = s.get("place") or ""
        key = " ".join(name.casefold().split())
        if not key or key in seen:
            continue
        seen.add(key)
        places.append({"name": name, "room": room_url(name) or None})
        if len(places) >= PLACES_MAX:
            break
    return {"on": True, "current": cur["id"] if cur else None,
            "scenes": [{"id": s["id"], "title": s["title"], "summary": s["summary"], "chapter": s["chapter"],
                        "time": s["time"], "room": room_url(s["place"]) if s["place"] else None, "mark": s["mark"]}
                       for s in scenes],
            "chapters": chapters, "next": list(ideas), "beat": cur["beat"] if cur else None,
            "fresh": bool(cur and cur.get("next") and cur.get("next_at") == cur.get("turns")),
            "place": state_end.get("place") or "", "time": state_end.get("time") or "",
            "chapter": cur.get("chapter") or None if cur else None,
            "people": people, "places": places}

"""Expression tag the chat model puts at the start of a reply: [scene: new|same; face: NAME]. Pure functions, no I/O."""
import re
from dataclasses import dataclass

# PHRASES: from Emotica natural_language.json, https://github.com/deepratna-awale/Emotica,
# MIT license, (c) 2023 Deepratna Awale.
PHRASES = {
    "admiration": "The person looks admiring.",
    "amusement": "The person looks amused.",
    "anger": "The person looks angry.",
    "annoyance": "The person looks annoyed.",
    "approval": "The person looks approving.",
    "caring": "The person looks caring.",
    "confusion": "The person looks confused.",
    "curiosity": "The person looks curious.",
    "desire": "The person looks full of longing.",
    "disappointment": "The person looks disappointed.",
    "disapproval": "The person looks disapproving.",
    "disgust": "The person looks disgusted.",
    "embarrassment": "The person looks shy and awkward.",
    "excitement": "The person looks excited.",
    "fear": "The person looks scared.",
    "gratitude": "The person looks grateful.",
    "grief": "The person looks grief-stricken.",
    "joy": "The person looks happy.",
    "love": "The person looks loving.",
    "nervousness": "The person looks nervous.",
    "neutral": "The person looks calm and neutral.",
    "optimism": "The person looks hopeful.",
    "pride": "The person looks proud.",
    "realization": "The person looks like they just realized something.",
    "relief": "The person looks relieved.",
    "remorse": "The person looks remorseful.",
    "sadness": "The person looks sad.",
    "surprise": "The person looks surprised.",
}
FACES = tuple(PHRASES)
INSTRUCTION = (
    "Formatting rule for every reply: begin with one tag on its own line, exactly "
    "[scene: new; face: NAME] or [scene: same; face: NAME]. scene is new when the place or time of day "
    "changed since your last reply, otherwise same. NAME is the main character's facial expression, one of: "
    + ", ".join(FACES) + ". Then write the reply as usual. The tag is hidden from the reader.")

TAG_MAX = 120  # longest text held while a tag may still be arriving
TAG_RE = re.compile(r"\[\s*(?:scene|face)\s*:[^\]\n]{0,100}\](?:\r?\n)?", re.IGNORECASE)
SCENE_RE = re.compile(r"scene\s*:\s*(\w+)", re.IGNORECASE)
FACE_RE = re.compile(r"face\s*:\s*(\w+)", re.IGNORECASE)


@dataclass(frozen=True)
class FaceTag:
    scene_new: bool | None
    face: str | None


def _cut(text: str) -> tuple[str, FaceTag | None, bool]:
    """(text without any tag, the first tag, True when the last tag ended the text without its newline)."""
    found = list(TAG_RE.finditer(text))
    if not found:
        return text, None, False
    m, last = found[0], found[-1]
    scene, face = SCENE_RE.search(m.group()), FACE_RE.search(m.group())
    word = scene.group(1).lower() if scene else ""
    name = face.group(1).lower() if face else ""
    tag = FaceTag({"new": True, "same": False}.get(word), name if name in PHRASES else None)
    return TAG_RE.sub("", text), tag, last.end() == len(text) and not last.group().endswith("\n")


def parse_tag(text: str) -> tuple[str, FaceTag | None]:
    text, tag, _ = _cut(text)
    return text, tag


def _could_start(s: str) -> bool:
    """True while s (leading whitespace removed) may still grow into a tag."""
    if not s:
        return True
    if s[0] != "[" or len(s) > TAG_MAX or "]" in s or "\n" in s:
        return False
    m = re.match(r"\[\s*([A-Za-z]*)", s)
    word, rest = m.group(1).lower(), s[m.end():]
    if not rest.strip():
        return "scene".startswith(word) or "face".startswith(word)
    return word in ("scene", "face") and rest.lstrip().startswith(":")


class TagStripper:
    """Removes the tag from a stream of text pieces. Holds text only while a tag may still be arriving."""

    def __init__(self) -> None:
        self.tag: FaceTag | None = None
        self._held = ""
        self._begun = False  # the reply start has been seen and is not a tag
        self._eat_newline = False

    def _take(self, text: str) -> str:
        text, tag, eat = _cut(text)
        if tag:
            self.tag, self._eat_newline = self.tag or tag, eat
        return text

    def feed(self, piece: str) -> str:
        if self._eat_newline and piece:
            piece, self._eat_newline = re.sub(r"^\r?\n", "", piece, count=1), False
        text = self._take(self._held + piece)
        self._held = ""
        if not self._begun:
            if self.tag is None and _could_start(text.lstrip()):
                self._held = text
                return ""
            self._begun = True
        i = text.rfind("[")
        if i >= 0 and len(text) - i <= TAG_MAX and "]" not in text[i:]:
            self._held, text = text[i:], text[:i]
        return text

    def flush(self) -> str:
        held, self._held = self._held, ""
        return self._take(held)

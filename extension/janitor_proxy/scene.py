"""Scene trigger and #lora tag. Pure functions, no I/O."""
import re
from dataclasses import dataclass

MIN_PARAGRAPH = 120
ACTION_SPAN = re.compile(r"\*[^*\n]+\*")
LORA_TAG = re.compile(r"[ \t]*#lora[ \t]+([\w.\-]{0,59}\w)", re.IGNORECASE)  # alias: one token, no spaces


@dataclass(frozen=True)
class SceneReady:
    idea: str


def _is_scene(paragraph: str) -> bool:
    if len(paragraph) < MIN_PARAGRAPH:
        return False
    has_span = bool(ACTION_SPAN.search(paragraph))
    if paragraph.endswith("?") and not has_span:
        return False
    sentences = re.split(r"[.!?]+", paragraph)
    return has_span or any(len(s.split()) >= 6 for s in sentences)


class SceneTrigger:
    """Fires once per reply, on the first full paragraph that sets a scene."""

    def __init__(self) -> None:
        self._text = ""
        self._seen = 0  # paragraphs already judged
        self._fired = False

    def feed(self, delta: str) -> SceneReady | None:
        if self._fired:
            return None
        self._text += delta
        *done, _open = self._text.split("\n\n")
        for paragraph in done[self._seen:]:
            self._seen += 1
            paragraph = paragraph.strip()
            if _is_scene(paragraph):
                self._fired = True
                return SceneReady(paragraph)
        return None


def extract_lora_tag(text: str) -> tuple[str, str | None]:
    match = LORA_TAG.search(text)
    if not match:
        return text, None
    return text[:match.start()] + text[match.end():], match.group(1).strip()

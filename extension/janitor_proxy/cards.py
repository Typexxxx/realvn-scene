"""Character card from Janitor's system message, and the loopback save into Scene Memory."""
import re
from dataclasses import asdict, dataclass, field

FIELD_MAX = 1500
READ_MAX = 20_000
LABEL = re.compile(r"^[ \t]*(name|appearance|outfit|clothes|personality|traits)[ \t]*:[ \t]*(.+)$",
                   re.IGNORECASE | re.MULTILINE)
KEYS = {"name": "name", "appearance": "appearance", "outfit": "outfit", "clothes": "outfit",
        "personality": "traits", "traits": "traits"}


PERSONA = re.compile(r"<([^<>\n]{1,60}?)'s Persona>(.*?)</\1's Persona>", re.IGNORECASE | re.DOTALL)
OUTFIT_LINE = re.compile(r"^[ \t]*(?:outfit|clothes)[ \t]*:[ \t]*(.+)$", re.IGNORECASE)
APPEARANCE_LINE = re.compile(r"^[ \t]*appearance[ \t]*:[ \t]*(\S.*)$", re.IGNORECASE)
TAGS_LINE = re.compile(r"^[ \t]*tags[ \t]*:[ \t]*(.+)$", re.IGNORECASE)


@dataclass(frozen=True)
class CharacterCard:
    name: str
    appearance: str
    outfit: str
    traits: str
    people: dict = field(default_factory=dict)  # name -> (appearance, outfit, traits) of every person the card has a block for


HEAD = re.compile(r"^[ \t]*(?:(?:>|#{1,6})[ \t]*([^\n:*\[\]]{1,40}?)|\[([^\]\n]{1,40})\]|\*\*([^*\n]{1,40}?):?\*\*"
                  r"|([A-Za-z][\w' ]{0,40}?)[ \t]*:|([A-Z][A-Z' ]{2,40}))[ \t]*:?[ \t]*$")
STORY_START = re.compile(r"^[ \t]*(?:>|#{1,6}|\[|\*\*)?[ \t]*(?:prologue|greeting|intro(?:duction)?|scenario|first message)\b",
                         re.IGNORECASE)
LOOK_NAMES = {"appearance", "looks", "physical appearance", "physical description"}


def _heading(line: str) -> str | None:
    """The lower-case heading name of a heading-shaped line (any common form), else None."""
    if STORY_START.match(line):
        return "story"
    if line.strip().lower() in LOOK_NAMES:  # bare, any case
        return line.strip().lower()
    m = HEAD.match(line)
    return next(g for g in m.groups() if g).strip().lower() if m else None


def _section(lines: list[str], names: set[str]) -> list[str]:
    """The non-empty lines under a heading named in `names`, up to the next heading."""
    for i, line in enumerate(lines):
        if _heading(line) in names:
            body = []
            for nxt in lines[i + 1:]:
                if _heading(nxt):
                    break
                if nxt.strip():
                    body.append(nxt.strip())
            return body
    return []


def _without_story(lines: list[str]) -> str:
    """The block with prologue/greeting/scenario sections removed: from the heading to the next heading,
    or to the blank line closing its first paragraph."""
    keep, skipping, has_text = [], False, False
    for line in lines:
        h = _heading(line)
        if h:
            skipping = h == "story"
            has_text = skipping and not HEAD.match(line)  # "> prologue *text*" carries its text inline
        elif skipping and not line.strip() and has_text:
            skipping = False
        elif skipping and line.strip():
            has_text = True
        if not skipping:
            keep.append(line)
    return "\n".join(keep).strip()


BLOCK = re.compile(r"<([^<>\n/]{1,40}?)>(.*?)</\1>", re.DOTALL)
NOT_PEOPLE = {"others", "scenario", "userpersona", "user", "persona"}


def _words(name: str) -> set[str]:
    return set(re.findall(r"\w+", name.casefold().replace("'s", " "))) - {"the", "a", "an", "and", "of"}


def same_person(a: str, b: str) -> bool:
    """True when a and b name one person: a shared word, or one word that starts the other's ('Ode', 'Odette')."""
    wa, wb = _words(a), _words(b)
    return bool(wa & wb) or any(len(x) >= 3 and len(y) >= 3 and (x.startswith(y) or y.startswith(x)) for x in wa for y in wb)


def people_of(text: str) -> dict[str, tuple[str, str, str]]:
    """{name: (appearance, outfit, traits)} of each <Name>...</Name> block in a card text (Others, scenario and user blocks left out)."""
    return {m.group(1).strip(): _persona_fields(m.group(2)) for m in BLOCK.finditer(text)
            if m.group(1).strip().casefold() not in NOT_PEOPLE}


def look_of(card: "CharacterCard", name: str) -> tuple[str, str] | None:
    """(appearance, outfit) of the person called name on the card, or None when the card has no look for that person."""
    if same_person(card.name, name) and card.appearance:
        return card.appearance, card.outfit
    found = next((v for n, v in getattr(card, "people", {}).items() if same_person(n, name)), None)
    return (found[0], found[1]) if found and found[0] else None


def card_from_text(name: str, description: str, personality: str) -> CharacterCard:
    """A card from a description text (SillyTavern, Chub): a text with a block per person gives the named person's own block."""
    people = people_of(description)
    if not people:
        return CharacterCard(name=name.strip()[:200], appearance=description[:FIELD_MAX], outfit="", traits=personality[:FIELD_MAX])
    mine = next((v for n, v in people.items() if same_person(n, name)), ("", "", ""))
    return CharacterCard(name=name.strip()[:200], appearance=mine[0][:FIELD_MAX], outfit=mine[1][:FIELD_MAX],
                         traits=personality[:FIELD_MAX] or mine[2][:FIELD_MAX], people=people)


def _persona_fields(block: str) -> tuple[str, str, str]:
    lines = block.split("\n")
    outfit = next((m.group(1).strip() for line in lines if (m := OUTFIT_LINE.match(line))), "")
    appearance = "; ".join(line for line in _section(lines, LOOK_NAMES) if not OUTFIT_LINE.match(line))
    if not appearance:
        appearance = next((m.group(1).strip() for line in lines if (m := APPEARANCE_LINE.match(line))), "")
    tags = next((m.group(1).strip() for line in lines if (m := TAGS_LINE.match(line))), "")
    traits = tags or "; ".join(_section(lines, {"personality"}))
    if not (appearance or outfit or traits):  # a layout we don't know: the block minus story text is better than no look
        appearance = _without_story(lines)
    return appearance, outfit, traits


def read_card(messages: list) -> CharacterCard | None:
    """The first system message as a card, or None. Never raises."""
    if not isinstance(messages, list):
        return None
    system = next((m for m in messages if isinstance(m, dict) and m.get("role") == "system"), None)
    text = system.get("content") if system else None
    if not isinstance(text, str) or not text.strip():
        return None
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text[:READ_MAX]
    if persona := PERSONA.search(text):  # Janitor layout: only the persona block is read
        name, body = persona.group(1).strip(), persona.group(2)
        people = people_of(body)
        if people:  # several people: only the card's own block gives its look; none of its own = no look
            appearance, outfit, traits = next((v for n, v in people.items() if same_person(n, name)), ("", "", ""))
        else:
            appearance, outfit, traits = _persona_fields(body)
        return CharacterCard(name=name[:200], appearance=appearance[:FIELD_MAX], outfit=outfit[:FIELD_MAX],
                             traits=traits[:FIELD_MAX], people=people)
    found: dict[str, str] = {}
    for key, value in LABEL.findall(text):
        found.setdefault(KEYS[key.lower()], value.strip()[:FIELD_MAX])
    name = found.get("name")
    if not name:
        return None
    return CharacterCard(name=name[:200], appearance=found.get("appearance") or text.strip()[:FIELD_MAX],
                         outfit=found.get("outfit", ""), traits=found.get("traits", ""))


async def sync_character(comfy, card: CharacterCard) -> str:
    reply = await comfy("POST", "/scene-memory/characters/import", {k: v for k, v in asdict(card).items() if k != "people"})
    return reply["id"]

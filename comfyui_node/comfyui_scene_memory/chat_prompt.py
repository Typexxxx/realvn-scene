"""The writer's brief for a chat scene (the bridge's requests with a moment). An optional WRITER_PROMPT.md next to
this file replaces sections of its fixed text and is read on every request; the built-in copy stands in otherwise.
The last request is saved in ComfyUI's user/scene_memory folder as LAST_WRITER_REQUEST.md.
"""
import logging
import re
import time
from pathlib import Path

log = logging.getLogger(__name__)
SECTIONS = ('job', 'examples', 'format', 'full scene', 'just talking', 'people', 'sex scene', 'look')  # the order they are sent in
# The sex terms of a request (chat_render's EVENT_WORDS has them too, plus kiss and bed, which are not sex acts).
SEX_TERMS = (r'sex|oral sex|fuck\w*|make love|making love|thrust(?:s|ing)? (?:into|inside)|penetrat\w*|blowjob|handjob|paizuri'
             r'|fellatio|cunnilingus|(?:reverse )?cowgirl position|reverse cowgirl|missionary|doggy|straddl\w*'
             r'|grind(?:s|ing)? (?:on|against)|masturbat\w*|orgasm\w*|creampie|intercourse')
SEX_ACT = re.compile(rf'\b(?:{SEX_TERMS})\b', re.I)
NUDITY_WORD = re.compile(r'\b(?:nude|naked|topless|bottomless|nothing on|undressed|unclothed|strip\w*|no clothes|without clothes'
                         r'|undress\w*|bare|shirtless|exposed|bath\w*|shower\w*|hot spring|onsen|takes? off|(?:no|without) (?:bra|panties))\b',
                         re.I)
NUDITY_TAG = re.compile(r'(?:(?:completely|fully|partially) )?(?:nude|naked)|topless|bottomless|nipples?|areolae?|pussy|penis'
                        r'|sex|vaginal|cum', re.I)
NOBODY = re.compile(r'(?:nobody|no one|no people|none)\b', re.I)
GENDER_WORD = re.compile(r'\b(?:(she|her|hers|herself|woman|girl)|he|his|him|himself|man|boy)\b', re.I)
COUNT_TAG = re.compile(r'(\d+)(girls?|boys?|others?)', re.I)
BOUNDARY = re.compile(r'\.(?:\s+(?=[A-Z0-9"\'“‘])|\s*$)|\n')  # where the tags end and the sentences begin
CHAT_EXAMPLES = (
    "Examples of the style. Never copy their content.\n"
    "Request:\n"
    "Visible: the woman\n"
    "Position: she sits at a table with both hands around a cup\n"
    "Wearing: the woman: a yellow sweater, grey leggings\n"
    "Place: a small kitchen in the morning\n"
    "Light: soft sunlight from the window\n"
    "View: from the viewer's own eyes, looking across the table at her\n"
    "prompt: safe, 1girl, solo, adult woman, mature female, pov, sitting, table, holding cup, yellow sweater, grey leggings, "
    "kitchen, morning, sunlight, window, looking at viewer\nsentences: The woman sits at the table in a yellow sweater and grey leggings, "
    "holding a cup in both hands, and looks at the viewer across it.\n"
    "Request:\n"
    "Visible: the woman, the man\n"
    "Position: they walk side by side along a path, the woman on the left\n"
    "Wearing: the woman: a green dress, brown boots\n"
    "Wearing: the man: a grey jacket, dark trousers\n"
    "Place: a park with trees in the afternoon\n"
    "Light: warm afternoon sun\n"
    "View: from the side, at their eye level\n"
    "prompt: safe, 1girl, 1boy, adult woman, mature female, adult man, walking, side by side, path, trees, green dress, "
    "brown boots, grey jacket, dark trousers, park, afternoon, sunlight, from side\nsentences: The woman in a green dress and brown boots "
    "walks on the left. The man in a grey jacket and dark trousers walks beside her on the right.\n"
)
IDEA_HEADER = 'Requested idea (write the prompt from this request alone; nothing from the examples):\n'
MOMENT = 'The moment for this turn is {moment}: set moment to {moment} and write the prompt in that style.\n'


PROMPT_DIR = Path(__file__).parent  # where an optional WRITER_PROMPT.md is looked for


def builtin(event_rule, rating_ask, sex_rule):
    """The copy used when the file is missing or unusable; a missing heading takes its text from here. The arguments
    are the node's own rules, so their wording is kept once."""
    from .style_wire import LOOK_RULE
    return {
        'job': ('Turn the request below into one image prompt for Anima. Rewrite faithfully. Keep every detail the '
                'request states. Do not add people, characters, '
                'artists, brands or objects it does not mention. Call named characters by name. Add no details beyond '
                'the request and the character sheet; leave any unsupported appearance or outfit detail unspecified.'),
        'format': ('Write lowercase Danbooru-style tags separated by commas, using spaces instead of underscores (score '
                   'tags keep theirs). Order them: exactly one safety tag, chosen from safe, sensitive, nsfw, explicit to '
                   'match the content level of the request (safe = clean scene; sensitive = revealing or suggestive, '
                   'clothed or in underwear; nsfw = nudity, panties or underwear shown on purpose, or a sexual pose; '
                   'explicit = sex acts or genitals). Use safe unless the request itself asks for more. Then the count tags; then the character and series as plain tags '
                   'when supplied by the request or character sheet; then an artist only when the request names one, '
                   'written with @ in front (@ is for artists only); then appearance, clothing, action, setting, framing '
                   'and lighting.\n'
                   'Keep every pose, body position, camera angle, framing and composition detail the request states, as '
                   'tags. Never drop, merge, soften or generalize them. Go over the word limit rather than drop one.\n'
                   + rating_ask.strip().replace('the complete positive "prompt" string', 'the "prompt" tags, the "sentences"') + '\nUse up to {words} words, and far fewer for a short request.\n'
                   'Do not write quality or score tags; they are added for you.'),
        'examples': CHAT_EXAMPLES.strip(),
        'sex scene': sex_rule,
        'full scene': MOMENT + 'Write the whole scene in the room the request describes.\n' + event_rule,
        'just talking': MOMENT + ('Write the character alone (solo), standing, knees-up (cowboy shot), facing the '
                                  'viewer, simple background, white background, with no room or furniture tags. This '
                                  'replaces any pose, place, light or view the request states. Draw only the one '
                                  'character the request is about.'),
        'people': ('Count the people the scene shows and write the matching count tags first: 1girl for a woman, 1boy '
                   'for a man, 1girl, 1boy for a woman and a man; 2girls, 2boys or 2others for two people, and so on for '
                   'more; 1other only when nothing suggests a man or a woman; no humans when there are no people. Use solo '
                   'only with exactly one person, never beside 2girls, 1boy or any partner. Never add a count tag for a '
                   'person who is not there. Keep the genders the request names: two women are 2girls, yuri, with no 1boy, '
                   'hetero or male tags.\n'
                   "With more than one person, keep each person's look and clothes apart from the others. Never repeat "
                   'a tag. Never name a series unless one is supplied.\n'
                   'Character sheet. Every tag and look tag that agrees with the request or fills a gap must appear as '
                   'written. Use the supplied name and series tags, then hair, eyes and the outfit pieces when provided. '
                   'Copy each character name exactly as spelled in the sheet, in the tags and in the sentence. Use the '
                   "request first for each character's appearance, except that a reference look (taken from the "
                   "character's picture) decides hair, eyes, makeup, piercings and body over any other appearance "
                   "wording. A Wearing line is that person's whole outfit: add no other clothes from a look line or the "
                   'sheet. Without one, follow the request, then the outfit line, and use clothing details from other '
                   'fields only when compatible with it.\n'
                   'Put only the tags in "prompt". In "sentences" write one short plain sentence for each person: where they are, what they '
                   'wear and hold, what is left or right, in front or behind, and which way the head, legs and camera face. '
                   "Write them about this request only; never reuse an example's sentence. With no people, write one sentence "
                   'about the place.'),
        'look': LOOK_RULE,
    }


def parse(text):
    """{section: text} of the "## " headings that are sections; lines starting with ">" are notes and are left out."""
    found, lines = {}, None
    for line in text.splitlines():
        if line.startswith('## '):
            name = line[3:].strip().casefold()
            lines = found.setdefault(name, []) if name in SECTIONS else None
        elif lines is not None and not line.lstrip().startswith('>'):
            lines.append(line)
    return {name: '\n'.join(lines).strip() for name, lines in found.items()}


def load(copy):
    """The sections to send now. An empty section sends nothing; a missing one, or a file that is missing, unreadable
    or without sections, takes the built-in text and says so in the log: it never stops a picture."""
    try:
        found = parse((PROMPT_DIR/'WRITER_PROMPT.md').read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        return copy
    except (OSError, UnicodeError) as exc:
        log.warning('WRITER_PROMPT.md cannot be read (%s): the built-in writer text is used.', type(exc).__name__)
        return copy
    if missing := [name for name in SECTIONS if name not in found]:
        log.warning('WRITER_PROMPT.md has no heading for %s: the built-in text is used there.', ', '.join(missing))
    return {**copy, **found}


def fixed_lines(anima_guide, style, guidance):
    """What goes after the sections whatever the file says: the school limit, the render model's own facts (its format
    and rating lines repeat or contradict the sections, so they are left out), the writer page's guidance."""
    parts = [anima_guide[anima_guide.index('Always: no school'):]]
    for key, label in (('trigger_words', 'Trigger words of the render model'), ('avoid', 'Avoid')):
        if style.get(key):
            parts.append(f"{label}: {', '.join(style[key])}")
    if notes := re.sub(r'One rating tag first[^.]*\.\s*', '', style.get('notes', '')).strip():
        parts.append(f'Notes on the render model: {notes}')
    if guidance:
        parts.append("User's writing guidance, broad scope first and specific scope last. Later applicable guidance "
                     'wins on conflicts:\n' + guidance)
    return parts


def _dressed_by_request(row, idea):
    """A character sheet line without its outfit when the request says what that person wears."""
    name, colon, rest = row.removeprefix('- ').partition(': ')
    if not colon or f'wearing: {name}:'.casefold() not in idea.casefold():
        return row
    return f"- {name}: " + '; '.join(part for part in rest.split('; ') if not part.startswith('outfit: '))


def scene_of(idea):
    """The request without its Room line (the saved room's words are not what the scene does)."""
    return '\n'.join(line for line in idea.splitlines() if not line.lstrip().lower().startswith('room:'))


def clean_tags(prompt, idea=''):
    """The tag part of a chat answer (the comma list before the first sentence) with repeats, a solo or a lone 1girl beside
    other people, a man tag for the unseen player beside the one visible woman (kept for a sex act), and nudity tags of
    a clothed request taken out. The sentences are never touched."""
    match = BOUNDARY.search(prompt)
    head, rest = (prompt[:match.start()], prompt[match.start():]) if match else (prompt, '')
    first = {}
    for tag in (part.strip() for part in head.split(',')):
        if tag:
            first.setdefault(tag.casefold(), tag)
    named = re.search(r'^Visible:[ \t]*(.+)$', idea, re.M | re.I)
    visible = len([name for name in re.split(r',|&|\band\b', named[1])
                   if name.strip() and not NOBODY.match(name.strip())]) if named else 0
    if visible == 1 and '1girl' in first and not SEX_ACT.search(scene_of(idea)):
        who = GENDER_WORD.search(scene_of(idea) + rest)  # the first one is about the visible person
        if who and who[1]:
            first = {tag: text for tag, text in first.items() if tag not in ('1boy', 'adult man')}
    tags = list(first.values())
    low = [tag.casefold() for tag in tags]
    counts = [(int(found[1]), found[2].casefold().rstrip('s')) for tag in low if (found := COUNT_TAG.fullmatch(tag))]
    people = sum(number for number, _ in counts) + 2 * any(tag.startswith('multiple ') for tag in low)
    people = max(people, visible)
    drop = {'solo'} if people > 1 else set()
    drop |= {f'1{kind}' for number, kind in counts if number > 1}
    if idea.strip() and not SEX_ACT.search(scene_of(idea)) and not NUDITY_WORD.search(scene_of(idea)):
        drop |= {tag for tag in low if NUDITY_TAG.fullmatch(tag)}
    return ', '.join(tag for tag, lowered in zip(tags, low) if lowered not in drop) + rest


def compose(sections, moment, words, fixed, idea, sheet, look):
    """The rules of this moment, then the scene, then the background: character sheet and reference look."""
    rules = [sections['job'], sections['examples'], sections['format'],
             sections['full scene' if moment == 'event' else 'just talking'], sections['people'],
             sections['sex scene'] if SEX_ACT.search(scene_of(idea)) else '', *fixed]
    text = '\n\n'.join(part for part in rules if part).replace('{words}', str(words)).replace('{moment}', moment)
    text += '\n\n' + IDEA_HEADER + idea.strip()
    rows = sheet.strip()
    if rows.startswith('Character sheet.'):  # its own header is the "people" text already
        rows = rows.partition('\n')[2]
    rows = '\n'.join(_dressed_by_request(row, idea) for row in rows.split('\n'))
    if rows:
        text += '\n\nCharacter sheet:\n' + rows
    if look and look.strip():
        text += '\n\n' + '\n'.join(part for part in (sections['look'], look.strip()) if part)
    return text + '\n'


def save_last(user_directory, brief, answer, tags):
    """Keep the last request for the user to read; a failure is logged and never stops the picture."""
    sent = brief.split('\n', 1)[1] if brief.startswith('SceneMemorySettings ') else brief
    try:
        path = Path(user_directory)/'scene_memory'
        if not path.is_dir():
            return
        (path/'LAST_WRITER_REQUEST.md').write_text(
            f"# The last picture request ({time.strftime('%Y-%m-%d %H:%M:%S')})\n\nOverwritten by every chat picture.\n\n"
            f'## Sent to the writer\n\n~~~~\n{sent.strip()}\n~~~~\n\n## The writer answered\n\n~~~~\n{answer}\n~~~~\n\n'
            f'## Tags given to the picture model\n\n~~~~\n{tags}\n~~~~\n', encoding='utf-8')
    except (OSError, UnicodeError) as exc:
        log.warning('Could not save the last writer request: %s', type(exc).__name__)

"""Shared input limits."""
import re

# Longest scene idea the chat, preview and writer pages accept.
IDEA_MAX_CHARS = 4000

# The content levels the prompt writer rates its own prompt with (the "rating" it answers after the prompt).
RATINGS = ("safe", "sensitive", "nsfw", "explicit")

# Longest positive prompt the writer may produce (a JSON schema maxLength); stops tag-repeat loops.
PROMPT_CAP = 1500
# The chat writer's sentences, a field of their own after the tags (so it cannot close the answer without them).
SENTENCES_MIN, SENTENCES_CAP = 40, 600
FINISHED = re.compile(r"""[.!?]["')\]]*(?=\s|$)""")  # the end of a sentence


def token_estimate(text):
    """An upper estimate of the writer's tokens: half the plain characters plus every byte of other scripts.
    The writer really needs about 1 token per 4 plain characters (7,689 bytes = 1,832 tokens, measured)."""
    plain = sum(ch.isascii() for ch in text)
    return (plain + 1) // 2 + len(text.encode()) - plain


# 5'8" in any spelling; without an inch mark only a believable height (3'0 to 8'11).
HEIGHT = re.compile(r"""(?<![\w.])(?:([1-9])['’′] ?(1[01]|\d)(\.\d+)?(?:["”″]|''|’’|′′)|([3-8])['’′](1[01]|\d)(?![\w'’′"”″]|\.\d))""")
MARK = re.compile(r'(\d+(?:\.\d+)?)?(["“”″])|\n')


def plain_quotes(text):
    """The text as sent to the writer: an inch mark or a double quote it copies unescaped would end its JSON string."""
    text = HEIGHT.sub(lambda m: f'{m[1] or m[4]} ft {m[2] or m[5]}{m[3] or ""} in', text)
    quoted = False  # inside quoted text on this line, where a mark after a number closes it: "route 66"

    def mark(found):
        nonlocal quoted
        number, quote = found[1] or '', found[2]
        if quote is None:  # a new line
            quoted = False
            return found[0]
        if number and (quote == '″' or not quoted):
            return f'{number} in'
        if quote == '″':
            return quote
        quoted = not quoted if quote == '"' else quote == '“'
        return number + ("'" if quote == '"' else quote)

    return MARK.sub(mark, text)


def trim_capped(text):
    """A prompt that hit PROMPT_CAP ends mid-tag and may be a repeat loop: cut back to the last comma, keep each part once."""
    if len(text) < PROMPT_CAP or ',' not in text or text.rstrip("\"')]").endswith(('.', '!', '?')):  # joined sentences stay
        return text
    seen, parts = set(), []
    for part in (p.strip() for p in text[:text.rfind(',')].split(',')):
        if part and part.casefold() not in seen:
            seen.add(part.casefold())
            parts.append(part)
    return ', '.join(parts)

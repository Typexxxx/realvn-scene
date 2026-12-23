"""Per-family writer guidance: how the prompt writer words a scene for each image family on disk.

`guide_for(family)` takes a family key ("anima", "moss", "krea") or a writer profile name ("Anima", "Krea 2", "MOSS-Image").
"""

FAMILY_KEYS = {"anima": "anima", "moss": "moss", "moss-image": "moss", "krea": "krea", "krea 2": "krea", "krea2": "krea"}

_ADULT = "Every character is clearly an adult. "

GUIDES = {
    "anima": (
        "Write lowercase Danbooru-style tags separated by commas, using spaces instead of underscores (score tags keep theirs). "
        "Order them: exactly one safety tag (safe, sensitive, nsfw or explicit) matching the content level of the request (safe unless the request asks for more); "
        "then who is in it (1girl, 1boy, 2girls, '1girl, 1boy', no humans); then the character and series only when the request names them; "
        "then an artist only when named, written with @ in front; then appearance, clothing, action, setting, framing and lighting. "
        "End with one or two plain sentences saying where things are and who wears or holds what."
    ),
    "moss": (
        "Write natural-language prose that describes the finished image, in one to three sentences, not a tag list. "
        "Name the medium first (anime illustration, or the photographic look the checkpoint is built for), then the subject, "
        "what she wears or does not wear, the pose and who touches what, the setting, the camera angle and the light. "
        "Make spatial relationships explicit (in front of, behind, straddling, pressed against). "
        "State the content plainly in words; the model reads sentences, so do not stack quality or rating tags. " + _ADULT +
        "Comma tags only work on the undistilled Base model with the prompt enhancer off, so avoid them."
    ),
    "krea": (
        "Write visually specific natural-language prose, not Danbooru tags and no score or rating tags. "
        "Open with the medium and style (anime illustration, or the photographic look the checkpoint is built for), then the subject, "
        "body, outfit and materials (lace, wet skin, satin), the pose and action, the setting, the composition and framing, "
        "and the visible light (direction, colour, softness). Use two to four flowing sentences; concrete detail beats adjectives. "
        "Say plainly what is shown and where; the turbo model follows the sentence it is given and has no negative prompt. " + _ADULT.rstrip()
    ),
}


def family_key(family):
    """The lowercase family key for a key or a writer profile name; ValueError for anything else."""
    key = FAMILY_KEYS.get(family.strip().casefold()) if isinstance(family, str) else None
    if key is None:
        raise ValueError(f"Unknown image family {family!r}. Known: {', '.join(GUIDES)}.")
    return key


def guide_for(family):
    return GUIDES[family_key(family)]

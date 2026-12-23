"""Style observations shared by the picture record and the per-character vote."""
import re
from collections import Counter


STYLE_FIELDS = {
    "style_family": (
        "modern moe anime", "90s retro anime", "80s anime", "gekiga/gritty seinen", "shoujo",
        "chibi", "korean webtoon/manhwa", "screentone manga", "western comic", "cartoon", "doujin",
        "semi-realistic digital painting", "realistic CG", "oil painting", "impasto", "watercolor",
        "gouache", "ink wash", "pencil sketch", "charcoal", "lineart only", "toon-shaded 3D",
        "realistic 3D render", "pixel art", "flat vector", "ukiyo-e", "art nouveau", "pop art",
        "vaporwave/neon", "dark fantasy", "pastel dreamy", "pin-up airbrush",
    ),
    "shading": ("flat", "2-tone cel", "soft gradient", "painterly blending", "glossy airbrush", "heavy shadow"),
    "lighting": ("soft diffuse", "daylight", "golden hour", "dramatic rim light", "neon glow", "low-key dark"),
    "palette": ("vibrant", "warm", "muted", "monochrome", "pastel", "dark", "neon", "earthy", "high-contrast"),
    "line_weight": ("bold", "medium", "fine", "minimal"),
    "composition": ("close-up", "portrait", "upper body", "cowboy shot", "full body", "dynamic angle", "from below", "from above"),
    "detail": ("minimal", "moderate", "highly detailed"),
}

TAG_STYLE_MAP = {
    "greyscale": ("palette", "monochrome"), "grayscale": ("palette", "monochrome"),
    "pastel colors": ("palette", "pastel"), "muted color": ("palette", "muted"),
    "limited palette": ("palette", "muted"), "high contrast": ("palette", "high-contrast"),
    "flat color": ("shading", "flat"), "cel shading": ("shading", "2-tone cel"),
    "gradient shading": ("shading", "soft gradient"), "painterly": ("shading", "painterly blending"),
    "backlighting": ("lighting", "dramatic rim light"), "rim lighting": ("lighting", "dramatic rim light"),
    "sunlight": ("lighting", "daylight"), "neon lights": ("lighting", "neon glow"),
    "thick outlines": ("line_weight", "bold"), "thick lines": ("line_weight", "bold"),
    "thin lines": ("line_weight", "fine"), "lineless": ("line_weight", "minimal"),
    "realistic": ("style_family", "realistic CG"), "watercolor (medium)": ("style_family", "watercolor"),
    "retro artstyle": ("style_family", "90s retro anime"), "1980s (style)": ("style_family", "80s anime"),
    "1990s (style)": ("style_family", "90s retro anime"), "sketch": ("style_family", "pencil sketch"),
    "lineart": ("style_family", "lineart only"), "3d": ("style_family", "realistic 3D render"),
    "oil painting (medium)": ("style_family", "oil painting"), "gouache (medium)": ("style_family", "gouache"),
    "charcoal (medium)": ("style_family", "charcoal"), "sumi-e": ("style_family", "ink wash"),
    "screentones": ("style_family", "screentone manga"), "vector art": ("style_family", "flat vector"),
    "dutch angle": ("composition", "dynamic angle"), "foreshortening": ("composition", "dynamic angle"),
    "intricate details": ("detail", "highly detailed"),
}
# Bare “minimal” is ambiguous between line weight and detail.
for _field, _values in STYLE_FIELDS.items():
    for _value in _values:
        if _value != "minimal":
            TAG_STYLE_MAP.setdefault(_value.lower(), (_field, _value))
STYLE_TAG_SET = frozenset(TAG_STYLE_MAP)


def _tag_key(tag):
    return " ".join(tag.casefold().replace("_", " ").split())


def style_from_tags(general):
    """Highest scoring mapped tag in each field, within a single backend."""
    style = dict.fromkeys(STYLE_FIELDS, "unknown")
    for tag, _ in sorted(general, key=lambda item: item[1], reverse=True):
        mapped = TAG_STYLE_MAP.get(_tag_key(tag))
        if mapped:
            field, value = mapped
            if style[field] == "unknown":
                style[field] = value
    return style


def _style_tags(run):
    return [(t["tag"], t["score"]) for t in run["tags"] if t["category"] in ("general", "style")]


def _words(text):
    return " ".join(re.findall(r"\w+", text.casefold().replace("_", " ")))


def _vision_terms(field):
    terms = {tag: value for tag, (target, value) in TAG_STYLE_MAP.items() if target == field}
    if field == "line_weight":
        for value in STYLE_FIELDS[field]:
            terms.pop(value, None)
            terms[value + " lines"] = terms[value + " outlines"] = value
            terms[value + " line weight"] = value
    elif field == "detail":
        terms.update({"minimal detail": "minimal", "moderate detail": "moderate"})
    return sorted(((_words(tag), value) for tag, value in terms.items()), key=lambda item: -len(item[0]))


_VISION_TERMS = {field: _vision_terms(field) for field in STYLE_FIELDS}


def style_from_record(record):
    """Use the PixAI baseline, fill gaps from secondary runs, then from scene observations."""
    style = dict.fromkeys(STYLE_FIELDS, "unknown")
    for run in sorted(record["tagger_runs"], key=lambda run: run["model_id"] != "pixai"):
        for field, value in style_from_tags(_style_tags(run)).items():
            if style[field] == "unknown":
                style[field] = value
    vision = record.get("vision_analysis") or {}
    rendering = vision.get("rendering_style", [])
    lighting = vision.get("lighting", [])
    for field, terms in _VISION_TERMS.items():
        if style[field] != "unknown":
            continue
        observations = rendering
        if field == "composition":
            observations = [vision.get("composition", "")]
        elif field == "lighting":
            observations = lighting
        elif field == "palette":
            observations = [*rendering, *lighting]
        for observation in observations:
            words = " " + _words(observation) + " "
            match = next((value for term, value in terms if " " + term + " " in words), None)
            if match:
                style[field] = match
                break
    return style


def vote_style(results):
    """Vote once per picture and field. A real observation wins over any number of unknowns."""
    voted = {}
    for field in STYLE_FIELDS:
        counts = Counter(row[field] for row in results if row.get(field, "unknown") != "unknown")
        voted[field] = counts.most_common(1)[0][0] if counts else "unknown"
    return voted


def vote_style_tags(records):
    counts = Counter()
    for record in records:
        tags = (_tag_key(tag) for run in record["tagger_runs"] for tag, _ in _style_tags(run))
        counts.update(list(dict.fromkeys(tag for tag in tags if tag in STYLE_TAG_SET)))
    return [tag for tag, count in counts.items() if count * 2 >= len(records)]


def artist_tags(records):
    return list(dict.fromkeys(t["tag"] for record in records for run in record["tagger_runs"]
                              for t in run["tags"] if t["category"] == "artist"))

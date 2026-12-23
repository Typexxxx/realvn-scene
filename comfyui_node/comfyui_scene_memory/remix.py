"""Learn substitutions from shared contexts. Emit ordinary, standalone Jinja2."""

import json
import random
import re
import textwrap
from collections import defaultdict
from functools import lru_cache

from jinja2 import Environment, StrictUndefined, pass_context

from .library import key_name, norm


DEFAULT_SWAPS = "auto"
STRUCTURAL = {"character", "identity", "subject_count", "appearance", "hair", "outfit", "setting",
              "pose", "action", "framing", "angle", "hand_placement", "camera_motion", "motion", "medium"}
ANCHOR_KEYS = ("setting", "pose", "action", "framing", "medium")
GENERIC = {"solo", "indoors", "outdoors", "indoor", "outdoor", "adult", "portrait", "person", "single subject", "solo subject"}
LOOK = {"outfit", "outerwear", "top", "bottoms", "shoes", "hat", "eyewear", "jewelry", "accessory"}
CAMERA = {"palette", "lighting", "atmosphere", "texture", "depth_of_field", "film_grain"}
SET = {"background_detail", "set_dressing", "window_detail", "surface_detail", "background_texture"}
GARMENTS = {
    "outerwear": r"\b(?:coat|raincoat|jacket|blazer|cardigan|parka|windbreaker)\b",
    "top": r"\b(?:shirt|blouse|sweater|hoodie|vest|top)\b",
    "bottoms": r"\b(?:skirt|jeans|trousers|pants|shorts)\b",
    "shoes": r"\b(?:shoes|boots|sneakers|loafers|sandals)\b",
    "hat": r"\b(?:hat|beanie|beret|cap)\b",
    "eyewear": r"\b(?:glasses|spectacles|sunglasses)\b",
    "earrings": r"\b(?:earrings|stud earrings)\b",
    "necklace": r"\b(?:necklace|pendant|choker)\b",
    "bracelet": r"\b(?:bracelet|bangle)\b",
    "brooch": r"\b(?:brooch|lapel pin|pin)\b",
    "watch": r"\b(?:watch|wristwatch)\b",
    "scarf": r"\b(?:scarf|neckerchief)\b",
    "dress": r"\b(?:dress|gown)\b",
}
SPECIALIZED = re.compile(r"\b(?:helmet|uniform|armor|armour|astronaut|spacesuit|space suit|hazmat|costume|scuba|safety gear)\b", re.I)
BOUND_DETAILS = {"identity", "character", "appearance", "outfit", "pose", "action", "handheld_prop", "hand_placement", "motion"}
LOADER_TAG = re.compile(r"<(?:lora|lyco):[^>]+>", re.I)


def dependency_signature(scene, keys):
    return tuple(tuple(sorted(norm(value) for value in scene['aspects'].get(key, ()))) for key in sorted(keys))


def coherent_slot(scene, key, value, contexts):
    """Return a semantic slot and compatibility guard for a reversible detail."""
    compatibility = scene.get("compatibility", {})
    if key in LOOK:
        classes = tuple(name for name, pattern in GARMENTS.items() if re.search(pattern, value, re.I))
        if len(classes) != 1 or SPECIALIZED.search(value) or not classes[0]:
            return None
        # The same category alone is insufficient. Match the occasion, role, and exact local setting.
        if not any(c.startswith("setting=") for c in contexts):
            return None
        guard = (compatibility.get("setting_type", ""), compatibility.get("wardrobe_type", ""),
                 tuple(norm(v) for v in scene["aspects"].get("role", ())))
        if not guard[1] or guard[1] in {"other", "space gear", "protective"}:
            return None
        if SPECIALIZED.search(scene['prompt']):
            return None
        # Wardrobe changes must fit the same action, hand use, identity and ensemble.
        guard += dependency_signature(scene, (BOUND_DETAILS | LOOK) - {key})
        return classes[0], "wardrobe", guard, [c for c in contexts if c.startswith("setting=")]
    if key in CAMERA:
        return key, "visual", (compatibility.get("setting_type", ""),), contexts
    if key in SET:
        guard = (compatibility.get("setting_type", ""),) + dependency_signature(scene, {'action','handheld_prop','hand_placement','motion'})
        return key, "background", guard, [c for c in contexts if c.startswith("setting=")]
    return None


def anchors(scene, category):
    # An aspect cannot provide its own compatibility evidence.
    own = {norm(v) for v in scene["aspects"].get(category, [])}
    tags = {"context=" + c for c in scene["contexts"] if c not in GENERIC and c not in own}
    for k in ANCHOR_KEYS:
        if k != category:
            tags.update(f"{k}={norm(v)}" for v in scene["aspects"].get(k, []) if norm(v) not in GENERIC | own)
    return tags


@lru_cache(maxsize=8192)
def positions(prompt, literal):
    # Word boundaries prevent replacing "red" inside "infrared".
    left = r"(?<!\w)" if literal[0].isalnum() else ""
    right = r"(?!\w)" if literal[-1].isalnum() else ""
    return tuple(m.span() for m in re.finditer(left + re.escape(literal) + right, prompt))


def compatible_form(left, right):
    # Keep short tag fragments and complete punctuated sentences in their own pools.
    return (left[0].isupper() == right[0].isupper()
            and left.endswith((".", "!", "?")) == right.endswith((".", "!", "?")))


def compile_rows(scenes, categories, minimum):
    selected = {key_name(k.strip()) for k in categories.split(",") if k.strip()}
    all_keys = categories.strip() == "*"
    coherent = categories.strip() == "coherent"
    if coherent:
        scenes = [{**scene, 'prompt':LOADER_TAG.sub('',scene['prompt']).strip(' ,')} for scene in scenes]
    pools = defaultdict(dict)
    uses = {}
    for scene in scenes:
        prompt = scene["prompt"]
        spans = [(key, value, span) for key, values in scene["aspects"].items()
                 for value in values for span in positions(prompt, value)]
        eligible = []
        for key, value, (start, end) in spans:
            if categories.strip() == "auto" and key in STRUCTURAL:
                continue
            if categories.strip() != "auto" and not all_keys and not coherent and key not in selected:
                continue
            if len(positions(prompt, value)) != 1 or len(value) > 300:
                continue
            if any((k != key or v != value) and a < end and b > start for k, v, (a, b) in spans):
                continue
            contexts = sorted(anchors(scene, key))
            guards = tuple(tuple(sorted(norm(v) for v in scene["aspects"].get(k, ())))
                           for k in ("time", "weather", "medium", "subject_count", "period") if k != key)
            slot_key, family = key, key
            if coherent:
                plan = coherent_slot(scene, key, value, contexts)
                if plan is None:
                    continue
                slot_key, family, extra_guard, contexts = plan
                # An accessory cannot be swapped if it is also mentioned elsewhere in the prompt, e.g. in an action.
                if family == "wardrobe" and len(re.findall(GARMENTS[slot_key], prompt, re.I)) != 1:
                    continue
                guards = guards + extra_guard
            for context in contexts:
                variants = pools[scene["profile"], slot_key, guards, context]
                item = variants.setdefault(norm(value), [value, 0, scene["id"]])
                item[1] += 1
            eligible.append((key, slot_key, family, value, start, end, guards, contexts))
        uses[scene["id"]] = eligible
    rows = []
    for scene in scenes:
        prompt = scene["prompt"]
        slots = []
        for key, slot_key, family, value, start, end, guards, contexts in uses[scene["id"]]:
            candidates = {}
            for context in contexts:
                group = pools[scene["profile"], slot_key, guards, context]
                original_count = group[norm(value)][1]
                if original_count < minimum:
                    continue
                for token, (alternative, count, source_id) in group.items():
                    if token == norm(value) or count < minimum or not compatible_form(value, alternative):
                        continue
                    if positions(prompt, alternative):
                        continue
                    # Keep a witness for the link, preferring its best-supported shared context.
                    support = min(original_count, count)
                    if token not in candidates or candidates[token]["support"] < support:
                        candidates[token] = dict(value=alternative, context=context, support=support, source=source_id)
            if candidates:
                slots.append(dict(category=key, family=family, original=value, start=start, end=end,
                                  options=[candidates[t] for t in sorted(candidates)]))
        rows.append(dict(id=scene["id"], prompt=prompt, aspects=scene["aspects"], contexts=scene["contexts"],
                         compatibility=scene.get("compatibility", {}), slots=slots))
    return rows


# The embedded data uses strings, integers, lists, and dictionaries only.
# Index notation avoids collisions with Jinja method names such as 'items'.
BODY = """{%- set row = records | random -%}
{%- if row['slots'] and ((range(100) | random) < chance) -%}
    {%- set slot = row['slots'] | random -%}
    {%- set opt = slot['options'] | random -%}
    {{- row['prompt'][:slot['start']] ~ opt['value'] ~ row['prompt'][slot['end']:] -}}
{%- else -%}
    {{- row['prompt'] -}}
{%- endif -%}"""

MIX_BODY = """{%- set row = records | random -%}
{%- set picked = namespace(slots=[], families=[], values=[]) -%}
{%- set candidates = namespace(remaining=row['slots'] | list) -%}
{%- for i in range(row['slots'] | length) -%}
    {%- set slot = candidates.remaining | random -%}
    {%- set candidates.remaining = candidates.remaining | reject('equalto', slot) | list -%}
    {%- if picked.slots | length < limit and slot['family'] not in picked.families and ((range(100) | random) < chance) -%}
        {%- set opt = slot['options'] | random -%}
        {%- if opt['value'] not in picked.values -%}
            {%- set picked.slots = picked.slots + [[slot['start'], slot['end'], opt['value']]] -%}
            {%- set picked.families = picked.families + [slot['family']] -%}
            {%- set picked.values = picked.values + [opt['value']] -%}
        {%- endif -%}
    {%- endif -%}
{%- endfor -%}
{%- set out = namespace(cursor=0) -%}
{%- for start, end, replacement in picked.slots | sort(attribute='0') -%}
    {{- row['prompt'][out.cursor:start] ~ replacement -}}
    {%- set out.cursor = end -%}
{%- endfor -%}
{{- row['prompt'][out.cursor:] -}}"""


def template_text(rows, chance, limit=1):
    if not rows:
        raise ValueError("The selected profile has no approved scenes. Record or approve a scene first.")
    parameters = "{% set chance = " + str(int(chance)) + " -%}\n"
    if limit > 1:
        parameters += "{% set limit = " + str(int(limit)) + " -%}\n"
    # repr preserves backslashes and control characters inside Jinja string literals.
    return "{% set records = " + repr(rows) + " -%}\n" + parameters + (MIX_BODY if limit > 1 else BODY)


@lru_cache(maxsize=2)
def render_template(mix):
    env = Environment(undefined=StrictUndefined, autoescape=False)

    @pass_context
    def seeded_choice(context, values):
        return context["rng"].choice(values)

    env.filters["random"] = seeded_choice
    return env.from_string(MIX_BODY if mix else BODY)


def render_row(row, chance, rng, limit=1):
    return render_catalog([row], chance, rng, limit)


def render_catalog(rows, chance, rng, limit=1):
    return render_template(limit > 1).render(records=rows, chance=chance, limit=limit, rng=rng)


def describe_links(row):
    return [{"category": slot["category"], "from": slot["original"], "alternatives": slot["options"]}
            for slot in row["slots"]]


def choose_examples(scenes, idea, n, seed, memory_chance, minimum):
    rng = random.Random(seed)
    if not scenes or not n or rng.randrange(100) >= memory_chance:
        return []
    def terms(text):
        return {w for w in re.findall(r"[^\W_]+", text.casefold()) if len(w) > 3}
    query = terms(idea)
    ranked = sorted(scenes, key=lambda s: (len(query & terms(s["prompt"] + " " + s["scene"])), rng.random()), reverse=True)
    examples = []
    # Sample from a small relevant pool so the highest-scoring scene does not always win.
    pool = ranked[:max(5, n * 3)] if query else ranked
    selected = rng.sample(pool, min(n, len(pool)))
    rows = {r["id"]: r for r in compile_rows(scenes, "coherent", minimum)}
    for source in selected:
        row = rows[source["id"]]
        text = render_row(row, 50, rng)
        if text == row["prompt"] and source["scene"]:
            text = source["scene"]
        elif text.count(",") >= 3 and not re.search(r"[.!?](?:\s|$)", text):
            text = "The scene includes " + text.rstrip(" ,") + "."
        examples.append(textwrap.shorten(text, width=850, placeholder=" …"))
    return examples

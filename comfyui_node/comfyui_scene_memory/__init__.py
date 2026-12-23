"""Scene Memory nodes for a local ComfyUI installation."""

import json
import random
import logging
import urllib.error
import urllib.request
from pathlib import Path

import folder_paths

from . import limits
from .catalog import live_catalog
from .family_guides import guide_for
from .library import Library, PROFILES, SETTING_TYPES, WARDROBE_TYPES, parse_response
from .remix import DEFAULT_SWAPS, choose_examples, compile_rows, describe_links, render_row, template_text
from .references import select_references, reference_instructions

CATEGORY = "prompt/Scene Memory"
OLLAMA_URL = "http://127.0.0.1:11434"
TEXT = ("STRING", {"forceInput": True})
SEED = ("INT", {"default": 1, "min": 0, "max": 0xffffffffffffffff})
MINIMUM = ("INT", {"default": 2, "min": 1, "max": 1000})
CHANCE = ("INT", {"default": 40, "min": 0, "max": 100})
SWAPS = ("STRING", {"default": DEFAULT_SWAPS})
PROFILES_INPUT = (PROFILES,)
TARGET_GUIDES = {
    "General still": "Write one visual still in descriptive language.",
    "Anima": "Write lowercase Danbooru-style tags separated by commas, using spaces instead of underscores (score tags keep theirs). "
             "Order them: exactly one safety tag, chosen from safe, sensitive, nsfw, explicit to match the content level of the request "
             "(safe = clean scene; sensitive = revealing or suggestive, clothed or in underwear; nsfw = nudity, panties or underwear shown on purpose, or a sexual pose; explicit = sex acts or genitals). Use safe unless the request asks for more. Then "
             "then who is in it: 1girl for a woman, 1boy for a man, 2girls, 2boys, '1girl, 1boy' or 2others for two people, 1other only when nothing suggests a man or a woman, or no humans when there are no people; "
             "then the character and series as plain tags when supplied by the request or character sheet; "
             "then an artist only when the request names one, written with @ in front (@ is for artists only); "
             "then appearance, clothing, action, setting, framing and lighting. "
             "End with one or two plain sentences saying where things are and who wears or holds what. "
             "Keep the genders the request names: two women are 2girls, yuri, with no 1boy, hetero or male tags. "
             "Use solo only with exactly one person, never beside 1boy, 2girls or any partner. "
             "Always: no school uniforms, school settings, students or teacher roles.",
    "Krea 2": guide_for("Krea 2"),
    "MOSS-Image": guide_for("MOSS-Image"),
    "Wan 2.2": "Write a single continuous shot with a starting frame, one main action, its visible endpoint, and camera behavior.",
    "Other video": "Write one shot. Describe the starting composition, subject movement over time, and the camera.",
}
POSE_RULE = (
    "Keep every pose, body position, camera angle, framing and composition detail the request states. "
    "Write each one as tags, and add one short sentence for spatial relations (what is left or right, in front or behind, "
    "which way the head, legs and camera face). Never drop, merge, soften or generalize them. "
    "Go over the word limit rather than drop one.\n"
)
PROSE_POSE_RULE = POSE_RULE.replace(
    "Write each one as tags, and add one short sentence for spatial relations (what is left or right, in front or behind, "
    "which way the head, legs and camera face).",
    "Write each one as plain descriptive words in a sentence, and say the spatial relations in words (what is left or right, in front or behind, "
    "which way the head, legs and camera face).")


def pose_rule(profile):
    """Tags for Anima only; every other family (prose, general, video) gets sentences."""
    return POSE_RULE if profile == "Anima" else PROSE_POSE_RULE
ANIMA_EXAMPLES = (
    "Examples of the style. Never copy their content.\n"
    "Request: an adult woman reading in a cafe\n"
    "prompt: safe, 1girl, solo, adult woman, mature female, sitting, reading, open book, coffee cup, cardigan, cafe, window, afternoon. "
    "The woman sits at a small table by the window and holds the book in both hands.\n"
    "Request: an adult woman watering plants, by the artist mira vale\n"
    "prompt: safe, 1girl, solo, adult woman, mature female, @mira vale, gardener, apron, watering can, potted plants, greenhouse, warm light\n"
    "Request: Captain Ilse from Harbor Nine at a map table\n"
    "prompt: safe, 1girl, solo, adult woman, mature female, captain ilse, harbor nine, long coat, leaning forward, map, table, lamp light, looking at viewer. "
    "Captain Ilse leans over a map on the table and looks up at the viewer.\n"
    "Request: an adult woman with a blonde ponytail at a night market, camera in front of her\n"
    "prompt: safe, 1girl, solo, adult woman, mature female, blonde hair, ponytail, night market, lantern light, standing, jacket, looking at viewer, front view, upper body. "
    "The woman faces the camera, and the lanterns hang behind her.\n"
)
# The prompt-only writer also answers a "rating".
RATING_ASK = ('Return one JSON object with the complete positive "prompt" string and a "rating": one of '
              + ', '.join(limits.RATINGS) + ', the content level the prompt shows. '
              'Use safe unless the request asks for more. ')
WRITER_SCHEMA = {
    "type": "object",
    "properties": {
        "prompt": {"type": "string"}, "scene": {"type": "string"},
        "aspects": {"type": "array", "minItems": 4, "maxItems": 18, "items": {
            "type": "object", "properties": {"category": {"type": "string"}, "excerpt": {"type": "string"}},
            "required": ["category", "excerpt"], "additionalProperties": False,
        }},
        "contexts": {"type": "array", "items": {"type": "string"}, "minItems": 2, "maxItems": 3},
        "setting_type": {"type": "string", "enum": list(SETTING_TYPES)},
        "wardrobe_type": {"type": "string", "enum": list(WARDROBE_TYPES)},
    },
    "required": ["prompt", "scene", "aspects", "contexts", "setting_type", "wardrobe_type"], "additionalProperties": False,
}


SEX_NUDITY = ("Adult scene rule: when the request itself is an adult scene, follow the request. Every person in it is clearly "
              "an adult. Do not add anything the request does not state.")
HEAD_COUNT = ("Head count rule: count the people the scene shows and write the matching count tags first: solo and 1girl for one woman alone; 1girl, 1boy for a woman and a man; 2girls, 1boy and so on for more. Never write solo when anyone else is in the scene, and never add a count tag for a person who is not there.")
MOMENT_RULE = ("Moment rule: set moment to event only for an important moment that needs the whole room in the picture: a kiss, a hug, people resting together, or a big action. Otherwise set it to talk. For talk, write the character alone (solo), standing, knees-up (cowboy shot), facing the viewer, simple background, white background, with no room or furniture tags. For event, write the whole scene in the room the request describes.")
EVENT_RULE = ("Event framing rule: the people fill the frame (close or medium shot, never a small figure in a wide room); the room is only its "
              "lighting, furniture and mood. Keep the pose and position the request states exactly (sitting, lying, kneeling, leaning, "
              "standing, who is on what, e.g. sitting on a table is on the table, not beside it); never change them. When the request has a View line, draw that view: a first-person "
              "(POV) view shows what the viewer sees from their own eyes, never the viewer's face, only hands or arms when they would be visible.")


def library():
    return Library(Path(folder_paths.get_user_directory()) / "scene_memory" / "library.sqlite3")


def scene_direction(idea, profile, seed):
    if idea.strip():
        return idea.strip()
    outlines = [row['scene'] for row in library().approved(profile) if row.get('scene')]
    if not outlines:
        outlines = [
            'An adult botanist ties a loose stem to a support in a rain-streaked greenhouse.',
            'An adult ferry attendant collects the last mooring rope under the dock lamp.',
            'An adult ceramicist turns a glazed bowl to inspect its rim by a studio window.',
        ]
    return ('Invent a fresh adult character and scene. Use this outline for loose inspiration only: '
            + random.Random(seed).choice(outlines))


class LiveLibrary:
    CATEGORY = CATEGORY

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        # The database can change outside the current graph. The recorder also
        # needs one receipt per delivery, even when an upstream text is repeated.
        return float("nan")


class WriterBrief(LiveLibrary):
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "idea": ("STRING", {"multiline": True, "default": "Invent a distinctive adult character and a scene with one clear action."}),
            "profile": PROFILES_INPUT, "seed": SEED,
            "memory_chance": ("INT", {"default": 30, "min": 0, "max": 100}),
            "max_examples": ("INT", {"default": 1, "min": 0, "max": 3}),
            "reference_scope": (["all profiles", "selected profile"],),
        }, 'optional': {'checkpoint': ('STRING', {'default': ''})}}

    RETURN_TYPES = ("STRING", "STRING", "STRING")
    RETURN_NAMES = ("writer_brief", "examples_only", "profile")
    FUNCTION = "build"

    def build(self, idea, profile, seed, memory_chance, max_examples, reference_scope, guidance_override=None, checkpoint='', settings_override=None, context_override=None, prompt_only=False, faithful=False, worked_examples=False, *, sheet_text=None, look_text=None):
        from .routing import validate_scene
        from .feedback import Feedback, WORDS, score_prefix
        from .examples_retrieval import block, WORKED_MARK
        feedback = Feedback(folder_paths.get_user_directory())
        idea = scene_direction(idea, profile, seed)
        settings = settings_override or feedback.settings(profile)
        from .recipe_planner import writer_hints
        hints = '' if faithful else writer_hints(profile,checkpoint,idea)
        context = context_override if context_override is not None else feedback.retrieve_context(profile,idea,checkpoint,max(512,settings['context_tokens']-settings['output_tokens']-3500-len(hints.encode())))
        curated = []
        for entry in [] if faithful else context['examples']:
            try:
                validate_scene(entry['prompt'])
                curated.append(entry)
            except ValueError:
                pass
        scenes = library().approved(profile if reference_scope == "selected profile" else None)
        examples = [] if curated or faithful else choose_examples(scenes, idea, max_examples, seed, memory_chance, 2)
        instructions = (
            f"Create one original scene for {profile}. {TARGET_GUIDES[profile]}\n"
            "Answer with one JSON object. Put the complete positive prompt in \"prompt\" and a short standalone "
            "plain-language description of the same scene in \"scene\". In \"aspects\", label the meaningful parts "
            "of the prompt as an array of objects with category and excerpt fields. Each excerpt must be a verbatim, "
            "non-overlapping excerpt from the prompt, including its original case. Label what is present. Consider named identity, "
            "adult character, role, appearance, hair, outfit pieces, jewelry, eyewear, hat, other accessories, handheld props, "
            "specific setting, set dressing, action, pose, weather, time, period, framing, angle, lighting, palette and medium. "
            "Give each outfit piece or accessory its own short excerpt. Label the exact place as setting and avoid putting "
            "its name into other excerpts. Use a new category where useful. Give two or three reusable contexts such as "
            "ferry commute or ceramics workshop, plus setting_type and wardrobe_type. Pick one framing only when the request gives none. Keep the action and "
            "clothes consistent with the character and setting. " + pose_rule(profile) +
            f"Use up to {WORDS[settings['detail']]} words in the positive prompt.\n"
        )
        if prompt_only:
            instructions = (
                f"Create one original scene for {profile}. {TARGET_GUIDES[profile]}\n"
                + RATING_ASK +
                "Describe one coherent action, a specific place, props that fit the character, "
                "one framing unless the request gives one, and motivated lighting. Preserve the requested details. "
                "Choose clothing that fits the scene for unnamed characters when the request leaves it open. "
                + pose_rule(profile) + f"Use up to {WORDS[settings['detail']]} words.\n"
            )
        if faithful:
            instructions = (
                f"Turn the request below into one image prompt for {profile}. {TARGET_GUIDES[profile]}\n"
                + RATING_ASK +
                "Rewrite faithfully. Keep every detail the request states. Do not add people, characters, artists, "
                "brands or objects it does not mention. "
                "Call named characters by name. "
                "Add no details beyond the request and the character sheet. " + pose_rule(profile) +
                f"Use up to {WORDS[settings['detail']]} words, and far fewer for a short request.\n"
            ) + (ANIMA_EXAMPLES if profile == 'Anima' else '')
        if scenes and not faithful:
            counts = {}
            for s in scenes:
                for key in s["aspects"]:
                    counts[key] = counts.get(key, 0) + 1
            known = sorted(counts, key=lambda k: (-counts[k], k))[:24]
            if known:
                instructions += "Established aspect labels: " + ", ".join(known) + ".\n"
        if examples:
            instructions += "\nPast scenes for loose inspiration. Invent a fresh composition.\n"
            instructions += "\n\n".join(examples) + "\n"
        from .writer_preview import guidance_for
        instructions += hints
        if worked_examples:  # the nearest training examples of this family (examples_retrieval); '' when there are none
            instructions += WORKED_MARK
        guidance = '\n'.join(row['text'] for row in context['guidance'])
        if guidance_override:
            guidance += '\nCurrent request guidance takes precedence for this draft:\n' + guidance_override.strip()
        if guidance:
            instructions += "\nUser's writing guidance, broad scope first and specific scope last. Later applicable guidance wins on conflicts:\n" + guidance + "\n"
        scores = score_prefix(settings.get('score_prefix', '')) if profile == 'Anima' else []
        style = {}
        if profile == 'Anima' and checkpoint:
            from . import model_settings
            known = model_settings.load(folder_paths.get_user_directory())
            style = (known.model(checkpoint) or {}).get('prompt_style', {})
            if text := known.style_text(checkpoint, quality=not prompt_only):
                # The render model is picked before the brief is written, so its style is known here.
                instructions += f"\nPrompt style for the render model {checkpoint}: {text}.\n"
        if profile == 'Anima':
            # The preview adds these itself; the workflow nodes rely on the model.
            tags = style.get('quality_tags') or [*scores, 'masterpiece', 'best quality']
            instructions += ('\nDo not write quality or score tags; they are added for you.\n' if prompt_only else
                             '\nBegin the positive prompt with these exact quality tags: ' + ', '.join(tags) + '.\n')
        instructions += '\n' + SEX_NUDITY + '\n' + HEAD_COUNT + '\n'
        if settings.get('moment'):
            instructions += MOMENT_RULE + '\n'
            if settings['moment'] in ('talk', 'event'):
                instructions += f"The moment for this turn is {settings['moment']}: set moment to {settings['moment']} and write the prompt in that style.\n"
                if settings['moment'] == 'event':
                    instructions += EVENT_RULE + '\n'
        instructions += ("For every named character, use only appearance and outfit details from the request or character sheet. "
                         "Leave any unsupported details unspecified.\n")
        if sheet_text is None:
            from .characters import load_characters, sheet_for
            sheet_text = sheet_for(idea, load_characters(folder_paths.get_user_directory()))
        from .style_wire import LOOK_RULE
        look_part = f"\n{LOOK_RULE}\n{look_text.strip()}\n" if look_text and look_text.strip() else ''  # the <<LOOK>> slot

        # A chat scene (the bridge sends a moment): its own brief, from WRITER_PROMPT.md, without worked examples.
        chat = None
        if profile == 'Anima' and faithful and prompt_only and settings.get('moment') in ('talk', 'event'):
            from . import chat_prompt
            copy = chat_prompt.builtin(EVENT_RULE, RATING_ASK, SEX_NUDITY)
            chat = chat_prompt.load(copy)
            fixed = chat_prompt.fixed_lines(TARGET_GUIDES['Anima'], style, guidance)
            worked_examples = False

        def assemble(count):
            plain = limits.plain_quotes  # for the card, sheet and request text only, never the fixed instructions
            if chat:
                return chat_prompt.compose(chat, settings['moment'], WORDS[settings['detail']], fixed, plain(idea),
                                           plain(sheet_text), plain(look_text or ''))
            text = '' if count == 0 else block(idea, profile, 'write', count)
            return (instructions.replace(WORKED_MARK, text) + reference_instructions(curated) + plain(sheet_text)
                    + plain(look_part) + "\nRequested idea:\n" + plain(idea.strip()))

        def too_long(text):
            return limits.token_estimate(text) + settings['output_tokens'] + 256 > settings['context_tokens']
        count = 3  # worked examples are dropped one at a time before the brief is refused
        brief = assemble(count if worked_examples else 0)
        if chat and too_long(brief) and chat != copy:
            logging.getLogger(__name__).warning('WRITER_PROMPT.md is too long for the writer: the built-in text is used.')
            chat = copy
            brief = assemble(0)
        while worked_examples and count > 0 and too_long(brief):
            count -= 1
            brief = assemble(count)
        if too_long(brief) and sheet_text:  # then the character sheet is shortened; the request is never cut
            over = limits.token_estimate(brief) + settings['output_tokens'] + 256 - settings['context_tokens']
            sheet = sheet_text.encode()
            sheet_text = sheet[:max(0, len(sheet) - 2 * over - 8)].decode('utf-8', 'ignore').rstrip() + '\n'
            brief = assemble(count)
        if too_long(brief):
            raise ValueError('Input exceeds the conservative context budget. Increase context or shorten guidance/idea.')
        if checkpoint:
            from .render_profiles import profiles
            matches = [row['id'] for row in profiles() if row['enabled'] and row['family']==profile and row['checkpoint']==checkpoint]
            if len(matches)==1:
                settings = {**settings,'render_profile':matches[0]}
        if prompt_only:
            settings = {**settings, 'prompt_only':True}
        if chat:
            settings = {**settings, 'chat_brief':True}
        brief = 'SceneMemorySettings ' + json.dumps(settings) + '\n' + brief
        return brief, "\n\n".join(entry["prompt"] for entry in curated) if curated else "\n\n".join(examples), profile


class LocalWriter:
    CATEGORY = CATEGORY
    FUNCTION = "write"
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("response",)

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "model": ("STRING", {"default": "qwen3.5:9b"}),
            "seed": SEED,
            "device": (["CPU only", "Ollama default"],),
            "residency": (["5 minutes", "unload after response", "keep loaded"],),
            "context_tokens": ("INT", {"default": 16384, "min": 1024, "max": 65536, "step": 512}),
            "writer_brief": TEXT,
        }}

    def write(self, writer_brief, model, seed, device, residency, context_tokens, output_tokens=1500, progress=None):
        from .writer_runtime import INFERENCE_LOCK
        with INFERENCE_LOCK:
            return self._write(writer_brief,model,seed,device,residency,context_tokens,output_tokens,progress)

    def _write(self, writer_brief, model, seed, device, residency, context_tokens, output_tokens=1500, progress=None):
        payload = self.payload(writer_brief, model, seed, device, context_tokens, output_tokens)
        from .feedback import DEFAULTS
        payload.update(stream=True, keep_alive={"5 minutes": "5m", "unload after response": 0, "keep loaded": -1}[residency])
        return (self.request("/api/chat", payload, progress, DEFAULTS['thinking_tokens'])["message"]["content"],)

    @staticmethod
    def payload(writer_brief, model, seed, device, context_tokens, output_tokens=1500):
        prompt_only = moment = chat = False
        if writer_brief.startswith('SceneMemorySettings '):
            header, writer_brief = writer_brief.split('\n',1)
            settings = json.loads(header[len('SceneMemorySettings '):])
            context_tokens, output_tokens = settings['context_tokens'],settings['output_tokens']
            prompt_only = settings.get('prompt_only', False)
            moment = settings.get('moment', False)
            chat = settings.get('chat_brief', False)
        if limits.token_estimate(writer_brief) + output_tokens + 256 > context_tokens:
            raise ValueError('Writer input exceeds context budget. Increase context or shorten the input.')
        opts = dict(seed=seed % 2147483647, num_ctx=context_tokens, num_predict=output_tokens)
        if device == "CPU only":
            opts["num_gpu"] = 0
        # maxLength: the grammar ends the string, so a tag-repeat loop cannot run to num_predict and cut the JSON off.
        fields = {"prompt":{"type":"string","maxLength":limits.PROMPT_CAP},
                  "rating":{"type":"string","enum":list(limits.RATINGS)}}  # after the prompt, so it describes what was written
        if chat:  # required, or the writer often closes its answer right after the tags
            fields = {"prompt":fields["prompt"],
                      "sentences":{"type":"string","minLength":limits.SENTENCES_MIN,"maxLength":limits.SENTENCES_CAP},
                      "rating":fields["rating"]}
        if moment:  # first, so the model decides talk or event before it writes the prompt
            fields = {"moment":{"type":"string","enum":["talk","event"]}, **fields}
        schema = {"type":"object","properties":fields,"required":list(fields),
                  "additionalProperties":False} if prompt_only else WRITER_SCHEMA
        return {"model": model.strip(), "messages": [{"role": "user", "content": writer_brief}],
                "format": schema, "options": opts}

    @staticmethod
    def request(path, payload, progress=None, thinking_budget=None):
        """One Ollama call. Streams when asked for progress or a thinking cap: after thinking_budget thinking
        pieces with no answer yet, stop reading and force the answer through /api/generate."""
        def post(route, body):
            return urllib.request.urlopen(urllib.request.Request(OLLAMA_URL + route, data=json.dumps(body).encode(),
                                          headers={"Content-Type": "application/json"}), timeout=600)
        first = payload
        if thinking_budget:
            options = payload["options"]
            first = {**payload, "options": {**options, "num_predict": options["num_predict"] + thinking_budget}}
        try:
            with post(path, first) as reply:
                if progress is None and not thinking_budget:
                    return json.load(reply)
                pieces, thoughts, written = [], [], 0
                for line in reply:
                    event = json.loads(line)
                    if event.get('error'):
                        raise RuntimeError(str(event['error']))
                    message = event.get('message', {})
                    if message.get('thinking'):
                        thoughts.append(message['thinking'])
                    text = message.get('content', '')
                    if text:
                        pieces.append(text)
                        written += len(text)
                        if progress:
                            progress(written)
                    if thinking_budget and len(thoughts) >= thinking_budget and not pieces:
                        break
                    if event.get('done'):
                        return {'message': {'content': ''.join(pieces)}}
                else:
                    raise RuntimeError('Ollama closed the response before finishing the draft.')
            from .writer_runtime import forced_answer
            with post("/api/generate", forced_answer(payload, ''.join(thoughts))) as final:
                text = json.load(final)['response']
            if progress:
                progress(len(text))
            return {'message': {'content': text}}
        except urllib.error.HTTPError as err:
            reason = err.read().decode(errors="replace")
            raise RuntimeError(f"Local Ollama returned HTTP {err.code}: {reason}") from err
        except (urllib.error.URLError, TimeoutError) as err:
            raise RuntimeError("Could not reach local Ollama on port 11434 or the request timed out.") from err


class CatalogBatch(LiveLibrary):
    """Write one scene per request and commit each response before going on."""
    OUTPUT_NODE = True
    FUNCTION = "write_batch"
    RETURN_TYPES = ()

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            **WriterBrief.INPUT_TYPES()["required"],
            **{k: v for k, v in LocalWriter.INPUT_TYPES()["required"].items() if k not in {"writer_brief", "seed"}},
            "learning": (["learn automatically", "hold for review"],),
            "scene_count": ("INT", {"default": 30, "min": 1, "max": 100}),
            "remix_chance": CHANCE, "max_swaps": ("INT", {"default": 2, "min": 1, "max": 3}),
        }}

    def write_batch(self, idea, profile, seed, memory_chance, max_examples, reference_scope,
                    model, device, residency, context_tokens, learning, scene_count, remix_chance, max_swaps):
        from comfy.model_management import throw_exception_if_processing_interrupted
        from comfy.utils import ProgressBar

        receipts = []
        invalid = []
        rng = random.Random(seed)
        writer = LocalWriter()
        archive = library()
        progress = ProgressBar(scene_count)
        keep = "5 minutes" if residency == "unload after response" else residency
        attempted = False
        try:
            for index in range(scene_count):
                throw_exception_if_processing_interrupted()
                scene_seed = rng.getrandbits(63)
                brief, _, _ = WriterBrief().build(idea, profile, scene_seed, memory_chance, max_examples, reference_scope)
                attempted = True
                raw, = writer.write(brief, model, scene_seed, device, keep, context_tokens)
                from .routing import validate_scene
                receipt, scene, _ = archive.record(raw, profile, learning == "learn automatically", brief, validate_scene)
                (receipts if scene else invalid).append(receipt)
                progress.update_absolute(index + 1)
        finally:
            archive.save_writer_batch(profile, receipts)
            if attempted and residency == "unload after response":
                try:
                    writer.request("/api/generate", {"model": model.strip(), "keep_alive": 0, "stream": False})
                except RuntimeError as exc:
                    logging.warning("Scene Memory could not unload Ollama: %s", exc)
            _, path = live_catalog(archive, profile, remix_chance, max_swaps)
        message = f"Archived {len(receipts)} usable responses. Invalid receipts: {invalid or 'none'}. Catalog: {path or 'empty'}"
        return {"ui": {"text": [message]}, "result": ()}


class Record(LiveLibrary):
    FUNCTION = "record"
    OUTPUT_NODE = True
    RETURN_TYPES = ("STRING", "INT", "STRING")
    RETURN_NAMES = ("positive_prompt", "receipt_id", "status")

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"response": TEXT, "profile": PROFILES_INPUT,
                             "learning": (["learn automatically", "hold for review"],)},
                "optional": {"writer_brief": TEXT, "profile_from_brief": TEXT}}

    def record(self, response, profile, learning, writer_brief="", profile_from_brief=""):
        profile = profile_from_brief or profile
        if profile not in PROFILES:
            raise ValueError(f"Unknown scene profile {profile!r}")
        from .routing import validate_scene
        render_profile = None
        if writer_brief.startswith('SceneMemorySettings '):
            settings = writer_brief.split('\n',1)[0].split(' ',1)[1]
            try:
                render_profile = json.loads(settings).get('render_profile')
            except (ValueError, AttributeError):
                pass
        receipt, scene, note = library().record(response, profile, learning == "learn automatically", writer_brief, validate_scene,
                                               render_profile=render_profile)
        if scene is None:
            raise ValueError(f"Archived as response {receipt}. {note} Inspect it in Scene Memory Review.")
        return scene["prompt"], receipt, f"Response {receipt}. {note}"


class Remix(LiveLibrary):
    FUNCTION = "generate"
    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("positive_prompt", "source_and_links")

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"profile": PROFILES_INPUT, "seed": SEED,
                             "swap_chance": CHANCE, "min_distinct_scenes": MINIMUM, "swap_categories": SWAPS}}

    def generate(self, profile, seed, swap_chance, min_distinct_scenes, swap_categories):
        rows = compile_rows(library().approved(profile), swap_categories, min_distinct_scenes)
        if not rows:
            raise ValueError(f"No approved scenes for {profile}. Record a response or approve a held scene.")
        rng = random.Random(seed)
        row = rng.choice(rows)
        prompt = render_row(row, swap_chance, rng)
        trace = dict(source_scene_id=row["id"], original=row["prompt"], changed=prompt != row["prompt"],
                     available_links=describe_links(row))
        return prompt, json.dumps(trace, ensure_ascii=False, indent=2)


class Export(LiveLibrary):
    FUNCTION = "export"
    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("template_code", "saved_file")
    OUTPUT_NODE = True

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"profile": PROFILES_INPUT, "swap_chance": CHANCE,
                             "min_distinct_scenes": MINIMUM, "swap_categories": SWAPS,
                             "save_snapshot": ("BOOLEAN", {"default": False})}}

    def export(self, profile, swap_chance, min_distinct_scenes, swap_categories, save_snapshot):
        import hashlib
        import os
        import tempfile
        rows = compile_rows(library().approved(profile), swap_categories, min_distinct_scenes)
        code = template_text(rows, swap_chance)
        path = ""
        if save_snapshot:
            directory = Path(folder_paths.get_output_directory()) / "scene_memory"
            directory.mkdir(parents=True, exist_ok=True)
            digest = hashlib.sha256(code.encode()).hexdigest()[:16]
            target = directory / f"{profile.replace(' ', '_')}-{digest}.jinja"
            if not target.exists():
                with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory, delete=False) as f:
                    temp = Path(f.name)
                    try:
                        f.write(code)
                    except BaseException:
                        f.close()
                        temp.unlink(missing_ok=True)
                        raise
                try:
                    os.replace(temp, target)
                finally:
                    temp.unlink(missing_ok=True)
            path = str(target)
        return code, path


class Review(LiveLibrary):
    FUNCTION = "review"
    OUTPUT_NODE = True
    RETURN_TYPES = ("STRING", "STRING", "STRING")
    RETURN_NAMES = ("library_report", "original_response", "recorded_positive_prompt")

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"receipt_id": ("INT", {"default": 0, "min": 0, "max": 0x7fffffff}),
                             "action": (["inspect", "approve", "exclude"],)}}

    def review(self, receipt_id, action):
        report, original = library().review(receipt_id, action)
        scene, _ = parse_response(original)
        return report, original, scene["prompt"] if scene else ""


NODE_CLASS_MAPPINGS = {
    "SceneMemoryBrief": WriterBrief, "SceneMemoryOllama": LocalWriter, "SceneMemoryRecord": Record,
    "SceneMemoryRemix": Remix, "SceneMemoryExport": Export, "SceneMemoryReview": Review,
    "SceneMemoryCatalogBatch": CatalogBatch,
}
from .recipe_planner import PlanScene
NODE_CLASS_MAPPINGS['SceneMemoryPlanScene'] = PlanScene
from .render_profiles import RecipeCheckpoint
NODE_CLASS_MAPPINGS['SceneMemoryRecipeCheckpoint'] = RecipeCheckpoint
NODE_DISPLAY_NAME_MAPPINGS = {
    "SceneMemoryBrief": "Scene Memory · Writer Brief", "SceneMemoryOllama": "Scene Memory · Local Ollama Writer",
    "SceneMemoryRecord": "Scene Memory · Record", "SceneMemoryRemix": "Scene Memory · Remix",
    "SceneMemoryExport": "Scene Memory · Export Jinja", "SceneMemoryReview": "Scene Memory · Review",
    "SceneMemoryCatalogBatch": "Scene Memory · Write Scene Catalog",
}
NODE_DISPLAY_NAME_MAPPINGS.update({
    'SceneMemoryPlanScene':'Scene Memory · Plan validated recipe',
    'SceneMemoryRecipeCheckpoint':'Scene Memory · Load recipe checkpoint',
})

from .routing import Route, TrackedSave, TrackedVideo, PromptSource, Variation, register_routes
WEB_DIRECTORY = "./web"


class RecordWhenUsed(Record):
    OUTPUT_NODE = False


NODE_CLASS_MAPPINGS.update(SceneMemoryRouteLoRA=Route, SceneMemoryTrackedSave=TrackedSave,
                           SceneMemoryTrackedVideo=TrackedVideo,
                           SceneMemoryVariation=Variation,
                           SceneMemoryPromptSource=PromptSource, SceneMemoryRecordWhenUsed=RecordWhenUsed)
NODE_DISPLAY_NAME_MAPPINGS.update(SceneMemoryRouteLoRA="Scene Memory · Route LoRAs",
                                  SceneMemoryTrackedSave="Scene Memory · Save Rated Image",
                                  SceneMemoryTrackedVideo="Scene Memory · Save Rated Video",
                                  SceneMemoryVariation="Scene Memory · Variation Roll",
                                  SceneMemoryPromptSource="Scene Memory · Prompt Source",
                                  SceneMemoryRecordWhenUsed="Scene Memory · Record When Used")
register_routes()

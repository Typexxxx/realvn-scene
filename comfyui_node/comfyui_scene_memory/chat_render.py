"""One request in, a queued image out, through the Writer's own routes."""
import asyncio
import json
import logging
import random
import re
import sqlite3
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

import aiohttp
import folder_paths
from aiohttp import web

from . import characters, limits, model_settings, reference_jobs
from . import render_profiles, style_wire, workflow_controls
from .chat_prompt import SEX_TERMS  # the sex terms are kept once, there
from .style_hints import known_style_fields, style_terms
from .style_tags import TAG_STYLE_MAP

# quick = the chosen model's full workflow with every heavy stage switched off; full = today's behaviour.
# quick on Anima: the turbo model (cfg 1, 8 steps from the sheet) at about 1 MP; Krea turbo is already fast and keeps its own size.
QUICK_TURBO = 'anima-turbo-v1.2.safetensors'
QUICK_SIZE = {'width': 832, 'height': 1216}
QUICK_STAGES = {'refine': False, 'background': False, 'detail': False, 'seedvr2': 'off'}
# VN mode: a talking turn draws the character alone (portrait sprite); an event draws the whole room (wide) from the saved room picture.
SPRITE_SIZE = {'width': 832, 'height': 1216}
WIDE_SIZE = {'width': 1216, 'height': 832}
# VN: a word rule on the turn's scene text decides talk (cut-out sprite) or event (whole room), not the writer.
EVENT_WORDS = re.compile(rf'\b(?:kiss(?:es|ed|ing)?|bed|{SEX_TERMS}|thrust\w*|cowgirl|grind\w*|cuddl\w*|hug(?:s|ged|ging)?|embrac\w*'
                         r'|lying down together|lie down together|fight\w*|battle|attack\w*|punch\w*)\b', re.I)


def moment_for(text):
    scene = '\n'.join(line for line in text.splitlines() if not line.lstrip().lower().startswith('room:'))
    return 'event' if EVENT_WORDS.search(scene) else 'talk'


log = logging.getLogger(__name__)
REFERENCE_MAX_IMAGES = 8
REFERENCE_MAX_BYTES = 10 * 1024 * 1024


class Refused(Exception):
    def __init__(self, status, text):
        super().__init__(text)
        self.status, self.text = status, text


def full_profile_for(checkpoint):
    """The enabled anima-full profile that loads this model file, else None (the simple graph is used)."""
    if not checkpoint:
        return None
    return next((row for row in render_profiles.profiles()
                 if row['enabled'] and (row['id'] == 'anima-full' or row.get('workflow_profile') == 'anima-full')
                 and row['checkpoint'] == checkpoint), None)


def family_full_profile(checkpoint, family):
    """The enabled <family>-full render profile that loads this model file, else None."""
    full = f'{family}-full'
    return next((row for row in render_profiles.profiles()
                 if checkpoint and row['enabled'] and (row['id'] == full or row.get('workflow_profile') == full)
                 and row['checkpoint'] == checkpoint), None)


def moss_lock():
    """The render profile id MOSS turns are locked to (the first enabled MOSS profile by id), or ''."""
    return next((row['id'] for row in sorted(render_profiles.profiles(), key=lambda row: row['id'])
                 if row['enabled'] and row.get('family_key') == 'moss'), '')


# The families a chat turn can write and render for, with their Writer profile names. Anima and Krea 2 have Writer-profile
# templates. MOSS-Image has none (writer_profiles.BLOCKED: the generic template graph cannot load it), so a MOSS turn is
# locked to a moss-full render profile instead, which has its own smoke-tested workflow.
CHAT_PROFILES = {'anima': 'Anima', 'krea': 'Krea 2', 'moss': 'MOSS-Image'}


def available_families():
    """The chat families that can render now: Anima always (as before), the others when they have an enabled render profile."""
    enabled = {row['family_key'] for row in render_profiles.profiles() if row['enabled']}
    return {'anima', *(enabled & CHAT_PROFILES.keys())}


def selection_family(selection):
    """The family of the render profile the caller locked; Anima when it names none we know (a Writer profile choice
    and anything else keep the family Anima, as before)."""
    locked = selection.get('locked')
    row = next((row for row in render_profiles.profiles() if row['id'] == locked), None) if locked else None
    key = row.get('family_key') if row else None
    return key if key in CHAT_PROFILES else 'anima'


def full_options(selection):
    """The full-workflow controls of a request, validated. Raises Refused(400) for a bad second_model."""
    if selection.get('render_settings') is not None and not isinstance(selection['render_settings'], dict):
        raise Refused(400, 'render_settings is an object with steps, cfg, width, height, sampler and scheduler.')
    options = {key: selection[key] for key in ('render_settings', 'stages') if selection.get(key) is not None}
    if selection.get('stage_loras') is True:
        options['stage_loras'] = True
    try:
        second = workflow_controls.second_model_value(selection.get('second_model'))
    except ValueError as exc:
        raise Refused(400, str(exc)) from exc
    if second:
        options['second_model'] = second
    return options


def is_anima(profile):
    return (profile.get('family_key') or str(profile.get('family', '')).casefold()) == 'anima'


def tier_options(tier):
    """Stage overrides for a tier. Raises Refused(400) for an unknown tier; "full" changes nothing."""
    if tier == 'full':
        return {}
    if tier == 'quick':
        return {'stages': dict(QUICK_STAGES)}
    raise Refused(400, 'Tier is "quick" or "full".')


def stage_names(recipe):
    """File names of the planned LoRAs per stage ({} when the recipe has no stage plan)."""
    plan = recipe.get('stage_plan') or {}
    return {stage: [row['name'] for row in plan.get(stage, [])] for stage in ('stage1', 'stage2')} if plan else {}


def describe(profile, options, recipe=None):
    """One line for the chat: profile, model, model B and the planned LoRAs per stage when there are any."""
    second = (recipe or {}).get('second_model') or options.get('second_model')
    line = f"{profile['id']} ({profile['checkpoint']}"
    if second:
        line += f", B: {second['model']}"
    for stage, label in (('stage1', 'stage 1 LoRAs'), ('stage2', 'stage 2 LoRAs')):
        if names := stage_names(recipe or {}).get(stage):
            line += f", {label}: {', '.join(names)}"
    return line + ')'


def reference_style_for(idea):
    rows = characters.load_characters(folder_paths.get_user_directory())
    first = None
    for row in rows:
        reference = row.get('reference')
        if not isinstance(reference, dict) or not reference:
            continue
        for name in (row['name'], *row.get('aliases', [])):
            name = name.strip()
            match = re.search(r'(?<!\w)' + re.escape(name) + r'(?!\w)', idea, re.I) if name else None
            if match and (first is None or match.start() < first[0]):
                first = (match.start(), reference)
    if first is None:
        return set()
    reference = first[1]
    style = reference.get('style')
    if known_style_fields(style):
        return {key: reference[key] for key in ('style', 'style_tags') if key in reference}
    terms = style_terms(style, reference.get('art_style', ''), reference.get('style_tags', ()))
    return {'style_tags': sorted(terms)} if terms and 'style_tags' in reference else terms


def lock_target(lock):
    """(usable, render selection for the locked model or None, its family). Not usable: a LoRA or the model is gone."""
    if not set(lock['loras']) <= set(folder_paths.get_filename_list('loras')):
        return False, None, None
    identity = lock['profile']
    if not identity:  # a look without a model (nothing to hold on to but the LoRAs)
        return True, None, None
    row = next((row for row in render_profiles.profiles() if row['id'] == identity and row['enabled']), None)
    if row:
        family = row.get('family_key') or 'anima'
        return (True, {'locked': identity}, family) if family in CHAT_PROFILES else (False, None, None)
    try:  # a simple-graph picture is locked to its Writer profile
        from .writer_profiles import WriterProfiles
        writer = WriterProfiles().get(identity)
    except (KeyError, ValueError, OSError, sqlite3.Error):
        return False, None, None
    if writer['enabled'] and writer['family'] == 'Anima':
        return True, {'writer_profile': identity}, 'anima'
    return False, None, None


def style_loras(recipe):
    """The style LoRAs a recipe really loads (model A's stack and model B's), at most 5."""
    files = [row['file'] for row in recipe.get('stack', [])]
    files += [row[0] for row in (recipe.get('second_model') or {}).get('loras', [])]
    sheet = model_settings.load() if files else None
    return [file for file in dict.fromkeys(files) if sheet.lora_role(file) == 'style'][:5]


# Tag fields that say how a picture is drawn (lighting and composition say where, when and from where).
STYLE_WORD_FIELDS = {'style_family', 'shading', 'palette', 'line_weight', 'detail'}


def style_words(prompt):
    """The art-style tags of a prompt (@artist and the known style tags), comma separated, at most 200 characters."""
    kept = []
    for tag in (prompt or '').split(','):
        tag = ' '.join(tag.replace('_', ' ').split())
        if tag.startswith('@') or TAG_STYLE_MAP.get(tag.casefold(), ('',))[0] in STYLE_WORD_FIELDS:
            if tag not in kept and len(', '.join([*kept, tag])) <= 200:
                kept.append(tag)
    return ', '.join(kept)


async def make_image(call, folder, body):
    if not isinstance(body, dict):
        raise Refused(400, 'Send an idea for the image.')
    idea, seed, identity = body.get('idea'), body.get('seed'), body.get('request_id')
    if not isinstance(idea, str) or not 0 < len(idea.strip()) <= limits.IDEA_MAX_CHARS:
        raise Refused(400, f'Describe the image in 1 to {limits.IDEA_MAX_CHARS:,} characters.')
    tier = body.get('tier', 'full')
    quick = tier_options(tier)
    if seed is None:
        seed = random.randrange(2147483647)
    if type(seed) is not int or not 0 <= seed <= 2147483646:
        raise Refused(400, 'Use a nonnegative integer seed below 2147483647.')
    if identity is not None and not (isinstance(identity, str) and re.fullmatch('[0-9a-f]{32}', identity)):
        raise Refused(400, 'A request ID is 32 lowercase hexadecimal characters.')
    pinned = body.get('pinned_loras')
    if pinned is not None and not (isinstance(pinned, list) and len(pinned) <= 5
                                   and all(isinstance(alias, str) and len(alias) <= 60 for alias in pinned)):
        raise Refused(400, 'pinned_loras is a list of up to 5 LoRA names of at most 60 characters.')
    vn = body.get('vn')
    if vn is not None and not (isinstance(vn, dict) and isinstance(vn.get('room'), str) and vn['room'].strip()):
        raise Refused(400, 'vn is an object with the saved room picture: {"room": "<output-relative name>"}.')
    if vn is not None and not isinstance(vn.get('skip_talk', False), bool):
        raise Refused(400, 'vn.skip_talk is true or false.')
    if vn is not None and 'moment' in vn and vn['moment'] not in ('talk', 'event'):
        raise Refused(400, 'vn.moment is "talk" or "event".')
    looks = body.get('card_looks')
    if looks is not None and not (isinstance(looks, dict) and len(looks) <= 5 and all(
            isinstance(name, str) and isinstance(line, str) for name, line in looks.items())):
        raise Refused(400, 'card_looks is an object of up to 5 character names, each with its card look line.')
    lock = body.get('look_lock')
    if lock is not None and not (isinstance(lock, dict) and isinstance(lock.get('profile'), str)
                                 and len(lock['profile']) <= 200 and isinstance(lock.get('loras'), list)
                                 and len(lock['loras']) <= 5
                                 and all(isinstance(name, str) and len(name) <= 200 for name in lock['loras'])
                                 and isinstance(lock.get('words', ''), str) and len(lock.get('words', '')) <= 200):
        raise Refused(400, 'look_lock is {"profile": "<id>", "loras": [up to 5 LoRA files], "words": "<style tags>"}.')
    moment = (vn.get('moment') or moment_for(idea)) if vn else None  # the caller's choice wins over the word rule
    selection = body.get('render_selection')
    options = full_options(selection) if isinstance(selection, dict) else {}
    plan_stages = not (isinstance(selection, dict) and selection.get('stage_loras') is False)
    if quick and isinstance(options.get('stages', {}), dict):
        # The tier sets the defaults; stage switches the caller sent explicitly win.
        options['stages'] = {**quick['stages'], **options.get('stages', {})}
    saved = folder/f'{identity}.json' if identity else None
    if saved and saved.is_file():
        result = json.loads(saved.read_text(encoding='utf-8'))
    else:
        if vn and vn.get('skip_talk') and moment == 'talk':
            # the caller shows a cached sprite: no writer call, no render. takes_moment: this node knows vn.moment
            return {'moment': 'talk', 'recipe_id': None, 'takes_moment': True}
        preview_selection = body.get('render_selection') or {'writer_auto':True}
        if looks:  # a person who has a look from a picture: the picture decides, not the card's text
            idea = characters.drop_card_looks(idea, looks, await asyncio.to_thread(
                characters.load_characters, folder_paths.get_user_directory()))
        style_hint = await asyncio.to_thread(reference_style_for, idea)
        sheet = await asyncio.to_thread(model_settings.load) if pinned or lock else None
        files = [file for alias in pinned or [] if (file := sheet.resolve_lora(alias))]
        pinned_adapters = [{'file': file} for file in files] or None
        # The main character's reference picture picks the family (when nothing fixes it), the LoRAs and the <<LOOK>>
        # slot; the planner decides alone when there is none. The user's own pins and model choice below win.
        explicit = isinstance(selection, dict) and bool(selection.get('locked') or selection.get('writer_profile'))
        if explicit:
            fixed = await asyncio.to_thread(selection_family, selection)
        else:  # pins, the quick tier (anima turbo) and the visual novel sizes are Anima's
            fixed = 'anima' if pinned or vn or tier != 'full' else None
        # The chat's look: the user's own model choice and pins win over it, it wins over the reference and the planner.
        locked_loras = locked_model = None
        dropped = False
        if lock is not None:
            usable, target, family = await asyncio.to_thread(lock_target, lock)
            if not usable:
                dropped = True
                log.warning('The look lock names a model or LoRA that is gone; rendering without it.')
            else:
                if not pinned_adapters:
                    locked_loras = lock['loras']
                if target and not explicit and tier == 'full' and (family == 'anima' or not (pinned or vn)):
                    locked_model, fixed = target, family
        families = await asyncio.to_thread(available_families) if fixed is None else None
        style = await asyncio.to_thread(style_wire.plan_style, idea, fixed, folder_paths.get_user_directory(),
                                        families=families, installed=folder_paths.get_filename_list('loras'))
        family = style['family'] if style else fixed or 'anima'
        if style and style['adapters'] and not pinned_adapters:
            pinned_adapters = style['adapters']
        adapters_locked = None  # the reference's character LoRAs plus the chat's style LoRAs
        if locked_loras is not None and pinned_adapters:
            adapters_locked = [row for row in pinned_adapters if sheet.lora_role(row['file']) != 'style']
            adapters_locked = (adapters_locked + [{'file': name, 'strength': sheet.lora_strength(name)}
                                                  for name in locked_loras])[-5:]

        async def plan(scene, *, locked='', writer_profile=None, render_options=None):
            controls = {'mode':'AI', 'seed':seed, 'max_loras':5, 'modality':'image'}

            async def submit(adapters=None, style_lock=None):
                choice = {'writer_profile': writer_profile} if writer_profile is not None else {'locked': locked}
                payload = {'scene': scene, **choice, **controls, **(render_options or {})}
                if draft_id := draft.get('draft_id'):
                    payload['draft_id'] = draft_id
                if style_hint:
                    payload['style_hint'] = style_hint if isinstance(style_hint, dict) else sorted(style_hint)
                if adapters is not None:
                    payload['adapters'] = adapters
                if style_lock is not None:
                    payload['style_loras'] = style_lock
                return await call('plan-recipe', payload)

            if locked_loras is not None:
                try:
                    return await submit(adapters_locked, locked_loras)
                except Refused as exc:
                    if exc.status != 400:
                        raise
                    log.warning('The locked style LoRAs were refused by the planner; rendering without them.')
            if not pinned_adapters:
                return await submit()
            try:
                return await submit(pinned_adapters)
            except Refused as exc:  # the pinned LoRA does not fit the chosen model: render without the lock
                if exc.status != 400:
                    raise
                log.warning('The pinned LoRA was refused by the planner (status %s); rendering without the lock.', exc.status)
                return await submit()

        turbo = None
        if tier == 'quick' and not (isinstance(selection, dict) and selection.get('locked')):
            turbo = await asyncio.to_thread(full_profile_for, QUICK_TURBO)
            if turbo:  # the writer writes for the model that will render (its tags and pick reason)
                preview_selection = {'locked': turbo['id']}
        if style and style['model'] and tier == 'full' and not explicit and not locked_model and family == 'anima':  # the lock is anima-full's
            picked = await asyncio.to_thread(full_profile_for, style['model'])
            if picked:
                preview_selection = {**{key: value for key, value in preview_selection.items() if key != 'writer_auto'},
                                     'locked': picked['id']}
        if family == 'moss' and not explicit and not locked_model:  # no Writer template: the preview takes the locked render profile
            preview_selection = {'locked': await asyncio.to_thread(moss_lock)}
        words = style_words(lock.get('words', '')) if lock else ''
        block = style['block'] if style else f'<<LOOK>>\nstyle: {words}\n<</LOOK>>' if words else ''  # a reference picture wins

        async def preview(chosen):
            return await call('preview', {'profile':CHAT_PROFILES[family], 'idea':idea, 'seed':seed, 'guidance':'',
                                          'render_selection':chosen, **({'moment': moment} if vn else {}),
                                          **({'look': block} if block else {})})

        if locked_model:
            kept = {key: value for key, value in preview_selection.items()
                    if key not in ('writer_auto', 'locked', 'writer_profile')}
            try:
                draft = await preview({**kept, **locked_model})
            except Refused as exc:
                if exc.status != 400:
                    raise
                log.warning('The locked render model was refused; rendering without it.')
                draft = await preview(preview_selection)
        else:
            draft = await preview(preview_selection)
        if vn:  # set before the quick-tier size below, which keeps a size that is already there
            options['render_settings'] = {**options.get('render_settings', {}), **(WIDE_SIZE if moment == 'event' else SPRITE_SIZE)}
            # An event is one whole picture with the people filling the frame; the room goes in as words only (the
            # caller puts them in the idea). Drawn on the saved wide room it made her a tiny figure in the middle.
        if family == 'moss':
            full = await asyncio.to_thread(family_full_profile, draft.get('checkpoint', ''), 'moss')
        else:
            full = await asyncio.to_thread(full_profile_for, draft.get('checkpoint', ''))
        if full and tier == 'quick' and is_anima(full):
            options['render_settings'] = {**QUICK_SIZE, **options.get('render_settings', {})}
        if full:
            # The writer plans LoRAs per stage (stage 1 on model A through the template's router, stage 2 on model B)
            # unless the caller switched it off with stage_loras false.
            if plan_stages and family != 'moss':  # the stage router is Anima's
                options['stage_loras'] = True
            if tier == 'quick' and 'second_model' not in options:
                options['model_b'] = False  # quick renders use model B only when the request asks for it
            recipe = await plan(draft['prompt'], locked=full['id'], render_options=options)
            second = recipe.get('second_model') or options.get('second_model') or {}
            result = {'recipe_id':recipe['id'], 'prompt':draft['prompt'], 'checkpoint':describe(full, options, recipe),
                      'profile':full['id'], 'model':full['checkpoint'], 'second_model':second.get('model')}
            if names := stage_names(recipe):
                result['stage_loras'] = names
                result.update(stage_plan=recipe['stage_plan'], second_model_detail=recipe.get('second_model'))
        else:
            # The simple graph takes only the requested width and height; the profile keeps the other settings.
            size = {key: options['render_settings'][key] for key in ('width', 'height') if key in options.get('render_settings', {})}
            wanted = {**({'render_settings': size} if size else {}), **({'init_image': options['init_image']} if 'init_image' in options else {})}
            recipe = await plan(draft['prompt'], writer_profile=draft['render_profile'], render_options=wanted or None)
            result = {'recipe_id':recipe['id'], 'prompt':draft['prompt'], 'checkpoint':recipe['checkpoint']}
        result['look'] = {'profile': full['id'] if full else draft['render_profile'],
                          'loras': await asyncio.to_thread(style_loras, recipe),
                          'words': style_words(draft['prompt'])}
        if dropped:  # the caller's stored look can never be used again
            result['look_dropped'] = True
        if style:  # what the finished render is scored against (style_wire.on_render_complete)
            await asyncio.to_thread(style_wire.save_pending, folder_paths.get_user_directory(), recipe['id'], {
                'ref_sha': style['ref']['sha256'], 'ref_path': str(style['ref']['path']), 'model': recipe['checkpoint'],
                'loras': [{'name': row['file'], 'strength': row['model_strength']} for row in recipe.get('stack', [])],
                'prompt': draft['prompt']})
        reason = draft.get('pick_reason')
        result.update(tier=tier, reason=reason.strip() if isinstance(reason, str) else '', idea=idea,
                      created=datetime.now().isoformat(timespec='seconds'))
        if vn:
            result['moment'] = moment
        if tier == 'quick' and not full:  # the stage switches belong to the full-workflow profiles
            result.update(tier='simple', tier_requested='quick',
                          tier_note='The quick tier applies to full-workflow profiles; this model rendered with its simple graph.')
        if saved:
            folder.mkdir(parents=True, exist_ok=True)
            temporary = saved.with_suffix('.tmp')
            temporary.write_text(json.dumps(result), encoding='utf-8')
            temporary.replace(saved)
    # Safe to repeat: the render route ignores a recipe it already has.
    try:
        await call(f"recipes/{result['recipe_id']}/render", {})
    except Refused as exc:
        # Busy, not rejected: the chat must keep its request ID so the retry reuses this recipe.
        if exc.status == 409:
            raise Refused(503, exc.text) from exc
        raise
    return result


def chat_log(user_dir, limit=20):
    """Newest chat requests first, each merged with its recipe's LoRA stack, exclusions and prompts (dev view).
    Read-only; a missing or unreadable file is skipped and logged."""
    limit = limit if type(limit) is int and limit > 0 else 20
    root = Path(user_dir)/'scene_memory'
    try:
        files = sorted(((path.stat().st_mtime, path) for path in (root/'chat_requests').glob('*.json')), reverse=True)
    except OSError:
        return []

    def read(path):
        value = json.loads(path.read_text(encoding='utf-8-sig'))
        if not isinstance(value, dict):
            raise ValueError('not an object')
        return value
    rows = []
    for stamp, path in files:
        if len(rows) >= min(limit, 50):
            break
        try:
            request = read(path)
        except (OSError, ValueError):
            log.warning('Chat log skipped %s', path.name, exc_info=True)
            continue
        recipe = {}
        if isinstance(request.get('recipe_id'), str) and re.fullmatch('[0-9A-Za-z_-]{1,64}', request['recipe_id']):
            try:
                recipe = read(root/'recipes'/(request['recipe_id']+'.json'))
            except (OSError, ValueError):
                log.warning('Chat log: no readable recipe for %s', path.name, exc_info=True)
        loras = [{'file': row.get('file'), 'strength': row.get('model_strength'), 'why': row.get('matches') or row.get('triggers') or [],
                  'score': row.get('selection_score'), 'stage': row.get('stage') or ''}
                 for row in recipe.get('stack', []) if isinstance(row, dict)]
        rows.append({'id': path.stem, 'recipe_id': request.get('recipe_id'),
                     'created': request.get('created') or datetime.fromtimestamp(stamp).isoformat(timespec='seconds'),
                     'idea': request.get('idea', ''), 'checkpoint': request.get('checkpoint') or recipe.get('checkpoint', ''),
                     'reason': request.get('reason', ''), 'recipe_reason': recipe.get('selection_reason', ''),
                     'loras': loras, 'excluded': recipe.get('excluded', []),
                     'positive': recipe.get('positive') or request.get('prompt', ''), 'negative': recipe.get('negative', ''),
                     'seed': recipe.get('seed'), 'settings': recipe.get('settings', {}), 'tier': request.get('tier', '')})
    return rows


def _configured_writer_model():
    """The writer model the app's writer settings hold (Anima profile, the same setting the chat/make writer reads)."""
    from .feedback import Feedback
    return Feedback(folder_paths.get_user_directory()).settings('Anima')['model']


def _configured_writer_context():
    from .feedback import Feedback
    return Feedback(folder_paths.get_user_directory()).settings('Anima')['context_tokens']


def register_chat_routes(server, call=None):
    from .comfy_batch import ComfyBatch
    lock = asyncio.Lock()
    folder = Path(folder_paths.get_user_directory())/'scene_memory'/'chat_requests'

    async def loopback(path, payload):
        url = ComfyBatch(server).address() + '/scene-memory/writer/' + path
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=900)) as session:
            async with session.post(url, json=payload) as reply:
                if reply.status >= 400:
                    raise Refused(reply.status, await reply.text())
                return await reply.json()

    @server.routes.get('/scene-memory/writer/chat.js')
    async def chat_script(request):
        return web.FileResponse(Path(__file__).with_name('chat_panel.js'))

    @server.routes.get('/scene-memory/writer/chat-log.js')
    async def chat_log_script(request):
        return web.FileResponse(Path(__file__).with_name('chat_log.js'))

    @server.routes.get('/scene-memory/writer/chat-log')
    async def chat_log_route(request):
        from .recipe_routes import _job
        try:
            limit = int(request.query.get('limit', 20))
        except ValueError:
            limit = 20
        rows = await asyncio.to_thread(chat_log, folder_paths.get_user_directory(), limit)
        service = ComfyBatch(server)

        async def render(row):
            try:
                state, history, images = await _job(service, str(uuid.UUID(hex=row['recipe_id'])))
                row['render'] = {'state': state or ('complete' if images else 'failed' if history else 'not queued'), 'images': images}
            except Exception:  # ComfyUI busy or a recipe id that is not a UUID: the card still lists
                log.warning('Chat log: no render state for %s', row['id'], exc_info=True)
                row['render'] = {'state': 'unknown', 'images': []}
        await asyncio.gather(*(render(row) for row in rows))
        return web.json_response({'entries': rows})

    @server.routes.post('/scene-memory/characters/import')
    async def import_character(request):
        from .characters import save_character
        try:
            body = await request.json()
        except json.JSONDecodeError:
            return web.Response(status=400, text='Send JSON.')
        if not isinstance(body, dict) or not isinstance(body.get('name'), str) or not body['name'].strip():
            return web.Response(status=400, text='Send a character with a name.')
        return web.json_response({'id': await asyncio.to_thread(save_character, folder_paths.get_user_directory(), body)})

    @server.routes.post('/scene-memory/characters/reference')
    async def reference_images(request):
        import base64
        try:
            body = await request.json()
        except json.JSONDecodeError:
            return web.Response(status=400, text='Send JSON.')
        images = body.get('images') if isinstance(body, dict) else None
        if (body.get('source') not in ('janitor', 'chub', 'sillytavern') if isinstance(body, dict) else True) \
                or not isinstance(images, list) or not 0 < len(images) <= REFERENCE_MAX_IMAGES:
            return web.Response(status=400, text=f'Send a source (janitor, chub or sillytavern) and 1-{REFERENCE_MAX_IMAGES} images.')
        user = folder_paths.get_user_directory()
        def store_all():
            stored = []
            for item in images:
                try:
                    if item['mime'] not in ('image/png', 'image/jpeg', 'image/webp'):
                        raise ValueError('Use a PNG, JPEG or WebP image.')
                    data = base64.b64decode(item['b64'], validate=True)
                    if len(data) > REFERENCE_MAX_BYTES:
                        raise ValueError('Each image may be at most 10 MB.')
                    digest, path = reference_jobs.store_asset(user, data)
                except (KeyError, TypeError, ValueError, OSError, SyntaxError) as exc:  # SyntaxError: Pillow's broken-PNG error
                    raise ValueError(f'Bad image: {exc}') from exc
                stored.append({'sha256': digest, 'path': str(path), 'nearby_text': str(item.get('nearby_text') or ''),
                               'url': str(item.get('url') or '')})
            return stored
        try:
            stored = await asyncio.to_thread(store_all)
        except ValueError as exc:
            return web.Response(status=400, text=str(exc))
        payload = {'source': body['source'], 'source_url': str(body.get('source_url') or ''),
                   'character': body.get('character') if isinstance(body.get('character'), str) else None,
                   'card_text': str(body.get('card_text') or ''), 'images': stored}

        def work():
            try:
                log.info('Reference job finished: %s', reference_jobs.collect(user, payload))
            except Exception:
                log.exception('Reference job failed')
        threading.Thread(target=work, daemon=True).start()
        return web.json_response({'queued': len(stored)})

    @server.routes.post('/scene-memory/writer/make')
    async def make(request):
        try:
            body = await request.json()
            async with lock:
                return web.json_response(await make_image(call or loopback, folder, body))
        except Refused as exc:
            return web.Response(status=exc.status, text=exc.text)
        except json.JSONDecodeError:
            return web.Response(status=400, text='Send JSON.')

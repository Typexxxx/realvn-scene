"""Plan and inspect recipes before any model is loaded for rendering."""
import asyncio
import json
import logging
import re
import uuid
from pathlib import Path

import folder_paths
from aiohttp import web

from . import style_wire
from .feedback import Feedback
from .recipe_planner import plan_recipe
from .render_profiles import profiles, build_graph
from .style_hints import style_terms
from .writer_profiles import TEMPLATES, WriterProfiles

log = logging.getLogger(__name__)

MAX_STYLE_WORDS = 64


def _is_style_word_list(value):
    return isinstance(value, list) and len(value) <= MAX_STYLE_WORDS and all(isinstance(word, str) for word in value)


def _parse_style_hint(value):
    if not isinstance(value, dict):
        return frozenset(value) if _is_style_word_list(value) else frozenset()
    style = value.get('style')
    hint = {'style': style} if isinstance(style, dict) else {}
    tags = value.get('style_tags')
    if _is_style_word_list(tags) and len(style_terms(style, style_tags=tags)) <= MAX_STYLE_WORDS:
        hint['style_tags'] = tags
    return hint


def _draft_character_reference(identity, scene):
    if not isinstance(identity, str) or not re.fullmatch('[0-9a-f]{32}', identity):
        return {}
    draft = Feedback(folder_paths.get_user_directory()).draft(identity)
    if not draft or draft['prompt'] != scene:
        return {}
    try:
        settings = json.loads(draft['settings'])
    except (ValueError, TypeError):
        log.warning("Draft %s has unreadable settings; planning without its character reference", identity, exc_info=True)
        return {}
    reference = settings.get('character_reference') if isinstance(settings, dict) else None
    if not isinstance(reference, dict):
        return {}
    return {key: reference[key] for key in ('canon_tag', 'style', 'style_tags') if key in reference}


def save_recipe(recipe):
    directory = Path(folder_paths.get_user_directory())/'scene_memory'/'recipes'
    directory.mkdir(parents=True,exist_ok=True)
    path = directory/(recipe['id']+'.json')
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(recipe,indent=2),encoding='utf-8')
    temporary.replace(path)


def read_recipe(identity):
    if not re.fullmatch('[0-9a-f]{32}',identity):
        raise web.HTTPBadRequest()
    path = Path(folder_paths.get_user_directory())/'scene_memory'/'recipes'/(identity+'.json')
    if not path.is_file():
        raise web.HTTPNotFound()
    return json.loads(path.read_text(encoding='utf-8'))


IMAGE_SUFFIXES = ('.png','.webp','.jpg','.jpeg')


async def _known(service, identity):
    """True when ComfyUI already has this prompt id queued, in history, or saved (a repeat submit is safe)."""
    queue = await service.api('/queue')
    return bool(any(row[1] == identity for rows in queue.values() for row in rows)
                or (await service.api('/history/' + identity)).get(identity)
                or await asyncio.to_thread(service.outputs, identity))


async def _job(service, identity):
    """(queued state or None, history, saved images) for one ComfyUI prompt id."""
    queue = await service.api('/queue')
    for key, state in (('queue_running','rendering'), ('queue_pending','queued')):
        if any(row[1] == identity for row in queue[key]):
            return state, None, []
    history = (await service.api('/history/' + identity)).get(identity)
    rows = await asyncio.to_thread(service.outputs, identity)
    return None, history, [row['file'] for row in rows if Path(row['file']).suffix.lower() in IMAGE_SUFFIXES]


async def _face_id(service, scene, expression):
    """The prompt id for this face: the first of a few fixed ids whose run is not a finished failure, so a failed
    face can be tried again (a run id is never reused)."""
    for n in range(5):
        identity = str(uuid.uuid5(scene, expression if n == 0 else f'{expression}#{n}'))
        state, history, images = await _job(service, identity)
        if state or images or not history:
            return identity
    return identity


def register_recipe_routes(routes):
    render_lock = asyncio.Lock()

    @routes.get('/scene-memory/writer/render-controls.js')
    async def render_script(request):
        return web.FileResponse(Path(__file__).with_name('writer_render.js'))
    @routes.get('/scene-memory/writer/render-profiles')
    async def available(request):
        rows = await asyncio.to_thread(profiles)
        families = {row['family'] for row in rows if row['enabled']}
        return web.json_response({'profiles':rows,'unavailable_families':[name for name in ('Anima','Krea 2','MOSS-Image','Wan 2.2') if name not in families]})

    @routes.get('/scene-memory/writer/model-catalog')
    async def catalog(request):
        from comfy.samplers import KSampler
        from .comfy_batch import ComfyBatch
        registry = WriterProfiles()
        for pending in await asyncio.to_thread(registry.pending):
            recipe_id = pending['recipe']
            images = await asyncio.to_thread(ComfyBatch.outputs,str(uuid.UUID(hex=recipe_id)))
            if images:
                try:
                    recipe = await asyncio.to_thread(read_recipe,recipe_id)
                    await asyncio.to_thread(registry.promote,recipe,images[0]['file'])
                except (ValueError, KeyError, web.HTTPNotFound):
                    await asyncio.to_thread(registry.discard,recipe_id)
        rows, saved = await asyncio.gather(asyncio.to_thread(registry.catalog),asyncio.to_thread(registry.list))
        return web.json_response({'assets':rows,'profiles':saved,'families':list(TEMPLATES),
                                  'samplers':KSampler.SAMPLERS,'schedulers':KSampler.SCHEDULERS})

    @routes.post('/scene-memory/writer/model-profiles')
    async def save_profile(request):
        try:
            value = await asyncio.to_thread(WriterProfiles().save,await request.json())
            return web.json_response(value)
        except (ValueError, KeyError, TypeError, OSError) as exc:
            raise web.HTTPBadRequest(text=str(exc)) from exc

    @routes.post('/scene-memory/writer/plan-recipe')
    async def plan(request):
        body = await request.json()
        if not isinstance(body,dict) or not isinstance(body.get('scene'),str) or not 0<len(body['scene'])<=16000 or type(body.get('seed',1)) is not int or not 0<=body.get('seed',1)<=0xffffffffffffffff or type(body.get('max_loras',5)) is not int or not isinstance(body.get('eligible_profiles',[]),list):
            raise web.HTTPBadRequest(text='Invalid scene or recipe controls.')
        hint = _parse_style_hint(body.get('style_hint'))
        try:
            recipe = await asyncio.to_thread(plan_recipe,body['scene'],body.get('eligible_profiles'),
                body.get('mode','Jinja2'),body.get('locked',''),body.get('seed',1),body.get('max_loras',5),
                body.get('modality','image'),body.get('adapters'),body.get('writer_profile'),False,
                {key:body[key] for key in ('render_settings','stages','second_model','stage_loras','model_b','init_image','style_loras') if body.get(key) is not None},style_hint=hint)
            if draft_id := body.get('draft_id'):
                recipe.update(await asyncio.to_thread(_draft_character_reference, draft_id, body['scene']))
            await asyncio.to_thread(save_recipe, recipe)
            return web.json_response(recipe)
        except (ValueError,KeyError) as exc:
            raise web.HTTPBadRequest(text=str(exc)) from exc

    @routes.get('/scene-memory/writer/recipes/{identity}/graph')
    async def graph(request):
        recipe = read_recipe(request.match_info['identity'])
        try:
            return web.json_response(await asyncio.to_thread(build_graph,recipe))
        except (ValueError,KeyError) as exc:
            raise web.HTTPBadRequest(text=str(exc)) from exc

    @routes.post('/scene-memory/writer/recipes/{identity}/render')
    async def render(request):
        from server import PromptServer
        from .comfy_batch import ComfyBatch
        from .writer_runtime import BATCH_ACTIVE, WriterBusy
        recipe = read_recipe(request.match_info['identity'])
        if recipe['modality'] != 'image':
            raise web.HTTPBadRequest(text='Choose a validated still-image profile for this test.')
        service = ComfyBatch(PromptServer.instance)
        identity = str(uuid.UUID(hex=recipe['id']))
        async with render_lock:
            # A repeat submit is acknowledged first, so the page can safely resend one with no reply.
            if await _known(service, identity):
                return web.json_response({'prompt_id': identity})
            if BATCH_ACTIVE.is_set():
                raise web.HTTPConflict(text='Pause the active Scene Memory batch before a test render.')
            try:
                graph = await asyncio.to_thread(build_graph, recipe)
                if recipe.get('version') == 2:
                    await asyncio.to_thread(WriterProfiles().track,recipe)
                await service.submit(identity, {'graph':graph})
            except WriterBusy as exc:
                if recipe.get('version') == 2:
                    await asyncio.to_thread(WriterProfiles().discard,recipe['id'])
                raise web.HTTPConflict(text=str(exc)) from exc
            except (ValueError, KeyError, ComfyBatch.Rejected) as exc:
                if recipe.get('version') == 2:
                    await asyncio.to_thread(WriterProfiles().discard,recipe['id'])
                raise web.HTTPBadRequest(text=str(exc)) from exc
        return web.json_response({'prompt_id': identity}, status=202)

    @routes.get('/scene-memory/writer/recipes/{identity}/render')
    async def render_status(request):
        from server import PromptServer
        from .comfy_batch import ComfyBatch
        recipe = read_recipe(request.match_info['identity'])
        service = ComfyBatch(PromptServer.instance)
        identity = str(uuid.UUID(hex=recipe['id']))
        state, history, images = await _job(service, identity)
        if state:
            return web.json_response({'state':state})
        if images:  # a finished render: scored against its reference in a background thread, this reply does not wait
            style_wire.on_render_complete(folder_paths.get_user_directory(), folder_paths.get_output_directory(), recipe['id'], images)
        # History is cleared by a restart; saved images are not.
        if not history:
            return web.json_response({'state':'complete','images':images} if images else {'state':'not queued'})
        if recipe.get('version') == 2:
            registry = WriterProfiles()
            if images and history.get('status',{}).get('completed'):
                try:
                    await asyncio.to_thread(registry.promote,recipe,images[0])
                except (ValueError,KeyError):
                    pass
            await asyncio.to_thread(registry.discard,recipe['id'])
        return web.json_response({'state':'complete' if images else 'failed','images':images})

    @routes.post('/scene-memory/writer/recipes/{identity}/cutout')
    async def cutout_route(request):
        """Cut the character out of the recipe's finished image (VN sprite). 409 until a render exists."""
        from server import PromptServer
        from . import cutout
        from .comfy_batch import ComfyBatch
        from .face_variant import EXPRESSIONS
        recipe = read_recipe(request.match_info['identity'])
        expression = request.query.get('expression')
        if expression is not None and expression not in EXPRESSIONS:
            raise web.HTTPBadRequest(text='Unknown expression.')
        service = ComfyBatch(PromptServer.instance)
        scene = uuid.UUID(hex=recipe['id'])
        job = str(scene) if expression is None else await _face_id(service, scene, expression)
        _, _, images = await _job(service, job)
        if not images:
            return web.json_response({'error': 'no_image'}, status=409)
        model = cutout.pick_model(recipe)
        try:
            image = await asyncio.to_thread(cutout.cut_out, Path(folder_paths.get_output_directory()), images[0], model)
        except Exception as exc:
            cutout.log.exception('cut-out of %s failed', images[0])
            return web.Response(status=500, text=f'Cut-out failed: {type(exc).__name__}: {str(exc)[:120]}')
        return web.json_response({'image': image, 'model': model})

    @routes.post('/scene-memory/writer/recipes/{identity}/face')
    async def face(request):
        """Repaint only the face of the recipe's finished image with one Emotica expression."""
        from server import PromptServer
        from .comfy_batch import ComfyBatch
        from .face_variant import EXPRESSIONS, NoFaceDetailer, face_graph
        from .writer_runtime import BATCH_ACTIVE, WriterBusy
        recipe = read_recipe(request.match_info['identity'])
        try:
            body = await request.json()
        except ValueError as exc:
            raise web.HTTPBadRequest(text='Send JSON {"expression": name}.') from exc
        expression = body.get('expression') if isinstance(body, dict) else None
        if expression not in EXPRESSIONS:
            raise web.HTTPBadRequest(text='Unknown expression.')
        service = ComfyBatch(PromptServer.instance)
        scene = uuid.UUID(hex=recipe['id'])
        async with render_lock:
            identity = await _face_id(service, scene, expression)
            if await _known(service, identity):
                return web.json_response({'prompt_id': identity})
            images = (await _job(service, str(scene)))[2]
            if not images:
                return web.json_response({'error': 'no_image'}, status=409)
            if BATCH_ACTIVE.is_set():
                raise web.HTTPConflict(text='Pause the active Scene Memory batch before a face render.')
            try:
                graph = face_graph(await asyncio.to_thread(build_graph, recipe), images[0], EXPRESSIONS[expression])
                await service.submit(identity, {'graph': graph})
            except NoFaceDetailer:
                return web.json_response({'error': 'no_face_detailer'}, status=409)
            except WriterBusy as exc:
                raise web.HTTPConflict(text=str(exc)) from exc
            except (ValueError, KeyError, ComfyBatch.Rejected) as exc:
                raise web.HTTPBadRequest(text=str(exc)) from exc
        return web.json_response({'prompt_id': identity}, status=202)

    @routes.get('/scene-memory/writer/recipes/{identity}/face')
    async def face_status(request):
        from server import PromptServer
        from .comfy_batch import ComfyBatch
        recipe = read_recipe(request.match_info['identity'])
        from .face_variant import EXPRESSIONS
        expression = request.query.get('expression')
        if expression not in EXPRESSIONS:
            raise web.HTTPBadRequest(text='Unknown expression.')
        service = ComfyBatch(PromptServer.instance)
        identity = await _face_id(service, uuid.UUID(hex=recipe['id']), expression)
        state, history, images = await _job(service, identity)
        if state:
            return web.json_response({'state': state})
        if not history:
            return web.json_response({'state': 'complete', 'images': images} if images else {'state': 'not queued'})
        return web.json_response({'state': 'complete' if images else 'failed', 'images': images})

    @routes.post('/scene-memory/writer/recipes/{identity}/adapter-feedback')
    async def adapter_feedback(request):
        from .routing import database
        recipe = read_recipe(request.match_info['identity'])
        body = await request.json()
        if not isinstance(body, dict) or type(body.get('rating')) is not int or not 1 <= body['rating'] <= 10 or (
                not isinstance(body.get('note',''), str) or len(body.get('note','')) > 1500):
            raise web.HTTPBadRequest(text='Enter a 1–10 rating and optional notes up to 1,500 characters.')
        adapter = next((entry for entry in recipe['stack'] if entry['file'] == body.get('file')), None)
        if adapter is None:
            raise web.HTTPBadRequest(text='Choose a LoRA from this recipe.')
        def save():
            with database() as db:
                db.execute('''INSERT INTO adapter_feedback(recipe,checkpoint,sha256,rating,note)
                    VALUES(?,?,?,?,?) ON CONFLICT(recipe,sha256) DO UPDATE
                    SET rating=excluded.rating,note=excluded.note,updated=CURRENT_TIMESTAMP''',
                    (recipe['id'], recipe['checkpoint'], adapter['sha256'], body['rating'], body.get('note','').strip()))
        await asyncio.to_thread(save)
        return web.json_response({'saved':True})

    @routes.get('/scene-memory/writer/recipes/{identity}')
    async def saved(request):
        from .routing import database
        recipe = read_recipe(request.match_info['identity'])
        def feedback():
            with database() as db:
                return {row['sha256']:{'rating':row['rating'],'note':row['note']} for row in db.execute(
                    'SELECT sha256,rating,note FROM adapter_feedback WHERE recipe=?',(recipe['id'],))}
        return web.json_response({**recipe,'adapter_feedback':await asyncio.to_thread(feedback)})

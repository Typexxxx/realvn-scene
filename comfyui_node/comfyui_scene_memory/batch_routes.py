"""Local batch controls. Render submission uses ComfyUI's normal prompt API."""
import asyncio
import hashlib
import json
import re
from pathlib import Path

import folder_paths
from aiohttp import web

from . import limits
from .batch_service import BatchService
from .comfy_batch import ComfyBatch
from .knowledge import Knowledge
from .library import PROFILES


def batch_config(body):
    if not isinstance(body, dict):
        raise ValueError('Enter batch settings.')
    defaults = {'mode':'AI', 'family':'Anima', 'modality':'image', 'count':1, 'seed':1, 'max_loras':5,
                'idea':'', 'locked':'', 'eligible_profiles':[], 'model':'qwen3.5:9b',
                'variation':'Finish only', 'render':True, 'learn':True}
    config = {name:body.get(name, value) for name,value in defaults.items()}
    if config['mode'] not in ('AI','Jinja2') or config['family'] not in PROFILES or config['modality'] not in ('image','video'):
        raise ValueError('Choose a supported scene source, family, and media type.')
    for key, low, high in [('count',1,100), ('seed',0,0xffffffff), ('max_loras',0,12)]:
        if type(config[key]) is not int or not low <= config[key] <= high:
            raise ValueError(f'{key} must be an integer from {low} to {high}.')
    for key, limit in [('idea',limits.IDEA_MAX_CHARS), ('locked',100), ('model',200)]:
        if not isinstance(config[key], str) or len(config[key]) > limit:
            raise ValueError(f'Describe the scene in up to {limits.IDEA_MAX_CHARS:,} characters.' if key == 'idea' else f'Invalid {key}.')
        config[key] = config[key].strip()
    profiles = config['eligible_profiles']
    if not isinstance(profiles,list) or len(profiles)>30 or any(not isinstance(name,str) or len(name)>100 for name in profiles):
        raise ValueError('Invalid eligible profile list.')
    if config['variation'] not in ('Off','Finish only','Light + finish') or any(type(config[key]) is not bool for key in ('render','learn')):
        raise ValueError('Invalid variation or batch mode.')
    return config


def register_batch_routes(server):
    backend = ComfyBatch(server)
    routes = server.routes
    service = None
    external_admission = asyncio.Lock()

    def coordinator():
        nonlocal service
        if service is None:
            path = Path(folder_paths.get_user_directory()) / 'scene_memory'
            service = BatchService(Knowledge(path), backend)
        return service

    @web.middleware
    async def guard_render_submission(request, handler):
        if request.method == 'POST' and request.path in ('/prompt','/api/prompt'):
            async with backend.admission:
                if backend.writing:
                    return web.json_response({'error':{'type':'scene_memory_writing',
                        'message':'Scene Memory is writing. Pause the batch or wait for rendering to begin.'},
                        'node_errors':{}}, status=409)
                return await handler(request)
        return await handler(request)

    async def resume_after_startup(app):
        async def resume():
            while not getattr(server,'port',None):
                await asyncio.sleep(.25)
            coordinator().start()
        app['scene_memory_batch_startup'] = asyncio.create_task(resume())

    async def shutdown(app):
        startup = app.get('scene_memory_batch_startup')
        if startup and not startup.done():
            startup.cancel()
        if service and service.task and not service.task.done():
            service.task.cancel()
            await asyncio.gather(service.task,return_exceptions=True)

    server.app.middlewares.append(guard_render_submission)
    server.app.on_startup.append(resume_after_startup)
    server.app.on_shutdown.append(shutdown)

    @routes.get('/scene-memory/batches')
    async def page(request):
        return web.FileResponse(Path(__file__).with_name('batch.html'))

    @routes.get('/scene-memory/batches/api')
    async def list_batches(request):
        return web.json_response({'batches':coordinator().status()})

    @routes.post('/scene-memory/batches/api')
    async def create_batch(request):
        from .recipe_planner import choose_profile
        body = await request.json()
        try:
            config = batch_config(body)
            if config['mode'] == 'AI' and 'model' not in body:
                from .feedback import Feedback
                config['model'] = Feedback(folder_paths.get_user_directory()).settings(config['family'])['model']
            if body.get('legacy') is True:
                from . import library
                receipts = library().last_writer_batch(config['family'])
                if not receipts:
                    raise ValueError('No saved AI receipts exist for this family.')
                config.update(receipts=receipts, count=len(receipts), mode='AI', render=True)
            await asyncio.to_thread(choose_profile, config['idea'], config['eligible_profiles'], config['locked'],
                                    config['seed'], config['modality'], config['family'])
            batch = coordinator().create(config)
            coordinator().start()
            return web.json_response({'batch_id':batch},status=202)
        except ValueError as exc:
            raise web.HTTPBadRequest(text=str(exc)) from exc

    @routes.get('/scene-memory/batches/api/{batch}')
    async def inspect_batch(request):
        result = coordinator().status(request.match_info['batch'])
        if not result:
            raise web.HTTPNotFound()
        return web.json_response(result)

    @routes.post('/scene-memory/batches/api/from-scene')
    async def external_scene(request):
        from .recipe_planner import plan_recipe
        from .recipe_routes import save_recipe

        if request.remote != '127.0.0.1' or request.host != f'127.0.0.1:{server.port}' or 'Origin' in request.headers:
            raise web.HTTPForbidden()
        if request.content_type != 'application/json':
            raise web.HTTPUnsupportedMediaType()
        try:
            body = await request.json()
        except ValueError as exc:
            raise web.HTTPBadRequest(text='Invalid scene request.') from exc
        if not isinstance(body, dict):
            raise web.HTTPBadRequest(text='Invalid scene request.')
        identity, scene = body.get('request_id'), body.get('scene')
        if (not isinstance(identity,str) or not re.fullmatch('[0-9a-f]{32}',identity)
                or not isinstance(scene,str) or not 0 < len(scene.strip()) <= 1600):
            raise web.HTTPBadRequest(text='Invalid scene or request ID.')
        try:
            config = batch_config({'mode':'Jinja2', 'locked':body.get('profile','anima-baseline'),
                                   'seed':body.get('seed',1), 'max_loras':body.get('max_loras',5),
                                   'learn':False, 'variation':'Off'})
            if not config['locked']:
                raise ValueError('Choose a render profile.')
            fingerprint = hashlib.sha256(json.dumps([scene.strip(), config],sort_keys=True).encode()).hexdigest()
            async with external_admission:
                batch_service = coordinator()
                existing = batch_service.status(identity)
                if existing:
                    settings = existing['config']
                    if settings.get('external_scene_sha256') != fingerprint:
                        raise web.HTTPConflict(text='This request ID already belongs to a different scene.')
                    return web.json_response({'batch_id':identity, 'recipe_id':settings['external_recipe_id']})

                def prepare():
                    recipe = plan_recipe(scene, mode='Jinja2', locked=config['locked'],
                                         seed=config['seed'], max_loras=config['max_loras'])
                    frozen = backend.freeze_recipe(recipe)
                    if recipe['family'] != config['family'] or len(frozen['primary_savers']) != 1:
                        raise ValueError('Choose an Anima profile with a single primary image saver.')
                    save_recipe(recipe)
                    return recipe['id'], frozen

                recipe_id, frozen = await asyncio.to_thread(prepare)
                config.update(external_scene_sha256=fingerprint, external_recipe_id=recipe_id)
                batch_service.create(config, (frozen,), batch_id=identity)
                batch_service.start()
            return web.json_response({'batch_id':identity, 'recipe_id':recipe_id}, status=202)
        except (ValueError,KeyError) as exc:
            raise web.HTTPBadRequest(text=str(exc)) from exc

    @routes.get('/scene-memory/batches/api/{batch}/{number}/outputs')
    async def outputs(request):
        batch = coordinator().status(request.match_info['batch'])
        if not batch or not request.match_info['number'].isdigit():
            raise web.HTTPNotFound()
        number = int(request.match_info['number'])
        slot = next((row for row in batch['slots'] if row['number']==number),None)
        if not slot or not slot['attempt_id']:
            return web.json_response({'outputs':[]})
        return web.json_response({'outputs':await asyncio.to_thread(backend.outputs,slot['attempt_id'])})

    @routes.post('/scene-memory/batches/api/{batch}')
    async def change(request):
        body = await request.json()
        if not isinstance(body, dict):
            raise web.HTTPBadRequest(text='Choose a batch action.')
        batch = request.match_info['batch']
        try:
            if body.get('action') == 'interrupt':
                view = coordinator().status(batch)
                active = next((row for row in view['slots'] if row['state'] in ('dispatching','rendering')), None) if view else None
                coordinator().action(batch,'pause')
                if active:
                    await backend.api('/queue',{'delete':[active['attempt_id']]})
                    await backend.api('/interrupt',{'prompt_id':active['attempt_id']})
            else:
                batch = coordinator().action(batch,body.get('action'),body.get('number'))
            coordinator().start()
            return web.json_response({'batch_id':batch})
        except ValueError as exc:
            raise web.HTTPBadRequest(text=str(exc)) from exc

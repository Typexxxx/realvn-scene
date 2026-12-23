"""ComfyUI and Ollama I/O for the durable Scene Memory batch coordinator."""
import asyncio
import hashlib
import json
from pathlib import Path

import aiohttp
import folder_paths

from .recipe_planner import choose_profile, plan_recipe, validate_recipe
from .render_profiles import build_graph
from .writer_runtime import INFERENCE_LOCK


class ComfyBatch:
    poll_interval = 2

    class Rejected(Exception):
        pass

    def __init__(self, server):
        self.server = server
        self.admission = asyncio.Lock()
        self.writing = False
        self.writer_digest = None

    def address(self):
        from comfy.cli_args import args
        protocol = 'https' if args.tls_keyfile and args.tls_certfile else 'http'
        host = '[::1]' if getattr(self.server, 'address', '').startswith('::') else '127.0.0.1'
        return f'{protocol}://{host}:{self.server.port}'

    async def api(self, path, body=None):
        url = self.address() + path
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as session:
            async with session.request('GET' if body is None else 'POST', url, json=body) as reply:
                if path == '/prompt' and reply.status == 409:
                    from .writer_runtime import WriterBusy
                    raise WriterBusy((await reply.json())['error']['message'])
                if reply.status == 400 and path == '/prompt':
                    raise self.Rejected(await reply.text())
                reply.raise_for_status()
                return await reply.json() if reply.content_type == 'application/json' else None

    async def begin_write(self, config):
        if config['mode'] != 'AI' or config.get('receipts'):
            return True
        async with self.admission:
            if self.server.scene_memory_writer_gpu.blocked():
                return False
            queue = await self.api('/queue')
            if queue['queue_running'] or queue['queue_pending']:
                return False
            self.writing = True
        try:
            await asyncio.to_thread(self.offload_renderer)
            self.writer_digest = await asyncio.to_thread(self.get_writer_digest, config['model'])
        except BaseException:
            self.writing = False
            raise
        return True

    @staticmethod
    def offload_renderer():
        from comfy import model_management
        with INFERENCE_LOCK:
            before = len(model_management.current_loaded_models)
            device = model_management.get_torch_device()
            free_before = model_management.get_free_memory(device)
            model_management.unload_all_models()
            model_management.soft_empty_cache()
            after = len(model_management.current_loaded_models)
            if after:
                raise RuntimeError('ComfyUI still has models loaded. Finish the render before writing.')
            return {'loaded_before':before, 'loaded_after':after, 'free_before':free_before,
                    'free_after':model_management.get_free_memory(device)}

    @staticmethod
    def get_writer_digest(model):
        from .vision_analysis import request
        model_tag = model if ':' in model.rsplit('/', 1)[-1] else model + ':latest'
        row = next((entry for entry in request('/api/tags')['models'] if entry['name'] == model_tag), None)
        if row is None:
            raise ValueError('The batch writer model must be installed in local Ollama.')
        if model_tag.endswith('-cloud'):
            raise ValueError('Choose a local model for batch writing.')
        return row['digest']

    @staticmethod
    def unload_writer(model):
        from .vision_analysis import request
        tag = model if ':' in model.rsplit('/', 1)[-1] else model + ':latest'
        with INFERENCE_LOCK:
            resident = request('/api/ps')['models']
            if any(row['name'] == tag for row in resident):
                request('/api/generate', {'model':model, 'keep_alive':0})
                if any(row['name'] == tag for row in request('/api/ps')['models']):
                    raise RuntimeError('Ollama still reports the batch writer resident. Resume after it unloads.')

    async def end_write(self, config):
        try:
            if config['mode'] == 'AI' and not config.get('receipts'):
                await asyncio.to_thread(self.unload_writer, config['model'])
        finally:
            self.writing = False

    async def can_dispatch(self, config):
        if self.server.scene_memory_writer_gpu.blocked():
            return False
        queue = await self.api('/queue')
        if queue['queue_running'] or queue['queue_pending']:
            return False
        if config['mode'] == 'AI' and not config.get('receipts'):
            await asyncio.to_thread(self.unload_writer, config['model'])
        return True

    async def write(self, config, seed, number):
        return await asyncio.to_thread(self.write_sync, config, seed, number)

    def write_sync(self, config, seed, number):
        from . import LocalWriter, WriterBrief, library, scene_direction
        from .routing import PromptSource
        family = config['family']
        outline = scene_direction(config['idea'], family, seed)
        chosen, _ = choose_profile(outline, config['eligible_profiles'], config['locked'], seed, config['modality'], family)
        if config.get('receipts'):
            receipt = config['receipts'][number-1]
            return {'scene':library().saved_prompt(receipt, family), 'receipt':receipt, 'profile_id':chosen['id']}
        if config['mode'] == 'Jinja2':
            starter = scene_direction('', family, seed).split(': ', 1)[-1]
            scene, = PromptSource().generate('Jinja2', seed, family, starter, render_profile=chosen['id'])
            return {'scene':scene, 'profile_id':chosen['id']}
        brief, examples, _ = WriterBrief().build(outline, family, seed, 30, 1, 'selected profile', checkpoint=chosen['checkpoint'])
        model = config['model']
        response, = LocalWriter().write(brief, model, seed, 'CPU only', '5 minutes', 8192)
        return {'raw':response, 'brief':brief, 'examples':examples, 'profile_id':chosen['id'],
                'writer':model, 'writer_digest':self.writer_digest}

    async def freeze(self, config, slot, response):
        return await asyncio.to_thread(self.freeze_sync, config, slot, response)

    def freeze_sync(self, config, slot, response):
        from . import library
        from .routing import Variation, validate_scene
        receipt = response.get('receipt')
        if 'raw' in response:
            archive = library()
            key = f"{slot['batch_id']}:{slot['number']}:{slot['write_attempt']}"
            receipt, parsed, note = archive.record(response['raw'], config['family'], config['learn'],
                                                    response['brief'], validate_scene, work_key=key,
                                                    render_profile=response['profile_id'])
            if not parsed:
                raise ValueError(f'Writer scene failed validation. Archived as receipt {receipt}. {note}')
            response = {**response, 'scene':parsed['prompt']}
        seed = slot['seed']
        prompt, lighting, variation = Variation().finish(config['variation'], seed, response['scene'])
        recipe = plan_recipe(prompt, config['eligible_profiles'], config['mode'], response.get('profile_id') or config['locked'],
                             seed, config['max_loras'], config['modality'])
        recipe['lighting_added'] = lighting
        recipe['variation'] = variation
        if 'raw' in response:
            recipe['writer'] = {'model':response['writer'], 'digest':response['writer_digest'],
                                'brief_sha256':hashlib.sha256(response['brief'].encode()).hexdigest()}
        return receipt, self.freeze_recipe(recipe)

    def freeze_recipe(self, recipe):
        graph = build_graph(recipe)
        frozen = {'recipe':recipe, 'graph':graph, 'dependencies':self.dependencies(graph),
                  'primary_savers':self.primary_savers(graph)}
        if not frozen['primary_savers']:
            raise ValueError('Render profile requires a primary tracked image or video saver.')
        return frozen

    async def catalog(self, config):
        from . import library, live_catalog
        await asyncio.to_thread(live_catalog, library(), config['family'])

    async def validate(self, payload):
        def validate():
            validate_recipe(payload['recipe'])
            if payload['dependencies'] != self.dependencies(payload['graph']):
                raise ValueError('A frozen graph dependency changed. Restore the original file before retrying.')
        await asyncio.to_thread(validate)

    @staticmethod
    def primary_savers(graph):
        return sorted(hashlib.sha256(node_id.encode()).hexdigest()[:12] for node_id,node in graph.items()
                      if node['class_type'] in ('SceneMemoryTrackedSave', 'SceneMemoryTrackedVideo') and node['inputs'].get('primary_output'))

    @staticmethod
    def dependencies(graph):
        from .routing import file_hash, stamp
        binding = {
            'CheckpointLoaderSimple': ('checkpoints', 'ckpt_name'),
            'CLIPLoader': ('text_encoders', 'clip_name'),
            'VAELoader': ('vae', 'vae_name'),
            'UNETLoader': ('diffusion_models', 'unet_name'),
            'UpscaleModelLoader': ('upscale_models', 'model_name'),
        }
        result = {}
        for node_id,node in graph.items():
            inputs = node['inputs']
            if node['class_type'] == 'UltralyticsDetectorProvider':
                category, name = inputs['model_name'].split('/', 1)
                try:
                    resolved = folder_paths.get_full_path('ultralytics_' + category, name)
                except KeyError:
                    resolved = None
                path = Path(resolved) if resolved else Path(folder_paths.models_dir) / 'ultralytics' / category / name
            elif node['class_type'] in binding:
                category, field = binding[node['class_type']]
                name = inputs[field]
                resolved = folder_paths.get_full_path(category, name)
                if not resolved:
                    raise ValueError(f'Missing render dependency {category}/{name}.')
                path = Path(resolved)
            else:
                continue
            signature = stamp(path)
            if not signature:
                raise ValueError(f'Missing render dependency {path.name}.')
            result[node_id] = {'name':name, 'sha256':file_hash(path, signature)}
        return result

    async def submit(self, attempt, payload):
        graph = payload['graph']
        for node in graph.values():
            if node['class_type'] == 'SceneMemoryRouteLoRA':
                node['inputs']['batch_attempt'] = attempt
        try:
            # Workflow-aware nodes expect real UI workflow data when extra_pnginfo exists.
            # The router input already records the exact attempt in the saved prompt.
            response = await self.api('/prompt', {'prompt':graph, 'prompt_id':attempt})
        except aiohttp.ClientError as exc:
            raise ConnectionError('Render submission outcome needs reconciliation.') from exc
        if response.get('prompt_id') != attempt:
            raise ValueError('ComfyUI returned a different prompt ID.')

    async def observe(self, attempt, payload):
        # Read the live queue first so a job transitioning to history stays discoverable.
        queue = await self.api('/queue')
        if any(row[1] == attempt for rows in queue.values() for row in rows):
            return 'rendering', None
        history = (await self.api('/history/' + attempt)).get(attempt)
        files = await asyncio.to_thread(self.outputs, attempt)
        actual = {row['node'] for row in files}
        if set(payload['primary_savers']) <= actual:
            return 'complete', None
        if history and not files and not history.get('status', {}).get('completed'):
            messages = history.get('status', {}).get('messages', [])
            return 'failed_render', 'ComfyUI render failed or was interrupted. ' + json.dumps(messages)[-1800:]
        return 'uncertain', 'No confirmed final output. Inspect the attempt before explicitly retrying.'

    @staticmethod
    def outputs(attempt):
        from .routing import database, reconcile
        run = attempt.replace('-', '')
        root = Path(folder_paths.get_output_directory()).resolve()
        with database() as db:
            reconcile(db, run)
            rows = db.execute('''SELECT o.* FROM outputs o JOIN saves s ON o.run=s.run AND o.node=s.node
                               WHERE o.run=? AND s.primary_output=1 ORDER BY o.node,o.batch''', (run,)).fetchall()
        return [dict(row) for row in rows if (root/row['file']).resolve().is_relative_to(root) and (root/row['file']).is_file()]

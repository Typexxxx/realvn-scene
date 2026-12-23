"""Reference collection controls on the existing writer page."""
import asyncio
import json
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

import folder_paths
from aiohttp import web

from .knowledge import Knowledge
from .reference_import import LIMIT, ReferenceImporter
import aiohttp
from .resource_index import ResourceIndex, requirement
from .vision_analysis import VisionAnalysis


def lora_filenames():
    if not hasattr(folder_paths, 'get_filename_list'):
        return {}
    return {str(Path(path).resolve()): name for name in folder_paths.get_filename_list('loras')
            if (path := folder_paths.get_full_path('loras', name))}


def register_reference_routes(routes):
    service = None
    lock = asyncio.Lock()
    tasks = set()
    thumbnails = {}

    def importer(request):
        nonlocal service
        if service is None:
            store = Knowledge(Path(folder_paths.get_user_directory()) / "scene_memory")
            store.recover()
            # Internal requests stay on loopback and follow the current server port.
            port = request.transport.get_extra_info('sockname')[1]
            service = ReferenceImporter(store, "http://127.0.0.1:" + str(port))
            service.resource_index = ResourceIndex(store, service.manager_url)
            service.vision = VisionAnalysis(store, service.assets, service.manager_url)
            service.vision.start()
        return service

    @routes.get('/scene-memory/writer/references/{identity}/observations')
    async def observations(request):
        service = importer(request)
        record = service.store.get(request.match_info['identity'])
        if record is None:
            raise web.HTTPNotFound()
        return web.json_response(service.vision.status(record))

    @routes.post('/scene-memory/writer/references/{identity}/analyze')
    async def analyze_image(request):
        service = importer(request)
        record = service.store.get(request.match_info['identity'])
        if record is None or not record['asset_sha256']:
            raise web.HTTPBadRequest(text='Import an image first. Manual notes remain available.')
        return web.json_response(await service.vision.enqueue(record,retry=True))

    @routes.post('/scene-memory/writer/references/{identity}/observations')
    async def review_observations(request):
        service = importer(request)
        record = service.store.get(request.match_info['identity'])
        if record is None:
            raise web.HTTPNotFound()
        body = await request.json()
        try:
            service.vision.save_review(record,body.get('notes'),body.get('accepted'),body.get('revision'))
        except ValueError as exc:
            raise web.HTTPBadRequest(text=str(exc)) from exc
        return web.json_response(service.vision.status(record))

    @routes.get('/scene-memory/writer/inventory')
    async def inventory(request):
        index = importer(request).resource_index
        files, revision, warnings = await asyncio.to_thread(index.snapshot)
        fields = ('name', 'path', 'kind', 'category', 'base_model', 'source_url', 'triggers', 'preview', 'version_id')
        names = await asyncio.to_thread(lora_filenames)
        return web.json_response({'count': len(files), 'revision': revision, 'warnings': warnings,
                                  'files': [{**{key: row.get(key) for key in fields},
                                             'file': names.get(row['path']) if row['kind'] == 'lora' else None} for row in files]})

    @routes.get('/scene-memory/writer/inventory/requirements')
    async def inventory_requirements(request):
        service = importer(request)
        def report():
            declarations = service.store.reference_requirements()
            unique = {}
            for requirements in declarations:
                for item in requirements:
                    model = requirement(item)
                    key = (model['kind'], model['version_id'], model['sha256'],
                           '' if model['version_id'] or model['sha256'] else str(model['name']).casefold())
                    previous = unique.get(key)
                    if previous is None or item.get('source') == 'civitai.image.getGenerationData':
                        unique[key] = item
            result = service.resource_index.resolve_resources(list(unique.values()))
            result['without_metadata'] = sum(not requirements for requirements in declarations)
            return result
        async with service.resource_index.lock:
            return web.json_response(await asyncio.to_thread(report))

    @routes.post('/scene-memory/writer/inventory/refresh')
    async def refresh_inventory(request):
        return web.json_response(await importer(request).resource_index.refresh())

    @routes.get('/scene-memory/writer/model-preview/{version}')
    async def model_preview(request):
        version = request.match_info['version']
        if not re.fullmatch('[1-9][0-9]{0,11}', version):
            raise web.HTTPNotFound()
        cached = thumbnails.get(version)
        if cached and cached[0] > time.monotonic():
            url = cached[1]
        else:
            url = None
            try:
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8)) as session:
                    data = json.loads(await importer(request).fetch(
                        session, f'https://civitai.red/api/v1/model-versions/{version}', api=True))
                images = sorted((item for item in data.get('images', []) if item.get('type') == 'image'),
                                key=lambda item: item.get('nsfwLevel') or 0)
                url = next((item['url'] for item in images if urlsplit(item.get('url') or '').scheme == 'https'
                            and urlsplit(item.get('url') or '').netloc == 'image.civitai.com'), None)
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, TypeError, AttributeError):
                pass
            if len(thumbnails) >= 500:
                thumbnails.pop(next(iter(thumbnails)))
            thumbnails[version] = (time.monotonic() + (3600 if url else 60), url)
        if not url:
            raise web.HTTPNotFound()
        raise web.HTTPFound(url, headers={'Cache-Control':'private, max-age=3600'})

    @routes.get('/scene-memory/writer/references/{identity}/resources')
    async def resources(request):
        service = importer(request)
        record = service.store.get(request.match_info['identity'])
        if record is None:
            raise web.HTTPNotFound()
        async with service.resource_index.lock:
            report = await asyncio.to_thread(service.resource_index.resolve_resources,
                record['normalized'].get('resource_requirements', []), request.query.get('revision'))
        return web.json_response(report)

    @routes.post('/scene-memory/writer/inventory/alias')
    async def alias(request):
        body = await request.json()
        if not isinstance(body, dict) or not isinstance(body.get('alias'), str) or not 0 < len(body['alias'].strip()) <= 500 or not isinstance(body.get('path'), str):
            raise web.HTTPBadRequest(text='Choose a reference name and indexed local file.')
        index = importer(request).resource_index
        try:
            async with index.lock:
                await asyncio.to_thread(index.save_alias, body['alias'].strip(), body['path'])
        except (OSError, ValueError) as exc:
            raise web.HTTPBadRequest(text=str(exc)) from exc
        return web.json_response({'saved': True})

    async def run(service, batch, retry=False, analyze=True):
        async with lock:
            for item in service.store.items(batch):
                service.store.item_state(item['id'], "importing")
                try:
                    record = await service.import_reference(item['source'], retry=retry)
                    service.store.item_state(item['id'], record['status'], record['id'], record['error'])
                    if analyze:
                        await service.vision.enqueue(record)
                except Exception as exc:
                    service.store.item_state(item['id'], "failed", error=str(exc))

    def schedule(service, batch, retry=False, analyze=True):
        task = asyncio.create_task(run(service, batch, retry, analyze))
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    @routes.get('/scene-memory/writer/import-controls.js')
    async def script(request):
        return web.FileResponse(Path(__file__).with_name('reference_controls.js'))

    @routes.get('/scene-memory/writer/references')
    async def listing(request):
        records = importer(request).store.recent(limit=-1)
        for record in records:
            record.pop('raw_metadata')
            record.pop('provenance')
        return web.json_response({'references': records})

    @routes.get('/scene-memory/writer/references/{identity}')
    async def detail(request):
        value = importer(request).store.get(request.match_info['identity'])
        if value is None:
            raise web.HTTPNotFound()
        return web.json_response(value)

    @routes.get('/scene-memory/writer/references/{identity}/image')
    async def image(request):
        service = importer(request)
        record = service.store.get(request.match_info['identity'])
        if record is None or not record['asset_sha256']:
            raise web.HTTPNotFound()
        return web.FileResponse(service.assets / (record['asset_sha256'] + record['asset_extension']))

    @routes.post('/scene-memory/writer/imports')
    async def start(request):
        body = await request.json()
        sources = body.get('sources') if isinstance(body, dict) else None
        if not isinstance(sources, list) or not 1 <= len(sources) <= 500 or any(
                not isinstance(source, str) or len(source) > 4096 for source in sources):
            raise web.HTTPBadRequest(text='Paste 1–500 image links.')
        # Invalid links get their own failed item, leaving valid links runnable.
        service = importer(request)
        batch = service.store.enqueue(sources)
        schedule(service, batch, analyze=body.get('analyze', True) is True)
        return web.json_response({'batch_id': batch}, status=202)

    @routes.get('/scene-memory/writer/imports/{batch}')
    async def progress(request):
        items = importer(request).store.items(request.match_info['batch'])
        if not items:
            raise web.HTTPNotFound()
        return web.json_response({'items': items})

    @routes.post('/scene-memory/writer/imports/{batch}/retry')
    async def retry_batch(request):
        service = importer(request)
        items = service.store.items(request.match_info['batch'])
        sources = [item['source'] for item in items if item['status'] in ('failed', 'partial')]
        if not sources:
            raise web.HTTPBadRequest(text='No failed or incomplete items to retry.')
        batch = service.store.enqueue(sources)
        schedule(service, batch, True)
        return web.json_response({'batch_id': batch}, status=202)

    @routes.post('/scene-memory/writer/import-file')
    async def upload(request):
        service = importer(request)
        reader = await request.multipart()
        fields = {}
        filename = 'upload'
        async for field in reader:
            if field.name not in ('image', 'metadata', 'prompt') or field.name in fields:
                raise web.HTTPBadRequest(text='Use one image, optional JSON metadata and optional prompt.')
            value = bytearray()
            limit = LIMIT if field.name == 'image' else 1024 * 1024
            while chunk := await field.read_chunk():
                value.extend(chunk)
                if len(value) > limit:
                    raise web.HTTPRequestEntityTooLarge(max_size=limit, actual_size=len(value))
            fields[field.name] = bytes(value)
            if field.name == 'image':
                filename = field.filename or filename
        if 'image' not in fields:
            raise web.HTTPBadRequest(text='Choose an image.')
        try:
            metadata = json.loads(fields['metadata']) if fields.get('metadata') else None
            if metadata is not None and not isinstance(metadata, dict):
                raise ValueError('Metadata must be a JSON object.')
            prompt = fields.get('prompt', b'').decode('utf-8')
        except (ValueError, UnicodeError) as exc:
            raise web.HTTPBadRequest(text=str(exc)) from exc
        async with lock:
            record = await service.import_reference(filename, fields['image'], metadata, prompt)
            await service.vision.enqueue(record)
        return web.json_response(record)

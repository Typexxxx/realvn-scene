"""Installed resource identity and conservative reference dependency resolution."""
import asyncio
import hashlib
import json
import re
from pathlib import Path

import aiohttp
import folder_paths

KINDS = {'loras': 'lora', 'checkpoints': 'checkpoint', 'diffusion_models': 'checkpoint',
         'unet': 'checkpoint', 'text_encoders': 'encoder', 'clip': 'encoder', 'vae': 'vae'}
EXTENSIONS = {'.safetensors', '.gguf', '.ckpt', '.pt', '.pth', '.bin'}


def read_json(path):
    try:
        value = json.loads(path.read_text(encoding='utf-8-sig'))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def family(value):
    value = re.sub(r'[^a-z0-9]', '', str(value).lower())
    for key, result in [('anima', 'anima'), ('wan22', 'wan2.2'), ('wan21', 'wan2.1'),
                        ('krea2', 'krea2'), ('mossimage', 'moss-image'), ('flux2', 'flux2'), ('flux', 'flux1'),
                        ('illustrious', 'sdxl'), ('pony', 'sdxl'), ('sdxl', 'sdxl'),
                        ('sd15', 'sd1.5'), ('sdv1', 'sd1.5'), ('stablediffusion15', 'sd1.5')]:
        if key in value:
            return result
    return None


def identity(value):
    return str(value) if value not in (None, '', 0, '0') else None


def digest_value(value):
    value = str(value or '').lower()
    return value if re.fullmatch('[0-9a-f]{64}', value) else None


def requirement(value):
    data = value.get('data', value)
    if isinstance(data, str):
        data = {'name': data}
    if not isinstance(data, dict):
        data = {}
    civitai = data.get('civitai') or {}
    hashes = data.get('hashes') or {}
    kind = str(value.get('kind') or 'unknown').lower()
    if kind not in ('lora', 'checkpoint', 'encoder', 'vae'):
        kind = str(data.get('modelType') or data.get('type') or 'unknown').lower()
    if kind not in ('lora', 'checkpoint', 'encoder', 'vae'):
        kind = 'unknown'
    return {'kind': kind, 'category': 'diffusion_models' if data.get('unet_name') else None,
            'name': data.get('file_name') or data.get('ckpt_name') or data.get('lora_name')
            or data.get('unet_name') or data.get('vae_name') or data.get('clip_name')
            or data.get('modelName') or data.get('name') or '',
            'sha256': digest_value(data.get('sha256') or hashes.get('SHA256') or data.get('hash')),
            'model_id': identity(data.get('modelId')),
            'version_id': identity(value.get('version_id') or data.get('modelVersionId') or data.get('version_id')
                                   or civitai.get('id') or data.get('id')),
            'base_model': data.get('baseModel') or data.get('base_model') or '', 'source': value.get('source', '')}


class ResourceIndex:
    def __init__(self, store, manager_url):
        self.store = store
        self.manager_url = manager_url
        self.lock = asyncio.Lock()

    async def manager(self, session, path):
        async with session.get(self.manager_url + '/api/lm/' + path) as response:
            response.raise_for_status()
            value = await response.json()
            if not isinstance(value, dict) or value.get('error'):
                raise ValueError('Unexpected LoRA Manager inventory response.')
            return value

    async def refresh(self):
        async with self.lock:
            rows, roots, warnings = {}, {}, []
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as session:
                for category in ('loras', 'checkpoints'):
                    try:
                        result = await self.manager(session, category + '/roots')
                        roots[category] = result.get('roots', [])
                        page = 1
                        while True:
                            result = await self.manager(session, category + '/list?page=' + str(page) + '&page_size=100')
                            for item in result['items']:
                                if item.get('file_path'):
                                    rows[str(Path(item['file_path']).resolve())] = item
                            if page >= int(result['total_pages']):
                                break
                            if page >= 10000:
                                raise ValueError('Inventory pagination exceeded 10,000 pages.')
                            page += 1
                    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, KeyError) as exc:
                        warnings.append(category + ': ' + str(exc))
            for category in KINDS:
                try:
                    roots.setdefault(category, []).extend(folder_paths.get_folder_paths(category))
                except (KeyError, AttributeError):
                    pass
            files = await asyncio.to_thread(self.scan, rows, roots, warnings)
            revision = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
            with self.store.connection() as db:
                db.execute('DELETE FROM inventory_files')
                db.executemany('INSERT INTO inventory_files(path,data) VALUES(?,?)',
                               [(row['path'], json.dumps(row)) for row in files])
                db.execute('INSERT OR REPLACE INTO inventory_state VALUES(1,?,?)', (revision, json.dumps(warnings)))
            return {'revision': revision, 'count': len(files), 'warnings': warnings}

    def scan(self, rows, roots, warnings):
        paths = {}
        output = Path(folder_paths.get_output_directory()).resolve() if hasattr(folder_paths, 'get_output_directory') else None
        for category, directories in roots.items():
            for directory in dict.fromkeys(directories):
                root = Path(directory)
                if not root.is_dir():
                    if output is not None and root.resolve().is_relative_to(output) and not root.exists():
                        continue
                    warnings.append('Unavailable root: ' + str(root))
                    continue
                try:
                    for path in root.rglob('*'):
                        if path.is_file() and path.suffix.lower() in EXTENSIONS:
                            paths.setdefault(str(path.resolve()), category)
                except OSError as exc:
                    warnings.append(str(exc))
        # Stale manager entries never establish local installation.
        for path in rows:
            if Path(path).is_file():
                paths.setdefault(path, 'checkpoints' if rows[path].get('sub_type') == 'checkpoint' else 'loras')
        result = []
        for path, category in sorted(paths.items()):
            file = Path(path)
            item = {**rows.get(path, {}), **read_json(file.with_suffix('.metadata.json'))}
            manual = read_json(file.with_suffix('.scene-memory.json'))
            fetched = read_json(file.with_suffix('.scene-memory-civitai.json'))
            civitai = item.get('civitai') or fetched
            if not isinstance(civitai, dict):
                civitai = {}
            header = {}
            if file.suffix.lower() == '.safetensors':
                try:
                    with file.open('rb') as stream:
                        length = int.from_bytes(stream.read(8), 'little')
                        if 0 < length <= 8_000_000:
                            header = json.loads(stream.read(length)).get('__metadata__') or {}
                            if not isinstance(header, dict):
                                header = {}
                except (OSError, ValueError, AttributeError):
                    pass
            try:
                stamp = self.stamp(file)
            except OSError as exc:
                warnings.append(str(exc))
                continue
            result.append({'path': path, 'kind': KINDS[category], 'category': category, 'stamp': stamp,
                           'name': item.get('model_name') or file.stem,
                           'version_id': identity(civitai.get('id')), 'model_id': identity(civitai.get('modelId')),
                           'declared_sha256': digest_value(item.get('sha256') or (civitai.get('hashes') or {}).get('SHA256')),
                           'base_model': manual.get('base_model') or item.get('base_model') or civitai.get('baseModel')
                                         or header.get('ss_base_model_version') or '',
                           'triggers': manual.get('triggers', civitai.get('trainedWords', [])),
                           'description': item.get('modelDescription') or civitai.get('description') or item.get('notes', ''),
                           'tags': item.get('tags', []), 'preview': item.get('preview_url', ''),
                           'source_url': item.get('source_url') or (('https://civitai.com/models/' + str(civitai['modelId'])
                               + '?modelVersionId=' + str(civitai['id'])) if civitai.get('modelId') and civitai.get('id') else ''),
                           'excluded': bool(manual.get('exclude') or item.get('exclude'))})
        return result

    @staticmethod
    def stamp(path):
        stat = path.stat()
        return [stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns]

    def verified_hash(self, resource):
        path = Path(resource['path'])
        before = self.stamp(path)
        if before != resource['stamp']:
            raise ValueError('Resource changed. Refresh inventory.')
        encoded = json.dumps(before)
        with self.store.connection() as db:
            row = db.execute('SELECT sha256 FROM resource_hashes WHERE path=? AND stamp=?',
                             (str(path), encoded)).fetchone()
        if row:
            return row[0]
        with path.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        if self.stamp(path) != before:
            raise ValueError('Resource changed while hashing. Refresh inventory.')
        with self.store.connection() as db:
            db.execute('INSERT OR REPLACE INTO resource_hashes VALUES(?,?,?)', (str(path), encoded, digest))
        return digest

    def snapshot(self):
        with self.store.connection() as db:
            state = db.execute('SELECT * FROM inventory_state WHERE id=1').fetchone()
            files = [json.loads(row[0]) for row in db.execute('SELECT data FROM inventory_files ORDER BY path')]
        return files, state['revision'] if state else None, json.loads(state['warnings']) if state else []

    def resolve_resources(self, requirements, inventory_revision=None):
        files, revision, warnings = self.snapshot()
        if inventory_revision and revision != inventory_revision:
            raise ValueError('Inventory revision changed. Refresh this report.')
        reports = []
        for raw in requirements:
            needed = requirement(raw)
            candidates = [row for row in files if needed['kind'] in ('unknown', row['kind'])]
            matches, method, conflicts = [], None, []
            if needed['sha256']:
                # Verify hinted files first, then scan remaining candidates to detect renamed files.
                candidates.sort(key=lambda row: (row['declared_sha256'] != needed['sha256'],
                                                row['version_id'] != needed['version_id']))
                for row in candidates:
                    try:
                        if self.verified_hash(row) == needed['sha256']:
                            matches.append(row)
                    except (OSError, ValueError) as exc:
                        conflicts.append(str(exc))
                method = 'sha256'
            elif needed['version_id']:
                matches = [row for row in candidates if row['version_id'] == needed['version_id']]
                method = 'published_version'
            else:
                with self.store.connection() as db:
                    alias = db.execute('SELECT sha256 FROM resource_aliases WHERE alias=?',
                                       (needed['name'].casefold(),)).fetchone()
                if alias:
                    for row in candidates:
                        try:
                            if self.verified_hash(row) == alias[0]:
                                matches.append(row)
                        except (OSError, ValueError) as exc:
                            conflicts.append(str(exc))
                    method = 'manual_alias'
            names = [row for row in candidates if needed['name'] and
                     Path(str(needed['name']).replace('\\', '/')).stem.casefold() in
                     (Path(row['path']).stem.casefold(), str(row['name']).casefold())]
            exact = bool(matches)
            if needed['sha256'] and needed['version_id'] and any(row['version_id'] and row['version_id'] != needed['version_id'] for row in matches):
                exact = False
                conflicts.append('File hash matches but published version metadata conflicts.')
            if not matches:
                matches = names
            for row in matches:
                try:
                    if self.stamp(Path(row['path'])) != row['stamp']:
                        exact = False
                        conflicts.append('File changed since inventory refresh: ' + row['path'])
                except OSError:
                    exact = False
                    conflicts.append('File no longer exists: ' + row['path'])
            expected = family(needed['base_model'])
            compatible = ['incompatible' if expected and family(row['base_model']) and family(row['base_model']) != expected
                          else 'compatible' if expected and family(row['base_model']) == expected else 'unknown' for row in matches]
            status = 'installed' if exact else 'uncertain' if matches or conflicts or warnings or not revision or not any(
                needed[key] for key in ('name', 'sha256', 'version_id')) else 'missing'
            reports.append({'requirement': needed, 'status': status, 'match': method if exact else 'name_candidate' if matches else None,
                            'compatibility': compatible, 'candidates': matches, 'warnings': conflicts,
                            'source_url': (f"https://civitai.com/models/{needed['model_id']}?modelVersionId={needed['version_id']}"
                                           if (needed['model_id'] or '').isdigit() and (needed['version_id'] or '').isdigit()
                                           else 'https://civitai.com/api/v1/model-versions/' + needed['version_id']
                                           if (needed['version_id'] or '').isdigit() else None)})
        return {'inventory_revision': revision, 'warnings': warnings, 'resources': reports,
                'metadata_status': 'resources_declared' if requirements else 'No resources declared in this reference.'}

    def save_alias(self, alias, path):
        files, _, _ = self.snapshot()
        resource = next((row for row in files if row['path'] == path), None)
        if resource is None:
            raise ValueError('Choose an indexed local resource.')
        digest = self.verified_hash(resource)
        with self.store.connection() as db:
            db.execute('INSERT OR REPLACE INTO resource_aliases VALUES(?,?)', (alias.casefold(), digest))

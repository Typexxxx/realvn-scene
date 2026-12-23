"""Bounded image imports using the installed LoRA Manager analysis endpoints."""
import asyncio
import base64
import hashlib
import io
import json
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import urlencode, urljoin, urlsplit, urlunsplit

import aiohttp
from PIL import Image

LIMIT = 32 * 1024 * 1024
PAGE_HOSTS = frozenset({"civitai.com", "civitai.red", "civitai.green"})
HOSTS = PAGE_HOSTS | {"www." + host for host in PAGE_HOSTS} | {"image.civitai.com"}


def canonical_url(value, hosts=HOSTS):
    parts = urlsplit(value.strip())
    if parts.scheme != "https" or parts.hostname not in hosts or parts.username or parts.password or parts.port not in (None, 443):
        raise ValueError("Use an HTTPS Civitai image-page or image URL.")
    image_id = re.fullmatch(r"/images/(\d+)/?", parts.path)
    host = parts.hostname.removeprefix("www.")
    if host in PAGE_HOSTS:
        if not image_id:
            raise ValueError("Paste a Civitai image link, such as https://civitai.com/images/123.")
        return f"https://{host}/images/{image_id[1]}"
    return urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, ""))


def without_image_data(value):
    if isinstance(value, dict):
        return {key: without_image_data(item) for key, item in value.items() if key != "image_base64"}
    if isinstance(value, list):
        return [without_image_data(item) for item in value]
    return value


def graph_recipe(embedded):
    """Trace standard API graph conditioning from a single saved-image output."""
    graph = embedded.get('prompt')
    try:
        graph = json.loads(graph) if isinstance(graph, str) else graph
    except ValueError:
        return None
    if not isinstance(graph, dict) or not any(isinstance(node, dict) and 'class_type' in node for node in graph.values()):
        return None
    outputs = [key for key, node in graph.items() if isinstance(node, dict) and node.get('class_type') == 'SaveImage']
    result = {'parameters': {}, 'resources': [], 'warnings': []}
    if len(outputs) != 1:
        result['warnings'].append('Embedded graph has no unique SaveImage output. Select the recipe manually in a sidecar.')
        return result
    ancestors, pending = {}, [outputs[0]]
    while pending:
        key = pending.pop()
        if key in ancestors or key not in graph or not isinstance(graph[key], dict):
            continue
        ancestors[key] = graph[key]
        for value in graph[key].get('inputs', {}).values():
            if isinstance(value, list) and len(value) == 2 and str(value[0]) in graph and isinstance(value[1], int):
                pending.append(str(value[0]))
    samplers = [node for node in ancestors.values() if node.get('class_type') in ('KSampler', 'KSamplerAdvanced')]
    if len(samplers) != 1:
        result['warnings'].append('Embedded graph has multiple or unsupported sampling stages. Preserve the graph and supply reviewed metadata.')
        return result
    inputs = samplers[0].get('inputs', {})
    parameters = result['parameters']
    for source, target in (('steps', 'steps'), ('cfg', 'cfg_scale'), ('seed', 'seed'), ('noise_seed', 'seed'),
                           ('sampler_name', 'sampler'), ('scheduler', 'scheduler'), ('denoise', 'denoise')):
        if source in inputs and not isinstance(inputs[source], list):
            parameters[target] = inputs[source]
    for source, target in (('positive', 'prompt'), ('negative', 'negative_prompt')):
        link = inputs.get(source)
        node = ancestors.get(str(link[0]), {}) if isinstance(link, list) and len(link) == 2 else {}
        text = node.get('inputs', {}).get('text')
        if node.get('class_type') == 'CLIPTextEncode' and isinstance(text, str):
            parameters[target] = text
    for node in ancestors.values():
        values = node.get('inputs', {})
        kind = node.get('class_type')
        if kind == 'EmptyLatentImage':
            for key in ('width', 'height'):
                if type(values.get(key)) is int:
                    parameters[key] = values[key]
        resource_kind = {'CheckpointLoaderSimple': 'checkpoint', 'UNETLoader': 'checkpoint',
                         'LoraLoader': 'lora', 'LoraLoaderModelOnly': 'lora',
                         'CLIPLoader': 'encoder', 'VAELoader': 'vae'}.get(kind)
        if resource_kind:
            result['resources'].append({'kind': resource_kind, 'source': 'embedded.prompt', 'data': values})
        if kind in ('DualCLIPLoader', 'TripleCLIPLoader'):
            result['resources'].extend({'kind': 'encoder', 'source': 'embedded.prompt', 'data': {'name': name}}
                                       for key, name in values.items()
                                       if key.startswith('clip_name') and isinstance(name, str))
    return result


def normalize(raw):
    """Preserve competing observations and identify the selected source per field."""
    fields, provenance = {}, {}
    aliases = {"prompt": "positive", "negative_prompt": "negative", "negativePrompt": "negative",
               "cfgScale": "cfg", "cfg_scale": "cfg", "sampler": "sampler",
               "steps": "steps", "seed": "seed", "size": "size", "width": "width", "height": "height",
               "scheduler": "scheduler"}
    graph = graph_recipe(raw.get('embedded', {}))
    sidecar = raw.get('sidecar') or {}
    sidecar_parameters = sidecar.get('gen_params') or sidecar.get('meta') or sidecar
    api = raw.get("civitai") or {}
    api_parameters = api.get("meta") or {}
    api_source = "civitai.meta"
    if isinstance(api_parameters, dict) and isinstance(api_parameters.get("meta"), dict):
        api_parameters = api_parameters["meta"]
        api_source = "civitai.meta.meta"
    for source, parameters in (("manager_local.gen_params", raw.get("manager_local", {}).get("gen_params", {}) if graph is None else {}),
                               ("manager_url.gen_params", raw.get("manager_url", {}).get("gen_params", {})),
                               (api_source, api_parameters),
                               ('embedded.prompt', graph['parameters'] if graph else {}),
                               ("sidecar", sidecar_parameters)):
        if not isinstance(parameters, dict):
            continue
        for key, value in parameters.items():
            name = aliases.get(key, key)
            if value is None or (value == "" and name != 'negative'):
                continue
            provenance.setdefault(name, []).append({"source": source, "value": value})
            fields[name] = value
    resources = []
    for source in ("manager_local", "manager_url"):
        if source == 'manager_local' and graph is not None:
            continue
        data = raw.get(source, {})
        checkpoint = data.get("checkpoint") or data.get("model")
        if checkpoint:
            resources.append({"kind": "checkpoint", "source": source, "data": checkpoint})
        for lora in data.get("loras", []):
            resources.append({"kind": "lora", "source": source, "data": lora})
    for resource in api.get("resources") or []:
        resources.append({"kind": "source_declared", "source": "civitai.resources", "data": resource})
    for resource in (raw.get("civitai_generation") or {}).get("resources") or []:
        if isinstance(resource, dict):
            resources.append({"kind": "source_declared", "source": "civitai.image.getGenerationData",
                              "data": resource})
    if isinstance(api_parameters, dict):
        for key in ("resources", "civitaiResources"):
            declared = api_parameters.get(key)
            if isinstance(declared, list):
                resources.extend({"kind": "source_declared", "source": api_source + "." + key, "data": item}
                                 for item in declared if isinstance(item, (str, dict)))
    for identity in api.get("modelVersionIds") or []:
        resources.append({"kind": "unknown", "source": "civitai.modelVersionIds", "version_id": identity})
    sidecar = raw.get('sidecar') or {}
    for key, kind in (('checkpoint', 'checkpoint'), ('loras', 'lora'), ('resources', 'source_declared')):
        value = sidecar.get(key)
        for resource in (value if isinstance(value, list) else [value] if value else []):
            resources.append({'kind': kind, 'source': 'sidecar.' + key, 'data': resource})
    fields["resource_requirements"] = resources
    if graph is not None:
        resources.extend(graph['resources'])
        fields['graph_warnings'] = graph['warnings']
    fields["missing_fields"] = [key for key in ("positive", "negative", "steps", "cfg", "sampler", "seed", "size")
                               if key not in fields and not (key == "size" and "width" in fields and "height" in fields)]
    if not resources:
        fields["missing_fields"].append("resources")
    return fields, provenance


class ReferenceImporter:
    def __init__(self, store, manager_url="http://127.0.0.1:8188"):
        self.store = store
        self.manager_url = manager_url.rstrip("/")
        self.assets = store.directory / "assets"
        self.assets.mkdir(exist_ok=True)

    async def fetch(self, session, url, api=False, headers=None, hosts=HOSTS):
        for _ in range(5):
            parts = urlsplit(url)
            if parts.scheme != "https" or parts.hostname not in hosts or parts.username or parts.password or parts.port not in (None, 443):
                raise ValueError("The download redirected to an unsupported address. Use a local image instead.")
            async with session.get(url, allow_redirects=False, headers=headers) as response:
                if response.status in (301, 302, 303, 307, 308):
                    url = urljoin(url, response.headers.get("Location", ""))
                    continue
                response.raise_for_status()
                data = bytearray()
                async for chunk in response.content.iter_chunked(65536):
                    data.extend(chunk)
                    if len(data) > (2 * 1024 * 1024 if api else LIMIT):
                        raise ValueError("Download is too large. Image limit is 32 MB.")
                return bytes(data)
        raise ValueError("Too many download redirects.")

    async def analyze(self, session, endpoint, payload, include_image=False):
        async with session.post(self.manager_url + "/api/lm/recipes/" + endpoint, json=payload) as response:
            response.raise_for_status()
            data = bytearray()
            async for chunk in response.content.iter_chunked(65536):
                data.extend(chunk)
                if len(data) > LIMIT * 2:
                    raise ValueError("Manager response exceeded the image limit.")
            value = json.loads(data)
            if not isinstance(value, dict):
                raise ValueError("Unexpected LoRA Manager response.")
            return value if include_image else without_image_data(value)

    def save_asset(self, data):
        if len(data) > LIMIT:
            raise ValueError("Image limit is 32 MB.")
        with Image.open(io.BytesIO(data)) as image:
            if image.format not in {"PNG", "JPEG", "WEBP"}:
                raise ValueError("Use a PNG, JPEG or WebP image.")
            extension = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp"}[image.format]
            if image.width * image.height > 40_000_000:
                raise ValueError("Image exceeds 40 megapixels.")
            embedded = without_image_data(dict(image.info))
            image.verify()
        # Pillow may expose EXIF as bytes. Keep those exact bytes in JSON-safe form.
        embedded = json.loads(json.dumps(embedded, default=lambda value: {"base64": base64.b64encode(value).decode()}
                                        if isinstance(value, bytes) else str(value)))
        digest = hashlib.sha256(data).hexdigest()
        path = self.assets / (digest + extension)
        if not path.exists():
            fd, temporary = tempfile.mkstemp(dir=self.assets, suffix=".part")
            try:
                with os.fdopen(fd, "wb") as file:
                    file.write(data)
                os.replace(temporary, path)
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)
        return digest, extension, path, embedded

    async def import_reference(self, source, data=None, sidecar=None, prompt="", retry=False):
        url, image_id, raw, errors = None, None, {}, []
        raw['input'] = source
        if data is None:
            url = canonical_url(source)
            page = urlsplit(url)
            match = re.fullmatch(r"/images/(\d+)", page.path) if page.hostname in PAGE_HOSTS else None
            image_id = match[1] if match else None
            # All site domains share image IDs. Keep the old database key for deduplication.
            source = f"https://civitai.com/images/{image_id}" if image_id else url
        else:
            source = "file:" + hashlib.sha256(data).hexdigest()
            if sidecar or prompt:
                source += ":" + hashlib.sha256(json.dumps([sidecar, prompt], sort_keys=True).encode()).hexdigest()
        existing = self.store.find(source)
        if existing and not retry and existing['status'] == 'ready':
            return existing
        timeout = aiohttp.ClientTimeout(total=90)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            try:
                if data is None:
                    download = url
                    if image_id:
                        # Reuse the manager's configured/authenticated Civitai client.
                        try:
                            analyzed = await self.analyze(session, 'analyze-image', {'url': url}, include_image=True)
                            raw['manager_url'] = without_image_data(analyzed)
                            if analyzed.get('image_base64'):
                                data = base64.b64decode(analyzed['image_base64'], validate=True)
                        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
                            raw['manager_url'] = {'error': str(exc)}
                        try:
                            api = json.loads(await asyncio.wait_for(self.fetch(session,
                                f"https://{page.hostname}/api/v1/images?imageId={image_id}&nsfw=X&withMeta=true", api=True), 15))
                            raw['civitai'] = next((item for item in api.get('items', [])
                                                   if str(item.get('id')) == image_id), None)
                            if raw['civitai']:
                                download = raw['civitai'].get('url', '')
                        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
                            raw['api_error'] = str(exc)
                        try:
                            query = urlencode({'input': json.dumps({'json': {'id': int(image_id)}})})
                            generation = json.loads(await asyncio.wait_for(self.fetch(session,
                                f"https://{page.hostname}/api/trpc/image.getGenerationData?{query}", api=True,
                                headers={'Accept': 'application/json', 'User-Agent': 'Mozilla/5.0', 'Referer': url}), 15))
                            payload = generation['result']['data']['json']
                            if isinstance(payload, dict):
                                raw['civitai_generation'] = payload
                        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, KeyError, TypeError) as exc:
                            raw['generation_api_error'] = str(exc)
                        if data is None and download == url:
                            raise ValueError('Civitai could not supply this image. Import a downloaded image and optional metadata instead.')
                    if data is None:
                        data = await self.fetch(session, download)
                digest, extension, path, embedded = await asyncio.to_thread(self.save_asset, data)
                raw["embedded"] = embedded
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, OSError) as exc:
                normalized, provenance = normalize(raw)
                status = 'partial' if normalized.get('positive') else 'failed'
                return self.store.save(source, url, image_id, None, None, raw, normalized, provenance, status, str(exc))
            for key, endpoint, payload in (
                ("manager_local", "analyze-local-image", {"path": str(path)}),
                ("manager_url", "analyze-image", {"url": url} if image_id else None)):
                if payload is None:
                    continue
                if key in raw:
                    if raw[key].get('error'):
                        errors.append(raw[key]['error'])
                    continue
                try:
                    raw[key] = await self.analyze(session, endpoint, payload)
                    if raw[key].get("error"):
                        errors.append(raw[key]["error"])
                except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
                    raw[key] = {"error": str(exc)}
                    errors.append(str(exc))
        if sidecar:
            raw["sidecar"] = sidecar
        if prompt.strip():
            raw.setdefault("sidecar", {})["prompt"] = prompt.strip()
        normalized, provenance = normalize(raw)
        if normalized.get("positive"):
            errors = [error for error in errors if error != "No metadata found in this image"]
        status = "partial" if normalized["missing_fields"] else "ready"
        return self.store.save(source, url, image_id, digest, extension, raw, normalized, provenance,
                               status, " | ".join(dict.fromkeys(errors)) or None)

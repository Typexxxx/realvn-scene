"""Explicit executable workflow profiles. Smoke evidence gates automatic use."""
import hashlib
import json
import re
import threading
from pathlib import Path

import folder_paths

PROFILE_LOCK = threading.RLock()


def directory():
    path = Path(folder_paths.get_user_directory()) / 'scene_memory' / 'render_profiles'
    path.mkdir(parents=True, exist_ok=True)
    return path


def _profiles():
    result = []
    for manifest in Path(__file__).parent.glob('*.profile.json'):
        value = json.loads(manifest.read_text())
        target = directory() / (value['id']+'.json')
        if not target.exists():
            if not value.get('workflow_profile'):  # profiles that name a workflow_profile share that profile's template
                (directory()/(value['id']+'.workflow.json')).write_bytes(manifest.with_name(value['id']+'.workflow.json').read_bytes())
            target.write_text(json.dumps(value,indent=2))
    for path in directory().glob('*.json'):
        if path.name.endswith('.workflow.json'):
            continue
        value = json.loads(path.read_text(encoding='utf-8'))
        if not value.get('family_key'):  # copies made before the key existed
            from .family_guides import family_key
            value['family_key'] = family_key(value['family'])
        template = path.with_name((value.get('workflow_profile') or value['id'])+'.workflow.json')
        missing = [name for category,name in value['components'].items() if not getattr(folder_paths,'get_full_path',lambda *args:None)(category,name)]
        valid_template = template.is_file() and hashlib.sha256(template.read_bytes()).hexdigest() == value['template_sha256']
        value['enabled'] = bool(value.get('smoke_prompt_id')) and not missing and valid_template
        value['missing'] = missing
        value['template_valid'] = valid_template
        result.append(value)
    template = next((row for row in result if row['id'] == 'anima-baseline' and row['template_valid']), None)
    if template and hasattr(folder_paths, 'get_filename_list'):
        registered = {row['checkpoint'] for row in result}
        from .resource_index import read_json, family
        for name in folder_paths.get_filename_list('checkpoints'):
            if name in registered or not name.lower().endswith('.safetensors'):
                continue
            resolved = folder_paths.get_full_path('checkpoints', name)
            if not resolved:
                continue
            path = Path(resolved)
            metadata = read_json(path.with_suffix('.metadata.json'))
            manual = read_json(path.with_suffix('.scene-memory.json'))
            civitai = metadata.get('civitai')
            base = manual.get('base_model') or metadata.get('base_model') or (civitai.get('baseModel') if isinstance(civitai, dict) else None)
            if (family(base) if base else ('anima' if re.search(r'(?<![a-z])anima(?![a-z])', name, re.I) else None)) != 'anima':
                continue
            components = {**template['components'], 'checkpoints':name}
            missing = [item for category,item in components.items() if not folder_paths.get_full_path(category,item)]
            result.append({**template, 'id':'anima-local-' + hashlib.sha256(name.encode()).hexdigest()[:16],
                           'checkpoint':name, 'components':components, 'component_hashes':{},
                           'workflow_profile':'anima-baseline', 'missing':missing, 'enabled':not missing,
                           'smoke_prompt_id':None, 'strengths_evidence':'Local Anima checkpoint using the validated Anima workflow.'})
    return result


def profiles():
    with PROFILE_LOCK:
        return _profiles()


def get_profile(identity):
    row = next((row for row in profiles() if row['id'] == identity and row['enabled']), None)
    return with_component_hashes(row) if row else None


def with_component_hashes(profile):
    if not profile.get('workflow_profile'):
        return profile
    from .routing import file_hash, stamp
    hashes = {}
    for category, name in profile['components'].items():
        resolved = folder_paths.get_full_path(category,name)
        if not resolved:
            raise ValueError(f'Missing render dependency {name}.')
        path = Path(resolved)
        hashes[category] = file_hash(path, stamp(path))
    return {**profile, 'component_hashes':hashes}


def build_graph(recipe):
    graph = _recipe_graph(recipe)
    if recipe.get('init_image'):  # img2img from a saved picture (VN event pictures)
        from . import workflow_controls
        workflow_controls.apply_init_image(graph, recipe['init_image'])
    return graph


def _recipe_graph(recipe):
    from .recipe_planner import validate_recipe
    profile = validate_recipe(recipe)
    if recipe.get('version') == 2:
        from .writer_profiles import compile_graph
        return compile_graph(recipe)
    graph = json.loads((directory() / (profile.get('workflow_profile', profile['id']) + '.workflow.json')).read_text(encoding='utf-8'))
    bindings = profile['bindings']
    from . import workflow_controls
    settings = workflow_controls.settings_for(profile, recipe['checkpoint'], recipe.get('render_settings'))
    workflow_controls.apply_loader(graph, profile, recipe['checkpoint'])
    workflow_controls.apply_settings(graph, bindings, settings)
    workflow_controls.apply_stages(graph, bindings, recipe.get('stages'))
    workflow_controls.apply_second_model(graph, bindings, recipe.get('second_model'))
    final_save = graph.get(bindings.get('final_save', '249'))
    if final_save and 'filename_prefix' in final_save['inputs']:
        final_save['inputs']['filename_prefix'] = 'Anima/' + profile['id']
    graph[bindings['positive']]['inputs'] = {'value':recipe['positive']}
    graph[bindings['positive']]['class_type'] = 'PrimitiveStringMultiline'
    for node in graph.values():
        for name, value in node['inputs'].items():
            if value == [bindings['positive'], 1]:
                node['inputs'][name] = recipe.get('lighting_added', '')
    if bindings.get('primary_sampler'):
        graph[bindings['primary_sampler']]['inputs']['seed'] = recipe['seed']
    apply_stage_seeds(graph, bindings.get('primary_sampler'), recipe['seed'])
    if bindings.get('orientation'):
        node = graph[bindings['orientation']]
        node['class_type'] = 'PrimitiveInt'
        node['inputs'] = {'value': recipe['seed'] & 1}
    router = graph[bindings['router']]['inputs']
    router['positive'] = [bindings['positive'],0]
    router['recipe'] = json.dumps(recipe)
    router['replay_run'] = ''
    router['checkpoint'] = recipe['checkpoint']
    router['seed'] = recipe['seed']
    if bindings.get('background_positive'):
        graph[bindings['background_positive']]['inputs']['text'] = background_prompt(recipe['positive'])
    return graph


def stage_seed(seed, node_id):
    """A later stage's seed: fixed by the request seed and the node, so one request repeats and two requests differ."""
    return (seed * 1000003 + int(node_id)) % 2**50


def apply_stage_seeds(graph, primary, seed):
    """Every other sampler and detailer gets its own seed derived from the request seed (the template's fixed
    seeds made all images share their later stages). A seed linked to a primitive number sets that primitive."""
    for node_id, node in graph.items():
        if node_id == primary or not any(word in node['class_type'] for word in ('Sampler', 'Detailer')):
            continue
        for field in ('seed', 'noise_seed'):
            value = node['inputs'].get(field)
            if isinstance(value, list) and graph.get(str(value[0]), {}).get('class_type') == 'PrimitiveInt':
                graph[str(value[0])]['inputs']['value'] = stage_seed(seed, value[0])
            elif isinstance(value, int) and not isinstance(value, bool):
                node['inputs'][field] = stage_seed(seed, node_id)


def background_prompt(scene):
    return 'Refine the existing background while preserving its layout, perspective, subject placement and lighting direction. Match the source illustration style and palette. Add coherent material detail and atmospheric depth. Scene context: '+scene


class RecipeCheckpoint:
    CATEGORY = 'prompt/Scene Memory'
    FUNCTION = 'load'
    RETURN_TYPES = ('MODEL','CLIP','VAE')

    @classmethod
    def INPUT_TYPES(cls):
        return {'required':{'recipe':('STRING',{'forceInput':True})}}

    def load(self,recipe):
        from .recipe_planner import validate_recipe
        from nodes import CheckpointLoaderSimple
        value=json.loads(recipe)
        validate_recipe(value)
        return CheckpointLoaderSimple().load_checkpoint(value['checkpoint'])

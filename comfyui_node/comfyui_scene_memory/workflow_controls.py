"""Per-model and per-request controls for the full workflow profiles (anima-full): loader, sampler settings, stage switches."""
from . import model_settings

SAMPLER_CLASSES = ("KSampler", "KSamplerAdvanced", "FaceDetailer")
# ImpactSwitch "select" values per stage. A stage left out of the request keeps the template value.
STAGE_CHOICES = {
    "refine": {True: 1, False: 2},          # 510: Image 3 (total refinement) or skip to Image 1
    "background": {True: 1, False: 3},      # 710: background pass after the LoRAs, or skip
    "detail": {True: 1, False: 2},          # 534: face and hand detailers on or skip
    "seedvr2": {"color": 1, "original": 2, "off": 2, "full": 3},  # 540: SeedVR2 finish
}
STAGE_OFF = {stage: choices.get(False, choices.get("off")) for stage, choices in STAGE_CHOICES.items()}
SETTING_TYPES = {"steps": int, "cfg": (int, float), "width": int, "height": int, "sampler": str, "scheduler": str}


def stage_values(stages):
    """Validate a request's stage switches and return {stage: select value}."""
    if stages is None:
        return {}
    if not isinstance(stages, dict) or set(stages) - set(STAGE_CHOICES):
        raise ValueError('Stage switches are: ' + ', '.join(STAGE_CHOICES) + '.')
    values = {}
    for stage, choice in stages.items():
        try:
            values[stage] = STAGE_CHOICES[stage][choice]
        except (KeyError, TypeError):
            raise ValueError(f'Invalid value for stage {stage}.') from None
    return values


def settings_for(profile, checkpoint, request):
    """The user's sheet entry for the model, overlaid by the request's own render_settings."""
    result = {}
    if profile.get('settings_source'):
        entry = model_settings.load().model(checkpoint) or {}
        result = {field: entry[field] for field in SETTING_TYPES if field in entry}
    request = request or {}
    if not isinstance(request, dict) or any(
            field not in SETTING_TYPES or isinstance(value, bool) or not isinstance(value, SETTING_TYPES[field])
            for field, value in request.items()):
        raise ValueError('render_settings may hold steps, cfg, width, height, sampler and scheduler.')
    return {**result, **request}


def apply_loader(graph, profile, checkpoint):
    node_id = profile['bindings']['checkpoint']
    if 'diffusion_models' in profile['components']:
        graph[node_id] = {'class_type': 'UNETLoader', 'inputs': {'unet_name': checkpoint, 'weight_dtype': 'default'},
                          '_meta': graph[node_id].get('_meta', {})}
    else:  # the template's node 210 is the recipe loader; a checkpoint profile loads its file directly
        graph[node_id] = {'class_type': 'CheckpointLoaderSimple', 'inputs': {'ckpt_name': checkpoint},
                          '_meta': graph[node_id].get('_meta', {})}


def apply_settings(graph, bindings, settings):
    fixed = set(bindings.get('fixed_samplers', ()))
    if 'steps' in settings and bindings.get('steps'):
        graph[bindings['steps']]['inputs']['expression'] = str(settings['steps'])
    if 'cfg' in settings and bindings.get('cfg'):
        graph[bindings['cfg']]['inputs']['expression'] = str(settings['cfg'])
    for key, node in graph.items():
        if node['class_type'] in SAMPLER_CLASSES and key not in fixed:
            if 'sampler' in settings:
                node['inputs']['sampler_name'] = settings['sampler']
            if 'scheduler' in settings:
                node['inputs']['scheduler'] = settings['scheduler']
    if 'width' in settings and 'height' in settings and bindings.get('latent'):
        graph[bindings['latent']]['inputs'].update(width=settings['width'], height=settings['height'])


def apply_stages(graph, bindings, stages):
    bound = bindings['stages']
    for stage, value in stage_values(stages).items():
        if stage not in bound:  # a profile without this stage: off is already true, on cannot be done
            if value != STAGE_OFF[stage]:
                raise ValueError(f'This profile has no {stage} stage to switch on.')
            continue
        graph[bound[stage]]['inputs']['select'] = value
        if stage == 'refine' and value == STAGE_OFF['refine']:
            drop_refine_saves(graph, bound[stage])


def drop_refine_saves(graph, switch):
    """With the refinement skipped, the template's own intermediate saves of the two upscale passes would still make
    ComfyUI run those passes (the switch only picks which image goes on). Remove saves of the refine branch's decoders."""
    stage_1 = str(graph[switch]['inputs']['input2'][0])
    decoders, todo, seen = set(), [str(graph[switch]['inputs']['input1'][0])], set()
    while todo:
        key = todo.pop()
        node = graph.get(key)
        if node is None or key in seen or key == stage_1:  # the stage-1 image and what feeds it stay
            continue
        seen.add(key)
        if node['class_type'] == 'VAEDecode':
            decoders.add(key)
        todo += [str(v[0]) for v in node['inputs'].values() if isinstance(v, list)]
    for key in [k for k, n in graph.items() if n['class_type'] == 'SceneMemoryTrackedSave'
                and isinstance(n['inputs'].get('images'), list) and str(n['inputs']['images'][0]) in decoders]:
        del graph[key]


def second_model_value(second):
    """Validate a request's second_model: {"model": file, "loras": [[file, strength], ...] (0-3), "start_fraction": 0 < x <= 1}."""
    if second is None:
        return None
    if not isinstance(second, dict) or set(second) - {"model", "loras", "start_fraction"} or not isinstance(second.get("model"), str) or not second["model"]:
        raise ValueError('second_model needs a model file and may hold loras and start_fraction.')
    loras = second.get("loras", [])
    if not isinstance(loras, list) or len(loras) > 3 or any(
            not isinstance(row, (list, tuple)) or len(row) != 2 or not isinstance(row[0], str)
            or isinstance(row[1], bool) or not isinstance(row[1], (int, float)) for row in loras):
        raise ValueError('second_model loras are up to three [file, strength] pairs.')
    fraction = second.get("start_fraction")
    if fraction is not None and (isinstance(fraction, bool) or not isinstance(fraction, (int, float)) or not 0 < fraction <= 1):
        raise ValueError('second_model start_fraction is above 0 and at most 1.')
    return {"model": second["model"], "loras": [list(row) for row in loras], "start_fraction": fraction}


def apply_second_model(graph, bindings, second):
    """Model B takes over every sampler after stage 1: stage 2, the later refinement and background passes, the face and hand detailers.
    Stage 1 (the primary sampler) and SeedVR2 keep their own model; conditioning is shared."""
    second = second_model_value(second)
    if not second:
        return
    shift_id = next((key for key, node in graph.items() if node['class_type'] == 'ModelSamplingAuraFlow'), None)
    if shift_id is None:
        raise ValueError('A second model needs a workflow with a ModelSamplingAuraFlow node (Anima); this one has none.')
    stage_1, router = bindings.get('primary_sampler'), bindings.get('router')
    if router is None:
        raise ValueError('A second model needs the workflow to bind its "router" node; this profile has no such binding.')
    consumers = [(key, node) for key, node in graph.items()
                 if key not in (stage_1, shift_id) and node['inputs'].get('model') in ([shift_id, 0], [router, 0])]
    shift = graph[shift_id]['inputs']
    graph['3000'] = {'class_type': 'UNETLoader', 'inputs': {'unet_name': second['model'], 'weight_dtype': 'default'},
                     '_meta': {'title': 'Model B (second model)'}}
    graph['3001'] = {'class_type': 'ModelSamplingAuraFlow', 'inputs': {'model': ['3000', 0], 'shift': shift['shift'], 'sampling': shift['sampling']},
                     '_meta': {'title': 'Model B sampling shift'}}
    head = ['3001', 0]
    for index, (name, strength) in enumerate(second['loras']):
        graph[str(3002 + index)] = {'class_type': 'LoraLoaderModelOnly', 'inputs': {'model': head, 'lora_name': name, 'strength_model': strength},
                                    '_meta': {'title': 'Model B LoRA'}}
        head = [str(3002 + index), 0]
    for _, node in consumers:
        node['inputs']['model'] = list(head)
    if second['start_fraction'] is not None:
        start_id = bindings.get('stage2_start', '472')
        if start_id not in graph:
            raise ValueError(f'A second model start fraction needs the stage 2 start node {start_id}; this workflow has none.')
        graph[start_id]['inputs']['expression'] = f"floor(a * {second['start_fraction']})"


EMPTY_LATENTS = ("EmptyLatentImage", "EmptySD3LatentImage")


def _output(link, key):
    """True when an input is output 0 of node key."""
    return isinstance(link, list) and len(link) == 2 and str(link[0]) == key and link[1] == 0


def apply_init_image(graph, init):
    """img2img: start from a saved output picture instead of the empty latent. init = {"image": output-relative name,
    "denoise": above 0, at most 1}. ValueError, with the graph left as it was, when the workflow cannot take it."""
    latents = [key for key, node in graph.items() if node['class_type'] in EMPTY_LATENTS]
    if len(latents) != 1:
        raise ValueError(f'An init image needs a workflow with exactly one empty latent node; this one has {len(latents)}.')
    latent = latents[0]
    samplers = {key: node for key, node in graph.items() if _output(node['inputs'].get('latent_image'), latent)}
    if not samplers:
        raise ValueError('No sampler reads the empty latent node, so an init image would change nothing.')
    for node in samplers.values():
        if node['class_type'] not in ('KSampler', 'KSamplerAdvanced'):
            raise ValueError(f"An init image cannot set where a {node['class_type']} node starts.")
        if node['class_type'] == 'KSamplerAdvanced' and not isinstance(node['inputs'].get('steps'), (int, float)):
            raise ValueError('An init image needs a fixed steps number on the KSamplerAdvanced node.')
    decoders = [node for node in graph.values() if node['class_type'] == 'VAEDecode']
    if not decoders:
        raise ValueError('An init image needs a VAEDecode node to take the VAE from.')
    fed = [node for node in decoders if any(_output(node['inputs'].get('samples'), key) for key in samplers)]
    loader = str(max((int(key) for key in graph if str(key).isdigit()), default=0) + 1)
    graph[loader] = {'class_type': 'LoadImage', 'inputs': {'image': init['image'] + ' [output]'}}
    graph[latent] = {'class_type': 'VAEEncode', 'inputs': {'pixels': [loader, 0], 'vae': list((fed or decoders)[0]['inputs']['vae'])}}
    for node in samplers.values():
        if node['class_type'] == 'KSampler':
            node['inputs']['denoise'] = init['denoise']
        else:
            node['inputs'].update(add_noise='enable', start_at_step=round(node['inputs']['steps'] * (1 - init['denoise'])))

"""Face-only repaint of a finished scene image: the recipe's own first FaceDetailer, fed the saved
image, with the expression added to its prompt. Expression wording ported from Emotica (MIT, see the JSON)."""
import json
from pathlib import Path

EXPRESSIONS = json.loads((Path(__file__).with_name('emotica_expressions.json')).read_text(encoding='utf-8'))['expressions']
DENOISE, GUIDE_SIZE = 0.5, 640


class NoFaceDetailer(ValueError):
    pass


def _link(value):
    return isinstance(value, list) and len(value) == 2 and isinstance(value[0], str)


def _add_detailer(graph, ids):
    """For a graph with no FaceDetailer (the writer's simple graph): add one built from its KSampler, its decoder's
    VAE and the anima-full template's detailer settings and face detector. Returns its key, or None."""
    sampler = next((n['inputs'] for n in graph.values() if n['class_type'] == 'KSampler'), None)
    decode = next((n['inputs'] for n in graph.values() if n['class_type'] == 'VAEDecode'), None)
    positive = graph.get(sampler['positive'][0]) if sampler and _link(sampler.get('positive')) else None
    if not (decode and positive and 'clip' in positive['inputs']):
        return None
    template = json.loads(Path(__file__).with_name('anima-full.workflow.json').read_text(encoding='utf-8'))
    detector, key = next(ids), next(ids)
    graph[detector] = {'class_type': 'UltralyticsDetectorProvider', 'inputs': dict(template['530']['inputs'])}
    graph[key] = {'class_type': 'FaceDetailer', 'inputs': {
        **template['531']['inputs'], 'bbox_detector': [detector, 0], 'clip': positive['inputs']['clip'],
        'vae': decode['vae'], **{k: sampler[k] for k in
                                 ('model', 'seed', 'steps', 'cfg', 'sampler_name', 'scheduler', 'positive', 'negative')}}}
    return key


def face_graph(graph, image, wording):
    """A new graph: LoadImage(output image) -> first FaceDetailer -> one tracked save; nothing else. The detailer's
    prompt is its old prompt text (the router's, with LoRA triggers and lighting) plus the expression wording."""
    graph = json.loads(json.dumps(graph))
    detailers = {k for k, n in graph.items() if n['class_type'] == 'FaceDetailer'}
    first = next((k for k in detailers
                  if not (_link(graph[k]['inputs'].get('image')) and graph[k]['inputs']['image'][0] in detailers)), None)
    saves = [n for n in graph.values() if n['class_type'] == 'SceneMemoryTrackedSave']
    save_from = next((n for n in saves if n['inputs'].get('primary_output') is True), saves[0] if saves else None)
    ids = iter(str(n) for n in range(max((int(k) for k in graph if k.isdigit()), default=0) + 1, 10**9))
    if first is None and save_from is not None:
        first = _add_detailer(graph, ids)
    if first is None or save_from is None:
        raise NoFaceDetailer('This model renders without a face detailer.')
    load, joined, positive, save = next(ids), next(ids), next(ids), next(ids)
    node = graph[first]['inputs']
    old = graph.get(node['positive'][0], {}) if _link(node.get('positive')) else {}
    graph[load] = {'class_type': 'LoadImage', 'inputs': {'image': f'{image} [output]'}}
    graph[joined] = {'class_type': 'StringConcatenate',
                     'inputs': {'string_a': old.get('inputs', {}).get('text', ''), 'string_b': f', {wording}', 'delimiter': ''}}
    graph[positive] = {'class_type': 'CLIPTextEncode', 'inputs': {'text': [joined, 0], 'clip': node['clip']}}
    node.update(image=[load, 0], positive=[positive, 0], denoise=DENOISE, guide_size=GUIDE_SIZE)
    graph[save] = {'class_type': 'SceneMemoryTrackedSave',
                   'inputs': {**save_from['inputs'], 'images': [first, 0], 'primary_output': True}}
    keep, todo = set(), [save]
    while todo:
        key = todo.pop()
        if key in keep:
            continue
        keep.add(key)
        todo.extend(v[0] for v in graph[key]['inputs'].values() if _link(v) and v[0] in graph)
    return {k: graph[k] for k in keep}

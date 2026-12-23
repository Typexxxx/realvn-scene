"""Joint recipe planning with deterministic local resource validation."""
import json
import re
import uuid
from pathlib import Path

import folder_paths

from . import model_settings
from .render_profiles import get_profile, profiles, with_component_hashes
from .style_hints import known_style_fields, load_labels, matching_style_fields, matching_style_terms, style_terms


def strip_loader_syntax(text):
    return re.sub(r'<(?:lora|lyco):[^>]+>', '', text, flags=re.I).strip(' ,')


def activations(name, triggers, selected=None, reviewed=False):
    from .routing import read_json
    path = folder_paths.get_full_path('loras',name)
    if not path:
        raise ValueError('LoRA file is no longer installed.')
    manual = read_json(Path(path).with_suffix('.scene-memory.json'))
    groups = manual.get('trigger_groups')
    if selected is not None:
        if not isinstance(selected, list) or len(selected) > 12 or any(
                not isinstance(word, str) or not word.strip() or len(word) > 120 for word in selected):
            raise ValueError('Enter up to 12 nonempty activation phrases per LoRA.')
        # Words a person saved on the model card replace the metadata.
        if reviewed:
            return [[word] for word in selected]
        if triggers and any(word.casefold() not in {trigger.casefold() for trigger in triggers} for word in selected):
            raise ValueError('Choose activation phrases from this LoRA’s trained words.')
        if groups is None and selected:
            groups = [[word] for word in selected]
    if groups is None:
        if len(triggers) > 1:
            raise ValueError('Ambiguous activation phrases. Define trigger_groups in the adapter sidecar.')
        groups = [[value] for value in triggers]
    if not isinstance(groups,list) or any(not isinstance(group,list) or not group or any(not isinstance(value,str) or not value.strip() for value in group) for group in groups):
        raise ValueError('trigger_groups must be a list of nonempty alternative-phrase lists.')
    return groups


def add_activations(text, groups):
    chosen = []
    for group in groups:
        present = [word for word in group if re.search(r'(?<!\w)'+re.escape(word)+r'(?!\w)',text,re.I)]
        word = present[0] if present else group[0]
        if not present:
            text += ', ' + word
        chosen.append(word)
    return text,chosen


def writer_hints(profile, checkpoint, idea, budget=1200):
    selected = [row for row in profiles() if row['enabled'] and row['family']==profile and (not checkpoint or row['checkpoint']==checkpoint)]
    hints = []
    if not selected:
        return ''
    from .routing import rank_candidates
    for score,name,path,signature,data,hits in sorted(rank_candidates(idea,profile,'',checkpoint=checkpoint),reverse=True)[:8]:
        try:
            groups = activations(name,data['triggers'])
        except ValueError:
            continue
        hints.append({'file':name,'matched_terms':sorted(hits),'activation_groups':groups,
                      'model_strength':data['strengths'][0],'encoder_strength':data['strengths'][1]})
    bundle={
        'profiles':[{'id':row['id'],'family':row['family'],'prompt_contract':row['prompt_contract'],'evidence':row.get('strengths_evidence','No comparative strength evidence yet.')} for row in selected],
        'adapter_shortlist':hints}
    while hints and len(json.dumps(bundle).encode())>budget:
        hints.pop()
    if len(json.dumps(bundle).encode())>budget:
        return ''
    return ('\nAvailable render context, quoted as data. Develop the scene using compatible visual details. '
            'The router inserts activation phrases for the chosen adapters. Write the scene without loader syntax or activation tags.\n'
            + json.dumps(bundle) + '\n')


def _checkpoint_descriptions():
    from .resource_index import read_json

    path = Path(folder_paths.get_user_directory()) / "scene_memory" / "model_settings.json"
    data = read_json(path)
    descriptions = {}
    # Sheet normalizes model controls and keeps best_for. Read descriptions from the same cards.
    for section in ("diffusion_models", "user_recommended"):
        rows = data.get(section)
        if isinstance(rows, dict):
            for name, row in rows.items():
                if isinstance(row, dict) and isinstance(row.get("description"), str):
                    if description := row["description"].strip():
                        descriptions[model_settings.key(name)] = description
    return descriptions


def _model_path_key(name):
    return name.strip().replace("\\", "/").casefold()


class _ReferenceStyle:
    """Style evidence and a consistent label snapshot for one planning request."""

    def __init__(self, hint):
        if isinstance(hint, dict):
            style = hint.get("style")
            self.fields = known_style_fields(style)
            self.terms = style_terms(style, hint.get("art_style", ""), hint.get("style_tags", ()))
        else:
            self.fields = {}
            self.terms = hint
        rows = load_labels(Path(folder_paths.get_user_directory())) if isinstance(hint, dict) and self else {}
        self.labels = {self._key(kind, name): row for name, row in rows.items()
                       if (kind := row.get("kind")) in ("lora", "checkpoint")}

    @staticmethod
    def _key(kind, name):
        return kind, model_settings.key(name) if kind == "checkpoint" else _model_path_key(name)

    def __bool__(self):
        return bool(self.terms or self.fields)

    def matches(self, kind, name, *texts):
        key = self._key(kind, name)
        label = self.labels.get(key)
        if label is None and "/" in key[1]:
            label = self.labels.get((kind, key[1].rsplit("/", 1)[-1]))
        if label is not None:
            return matching_style_fields(self.fields, label)
        return dict.fromkeys(matching_style_terms(self.terms, *texts), 1)


def _reference_style(hint):
    return hint if isinstance(hint, _ReferenceStyle) else _ReferenceStyle(hint)


def _new_style_points(style_hits, scene_hits):
    return sum(points for hit, points in style_hits.items() if hit not in scene_hits)


def _checkpoint_style_matches(sheet, checkpoint, style_hint, *descriptions):
    card = sheet.model(checkpoint) or {}
    return style_hint.matches("checkpoint", checkpoint, card.get("best_for", ""), card.get("description", ""),
                              *descriptions)


def _profile_evidence(row, terms, sheet, style_hint, descriptions):
    checkpoint = row.get("checkpoint", "")
    scene_hits = terms & ({str(term).casefold() for term in row.get("scene_terms", [])}
                          | sheet.best_for_terms(checkpoint))
    style_hits = {}
    if style_hint:
        style_hits = _checkpoint_style_matches(sheet, checkpoint, style_hint, row.get("description", ""),
                                              descriptions.get(model_settings.key(checkpoint), ""))
    return len(scene_hits) + _new_style_points(style_hits, scene_hits), bool(style_hits)


def best_profile(available, scene, style_hint):
    terms = set(re.findall(r'\w+', scene.casefold()))
    sheet = model_settings.load()
    style_hint = _reference_style(style_hint)
    descriptions = _checkpoint_descriptions() if style_hint else {}
    scored = ((*_profile_evidence(row, terms, sheet, style_hint, descriptions), row) for row in available)
    return min(scored, key=lambda entry: (-entry[0], not entry[1], entry[2]['id']))


def choose_profile(scene, eligible_profiles=None, locked='', seed=1, modality='image', family=None,
                   style_hint=frozenset()):
    available = [row for row in profiles() if row['enabled'] and row['modality']==modality
                 and (not eligible_profiles or row['id'] in eligible_profiles)
                 and (not family or row['family']==family)]
    if locked:
        available = [row for row in available if row['id']==locked]
    if not available:
        raise ValueError('No validated installed render profile matches this request.')
    # Evidence is explicit. Neutral ties take the first profile by id: no random pick.
    best, matched_style, profile = best_profile(available, scene, style_hint)
    if locked:
        reason = 'Locked to the requested render profile.'
    elif matched_style:
        reason = 'Matched the character reference style.'
    elif best:
        reason = 'Matched reviewed profile scene terms.'
    else:
        reason = 'First validated compatible profile by id; equal scene evidence, no random pick.'
    return profile, reason


def plan_recipe(scene, eligible_profiles=None, mode='Jinja2', locked='', seed=1, max_loras=5, modality='image',
                adapter_selection=None, writer_profile=None, reviewed_triggers=False, render_options=None,
                style_hint=frozenset()):
    from .routing import compatible_base, rank_candidates, file_hash, validate_scene, database, history, tokens, GENERIC, candidate_preference, metadata, stamp
    if (not isinstance(scene, str) or not scene.strip() or len(scene) > 16000
            or mode not in ('AI', 'Jinja2') or modality not in ('image', 'video')
            or type(max_loras) is not int or not 0 <= max_loras <= 12):
        raise ValueError('Invalid recipe controls.')
    style_hint = _reference_style(style_hint)
    if writer_profile is None:
        profile, reason = choose_profile(scene, eligible_profiles, locked, seed, modality, style_hint=style_hint)
        profile = with_component_hashes(profile)
    else:
        from .writer_profiles import WriterProfiles
        profile = WriterProfiles().get(writer_profile)
        if not profile['enabled'] or modality != profile['modality']:
            raise ValueError('The Writer profile revision is unavailable for this render.')
        reason = 'Dedicated Writer profile selected.'
    positive = strip_loader_syntax(scene)
    if not positive:
        raise ValueError('Enter a visual scene description.')
    validate_scene(positive)
    with database() as db:
        prior,effects = history(db,profile['checkpoint'],' '.join(sorted(tokens(positive)-GENERIC)))
        preferences = {row['sha256']:row['bias'] for row in db.execute(
            'SELECT sha256,SUM(rating-5.5)/(2.0+COUNT(*)) bias FROM adapter_feedback WHERE checkpoint=? GROUP BY sha256',
            (profile['checkpoint'],))}
    stack, covered, excluded = [],set(),[]
    candidates=[]
    sheet = model_settings.load()
    if sheet.error:
        excluded.append({'file':'model_settings.json','reason':sheet.error})
    stage_plan, planned = None, {}
    lock = (render_options or {}).get('style_loras')  # the chat's look: exactly these style LoRAs
    if lock is not None:
        installed = set(folder_paths.get_filename_list('loras'))
        if not isinstance(lock, list) or any(name not in installed or incompatible(name, profile) for name in lock):
            raise ValueError('A locked style LoRA is missing or does not fit the render model.')
    if render_options and profile.get('bindings') and render_options.get('stage_loras') is True:
        stage_plan = plan_stage_loras(positive, sheet, profile['checkpoint'], set(folder_paths.get_filename_list('loras')),
                                      models_installed=set(folder_paths.get_filename_list('diffusion_models')),
                                      model_b_allowed=model_b_candidates(profile, render_options.get('model_b') is not False),
                                      style_hint=style_hint)
        if lock is not None:
            lock_stage_styles(stage_plan, sheet, lock, on_b=not render_options.get('second_model'))
        if render_options.get('second_model'):  # the caller's own model B and LoRAs apply, not the plan's
            stage_plan['excluded'] += [{'name':row['name'],'reason':'second_model given'} for row in stage_plan['stage2']]
            stage_plan['stage2'] = []
            stage_plan['model_b'] = render_options['second_model'].get('model')
        elif not stage_plan['model_b']:  # stage 2 LoRAs ride on model B
            stage_plan['excluded'] += [{'name':row['name'],'reason':'no model B'} for row in stage_plan['stage2']]
            stage_plan['stage2'] = []
        if adapter_selection is not None:  # the caller's own adapters apply, not stage 1 of the plan
            stage_plan['excluded'] += [{'name':row['name'],'reason':'adapters given'} for row in stage_plan['stage1']]
            stage_plan['stage1'] = []
        usable = []
        for row in stage_plan['stage1']:
            if len(usable)<max_loras and not incompatible(row['name'],profile):
                usable.append(row)
            elif len(usable)<max_loras:
                stage_plan['excluded'].append({'name':row['name'],'reason':'incompatible'})
        stage_plan['stage1'] = usable
        planned = {row['name']:row['strength'] for row in usable}
        if adapter_selection is None:  # stage 1 goes on model A through the normal stack
            adapter_selection = [{'file':name} for name in planned]
    forced = adapter_selection
    if forced is None and lock:
        forced = [{'file':name,'strength':sheet.lora_strength(name)} for name in lock][:max_loras]
    if forced is not None:
        if not isinstance(forced,list) or len(forced)>min(12,max_loras):
            raise ValueError('Choose at most the displayed LoRA limit.')
        allowed = set(folder_paths.get_filename_list('loras'))
        for choice in forced:
            if not isinstance(choice,dict) or not isinstance(choice.get('file'), str) or choice['file'] not in allowed:
                raise ValueError('Select a LoRA from your installed files.')
            name = choice['file']
            path = Path(folder_paths.get_full_path('loras',name))
            signature = stamp(path)
            data = metadata(path,signature,tuple(stamp(path.with_suffix(s)) for s in
                ('.metadata.json','.scene-memory.json','.scene-memory-civitai.json')))
            if data['disabled'] or not compatible_base(data['base'],profile['family'],profile['checkpoint']) or data['stage']!=profile['stage']:
                raise ValueError(f'{name} is excluded or incompatible with the selected render profile.')
            given = choice.get('strength')  # a strength the caller chose (the style picker's, from the sheet) beats the file's own
            given = float(given) if type(given) in (int,float) and 0<given<=1.5 else None
            selected = choice.get('triggers')
            groups = activations(name,data['triggers'],selected,reviewed_triggers)
            positive, words = add_activations(positive,groups)
            stack.append({'file':name,'sha256':file_hash(path,signature),'stage':profile['stage'],
                          'model_strength':given or data['strengths'][0],'clip_strength':given or data['strengths'][1],
                          'trigger_groups':groups,'triggers':words,'activation_choices':selected,'matches':[],
                          **({'reviewed_triggers':True} if reviewed_triggers else {})})
    for entry in stack:  # the sheet's strength, not the file's own range
        if entry['file'] in planned:
            entry['model_strength'] = entry['clip_strength'] = planned[entry['file']]
    choices = rank_candidates(positive,profile['family'],profile['stage'],allow_ambiguous=True,checkpoint=profile['checkpoint']) if max_loras and adapter_selection is None else []
    if style_hint and max_loras and adapter_selection is None:
        choices = with_style_candidates(choices, sheet, profile, style_hint)
    if lock is not None:
        choices = [row for row in choices if sheet.lora_role(row[1]) != 'style']
    recommended = sheet.good_loras(profile['checkpoint'],[row[1] for row in choices])
    for score,name,path,signature,data,hits in sorted(choices,key=lambda row:(-row[0],row[1])):
        try:
            groups = activations(name,data['triggers'])
        except ValueError as exc:
            excluded.append({'file':name,'reason':str(exc)})
            continue
        if not any(data['strengths']):
            continue
        if sheet.lora_role(name) == 'pose' and not pose_phrase_hit([data['title'], *data['triggers']], positive):
            excluded.append({'file':name,'reason':'pose LoRA needs its trigger phrase in the scene'})
            continue
        strength = sheet.lora_strength(name)  # the sheet's value, when known
        strengths = (strength,strength) if strength else data['strengths']
        candidate={'file':name,'sha256':file_hash(path,signature) if prior or preferences else '', 'stage':profile['stage'],
                      'model_strength':strengths[0],'clip_strength':strengths[1],
                      'trigger_groups':groups}
        # The recommended bonus applies only to adapters that already matched the scene or reference.
        boost = model_settings.LORA_BOOST if name in recommended else 0
        candidates.append((score+boost,candidate,hits,path,signature))
    while candidates and len(stack)<max_loras:
        ranked=[(score+candidate_preference(candidate,stack,prior,effects)+preferences.get(candidate['sha256'],0),candidate['file'],candidate,hits,path,signature)
                for score,candidate,hits,path,signature in candidates if hits-covered]
        if not ranked:
            break
        score,name,candidate,hits,path,signature=max(ranked,key=lambda row:row[:2])
        if score<3:
            break
        candidates=[row for row in candidates if row[1]['file']!=name]
        digest=candidate['sha256'] or file_hash(path,signature)
        if digest in {entry['sha256'] for entry in stack}:
            continue
        positive,choices=add_activations(positive,candidate['trigger_groups'])
        stack.append({**candidate, 'sha256':digest, 'triggers':choices, 'matches':sorted(hits-covered),
                      'selection_score':round(score, 3)})
        covered.update(hits)
    recipe = {'version':1,'id':uuid.uuid4().hex,'profile_id':profile['id'],'template_sha256':profile['template_sha256'],
              'checkpoint':profile['checkpoint'],'components':profile['components'],'component_hashes':profile['component_hashes'],'family':profile['family'],
              'modality':modality,'mode':mode,'neutral_scene':scene,'positive':positive,'negative':profile['negative'],
              'stack':stack,'seed':seed,'excluded':excluded,'selection_reason':reason}
    if render_options and profile.get('bindings'):  # full-workflow profiles only; build_graph reads these keys
        recipe.update(full_controls(profile, render_options, stage_plan,
                                    sheet.model_b_policy(profile['checkpoint'])['start_fraction']))
    if writer_profile is not None:
        recipe.update(version=2, checkpoint_id=profile['checkpoint_id'],
                      settings={**profile['settings'], **_requested_size(profile, render_options)})
        if (render_options or {}).get('init_image') is not None:
            recipe['init_image'] = _check_init_image(render_options['init_image'])
    if style_hint.terms:
        recipe['style_hint'] = sorted(style_hint.terms)
    validate_recipe(recipe)
    return recipe


def _check_size(profile, settings):
    """width and height of a simple-graph recipe: integers, multiples of 8 (16 on Anima/Krea 2), 64 to 4096."""
    step = 16 if profile['family'] in ('Anima', 'Krea 2') else 8
    for field in ('width', 'height'):
        value = settings.get(field)
        if type(value) is not int or not 64 <= value <= 4096 or value % step:
            raise ValueError(f'Invalid {field}: use a multiple of {step} from 64 to 4096.')


def _check_init_image(value):
    """A render option's init image: {"image": output-relative name, "denoise": above 0, at most 1}. ValueError when not."""
    if (not isinstance(value, dict) or not isinstance(value.get('image'), str) or not value['image']
            or isinstance(value.get('denoise'), bool) or not isinstance(value.get('denoise'), (int, float))
            or not 0 < value['denoise'] <= 1):
        raise ValueError('init_image needs an image name and a denoise above 0 and at most 1.')
    return {'image': value['image'], 'denoise': value['denoise']}


def _requested_size(profile, render_options):
    """The width and height a request asks for on a simple-graph (writer profile) recipe; nothing else is taken."""
    from . import workflow_controls
    asked = (render_options or {}).get('render_settings')
    if not asked:
        return {}
    workflow_controls.settings_for({}, profile['checkpoint'], asked)  # ValueError for a wrong type or key
    size = {key: asked[key] for key in ('width', 'height') if key in asked}
    _check_size(profile, {**profile['settings'], **size})
    return size


def _lora_style_matches(sheet, name, style_hint):
    path = Path(name)
    card = sheet.lora_meta.get(path.name.casefold(), {})
    return style_hint.matches("lora", name, path.stem, card.get("description", ""))


def with_style_candidates(choices, sheet, profile, style_hint):
    """Add reference matches to the simple graph's normal compatible LoRA candidates."""
    from .routing import compatible_base, metadata, stamp

    style_hint = _reference_style(style_hint)
    ranked = {row[1]: row for row in choices}
    for name in folder_paths.get_filename_list("loras"):
        if sheet.lora_role(name) != "style" or not name.lower().endswith(".safetensors"):
            continue
        style_hits = _lora_style_matches(sheet, name, style_hint)
        if not style_hits:
            continue
        if name in ranked:
            score, _, path, signature, data, hits = ranked[name]
        else:
            resolved = folder_paths.get_full_path("loras", name)
            if not resolved:
                continue
            path = Path(resolved)
            signature = stamp(path)
            if not signature:
                continue
            data = metadata(path, signature, tuple(stamp(path.with_suffix(suffix)) for suffix in
                (".metadata.json", ".scene-memory.json", ".scene-memory-civitai.json")))
            if (data["disabled"] or data["stage"] != profile["stage"]
                    or not compatible_base(data["base"], profile["family"], profile["checkpoint"])):
                continue
            score, hits = 0, set()
        score += model_settings.LORA_BOOST * _new_style_points(style_hits, hits)
        ranked[name] = (score, name, path, signature, data, hits | style_hits.keys())
    return ranked.values()


STAGE_ROLES = {"stage1": ("character", "pose", "composition"), "stage2": ("style", "detail")}


def pose_phrase_hit(phrases, text):
    """A pose LoRA needs a whole trigger phrase or title in the text (same test as routing.rank_candidates)."""
    from .routing import GENERIC, phrase, tokens
    source = f" {phrase(text)} "
    return any(tokens(t) - GENERIC and f" {phrase(t)} " in source for t in phrases if isinstance(t, str))


def scene_terms(scene):
    return model_settings.strong(re.findall(r"[^\W\d_]{4,}", scene.casefold()))


def plan_stage_loras(scene, sheet, checkpoint, installed, budget=2.4, per_stage=(2, 3), models_installed=None,
                     model_b_allowed=None, style_hint=frozenset()):
    """The writer's LoRAs per stage and its model B pick, from the sheet only (no randomness).

    Stage 1 (model A): character, pose, composition. Stage 2 (model B): style, detail. A LoRA is a candidate when
    it matches the scene, is marked liked, or is recommended for the checkpoint. A style LoRA can also match
    the reference style. Rank by scene and style evidence, then known strength, liked, and file name. Keep at most per_stage[1]
    LoRAs per stage, within budget and one per style family."""
    terms = scene_terms(scene)
    recommended = sheet.good_loras(checkpoint, installed)
    style_hint = _reference_style(style_hint)
    ranked = []
    for name in installed:
        role = sheet.lora_role(name)
        if role == "unknown":
            continue
        if role == "pose":
            raw = sheet.lora_meta.get(Path(name).name.casefold()) or {}
            triggers = raw.get("triggers") if isinstance(raw.get("triggers"), list) else []
            if not pose_phrase_hit([Path(name).stem, *triggers], scene):
                continue
        hits =terms & sheet.lora_terms(name)
        overlap = len(hits) if len(hits) >= 2 or role not in ("style", "detail") else 0  # one word is not evidence
        if style_hint and role == "style":
            overlap += _new_style_points(_lora_style_matches(sheet, name, style_hint), hits)
        ranked.append({"name": name, "role": role, "overlap": overlap})
    ranked.sort(key=lambda row: (-row["overlap"], sheet.lora_default(row["name"]),
                                 not sheet.lora_liked(row["name"]), row["name"]))
    plan, excluded = {"stage1": [], "stage2": []}, []
    families = {"stage1": set(), "stage2": set()}
    for row in ranked:
        name, role = row["name"], row["role"]
        if not (row["overlap"] or sheet.lora_liked(name) or name in recommended):
            continue
        stage = "stage1" if role in STAGE_ROLES["stage1"] else "stage2"
        strength = sheet.lora_strength(name)
        family = sheet.lora_style_family(name)
        if strength is None:
            excluded.append({"name": name, "reason": "no known strength"})
        elif len(plan[stage]) >= per_stage[1]:
            continue
        elif family and family in families[stage]:
            excluded.append({"name": name, "reason": "style family"})
        elif sum(item["strength"] for item in plan[stage]) + abs(strength) > budget + 1e-9:
            excluded.append({"name": name, "reason": "budget"})
        else:
            plan[stage].append({"name": name, "strength": strength, "role": role, **({"default": True} if sheet.lora_default(name) else {})})
            families[stage].add(family)
    return {"model_b": pick_model_b(scene, sheet, checkpoint, models_installed, model_b_allowed, style_hint),
            **plan, "excluded": excluded}


def lock_stage_styles(stage_plan, sheet, files, on_b=True):
    """Swap the plan's style LoRAs for the locked ones: on model B when there is one (at most 3), else on model A."""
    for stage in ('stage1', 'stage2'):
        stage_plan[stage] = [row for row in stage_plan[stage] if row['role'] != 'style']
    rows = [{'name':name, 'strength':sheet.lora_strength(name) or 0.5, 'role':'style'} for name in files]
    split = 3 if on_b and stage_plan['model_b'] else 0
    stage_plan['stage2'] = (rows[:split] + stage_plan['stage2'])[:3]
    stage_plan['stage1'] = stage_plan['stage1'] + rows[split:]


def _resolve_model_b(name, files):
    if files is None:
        return name
    key = _model_path_key(name)
    if key in files or "/" in key:
        return files.get(key)
    matches = [file for path, file in files.items() if path.rsplit("/", 1)[-1] == key]
    return matches[0] if len(matches) == 1 else None


def pick_model_b(scene, sheet, checkpoint, models_installed=None, allowed=None,
                 style_hint=frozenset()):
    """Model B file for this scene under the sheet's policy: None, the fixed model, or the best_for match.
    allowed (file names; None = no limit) holds the checkpoints of enabled profiles of model A's family."""
    policy = sheet.model_b_policy(checkpoint)
    if policy["mode"] not in ("fixed", "writer"):
        return None
    on_disk = None if models_installed is None else {_model_path_key(name): name for name in models_installed}
    eligible = on_disk
    if allowed is not None:
        eligible = {_model_path_key(file): file for name in allowed if (file := _resolve_model_b(name, on_disk))}
    if policy["mode"] == "fixed":
        return _resolve_model_b(policy["model"], eligible)
    terms = scene_terms(scene)
    style_hint = _reference_style(style_hint)
    descriptions = _checkpoint_descriptions() if style_hint else {}
    checkpoint_key = model_settings.key(checkpoint)
    checkpoint_path = _model_path_key(checkpoint)
    scored = []
    for key, file in sheet.model_files.items():
        resolved = _resolve_model_b(file, eligible)
        if not resolved or key == checkpoint_key or _model_path_key(resolved) == checkpoint_path:
            continue
        hits = terms & sheet.best_for_terms(file)
        overlap = len(hits)
        if style_hint:
            style_hits = _checkpoint_style_matches(sheet, file, style_hint, descriptions.get(key, ""))
            overlap += _new_style_points(style_hits, hits)
        scored.append((-overlap, file, resolved))
    scored.sort()
    return next((resolved for score, _, resolved in scored if score < 0), None)


def to_second_model(stage2, model_b, start_fraction):
    """The second_model control for model B: at most three model-only LoRAs, in the plan's order."""
    return {"model": model_b, "loras": [[row["name"], row["strength"]] for row in stage2[:3]], "start_fraction": start_fraction}


def model_b_candidates(profile, wanted=True):
    """Checkpoints that may be model B for this profile: enabled profiles of the same family (the file must load
    in model A's pipeline). Nothing when the request turned model B off."""
    from .family_guides import family_key
    mine = profile.get('family_key') or family_key(profile['family'])
    if not wanted or mine != 'anima':  # only the Anima template has the shift node model B hooks into
        return set()
    return {row['checkpoint'] for row in profiles() if row.get('enabled')
            and (row.get('family_key') or family_key(row['family'])) == mine and row['checkpoint'] != profile['checkpoint']}


def incompatible(name, profile):
    """True when a LoRA file cannot join this profile's stack (disabled, other base or stage, bad trigger rules)."""
    from .routing import compatible_base, metadata, stamp
    path = Path(folder_paths.get_full_path('loras',name))
    data = metadata(path,stamp(path),tuple(stamp(path.with_suffix(s)) for s in ('.metadata.json','.scene-memory.json','.scene-memory-civitai.json')))
    if data['disabled'] or not compatible_base(data['base'],profile['family'],profile['checkpoint']) or data['stage']!=profile['stage']:
        return True
    try:
        activations(name,data['triggers'])
    except ValueError:
        return True
    return False


def full_controls(profile, options, stage_plan=None, start_fraction=None):
    """Validated render_settings, stages and second_model for a full-workflow recipe. ValueError when invalid.
    A stage plan (options["stage_loras"]) supplies model B and its LoRAs unless the caller named a second_model."""
    from . import workflow_controls
    if not isinstance(options, dict) or set(options) - {'render_settings', 'stages', 'second_model', 'stage_loras', 'model_b', 'init_image', 'style_loras'}:
        raise ValueError('Full-workflow options are render_settings, stages, second_model, stage_loras and init_image.')
    if any(options.get(name) is not None and not isinstance(options[name], bool) for name in ('stage_loras', 'model_b')):
        raise ValueError('stage_loras and model_b are true or false.')
    controls = {}
    if options.get('render_settings') is not None:
        workflow_controls.settings_for({}, profile['checkpoint'], options['render_settings'])
        controls['render_settings'] = options['render_settings']
    if options.get('stages') is not None:
        workflow_controls.stage_values(options['stages'])
        controls['stages'] = options['stages']
    if options.get('init_image') is not None:
        controls['init_image'] = _check_init_image(options['init_image'])
    second = workflow_controls.second_model_value(options.get('second_model'))
    if stage_plan:
        controls['stage_plan'] = stage_plan
        if not second and stage_plan['model_b']:
            second = workflow_controls.second_model_value(to_second_model(stage_plan['stage2'], stage_plan['model_b'], start_fraction))
    if second:
        controls['second_model'] = second
    return controls


def validate_recipe(recipe):
    from .routing import compatible_base, metadata, stamp, file_hash, validate_scene
    if recipe.get('version') == 2:
        from .writer_profiles import WriterProfiles
        profile = WriterProfiles().get(recipe['profile_id'])
        settings = recipe.get('settings')
        if not profile['enabled'] or recipe.get('checkpoint_id') != profile['checkpoint_id'] or not isinstance(settings, dict) \
                or {k: v for k, v in settings.items() if k not in ('width', 'height')} != \
                   {k: v for k, v in profile['settings'].items() if k not in ('width', 'height')}:
            raise ValueError('Writer profile, settings or dependencies changed.')
        if settings != profile['settings']:  # a requested size is the only allowed difference
            _check_size(profile, settings)
    else:
        profile = get_profile(recipe['profile_id'])
    if profile is None:
        raise ValueError('Recipe profile is unavailable.')
    expected = {'version':2 if recipe.get('version') == 2 else 1,'template_sha256':profile['template_sha256'],'checkpoint':profile['checkpoint'],
                'components':profile['components'],'family':profile['family'],'modality':profile['modality'],
                'negative':profile['negative']}
    if any(recipe.get(key)!=value for key,value in expected.items()) or not isinstance(recipe.get('stack'),list) or len(recipe['stack'])>12:
        raise ValueError('Recipe profile, dependencies or template changed.')
    if recipe.get('component_hashes', profile['component_hashes']) != profile['component_hashes']:
        raise ValueError('Recipe component identities differ from the validated profile.')
    for category,name in profile['components'].items():
        resolved = folder_paths.get_full_path(category,name)
        if not resolved:
            raise ValueError(f'Missing recipe dependency {name}.')
        path = Path(resolved)
        if file_hash(path,stamp(path)) != profile['component_hashes'][category]:
            raise ValueError('Profile component bytes changed. Repeat profile validation.')
    validate_scene(recipe['positive'])
    seen = set()
    for entry in recipe['stack']:
        path = folder_paths.get_full_path('loras',entry['file'])
        if not path or entry['sha256'] in seen or file_hash(Path(path),stamp(Path(path)))!=entry['sha256']:
            raise ValueError('Recipe adapter is missing, duplicated or changed.')
        seen.add(entry['sha256'])
        data = metadata(Path(path),stamp(Path(path)),tuple(stamp(Path(path).with_suffix(s)) for s in ('.metadata.json','.scene-memory.json','.scene-memory-civitai.json')))
        if data['disabled'] or not compatible_base(data['base'],profile['family'],profile['checkpoint']) or entry['stage']!=data['stage'] or entry['stage']!=profile['stage']:
            raise ValueError('Adapter family or execution stage is incompatible.')
        if any(type(entry[key]) not in (int,float) or not 0<=entry[key]<=1.5 for key in ('model_strength','clip_strength')):
            raise ValueError('Invalid adapter strength.')
        groups = activations(entry['file'],data['triggers'],entry.get('activation_choices'),entry.get('reviewed_triggers',False))
        for group in groups:
            if not any(re.search(r'(?<!\w)'+re.escape(word)+r'(?!\w)',recipe['positive'],re.I) for word in group):
                raise ValueError('Recipe is missing a required activation phrase.')
    return profile


class PlanScene:
    CATEGORY = 'prompt/Scene Memory'
    FUNCTION = 'plan'
    RETURN_TYPES = ('STRING','STRING','STRING','STRING')
    RETURN_NAMES = ('positive_prompt','recipe','checkpoint','background_prompt')

    @classmethod
    def INPUT_TYPES(cls):
        return {'required':{'scene':('STRING',{'forceInput':True}), 'mode':(['Jinja2','AI'],),
            'locked_profile':('STRING',{'default':'anima-baseline'}),'eligible_profiles':('STRING',{'default':''}),
            'modality':(['image','video'],),'seed':('INT',{'default':1,'min':0,'max':0xffffffffffffffff,'control_after_generate':True}),
            'max_loras':('INT',{'default':5,'min':0,'max':12})}}

    def plan(self,scene,mode,locked_profile,eligible_profiles,modality,seed,max_loras):
        recipe = plan_recipe(scene,[value.strip() for value in eligible_profiles.split(',') if value.strip()],mode,locked_profile,seed,max_loras,modality)
        from .render_profiles import background_prompt
        return recipe['positive'],json.dumps(recipe),recipe['checkpoint'],background_prompt(recipe['positive'])

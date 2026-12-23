"""Background job behind /scene-memory/characters/reference: read the card, describe each image, match it to a character."""
import json
import logging
import re
from collections import Counter, defaultdict
from functools import cache
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import characters as memory, style_tags, tagger
from .characters import save_character, set_reference
from .vision_analysis import DESCRIBE_MODEL, ENUMS, analyse_image, art_style
from .writer_runtime import INFERENCE_LOCK

log = logging.getLogger(__name__)
T1, T2 = .5, .85  # provisional per-backend cutoffs


def _label(text):
    return ' '.join(re.sub(r'[-_]', ' ', text.casefold()).split())


def _qualifier(tag):
    match = re.search(r'(?:\(([^()]*)\)|\[([^\[\]]*)\])\s*$', tag)
    return _label(match[1] or match[2] or '') if match else ''


def _mentioned(label, text):
    key = _label(label)
    return bool(key and re.search(r'(?<!\w)' + re.escape(key) + r'(?!\w)', text))


def _series_for(character, copyrights, text, sole_character):
    qualifier = _qualifier(character)
    if qualifier:
        copyrights = [t for t in copyrights if _label(t['tag']) == qualifier]
    elif not sole_character:
        return '', False
    series = {_label(t['tag']): t['tag'] for t in copyrights}
    # A card mention cannot tell us which of several copyright tags belongs to this character.
    if len(series) != 1:
        return '', False
    label = next(iter(series.values()))
    return label, _mentioned(label, text)


def _character_detections(run, text=''):
    characters = [tag for tag in run['tags'] if tag['category'] == 'character']
    copyrights = [tag for tag in run['tags'] if tag['category'] == 'copyright']
    identities = {(tagger.normalise_name(tag['tag']), _qualifier(tag['tag'])) for tag in characters}
    for tag in characters:
        yield tag, *_series_for(tag['tag'], copyrights, text, len(identities) == 1)


def _limits(thresholds, model):
    limits = thresholds.get(model, (T1, T2))
    if isinstance(limits, dict):
        return limits.get('t1', limits.get('T1', T1)), limits.get('t2', limits.get('T2', T2))
    return limits


def _candidate(tag, series='', confidence=None, confirmed=False):
    return {'character_tag': tag, 'series_tag': series, 'confidence': confidence, 'confirmed_by_card': confirmed}


def _matches(tag, names, series=''):
    matches = [name for name in names if tagger.name_matches(tag, [name])]
    qualifiers = {_qualifier(name) for name in matches} - {''}
    series = _qualifier(tag) or _label(series)
    return bool(matches) and (not qualifiers or not series or series in qualifiers)


def _known_card(names):
    keys = {tagger.normalise_name(name) for name in names} - {''}
    return any(tagger.normalise_name(tag) in keys for vocab in tagger.character_tags(tagger.MODELS_DIR).values()
               for tag in vocab)


def _subject_named(subject, names):
    return any(_matches(label, names) for label in subject['identity_candidates'])


def _group_picture(record):
    return record.get('_group_picture', False) or len((record.get('vision_analysis') or {}).get('subjects', [])) > 1


def _valid_vision(record):
    vision = record.get('vision_analysis') or {}
    subjects = vision.get('subjects', [])
    ids = [s['subject_id'].strip() if isinstance(s.get('subject_id'), str) else '' for s in subjects]
    counts = Counter(ids)
    valid = [s for s, sid in zip(subjects, ids) if sid and counts[sid] == 1]
    if len(valid) == len(subjects):
        return vision
    log.warning('Dropped subjects with a blank or duplicate subject_id for %s', record['image_id'])
    return {**vision, 'subjects': valid}


def _scope_record(record, subject, names, other_names=()):
    """Image-level character tags cannot identify an unrelated person in a shared picture."""
    vision = record['vision_analysis']
    group_picture = _group_picture(record)
    identities = [*names, *(subject['identity_candidates'] if subject else [])]
    runs = []
    for run in record['tagger_runs']:
        scoped = set()
        for tag, series, _ in _character_detections(run):
            label = tag['tag']
            if not _matches(label, names, series):
                if _matches(label, other_names, series) or (group_picture and not _matches(label, identities, series)):
                    continue
            scoped.add(label)
        runs.append({**run, '_scoped_characters': scoped})
    return {**record, '_group_picture': False, 'tagger_runs': runs,
            'vision_analysis': {**vision, 'subjects': [subject] if subject else []}}


def recognise(records, names, card_text, thresholds):
    """Decide one card character's identity. Thresholds are per model, e.g. {'pixai': {'t1': .5, 't2': .85}}."""
    text = _label(card_text)
    evidence, detections, vision_names = [], [], []
    for record in records:
        record = {**record, '_group_picture': _group_picture(record), 'vision_analysis': _valid_vision(record)}
        subjects = record['vision_analysis'].get('subjects', [])
        if names and record['_group_picture']:
            matched = [subject for subject in subjects if _subject_named(subject, names)]
            record = _scope_record(record, matched[0] if len(matched) == 1 else None, names)
        for run in record['tagger_runs']:
            series_info = {tag['tag']: (series, in_card)
                           for tag, series, in_card in _character_detections(run, text)}
            scoped = run.get('_scoped_characters')
            for tag in run['tags']:
                if tag['category'] not in ('character', 'copyright'):
                    continue
                if tag['category'] == 'character':
                    if scoped is not None and tag['tag'] not in scoped:
                        continue
                    detections.append((record['image_id'], run['model_id'], tag, *series_info[tag['tag']]))
                evidence.append({'image_id': record['image_id'], 'model_id': run['model_id'],
                                 'revision': run['revision'], 'threshold_profile': run['threshold_profile'], **tag})
        for subject in (record.get('vision_analysis') or {}).get('subjects', []):
            for name in subject['identity_candidates']:
                if name.strip():
                    vision_names.append(name.strip())
                    evidence.append({'image_id': record['image_id'], 'source': 'vision_analysis',
                                     'subject_id': subject['subject_id'], 'category': 'identity_candidate', 'tag': name})

    # The card can name a different known character even if the picture's tagger missed them.
    labels = [t['tag'] for _, _, t, *_ in detections] + vision_names
    known = any(tagger.name_matches(tag['tag'], names) for _, _, tag, *_ in detections)
    if names and not known and any(not tagger.name_matches(label, names) for label in labels):
        known = _known_card(names)

    confirmed, suggestions = [], []
    for image_id, model, tag, series, series_in_card in detections:
        label, score = tag['tag'], tag['score']
        matched = _matches(label, names, series)
        if known and not matched:
            continue
        t1, t2 = _limits(thresholds, model)
        direct = matched and score >= t1
        if direct or (series_in_card and score >= t2):
            confirmed.append((image_id, model, _candidate(label, series, score, direct)))
        elif score >= t1:
            suggestions.append((image_id, model, _candidate(label, series, score)))

    # Sum repeated picture support only within its own model. Different model winners remain ambiguous.
    choices = confirmed or suggestions
    per_model, candidates = {}, {}
    for image_id, model, candidate in choices:
        tag = candidate['character_tag']
        key = tagger.normalise_name(tag), _qualifier(tag) or _label(candidate['series_tag'])
        by_picture = per_model.setdefault(model, {}).setdefault(key, {})
        by_picture[image_id] = max(by_picture.get(image_id, 0), candidate['confidence'])
        candidates.setdefault(key, candidate)
    winners = {}
    for totals in per_model.values():
        scores = {key: sum(votes.values()) for key, votes in totals.items()}
        best = max(scores.values())
        for key, score in scores.items():
            if score == best:
                winners[key] = candidates[key]
    # Confidence cannot distinguish homonyms that passed their respective thresholds.
    for base in {key[0] for key in winners}:
        variants = [key for key in candidates if key[0] == base and key[1]]
        if len(variants) > 1:
            cited = [key for key in variants if _mentioned(key[1], text)]
            for key in list(winners):
                if key[0] == base:
                    del winners[key]
            for key in cited or variants:
                winners[key] = candidates[key]
        elif variants:
            winners.pop((base, ''), None)
            winners[variants[0]] = candidates[variants[0]]
    if not confirmed:
        for label in vision_names:
            if known and not _matches(label, names):
                continue
            key = tagger.normalise_name(label), _qualifier(label)
            if not any(existing[0] == key[0] and (not key[1] or existing[1] == key[1]) for existing in winners):
                winners[key] = _candidate(label)
    values = list(winners.values())
    canon = suggestion = None
    if len(values) == 1 and confirmed:
        canon = values[0]
    elif len(values) == 1:
        suggestion = values[0]
    elif values:
        suggestion = {'candidates': values}
    return {'canon': canon, 'canon_suggestion': suggestion, 'evidence': evidence}


@cache
def _warn_no_tagger():
    log.warning('No reference tagger available; using vision observations alone')


def describe_character(path, backends=('pixai',)):
    """Read a content-addressed asset. Each model gets only the original picture."""
    with INFERENCE_LOCK:
        available = tagger.available_backends(tagger.MODELS_DIR)
        selected = [model for model in backends if model in available]
        runs = tagger.run_taggers(path, selected, tagger.MODELS_DIR) if selected else []
        if not selected:
            _warn_no_tagger()
        try:
            vision = analyse_image(path)
        except (OSError, ValueError):
            if not runs:
                raise
            log.exception('Vision analysis failed for %s; retaining tagger observations', path.stem)
            vision = None
    if not runs and vision is None:
        return None
    return {'image_id': path.stem, 'tagger_runs': runs, 'vision_analysis': vision or {}}


def _read_picture(path, sha, describe):
    # Image readers glob <digest>.* in assets, so JSON records live in a sibling subdirectory.
    directory = path.parent / 'analysis'
    saved = directory / (sha + '.json')
    try:  # the slow vision read runs once per picture (content hash); later turns reuse the saved record
        cached = json.loads(saved.read_text(encoding='utf-8'))
        if cached['image_id'] == sha and 'tagger_runs' in cached and cached['vision_analysis'].get('subjects'):  # an empty reading is read again
            return {**cached, '_group_picture': _group_picture(cached)}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    record = describe(path)
    if record is None or 'tagger_runs' not in record:  # original injected describe callback
        return record
    group_picture = _group_picture(record)
    record = {'image_id': sha, 'tagger_runs': record['tagger_runs'], 'vision_analysis': _valid_vision(record)}
    if not record['vision_analysis'].get('subjects'):  # an empty reading is a failure: not kept, read again next time
        log.warning('Picture %s: the vision model found no subject; not kept as a finished reading', sha[:12])
        return {**record, '_group_picture': group_picture}
    directory.mkdir(exist_ok=True)
    tmp = NamedTemporaryFile(mode='w', encoding='utf-8', dir=directory, delete=False)
    temporary = Path(tmp.name)
    try:
        with tmp:
            json.dump(record, tmp, ensure_ascii=False)
        temporary.replace(directory / (sha + '.json'))
    finally:
        temporary.unlink(missing_ok=True)
    return {**record, '_group_picture': group_picture}


def writer_ask(prompt):
    """One answer from the same writer model the chat writer uses (Ollama)."""
    from . import writer_runtime
    from .chat_render import _configured_writer_context, _configured_writer_model
    try:
        model = _configured_writer_model() or writer_runtime.DEFAULT_MODEL
        context = _configured_writer_context()  # same num_ctx as the writer, or Ollama reloads the model
    except Exception:
        log.exception('Writer settings unreadable; using the default writer model')
        model, context = writer_runtime.DEFAULT_MODEL, 8192
    reply = writer_runtime.ollama_post({'model': model, 'prompt': prompt, 'stream': False, 'think': False, 'keep_alive': 0,
                                       'options': {'temperature': 0, 'num_ctx': context, 'num_predict': 800}})
    return reply.get('response', '')


def card_characters(card_text, ask):
    """The characters a card describes, main first: [{"name", "appearance", "role"}]; [] when the answer is unusable."""
    answer = ask('List the characters a roleplay card describes. Reply with JSON only: '
                 '{"characters":[{"name":"","appearance":"hair, eyes, body, clothes as written","role":"main or side"}]}. '
                 'The bot itself is main; other named people on the card are side.\nCard:\n' + card_text)
    try:
        rows = json.loads(answer)["characters"]
        found = [{'name': r['name'].strip(), 'appearance': str(r.get('appearance') or '').strip(),
                  'role': 'main' if r.get('role') == 'main' else 'side'}
                 for r in rows if isinstance(r, dict) and isinstance(r.get('name'), str) and r['name'].strip()]
    except (ValueError, KeyError, TypeError, AttributeError):
        log.warning('Card character list was not usable: %r', answer[:200])
        return []
    return sorted(found, key=lambda r: r['role'] != 'main')


def pick_character(description, nearby_text, characters, ask):
    """The listed character the picture shows, or None when the answer is not exactly one listed name."""
    names = [c['name'] for c in characters]
    answer = ask('Which character from the list does this picture show?\nCharacters: ' + '; '.join(names) +
                 f'\nPicture description: {description}\nText next to the picture: {nearby_text}\n'
                 'Answer with exactly one name from the list, or none if unsure. No other words.').strip().lower()
    return next((name for name in names if name.lower() == answer), None)


def store_asset(user_directory, data):
    """Save image bytes in the asset store (Pillow-checked); returns (sha256, path)."""
    from types import SimpleNamespace
    from .reference_import import ReferenceImporter
    assets = Path(user_directory) / 'scene_memory' / 'assets'
    assets.mkdir(parents=True, exist_ok=True)
    digest, _, path, _ = ReferenceImporter.save_asset(SimpleNamespace(assets=assets), data)
    return digest, path


def describe_manual(user_directory, jobs):
    """Background: describe each manually supplied picture [(name, sha256, path)] and add it to the manual reference."""
    for name, sha, path in jobs:
        try:
            described = _read_picture(Path(path), sha, describe_character)
            if described is None:
                log.warning('No description for the manual picture of %s', name)
                continue
            if 'tagger_runs' in described:
                row = memory._find(memory._read_characters(user_directory), name) or {'name': name}
                names = [row['name'], *row.get('aliases', [])]
                subjects = described['vision_analysis'].get('subjects', [])
                matches = [s for s in subjects if _subject_named(s, names)]
                chosen = matches[0] if len(matches) == 1 else None
                if not matches and len(subjects) == 1 and not _group_picture(described) and _can_assign(subjects[0], names):
                    chosen = subjects[0]
                described = _aggregate([(described, chosen)], names, '', {})
            set_reference(user_directory, name, {'sha256': sha, 'source': 'manual', 'source_url': '', **described})
        except Exception:
            log.exception('Describing the manual picture of %s failed', name)


def vote_style(results):
    """Vote new picture fields or retain the description format of legacy callers."""
    if results and 'tagger_runs' in results[0]:
        return style_tags.vote_style([style_tags.style_from_record(r) for r in results])
    if results and 'style_family' in results[0]:
        return style_tags.vote_style(results)
    styled = [r for r in results if isinstance(r.get('style'), dict)]
    if not styled:
        return None
    style = {k: Counter(r['style'][k] for r in styled).most_common(1)[0][0] for k in ENUMS}
    notes = styled[0]['art_style'].partition('; ')[2]
    return {**styled[0], 'style': style, 'art_style': art_style(style, notes)}


vote_style_tags = style_tags.vote_style_tags


def _look(subject):
    return ', '.join(dict.fromkeys(s.strip() for s in [*subject['appearance'], *subject['clothing']] if s.strip()))


def _can_assign(subject, names):
    return not subject['identity_candidates'] or _subject_named(subject, names) or not _known_card(names)


def _subject_matches(record, characters, aliases, direct, nearby_text, ask, thresholds, card_text):
    subjects = record['vision_analysis'].get('subjects', [])
    by_name = defaultdict(list)
    unresolved = []
    for subject in subjects:
        matches = [name for name, names in aliases.items() if _subject_named(subject, names)]
        if len(matches) == 1:
            by_name[matches[0]].append(subject)
        elif not matches:
            unresolved.append(subject)
    unresolved_chars = [row for row in characters if row['name'] not in by_name]
    for subject in unresolved:
        possible = [row for row in unresolved_chars if _can_assign(subject, aliases[row['name']])]
        if possible:
            name = possible[0]['name'] if direct and len(subjects) == 1 and not _group_picture(record) else \
                pick_character(_look(subject), nearby_text, possible, ask)
            if name:
                by_name[name].append(subject)
                unresolved_chars = [row for row in unresolved_chars if row['name'] != name]  # one person per character
    # A global tag may identify a character without locating them in a group picture.
    tags = [(tag['tag'], series) for run in record['tagger_runs']
            for tag, series, _ in _character_detections(run) if tag['score'] >= _limits(thresholds, run['model_id'])[0]]
    for label, series in tags:
        matches = [name for name, names in aliases.items() if _matches(label, names, series)]
        if len(matches) == 1:
            by_name.setdefault(matches[0], [])
    if len(characters) == 1 and not subjects and not by_name:
        name = characters[0]['name']
        if (direct and not tags) or recognise([record], aliases[name], card_text, thresholds)['canon']:
            by_name[name] = []
    return {name: matches[0] if len(matches) == 1 else None for name, matches in by_name.items()}


_LOOK_TAG = re.compile(r'\b(?:hair|eyes?|bangs|makeup|lipstick|eyeshadow|eyeliner|piercings?|earrings?|choker|ponytail|braids?|twintails)\b')


def _tag_look(records):
    """Hair, eye, makeup and piercing words from the local image tagger, for a picture the vision model gave nothing for."""
    terms = [tag['tag'].replace('_', ' ') for record in records for run in record['tagger_runs'] for tag in run['tags']
             if tag['category'] == 'general' and tag['score'] >= T1 and _LOOK_TAG.search(tag['tag'].replace('_', ' '))]
    return list(dict.fromkeys(terms))


def _aggregate(pictures, names, card_text, thresholds, other_names=()):
    """Build the storage payload; global style and subject-specific look have different scopes."""
    records, scoped = [], []
    look = {'appearance': [], 'clothing': []}
    for record, subject in pictures:
        records.append(record)
        scoped.append(_scope_record(record, subject, names, other_names))
        if subject:
            for field in look:
                for value in subject[field]:
                    if value.strip() and value.strip() not in look[field]:
                        look[field].append(value.strip())
    style = vote_style(records)
    return {**recognise(scoped, names, card_text, thresholds), 'style': style,
            'style_tags': vote_style_tags(records), 'artist_tags': style_tags.artist_tags(records),
            'look': look, 'description': ', '.join([*look['appearance'], *look['clothing']]),
            'art_style': ', '.join(value for value in style.values() if value != 'unknown'), 'model': DESCRIBE_MODEL}


def collect(user_directory, payload, describe=None, ask=writer_ask, *, thresholds=None):
    """Save the card's characters, then describe and match each image; returns one result string per image."""
    characters = card_characters(payload['card_text'], ask) if payload['card_text'].strip() else []
    thresholds = thresholds or {}
    if not characters and payload.get('character'):
        characters = [{'name': payload['character'], 'appearance': '', 'role': 'main'}]
    for row in characters:
        row['name'] = save_character(user_directory, row)
    stored = memory._read_characters(user_directory)
    aliases = {row['name']: [row['name'], *(memory._find(stored, row['name']) or {}).get('aliases', [])]
               for row in characters}
    direct = (len(characters) == 1 and len(payload['images']) == 1
              and tagger.name_matches(payload.get('character') or '', aliases[characters[0]['name']]))
    results = ['unmatched'] * len(payload['images'])
    matched = defaultdict(list)
    for index, image in enumerate(payload['images']):
        try:
            described = _read_picture(Path(image['path']), image['sha256'], describe or describe_character)
            if described is None:
                results[index] = 'no_description'
            elif 'tagger_runs' in described:
                matches = _subject_matches(described, characters, aliases, direct, image.get('nearby_text', ''),
                                           ask, thresholds, payload['card_text'])
                for name, subject in matches.items():
                    matched[name].append((index, image, described, subject))
            else:
                name = characters[0]['name'] if direct else \
                    pick_character(described['description'], image.get('nearby_text', ''), characters, ask) if characters else None
                if name:
                    matched[name].append((index, image, described, None))
        except Exception:
            log.exception('Reference image %s failed', image.get('sha256', '')[:12])
            results[index] = 'error'
    for name, group in matched.items():
        try:
            first = group[0][2]
            if 'tagger_runs' in first:
                pictures = {image['sha256']: (record, subject) for _, image, record, subject in group}
                other_names = [label for person, labels in aliases.items() if person != name for label in labels]
                described = _aggregate(pictures.values(), aliases[name], payload['card_text'], thresholds, other_names)
                if not (described['look']['appearance'] or described['look']['clothing']):
                    described['look']['appearance'] = _tag_look([record for record, _ in pictures.values()])
                    described['description'] = ', '.join(described['look']['appearance'])
                if not (described['description'] or described.get('canon') or described.get('canon_suggestion')):  # nothing was read from the picture: no finished reference
                    log.warning('Reference for %s: the picture gave no look; nothing saved', name)
                    for index, *_ in group:
                        results[index] = 'no_description'
                    continue
            else:
                described = first if len(group) == 1 else vote_style([g[2] for g in group]) or first
            outcome = set_reference(user_directory, name, {
                'sha256': group[0][1]['sha256'], 'source': payload['source'], 'source_url': payload['source_url'], **described})
        except Exception:
            log.exception('Reference for %s failed', name)
            outcome = 'error'
        for index, *_ in group:
            if results[index] == 'unmatched' or outcome == 'error' or (outcome == 'saved' and results[index] != 'error'):
                results[index] = outcome
    return results

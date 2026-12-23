"""Durable writing revisions and scoped retrieval for preview and workflow writers."""
import hashlib
import json
import re
import uuid
from pathlib import Path

from .knowledge import Knowledge

DEFAULTS = {'detail': 'detailed', 'context_tokens': 16384, 'output_tokens': 2048,
            'model': 'qwen3.5:9b', 'no_thinking': False,
            'thinking_tokens': 1024}
WORDS = {'concise': 120, 'detailed': 240, 'extensive': 400}
SCORE_TAG = re.compile(r'(?<!\w)score_[1-9](?![\w])', re.I)


def score_prefix(value):
    if not isinstance(value, str) or len(value) > 90 or (value.strip() and
            any(not SCORE_TAG.fullmatch(tag.strip()) for tag in value.split(','))):
        raise ValueError('Use Anima score tags such as score_9, score_8, or leave the field empty.')
    return list(dict.fromkeys(tag.strip().lower() for tag in value.split(',') if tag.strip()))


class Feedback:
    def __init__(self, root):
        self.store = Knowledge(Path(root) / 'scene_memory')

    def legacy(self, profile):
        directory = self.store.directory / 'references'
        for suffix in ('.txt', '.corrections.txt', '.feedback.txt'):
            path = directory / (profile + suffix)
            if not path.exists():
                continue
            text = path.read_text(encoding='utf-8-sig')
            digest = hashlib.sha256(text.encode()).hexdigest()
            with self.store.connection() as db:
                old = db.execute('SELECT digest FROM legacy_imports WHERE path=?', (str(path),)).fetchone()
                if old and old[0] == digest:
                    continue
                db.execute('UPDATE writer_feedback SET active=0 WHERE source=?', (str(path),))
                blocks = [text] if suffix == '.feedback.txt' else re.split(r'(?m)^\s*---[ \t]*$', text)
                for block in blocks:
                    lines = [line for line in block.splitlines() if line.strip() and not line.lstrip().startswith('#')]
                    if lines and lines[0].lower().startswith('idea:'):
                        lines.pop(0)
                    value = '\n'.join(lines).strip()
                    if not value:
                        continue
                    identity = uuid.uuid4().hex
                    db.execute('INSERT INTO writer_feedback VALUES(?,?,?,?,?,?,?,?,?,?,?,?,CURRENT_TIMESTAMP)',
                        (identity,None,identity,None,None,'family',profile,None,
                         value if suffix == '.feedback.txt' else '',value if suffix != '.feedback.txt' else '',1,str(path)))
                db.execute('INSERT OR REPLACE INTO legacy_imports VALUES(?,?)', (str(path), digest))

    def settings(self, profile):
        with self.store.connection() as db:
            row = db.execute('SELECT data FROM writer_settings WHERE profile=?', (profile,)).fetchone()
        return {**DEFAULTS, 'score_prefix': 'score_9' if profile == 'Anima' else '',
                **(json.loads(row[0]) if row else {})}

    def save_settings(self, profile, settings):
        score_prefix(settings.get('score_prefix', ''))
        if type(settings.get('no_thinking', DEFAULTS['no_thinking'])) is not bool:
            raise ValueError('Choose a valid No thinking setting.')
        if settings.get('detail') not in WORDS or type(settings.get('context_tokens')) is not int or not 4096 <= settings['context_tokens'] <= 32768 or type(settings.get('output_tokens')) is not int or not 512 <= settings['output_tokens'] <= 8192 or settings['output_tokens'] >= settings['context_tokens'] - 2048:
            raise ValueError('Choose a detail level and leave at least 2,048 context tokens for input.')
        with self.store.connection() as db:
            db.execute('INSERT OR REPLACE INTO writer_settings VALUES(?,?)', (profile,json.dumps(settings)))

    def history(self, profile, checkpoint=''):
        self.legacy(profile)
        with self.store.connection() as db:
            return [dict(row) for row in db.execute("SELECT * FROM writer_feedback WHERE scope='global' OR (scope='family' AND scope_id=?) OR (scope='checkpoint' AND scope_id=?) ORDER BY rowid DESC", (profile,checkpoint))]

    def save(self, profile, body):
        scope = body.get('scope', 'family')
        if not isinstance(body.get('checkpoint',''),str) or type(body.get('active',True)) is not bool:
            raise ValueError('Invalid checkpoint or feedback state.')
        scope_id = '' if scope == 'global' else profile if scope == 'family' else body.get('checkpoint', '').strip()
        if scope not in ('global', 'family', 'checkpoint') or (scope != 'global' and not scope_id):
            raise ValueError('Choose a valid feedback scope and checkpoint when needed.')
        critique, corrected = body.get('critique',''), body.get('prompt','')
        rating = body.get('rating')
        if not isinstance(critique,str) or not isinstance(corrected,str) or len(critique) > 6000 or len(corrected) > 12000 or (rating is not None and (type(rating) is not int or not 1 <= rating <= 10)):
            raise ValueError('Use rating 1–10, critique up to 6,000 characters, and correction up to 12,000 characters.')
        identity = uuid.uuid4().hex
        with self.store.connection() as db:
            previous = body.get('previous_id')
            old = db.execute('SELECT * FROM writer_feedback WHERE id=?', (previous,)).fetchone() if previous else None
            if previous and (old is None or not old['active']):
                raise ValueError('Feedback changed. Reload history before editing.')
            if not critique.strip() and not corrected.strip() and rating is None and not previous:
                raise ValueError('Enter a critique, correction or writing rating.')
            for table, key in (('writer_drafts','draft_id'), ('reference_imports','reference_id')):
                if body.get(key) and db.execute('SELECT id FROM ' + table + ' WHERE id=?', (body[key],)).fetchone() is None:
                    raise ValueError('Selected draft or reference is unavailable.')
            if body.get('draft_id'):
                draft = db.execute('SELECT profile FROM writer_drafts WHERE id=?',(body['draft_id'],)).fetchone()
                if draft['profile'] != profile:
                    raise ValueError('Feedback profile must match the source draft.')
            if old:
                db.execute('UPDATE writer_feedback SET active=0 WHERE id=?', (previous,))
            db.execute('INSERT INTO writer_feedback VALUES(?,?,?,?,?,?,?,?,?,?,?,?,CURRENT_TIMESTAMP)',
                (identity,previous,old['group_id'] if old else identity,body.get('draft_id'),body.get('reference_id'),
                 scope,scope_id,rating,critique.strip(),corrected.strip(),int(body.get('active',True)), 'user'))
        return identity

    def draft(self, identity):
        with self.store.connection() as db:
            row = db.execute('SELECT * FROM writer_drafts WHERE id=?',(identity,)).fetchone()
        return dict(row) if row else None

    def save_draft(self, profile, checkpoint, idea, prompt, raw, context, settings, parent=None):
        identity = uuid.uuid4().hex
        with self.store.connection() as db:
            db.execute('INSERT INTO writer_drafts VALUES(?,?,?,?,?,?,?,?,?,CURRENT_TIMESTAMP)',
                       (identity,parent,profile,checkpoint,idea,prompt,raw,json.dumps(context),json.dumps(settings)))
        return identity

    def retrieve_context(self, profile, idea, checkpoint='', budget=3500):
        rows = [row for row in self.history(profile,checkpoint) if row['active']]
        specificity = {'global':0,'family':1,'checkpoint':2}
        # Broad guidance first. Specific/current guidance takes precedence on conflicts.
        rows.reverse()
        rows.sort(key=lambda row:specificity[row['scope']])
        candidates = [{'id':row['id'],'scope':row['scope'],'text':row['critique']} for row in rows if row['critique']]
        guidance, omitted_guidance = [], []
        used = 2
        for item in reversed(candidates):
            size = len(json.dumps(item, ensure_ascii=False).encode()) + 2
            if used + size > budget:
                omitted_guidance.append(item['id'])
                continue
            guidance.append(item)
            used += size
        guidance.reverse()
        from .references import TOKEN
        from .resource_index import family
        common = {'the', 'and', 'with', 'adult', 'scene', 'character', 'from', 'for', 'one', 'her', 'his'}
        query = set(TOKEN.findall(idea.casefold())) - common
        examples = [{'id':row['id'], 'prompt':row['corrected_prompt'], 'priority':3 if row['source']=='user' else 2,
                     'rating':row['rating'] or 0, 'reference_id':row['reference_id']} for row in reversed(rows)
                    if row['corrected_prompt'] and (row['rating'] is None or row['rating'] >= 6)]
        with self.store.connection() as db:
            reviews = {row['reference_id']:row for row in db.execute(
                'SELECT * FROM observation_reviews ORDER BY id')}
        for reference in self.store.recent(limit=-1):
            prompt = reference['normalized'].get('positive')
            review = reviews.get(reference['id'])
            notes = review['notes'] if review and review['accepted'] else ''
            metadata = reference['raw_metadata']
            base = next((item.get('baseModel') for item in (metadata.get('civitai_generation') or {}).get('resources', [])
                         if str(item.get('modelType')).lower() == 'checkpoint' and item.get('baseModel')), None)
            base = base or (metadata.get('civitai') or {}).get('baseModel') or (metadata.get('manager_url') or {}).get('base_model') or (metadata.get('manager_local') or {}).get('base_model')
            if family(base) and family(profile) and family(base) != family(profile):
                continue
            if prompt or notes:
                examples.append({'id':'reference:' + reference['id'], 'prompt':prompt or '', 'visual_notes':notes,
                                 'priority':2 if notes else 1 if family(base) else 0, 'rating':0})
        def rank(row):
            overlap = len(query.intersection(TOKEN.findall((row['prompt'] + ' ' + row.get('visual_notes', '')).casefold())))
            return row['priority'], overlap, row['rating']
        examples.sort(key=rank, reverse=True)
        selected, skipped, seen = [], [], set()
        for example in examples:
            example = {key:value for key,value in example.items() if key not in ('priority', 'rating')}
            key = ' '.join((example['prompt']+' '+example.get('visual_notes','')).lower().split())
            if key in seen:
                continue
            seen.add(key)
            for field, limit in (('prompt', 1500), ('visual_notes', 600)):
                value = example.get(field, '')
                if len(value) > limit:
                    example[field] = value[:limit].rsplit(' ', 1)[0]
            size = len(json.dumps(example).encode())
            if len(selected) >= 3 or used + size > budget:
                skipped.append(example['id'])
                continue
            selected.append(example)
            used += size
        return {'guidance':guidance,'examples':selected,'omitted_examples':skipped,
                'budget_warning':f'{len(omitted_guidance)} saved instructions did not fit this draft. Increase context or shorten older feedback.'
                if omitted_guidance else None}


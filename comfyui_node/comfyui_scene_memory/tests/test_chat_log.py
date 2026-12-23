"""The dev view of chat renders: what make_image saves and what the chat-log route lists."""
import asyncio
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base
from test_chat_render import Writer

from smcards import chat_render


def put(folder, name, data, age=0):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder/name
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding='utf-8')
    os.utime(path, (1_800_000_000 - age, 1_800_000_000 - age))


class ChatLog(unittest.TestCase):
    def setUp(self):
        self.user = Path(tempfile.mkdtemp(dir=base.TEMP))
        self.requests = self.user/'scene_memory'/'chat_requests'
        self.recipes = self.user/'scene_memory'/'recipes'

    def test_make_image_saves_idea_and_created(self):
        asyncio.run(chat_render.make_image(Writer(), self.requests, {'idea': 'a boat', 'request_id': 'cd'*16}))
        saved = json.loads((self.requests/('cd'*16+'.json')).read_text(encoding='utf-8'))
        self.assertEqual(saved['idea'], 'a boat')
        self.assertRegex(saved['created'], r'^\d{4}-\d\d-\d\dT')

    def test_merges_recipe_newest_first_and_skips_broken_files(self):
        recipe = {'checkpoint': 'm.safetensors', 'selection_reason': 'fits', 'positive': 'p', 'negative': 'n', 'seed': 5,
                  'settings': {'cfg': 4},
                  'stack': [{'file': 'a.safetensors', 'model_strength': 0.8, 'matches': ['sweet'], 'selection_score': 7.3, 'stage': 'A', 'sha256': 'x'}],
                  'excluded': [{'file': 'b.safetensors', 'reason': 'no trigger'}]}
        put(self.recipes, 'r1.json', recipe)
        put(self.requests, 'old.json', {'recipe_id': 'r1', 'prompt': 'old', 'checkpoint': 'c', 'reason': 'why'}, age=100)
        put(self.requests, 'new.json', {'recipe_id': 'missing', 'prompt': 'new', 'idea': 'i', 'created': '2027-01-01T00:00:00'})
        put(self.requests, 'bad.json', '{')
        put(self.requests, 'list.json', '[]')
        with self.assertLogs(chat_render.__name__, level='WARNING'):
            rows = chat_render.chat_log(self.user, 20)
        self.assertEqual([row['id'] for row in rows], ['new', 'old'])
        self.assertEqual((rows[0]['idea'], rows[0]['loras']), ('i', []))
        old = rows[1]
        self.assertEqual((old['checkpoint'], old['reason'], old['recipe_reason']), ('c', 'why', 'fits'))
        self.assertEqual(old['loras'], [{'file': 'a.safetensors', 'strength': 0.8, 'why': ['sweet'], 'score': 7.3, 'stage': 'A'}])
        self.assertEqual(old['excluded'], recipe['excluded'])
        self.assertEqual((old['positive'], old['negative'], old['seed'], old['settings']), ('p', 'n', 5, {'cfg': 4}))
        self.assertNotIn('sha256', json.dumps(old))

    def test_limit_is_bounded(self):
        for n in range(3):
            put(self.requests, f'{n}.json', {'recipe_id': 'x'}, age=n)
        self.assertEqual([row['id'] for row in chat_render.chat_log(self.user, 2)], ['0', '1'])
        self.assertEqual(len(chat_render.chat_log(self.user, 9999)), 3)
        self.assertEqual(chat_render.chat_log(self.user, 'junk'), chat_render.chat_log(self.user, 20))

    def test_no_folder_gives_empty_list(self):
        self.assertEqual(chat_render.chat_log(self.user, 20), [])


if __name__ == '__main__':
    unittest.main()

"""SillyTavern add-on: chat import, run in node."""
import shutil
import subprocess
import unittest
from pathlib import Path

ADDON = Path(__file__).resolve().parents[2] / "sillytavern_addon"

NODE_TESTS = r"""
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { test } = require('node:test');

const addon = process.argv[2];
const load = (name) => import('data:text/javascript;base64,' + Buffer.from(readFileSync(join(addon, name), 'utf8')).toString('base64'));
const bridge = { origin: 'http://127.0.0.1:8790', key: 'fixture' };
const chatText = [{ chat_metadata: {}, user_name: 'unused' }, { name: 'Mara', is_user: false, mes: 'Hi "you"\nthere' }, { name: 'User', is_user: true, mes: 'Hey' }]
  .map((line) => JSON.stringify(line)).join('\n');

async function runImport({ withChat = true, importReply = { res: true, fileNames: ['Mara - now imported.jsonl'] }, lorebook = false } = {}) {
  const { importJanitorExport } = await load('setup.js');
  const calls = [];
  const out = {};
  global.fetch = async (target, options) => {
    if (target.startsWith(bridge.origin)) {
      return new Response(target.includes('/file/' + (lorebook ? 2 : 1) + '?') ? chatText : 'bytes');
    }
    calls.push([target, options.body]);
    if (target === '/api/characters/import') return Response.json({ file_name: 'mara' });
    if (target === '/api/worldinfo/import') return Response.json({ name: 'Mara' });
    if (target === '/api/chats/import') return Response.json(importReply);
    return Response.json({});
  };
  const files = [{ kind: 'card', name: 'card.png' }, ...(lorebook ? [{ kind: 'lorebook', name: 'Mara.json' }] : []),
    ...(withChat ? [{ kind: 'chat', name: 'chat.jsonl' }] : [])];
  const ctx = { name1: 'Kai', getRequestHeaders: () => ({}), updateWorldInfoList() {}, getCharacters() {} };
  await importJanitorExport({ id: 'Mara-1', name: 'Mara', created: 'x', files }, bridge, ctx,
    (text) => { out.notice = text; }, async (receipt) => { out.receipt = receipt; return true; });
  return { calls, ...out };
}

test('the chat is imported after the card and opened with it', async () => {
  const { calls, notice, receipt } = await runImport();
  assert.deepEqual(calls.map((c) => c[0]), ['/api/characters/import', '/api/chats/get', '/api/chats/import', '/api/characters/merge-attributes']);
  const form = calls[2][1];
  assert.equal(form.get('file_type'), 'jsonl');
  assert.equal(form.get('avatar_url'), 'mara.png');
  assert.equal(form.get('character_name'), 'Mara');
  assert.equal(form.get('user_name'), 'Kai');
  const lines = (await form.get('avatar').text()).split('\n').map((line) => JSON.parse(line));
  assert.deepEqual(lines.slice(1).map((line) => [line.name, line.mes]), [['Mara', 'Hi "you"\nthere'], ['Kai', 'Hey']]);
  assert.deepEqual(JSON.parse(calls[3][1]), { avatar: 'mara.png', chat: 'Mara - now imported' });
  assert.match(notice, /card, chat,/);
  assert.deepEqual([receipt.assets.done, receipt.assets.total], [1, 1]);
});

test('a failed chat import is named and the rest still imports', async () => {
  const { calls, notice } = await runImport({ importReply: { error: true }, lorebook: true });
  assert.ok(calls.some((c) => c[0] === '/api/worldinfo/import'));
  assert.match(notice, /card, lorebook,/);
  assert.match(notice, /Failed: chat \(/);
});

test('a bundle without a chat imports as before', async () => {
  const { calls, notice } = await runImport({ withChat: false });
  assert.deepEqual(calls.map((c) => c[0]), ['/api/characters/import']);
  assert.doesNotMatch(notice, /chat/);
});

"""


@unittest.skipUnless(shutil.which("node"), "Node.js is required for the add-on tests")
class StCarry(unittest.TestCase):
    def test_addon(self):
        result = subprocess.run(["node", "-", str(ADDON)], input=NODE_TESTS, capture_output=True,
                                text=True, encoding="utf-8", timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()

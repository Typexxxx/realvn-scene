"""Exercise the Janitor export UI and SillyTavern importer offline."""

import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_userscript_readers import FIXTURE_PLATFORM, HERE, SCRIPT, run_page
from test_userscript_vn import js

CHARACTER = json.loads((HERE / 'fixtures/janitor_export_character.json').read_text(encoding='utf-8'))
SCRIPT_DATA = json.loads((HERE / 'fixtures/janitor_export_script.json').read_text(encoding='utf-8'))
CARD_ID = CHARACTER['id']
SESSION_TOKEN = 'fixture-janitor-session-token'
CHAT_MESSAGES = [
    {'is_bot': True, 'message': 'The lantern turns.', 'created_at': '2026-12-01T10:00:00+00:00', 'is_main': True},
]


def export_page(actions, *, private=False, hidden=False, avatar_status=200,
                first_lookup_status=200, script_status=200, script_data=SCRIPT_DATA, notices=None,
                chat_status=200, messages=CHAT_MESSAGES):
    character = dict(CHARACTER, showdefinition=not hidden)
    if hidden:
        character.update(personality='', scenario='', example_dialogs='')
    bridge = dict(ok=True, name=CHARACTER['name'], sprites=2, backgrounds=1,
                  lorebook=not private and script_status == 200 and isinstance(script_data.get('script'), list),
                  definition_hidden=hidden)
    if notices is not None:
        bridge['notices'] = notices
    options = dict(avatarStatus=avatar_status, firstLookupStatus=first_lookup_status, scriptStatus=script_status,
                   chatStatus=chat_status, messages=messages)
    html = ('<!doctype html><meta charset=utf-8><pre id=out>pending</pre>'
            '<ul><li class="_messageDisplayWrapper_fixture"><div class="_messageBody_fixture">'
            '<p>Mara watches the harbor.</p></div></li>'
            '<li class="_messageDisplayWrapper_fixture"><div class="_messageBody_fixture">'
            '<p>The lantern turns.</p></div></li></ul><script>'
            f'{FIXTURE_PLATFORM}const userscript = {js(SCRIPT.read_text(encoding="utf-8"))};'
            f'const character = {js(character)}, lore = {js(script_data)}, bridge = {js(bridge)};'
            f'const privateLore = {js(private)}, token = {js(SESSION_TOKEN)}, caseOptions = {js(options)};'
            """
            const pageUrl = new URL('https://janitorai.com/chats/characters/chat-fixture');
            const result = {api: [], gm: []};
            let chatLookups = 0;
            localStorage.setItem('sb-fixture-auth-token', JSON.stringify({access_token: token}));
            window.smPlatform = fixturePlatform({tunnel: 'https://bridge.invalid', key: 'fixture-bridge-key'}, request => {
              result.gm.push({method: request.method, url: request.url, headers: request.headers,
                              data: request.data, responseType: request.responseType});
              const isAvatar = request.url === 'https://ella.janitorai.com/bot-avatars/' + character.avatar;
              if (request.method === 'GET' && isAvatar && request.responseType === 'arraybuffer') {
                request.onload({status: caseOptions.avatarStatus, response: Uint8Array.of(1, 2, 3).buffer});
              } else if (request.method === 'POST' && request.url === 'https://bridge.invalid/v1/export') {
                request.onload({status: 200, responseText: JSON.stringify(bridge)});
              } else {
                request.onload({status: 404, responseText: '{}'});
              }
            });
            window.fetch = async (url, options) => {
              const target = new URL(url, pageUrl.origin);
              result.api.push({url: target.href, credentials: options.credentials,
                               headers: Object.fromEntries(new Headers(options.headers))});
              const path = target.pathname;
              const send = (data, status = 200) => ({ok: status < 400, status, json: async () => data});
              if (path === '/hampter/chats/chat-fixture') {
                if (++chatLookups === 1 && caseOptions.firstLookupStatus !== 200) {
                  return send({}, caseOptions.firstLookupStatus);
                }
                if (chatLookups > 1 && caseOptions.chatStatus !== 200) return send({}, caseOptions.chatStatus);
                return send({character: {id: character.id}, chatMessages: caseOptions.messages});
              }
              if (path === '/hampter/chats/alternate-shape') return send({chat: {character_id: character.id}});
              if (path === '/hampter/chats/no-character') return send({chat: {}});
              if (path === '/hampter/characters/' + character.id) return send(character);
              if (path === '/hampter/script/' + character.scripts[0].id) {
                return privateLore ? send({error: 'private'}, 403) : send(lore, caseOptions.scriptStatus);
              }
              return send({}, 404);
            };
            new Function('location', 'setInterval', userscript)(pageUrl, () => {});
            const adapter = smReaders.adapter;
            const tick = () => new Promise(resolve => setTimeout(resolve, 0));
            const button = () => document.querySelector('.smv-menu .smv-export');
            (async () => {
            """ + actions + """
            })().catch(error => { result.error = error.message; }).finally(() => {
              document.getElementById('out').textContent = JSON.stringify(result);
            });
            </script>""")
    return run_page(html)


class JanitorExport(unittest.TestCase):
    def test_can_export_on_chat_page(self):
        result = export_page("""
          result.chat = await adapter.canExport?.();
          await tick();
          result.besideMap = ['MAP', 'ACT'].includes(button()?.previousElementSibling.textContent) && !button().hidden;  // ACT sits between them since VN Part 1
          pageUrl.pathname = '/chats/alternate-shape';
          result.alternate = await adapter.canExport?.();
          pageUrl.pathname = '/chats/no-character';
          result.missing = await adapter.canExport?.();
          pageUrl.pathname = '/chats/characters/';
          result.incomplete = await adapter.canExport?.();
          pageUrl.pathname = '/characters/' + character.id;
          result.catalog = await adapter.canExport?.();
        """)
        keys = ('chat', 'besideMap', 'alternate', 'missing', 'incomplete', 'catalog')
        self.assertEqual([result.get(key) for key in keys], [True, True, True, False, False, False])
        self.assertEqual(len(result['api']), 3)

    def test_export_posts_card_without_token(self):
        result = export_page("""
          await tick();
          const exportButton = button();
          if (exportButton && !exportButton.hidden) exportButton.click();
          await tick();
          const note = document.querySelector('.smv-note');
          result.notice = note.hidden ? null : note.textContent;
        """)
        posts = [r for r in result['gm'] if r['url'].endswith('/v1/export')]
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0]['headers']['Authorization'], 'Bearer fixture-bridge-key')
        self.assertEqual(json.loads(posts[0]['data']), {
            'source': 'janitor', 'character_id': CARD_ID, 'chat_id': 'chat-fixture', 'character': CHARACTER,
            'script': SCRIPT_DATA, 'avatar_b64': 'AQID', 'marks': ['the lantern turns', 'mara watches the harbor'],
            'chat_messages': CHAT_MESSAGES,
        })
        self.assertNotIn(SESSION_TOKEN, json.dumps(result['gm']))
        self.assertEqual([r['url'] for r in result['api']], [
            'https://janitorai.com/hampter/chats/chat-fixture',
            f'https://janitorai.com/hampter/characters/{CARD_ID}',
            f"https://janitorai.com/hampter/script/{CHARACTER['scripts'][0]['id']}",
            'https://janitorai.com/hampter/chats/chat-fixture',
        ])
        for request in result['api']:
            self.assertEqual(request['credentials'], 'include')
            self.assertEqual(request['headers']['authorization'], f'Bearer {SESSION_TOKEN}')
        self.assertEqual(result['notice'], f"Saved {CHARACTER['name']}: 2 sprites, 1 rooms, lorebook. "
                                          'In SillyTavern: REALVN Scene -> Import.')

    def test_chat_lookup_failure_shows_retry_and_click_retries(self):
        result = export_page("""
          await tick();
          const exportButton = button();
          result.visible = !exportButton.hidden;
          result.label = exportButton.textContent;
          result.title = exportButton.title;
          if (!exportButton.hidden) exportButton.click();
          await tick();
          result.notice = document.querySelector('.smv-note').textContent;
          await adapter.canExport();
        """, first_lookup_status=503)
        self.assertTrue(result['visible'])
        self.assertIn('Retry export', result['label'])
        self.assertIn('503', result['title'])
        chats = [request for request in result['api'] if request['url'].endswith('/chats/chat-fixture')]
        self.assertEqual(len(chats), 3)  # failed lookup, retry, then the messages for the export
        self.assertIn(f"Saved {CHARACTER['name']}", result['notice'])

    def test_chat_error_still_exports_and_says_the_chat_is_missing(self):
        result = export_page('result.notice = await adapter.exportToSt();', chat_status=500)
        post = next(r for r in result['gm'] if r['url'].endswith('/v1/export'))
        self.assertNotIn('chat_messages', json.loads(post['data']))
        self.assertTrue(result['notice'].startswith(f"Saved {CHARACTER['name']}"), result['notice'])
        self.assertIn('Chat messages are missing', result['notice'])

    def test_missing_avatar_still_posts_and_mentions_placeholder(self):
        result = export_page('result.notice = await adapter.exportToSt();', avatar_status=404)
        posts = [request for request in result['gm'] if request['url'].endswith('/v1/export')]
        self.assertEqual(len(posts), 1)
        self.assertEqual(json.loads(posts[0]['data'])['avatar_b64'], '')
        self.assertIn('placeholder', result['notice'])

    def test_unsupported_public_script_is_reported_as_omitted(self):
        for data in ({'unsupported': []}, {'script': {'unsupported': []}}, {'script': 'not JSON'}, {'script': [None]}):
            with self.subTest(data=data):
                result = export_page('result.notice = await adapter.exportToSt();', script_data=data)
                posts = [request for request in result['gm'] if request['url'].endswith('/v1/export')]
                self.assertEqual(len(posts), 1)
                self.assertIsNone(json.loads(posts[0]['data'])['script'])
                self.assertIn('omitted', result['notice'])

    def test_public_script_payload_keeps_metadata_and_original_records(self):
        raw = {**SCRIPT_DATA, 'name': 'Harbor lore', 'script': json.dumps(SCRIPT_DATA['script'])}
        result = export_page('result.notice = await adapter.exportToSt();', script_data=raw)
        (post,) = [request for request in result['gm'] if request['url'].endswith('/v1/export')]
        self.assertEqual(json.loads(post['data'])['script'], raw)

    def test_script_401_reports_authorization_failure(self):
        result = export_page('result.notice = await adapter.exportToSt();', script_status=401)
        self.assertIn('authorization', result['notice'])
        self.assertNotIn('private', result['notice'])

    def test_export_notice_shows_bridge_asset_messages(self):
        messages = ['Could not match the chat room.', 'Sprite joy was missing.']
        result = export_page('result.notice = await adapter.exportToSt();', notices=messages)
        for message in messages:
            self.assertIn(message, result['notice'])

    def test_private_script_posts_null_and_says_so(self):
        result = export_page('result.notice = await adapter.exportToSt?.();', private=True)
        posts = [r for r in result['gm'] if r['url'].endswith('/v1/export')]
        self.assertEqual(len(posts), 1)
        self.assertIsNone(json.loads(posts[0]['data'])['script'])
        self.assertIn('Lorebook is private, saved without it.', result['notice'])

    def test_hidden_definition_notice(self):
        result = export_page('result.notice = await adapter.exportToSt?.();', hidden=True)
        self.assertIn(f"Saved {CHARACTER['name']}", result.get('notice', ''))
        self.assertIn('The definition is hidden by its creator', result['notice'])

    def test_button_hidden_when_adapter_cannot_export(self):
        core = (HERE.parents[1] / 'scene_core/core.js').read_text(encoding='utf-8')
        html = ('<!doctype html><meta charset=utf-8><pre id=out>pending</pre><script>'
                f'{core}'
                """
                (async () => {
                  const make = extra => createSceneCore({settings: {mode: 'vn'}, lastCharacterMessage: () => null,
                    onNewMessage: () => () => {}, mount: el => document.body.append(el),
                    unmount: () => document.querySelector('.smv-root').remove(), ...extra});
                  const states = [];
                  for (const extra of [{}, {canExport: () => false, exportToSt: async () => 'Saved'}]) {
                    const core = make(extra);
                    core.start();
                    await Promise.resolve();
                    const button = [...document.querySelectorAll('.smv-menu button')]
                      .find(el => el.textContent === 'Export to ST');
                    states.push(button?.hidden ?? null);
                    core.stop();
                  }
                  document.getElementById('out').textContent = JSON.stringify(states);
                })();
                </script>""")
        self.assertEqual(run_page(html), [True, True])


class SillyTavernExport(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node.js is required for the SillyTavern importer tests')
    def test_import_revision_world_link_and_refresh(self):
        result = subprocess.run(['node', '-', str(HERE.parents[1])], input=SILLYTAVERN_TESTS,
                                capture_output=True, text=True, encoding='utf-8', timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


SILLYTAVERN_TESTS = r"""
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { test } = require('node:test');

const addon = join(process.argv[2] || process.cwd(), 'sillytavern_addon');
const moduleUrl = source => 'data:text/javascript;base64,' + Buffer.from(source).toString('base64');
const setupUrl = moduleUrl(readFileSync(join(addon, 'setup.js'), 'utf8'));
const bridge = { origin: 'http://127.0.0.1:8790', key: 'fixture' };
const ctx = {
  extensionSettings: {},
  getRequestHeaders: () => ({}),
  updateWorldInfoList: () => {},
  getCharacters: () => {},
};
const bundle = {
  id: 'Mara-123', name: 'Mara', revision: 'older-revision', created: '2026-12-10',
  files: [
    { kind: 'card', name: 'card.png' },
    { kind: 'lorebook', name: 'Mara-123.json' },
    { kind: 'sprite', name: 'sprite-joy.png', label: 'joy' },
  ],
};

test('a stale manifest cannot upload new bytes with old file labels', async () => {
  const { importJanitorExport } = await import(setupUrl);
  const uploaded = [];
  global.fetch = async (target, options) => {
    if (target.startsWith(bridge.origin)) {
      const url = new URL(target);
      if (url.searchParams.get('revision') === 'older-revision') return new Response(null, { status: 404 });
      return new Response('bytes from the replacement export');
    }
    uploaded.push([target, await options.body.get('avatar').text()]);
    return Response.json({ file_name: 'imported-mara', name: 'Mara' });
  };

  let notice;
  await importJanitorExport(bundle, bridge, ctx, text => { notice = text; });
  assert.deepEqual(uploaded, []);
  assert.match(notice, /lorebook \(HTTP 404\)/);
});

test('the imported card links to the world name returned by SillyTavern', async () => {
  const { importJanitorExport } = await import(setupUrl);
  let attributes;
  global.fetch = async (target, options) => {
    if (target.startsWith(bridge.origin)) return new Response('fixture bytes');
    if (target === '/api/characters/import') return Response.json({ file_name: 'imported-mara' });
    if (target === '/api/worldinfo/import') return Response.json({ name: 'Mara' });
    if (target === '/api/characters/merge-attributes') attributes = JSON.parse(options.body);
    return Response.json({});
  };

  await importJanitorExport(bundle, bridge, ctx, () => {});
  assert.deepEqual(attributes, { avatar: 'imported-mara.png', data: { extensions: { world: 'Mara' } } });
});

test('a refreshed export row keeps its pending import and receives its failure', async () => {
  class Element {
    constructor() { this.children = []; this.disabled = false; this.textContent = ''; }
    append(...items) { this.children.push(...items); }
    replaceChildren(...items) { this.children = items; }
  }
  const panel = new Element();
  function find(element, predicate) {
    if (!(element instanceof Element)) return undefined;
    return predicate(element) ? element : element.children.map(child => find(child, predicate)).find(Boolean);
  }
  const button = text => find(panel, element => element.textContent === text);
  const status = () => find(panel, element => element.role === 'status');
  global.document = { createElement: () => new Element(), getElementById: () => panel };
  global.SillyTavern = { getContext: () => ctx };
  let finish;
  const download = new Promise(resolve => { finish = resolve; });
  global.fetch = async target => {
    const path = new URL(target).pathname;
    if (path === '/v1/scene/setup') return Response.json({});
    if (path === '/v1/export') return Response.json({ exports: [{ ...bundle, files: bundle.files.slice(0, 1) }] });
    return download;
  };

  const indexSource = readFileSync(join(addon, 'index.js'), 'utf8')
    .replace('./adapter.js', moduleUrl('export const createAddon = () => ({ apply() {} });'))
    .replace('./scene_core.js', moduleUrl('export const createSceneCore = () => {};'))
    .replace('./setup.js', setupUrl);
  await import(moduleUrl(indexSource));
  await button('Setup').onclick();
  const importing = button('Import').onclick();
  let pending, pendingText;
  try {
    await button('Check again').onclick();
    pending = button('Import').disabled;
    pendingText = status().textContent;
  } finally {
    finish(new Response(null, { status: 503 }));
    await importing;
  }
  assert.equal(pending, true);
  assert.match(pendingText, /Importing Mara/);
  assert.equal(button('Import').disabled, false);
  assert.match(status().textContent, /Failed: card \(HTTP 503\)/);
});
"""

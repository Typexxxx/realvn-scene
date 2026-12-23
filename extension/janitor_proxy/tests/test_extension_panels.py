"""Exercise the five panels with DOM fixtures and recording data boundaries."""
import unittest

from test_extension_transport import EXT
from test_extension_window import window_page
from test_userscript_readers import run_page


PANEL_FIXTURE = """
const runtime = {
  request: async () => ({status: 404}),
  bundles: async () => [saved, pending],
  account: Promise.resolve({
    reset() {},
    async listChats(page) { calls.push(['page', page]); return {items: rows, hasMore: false}; },
    async getChatCount() { return {total: 14, complete: true}; },
  }),
  async call(op, ...args) {
    calls.push([op, ...args]);
    if (op === 'janitor.export') return 'Saved Mara: 0 sprites, 0 rooms.';
    return null;
  },
  bridge: {async refresh() { calls.push(['probe']); return health; }},
  shell: {resetGeometry() { calls.push(['reset']); }},
  storage: {async get() { return {smSettings: {key: 'local fixture', mode: 'vn'}}; },
            async set(data) { calls.push(['storage', data]); }},
  permissions: {async request(data) { calls.push(['grant', data]); return true; }},
};
const calls = [];
const old = {revision: 'r0', cardImported: true, importedAt: '2026-12-09T16:30:00Z',
             assets: {done: 2, total: 2}, failedParts: []};
const saved = {id: 'mara-bundle', character_id: 'mara', created: '2026-12-11', name: 'Mara Keeper',
               files: [], receipt: {...old, revision: 'r1', assets: {done: 1, total: 2},
                 failedParts: ['sprite joy (HTTP 500)']}, priorReceipt: old};
const pending = {...saved, id: 'iris-bundle', character_id: 'iris', name: 'Iris',
                 receipt: null, priorReceipt: null};
const rows = [
  {id: '1', characterId: 'mara', name: 'Mara', lastAt: '2026-12-11T15:40:00Z'},
  {id: '2', characterId: 'mara', name: 'Mara', lastAt: '2026-12-09T15:40:00Z'},
  {id: '3', characterId: 'iris', name: 'Iris', lastAt: '2026-12-07T15:40:00Z'},
];
const pixel = 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7';
const health = {up: true, status: 'Up', checkedAt: Date.parse('2026-12-11T16:42:00Z'),
  waiting: 2, activeStep: 'room', dependencies: {comfyui: true, ollama: false},
  recent: [{frame: 28, layer: 'full', url: pixel},
           {frame: 27, layer: 'sprite', room: pixel, url: pixel},
           {frame: 26, layer: 'full', url: 'about:blank#expired'}]};
"""


def panel_page(body, fixture=PANEL_FIXTURE):
    script = (EXT / "panels.js").read_text(encoding="utf-8").replace("</", "<\\/")
    library = (EXT / "library.js").read_text(encoding="utf-8").replace("</", "<\\/")
    return window_page(f"""
{library}
{script}
{fixture}
const panels = smPanels.create(runtime);
const show = (tab) => {{
  document.getElementById('hub').hidden = false;
  document.getElementById('seal').hidden = true;
  document.querySelectorAll('[role=tabpanel]').forEach(node => node.hidden = node.id !== tab);
  return panels.change({{tab, collapsed: false}});
}};
panels.setBridge(health);
const out = document.getElementById('out');
(async () => {{
{body}
}})().catch(error => out.textContent = JSON.stringify({{error: error.stack}}));
""")


class Panels(unittest.TestCase):
    def test_all_panels_show_live_contract_and_wire_actions(self):
        self.assertTrue((EXT / "panels.js").is_file(), "missing the five backstage panels")
        r = run_page(panel_page("""
const text = id => document.getElementById(id).textContent;
const button = (id, label) => [...document.querySelectorAll('#' + id + ' button')].find(b => b.textContent.trim() === label);
await show('characters');
const characters = text('characters');
button('characters', 'Re-export').click();
const picker = document.querySelector('#source-dialog select');
picker.value = '2';
button('source-dialog', 'Export').click();
await new Promise(resolve => setTimeout(resolve, 20));
await show('chats');
const chats = text('chats');
button('chats', 'Open').click();
await show('pictures');
await new Promise(resolve => setTimeout(resolve, 100));
const pictures = text('pictures');
document.querySelector('.frame-card').click();
const zoom = document.querySelector('#frame-dialog').open;
document.querySelector('#frame-dialog').close();
await show('bridge');
const bridge = text('bridge');
const lamp = document.querySelector('.stage-light').classList.contains('lit');
await show('settings');
const key = document.querySelector('#bridge-key');
const types = [key.type, key.value];
button('settings', 'Reset window position').click();
button('settings', 'Test connection').click();
await new Promise(resolve => setTimeout(resolve, 20));
out.textContent = JSON.stringify({characters, chats, pictures, bridge, zoom, lamp, types, calls,
  serif: getComputedStyle(document.querySelector('.character-name')).fontFamily,
  mono: getComputedStyle(document.querySelector('.ticket')).fontFamily});
"""))
        self.assertNotIn("error", r)
        for text in ("Mara Keeper", "IN ST", "EXPORTED", "Partial", "Earlier imports unverified"):
            self.assertIn(text, r["characters"])
        self.assertIn("No. 014", r["chats"])
        self.assertIn("No. 028", r["pictures"])
        self.assertIn("Frame unavailable", r["pictures"])
        self.assertTrue(r["zoom"])
        self.assertTrue(r["lamp"])
        self.assertIn("No. 002", r["bridge"])
        self.assertIn("Ollama down", r["bridge"])
        self.assertEqual(r["types"], ["password", "local fixture"])
        self.assertIn(["janitor.export", "mara", "2"], r["calls"])
        self.assertIn(["janitor.open", "1"], r["calls"])
        self.assertIn(["reset"], r["calls"])
        self.assertIn(["probe"], r["calls"])
        self.assertIn("DejaVu Serif", r["serif"])
        self.assertIn("DejaVu Sans Mono", r["mono"])

    def test_failed_panels_retry_their_own_source(self):
        self.assertTrue((EXT / "panels.js").is_file(), "missing the five backstage panels")
        r = run_page(panel_page("""
runtime.bundles = async () => { calls.push(['bundles']); throw new Error('Bridge down'); };
runtime.account = Promise.resolve({
  reset() {},
  async listChats() { calls.push(['account']); throw Object.assign(new Error('Unauthorized'), {status: 401}); },
  async getChatCount() { return {total: 0, complete: false, error: 'Sign in to Janitor'}; },
});
const views = smPanels.create(runtime);
await views.change({tab: 'characters', collapsed: false});
const before = document.querySelector('#characters').textContent;
[...document.querySelectorAll('#characters button')].find(b => b.textContent === 'Retry').click();
await new Promise(resolve => setTimeout(resolve, 100));
out.textContent = JSON.stringify({before, calls});
"""))
        self.assertNotIn("error", r)
        self.assertIn("Bridge down", r["before"])
        self.assertEqual(r["calls"].count(["bundles"]), 2)
        self.assertEqual(r["calls"].count(["account"]), 1)

    def test_source_lookup_cannot_continue_after_account_change(self):
        r = run_page(panel_page("""
let switched = false, finishOldPage;
const oldPage = new Promise(resolve => { finishOldPage = resolve; });
runtime.account = Promise.resolve({
  reset() {},
  async listChats(page) {
    if (switched) return {items: [{id: 'new-account-chat', characterId: 'mara'}], hasMore: false};
    return page === 1 ? {items: [rows[0]], hasMore: true} : oldPage;
  },
});
await show('characters');
[...document.querySelectorAll('#characters button')].find(b => b.textContent === 'Re-export').click();
await new Promise(resolve => setTimeout(resolve, 10));
switched = true;
panels.accountChanged();
await new Promise(resolve => setTimeout(resolve, 10));
finishOldPage({items: [], hasMore: false});
await new Promise(resolve => setTimeout(resolve, 10));
out.textContent = JSON.stringify({exports: calls.filter(call => call[0] === 'janitor.export'),
  chooser: document.getElementById('source-dialog').open});
"""))
        self.assertEqual(r, {"exports": [], "chooser": False})

    def test_settings_tab_lists_how_to_play(self):
        r = run_page(panel_page("""
await show('settings');
const dl = document.getElementById('how-to-play');
out.textContent = JSON.stringify({tag: dl && dl.tagName, text: dl ? dl.textContent : '',
  bridge: document.getElementById('settings').textContent.includes('need the bridge model')});
"""))
        self.assertNotIn("error", r)
        self.assertEqual(r["tag"], "DL")
        self.assertIn("Shows the next line of the reply.", r["text"])
        self.assertIn("Saves this character for SillyTavern (Janitor only).", r["text"])
        self.assertTrue(r["bridge"])

    def test_older_manual_refresh_does_not_replace_latest_bridge_state(self):
        r = run_page(panel_page("""
let finish;
runtime.bridge.refresh = () => new Promise(resolve => { finish = resolve; });
await show('bridge');
[...document.querySelectorAll('#bridge button')].find(b => b.textContent === 'Refresh').click();
panels.setBridge({...health, status: 'New status'});
finish({...health, status: 'Old status'});
await new Promise(resolve => setTimeout(resolve, 10));
out.textContent = JSON.stringify(document.getElementById('bridge').textContent);
"""))
        self.assertIn("New status", r)
        self.assertNotIn("Old status", r)

"""Play page (play/index.html, home.js) and its home adapter, in headless Chrome with fake bridge answers (no server, no network).

    python -m unittest discover -s extension/janitor_proxy/tests -p test_play_adapter.py
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_userscript_readers import run_page

STAGING = Path(__file__).resolve().parents[2]
PLAY = STAGING / "janitor_proxy" / "play"
CORE = STAGING / "scene_core"
START_LINE = "The story has not begun. Say something to start it."
FOLDER_URL = "https://b.test/play/api/stories/Caf%C3%A9%20(2)"

FAKE = """
const errors = []; window.onerror = (m) => errors.push(String(m));
const result = {};
const calls = [];
let route = () => [200, {}];   // (method, url, body) -> [status, object | string]
const fetchFn = async (url, init = {}) => {
  calls.push({url, method: init.method || 'GET', headers: init.headers || {}, body: init.body});
  const [status, obj] = route(init.method || 'GET', url, init.body);
  const text = typeof obj === 'string' ? obj : JSON.stringify(obj);
  return {status, ok: status >= 200 && status < 300, text: async () => text, json: async () => JSON.parse(text)};
};
localStorage.setItem('smp-key', 'k');
const settings = makeSettings(localStorage, {origin: 'https://b.test'});
const GREETING = {id: 'm0s0', name: 'Mira', is_user: false, mes: '*waves* Hi'};
const STORY = {name: 'Mira', user_name: 'Kai', play_id: 'abc', messages: [GREETING]};
let closed = 0, pings = 0, keyErrors = 0;
const restarts = [], branched = [];
const mk = (story = STORY) => {
  const a = createHomeAdapter({folder: 'Café (2)', story: JSON.parse(JSON.stringify(story)), settings, fetchFn, onClose: () => closed++,
    onKeyError: () => keyErrors++, onRestart: (j) => restarts.push(j), onBranch: (f) => branched.push(f)});
  a.onNewMessage(() => pings++);
  return a;
};
const steps = __STEPS__;
const wait = (ms) => new Promise((ok) => setTimeout(ok, ms));
let at = 0;
for (const [ms, fn] of steps) { at += ms; setTimeout(async () => { try { await fn(); } catch (e) { errors.push('step: ' + e.message); } }, at); }
setTimeout(() => { result.errors = errors; document.getElementById('out').textContent = JSON.stringify(result); }, at + 50);
"""


def adapter_run(steps):
    """home.js (adapter only, no page script) with the real core beside it."""
    home = (PLAY / "home.js").read_text(encoding="utf-8").replace("</", "<\\/")
    html = ("<!doctype html><meta charset=utf-8><pre id=out>pending</pre>"
            f"<script>{(CORE / 'core.js').read_text(encoding='utf-8')}{(CORE / 'roam.js').read_text(encoding='utf-8')}</script>"
            f"<script>{home}</script><script>{FAKE.replace('__STEPS__', steps)}</script>")
    return run_page(html, budget=20000)


def page_run(steps):
    """The real index.html with its three scripts inlined; startPlayPage is called by the steps (with fake fetch)."""
    page = (PLAY / "index.html").read_text(encoding="utf-8")
    inline = {
        '<script src="/play/files/core.js"></script>': f"<script>{(CORE / 'core.js').read_text(encoding='utf-8')}{(CORE / 'roam.js').read_text(encoding='utf-8')}</script>",
        '<script src="/play/files/home.js"></script>': f"<script>{(PLAY / 'home.js').read_text(encoding='utf-8').replace('</', '<' + chr(92) + '/')}</script>",
        "<script>startPlayPage().reload();</script>": "",
    }
    for old, new in inline.items():
        if old not in page:
            raise AssertionError("index.html lacks " + old)
        page = page.replace(old, new)
    page = page.replace('<link rel="stylesheet" href="/play/files/play.css">', f"<style>{(PLAY / 'play.css').read_text(encoding='utf-8')}</style>")
    page = page.replace("<body>", "<body><pre id=out>pending</pre>", 1)
    page = page.replace("</body>", f"<script>{FAKE.replace('__STEPS__', steps)}</script></body>")
    return run_page(page, budget=20000)


TURN_OK = ("{player: {id: 'm1s0', name: 'Kai', is_user: true, mes: 'Hi'},"
           " reply: {id: 'm2s0', name: 'Mira', is_user: false, mes: 'Hello *smiles*'}}")


PAGE_SETUP = """
            const where = {hostname: '127.0.0.1', origin: 'https://b.test'};
            const STORIES = [{folder: 'Mira', name: 'Mira', messages: 4, played: 100}];
            const base = (m, url) => {
              if (url.endsWith('/open')) return [200, {name: 'Mira', user_name: 'Kai', play_id: 'abc', messages: [GREETING]}];
              if (url.endsWith('/play/api/stories')) return [200, STORIES];
              if (url.endsWith('/picture')) return [200, {state: 'kept', reason: '', step: ''}];
              return [200, {on: false}];
            };
            route = base;
            const openFirst = async (page) => { await page.reload(); document.querySelector('#stories .story button').click(); await wait(800); };
"""


class HomeAdapter(unittest.TestCase):
    def test_last_message_and_lines(self):
        r = adapter_run("[[0, () => { result.last = mk().lastCharacterMessage(); }]]")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["last"], {"id": "m0s0", "speaker": "Mira", "text": "*waves* Hi",
                                     "lines": [{"kind": "narration", "text": "waves"}, {"kind": "speech", "text": "Hi"}]})

    def test_start_line_when_no_reply(self):
        r = adapter_run("""[[0, () => {
            const a = mk({name: 'Mira', user_name: 'Kai', play_id: 'abc', messages: []});
            result.last = a.lastCharacterMessage(); result.history = a.history();
            const b = mk({name: 'Mira', user_name: 'Kai', play_id: 'abc', messages: [{id: 'm0s0', name: 'Kai', is_user: true, mes: 'yo'}]});
            result.userOnly = b.lastCharacterMessage().id; result.userHistory = b.history();
          }]]""")
        self.assertEqual(r["last"]["id"], "start")
        self.assertEqual(r["last"]["lines"], [{"kind": "narration", "text": START_LINE}])
        self.assertEqual(r["history"], [])
        self.assertEqual(r["userOnly"], "start")
        self.assertEqual(r["userHistory"], [{"speaker": "Kai", "text": "yo"}])  # the start line never enters it

    def test_send_posts_turn(self):
        r = adapter_run(f"""[[0, async () => {{
            route = () => [200, {TURN_OK}];
            const a = mk(); await a.send('Hi');
            result.calls = calls; result.last = a.lastCharacterMessage(); result.pings = pings; result.history = a.history();
          }}]]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(len(r["calls"]), 1)
        c = r["calls"][0]
        self.assertEqual((c["url"], c["method"], c["headers"]["Authorization"], c["body"]), (FOLDER_URL + "/turn", "POST", "Bearer k", '{"text":"Hi"}'))
        self.assertEqual(r["last"]["id"], "m2s0")
        self.assertEqual(r["pings"], 1)
        self.assertEqual([h["text"] for h in r["history"]], ["waves Hi", "Hi", "Hello smiles"])

    def test_send_error_throws(self):
        r = adapter_run("""[[0, async () => {
            route = () => [502, {error: {message: 'The AI did not answer (status 500). Your line was not sent.'}}];
            const a = mk();
            try { await a.send('Hi'); result.msg = 'no error'; } catch (e) { result.msg = e.message; }
            result.last = a.lastCharacterMessage().id; result.history = a.history().length; result.pings = pings;
          }]]""")
        self.assertEqual(r["msg"], "The AI did not answer (status 500). Your line was not sent.")
        self.assertEqual((r["last"], r["history"], r["pings"]), ("m0s0", 1, 0))

    def test_regenerate_posts_redo(self):
        r = adapter_run("""[[0, async () => {
            route = () => [200, {reply: {id: 'm2s1', name: 'Mira', is_user: false, mes: 'R2'}}];
            const a = mk({name: 'Mira', user_name: 'Kai', play_id: 'abc', messages: [GREETING,
              {id: 'm1s0', name: 'Kai', is_user: true, mes: 'Hi'}, {id: 'm2s0', name: 'Mira', is_user: false, mes: 'R1'}]});
            await a.regenerate();
            result.calls = calls; result.last = a.lastCharacterMessage(); result.pings = pings; result.history = a.history().map((h) => h.text);
          }]]""")
        self.assertEqual((r["calls"][0]["url"], r["calls"][0]["method"], r["calls"][0]["headers"]["Authorization"]), (FOLDER_URL + "/redo", "POST", "Bearer k"))
        self.assertEqual((r["last"]["id"], r["last"]["text"]), ("m2s1", "R2"))
        self.assertEqual(r["pings"], 1)
        self.assertEqual(r["history"], ["waves Hi", "Hi", "R2"])

    def test_history_plain_text(self):
        r = adapter_run("""[[0, () => {
            result.h = mk({name: 'Mira', user_name: 'Kai', play_id: 'abc', messages: [{id: 'm0s0', name: 'Mira', is_user: false, mes: '*waves* Hi  there'},
              {id: 'm1s0', name: 'Kai', is_user: true, mes: '   '}]}).history();
          }]]""")
        self.assertEqual(r["h"], [{"speaker": "Mira", "text": "waves Hi there", "index": 0}])

    def test_request_last_maps_to_picture(self):
        r = adapter_run("""[[0, async () => {
            const a = mk(), ask = async () => JSON.parse((await a.request({method: 'GET', url: 'https://b.test/v1/scene/last', headers: {Authorization: 'Bearer k'}})).text);
            route = () => [200, {state: 'ok', reason: '', step: '', url: '/img/t', layer: 'sprite', room: '/img/r'}];
            result.ok = await ask(); result.now = Date.now() / 1000;
            route = () => [200, {state: 'none', reason: '', step: 'room'}];
            result.none = await ask();
            route = () => [200, {state: 'kept', reason: '', step: ''}];
            result.kept = await ask();
            result.calls = calls.map((c) => [c.method, c.url, c.headers.Authorization]);
          }]]""")
        self.assertEqual(r["calls"][0], ["GET", FOLDER_URL + "/picture", "Bearer k"])
        self.assertEqual((r["ok"]["state"], r["ok"]["url"], r["ok"]["room"]), ("ok", "/img/t", "/img/r"))
        self.assertLess(abs(r["ok"]["at"] - r["now"]), 5)
        self.assertNotIn("at", r["none"])
        self.assertEqual(r["none"]["step"], "room")
        self.assertLess(abs(r["kept"]["at"] - r["now"]), 5)  # "kept" must be accepted by the core, so it is stamped

    def test_request_regen_maps_to_redraw(self):
        r = adapter_run("""[[0, async () => {
            route = () => [200, {url: '/img/n', layer: 'full'}];
            const a = mk(); const res = await a.request({method: 'POST', url: 'https://b.test/v1/scene/regen', headers: {Authorization: 'Bearer k'}, body: '{}'});
            result.calls = calls.map((c) => [c.method, c.url, c.headers.Authorization]); result.status = res.status; result.text = res.text;
          }]]""")
        self.assertEqual(r["calls"], [["POST", FOLDER_URL + "/redraw", "Bearer k"]])
        self.assertEqual((r["status"], r["text"]), (200, '{"url":"/img/n","layer":"full"}'))

    def test_request_story_roam_add_chat(self):
        r = adapter_run("""[[0, async () => {
            const a = mk(), H = {Authorization: 'Bearer k', 'Content-Type': 'application/json'};
            await a.request({method: 'POST', url: 'https://b.test/v1/scene/story', headers: H, body: JSON.stringify({marks: ['a']})});
            await a.request({method: 'POST', url: 'https://b.test/v1/scene/roam', headers: H, body: JSON.stringify({marks: ['a'], here: null})});
            await a.request({method: 'POST', url: 'https://b.test/v1/scene/view', headers: H, body: '{"mode":"vn"}'});
            await a.request({method: 'GET', url: 'https://b.test/v1/scene/setup', headers: H});
            result.calls = calls.map((c) => [c.method, c.url, c.body === undefined ? null : c.body, c.headers.Authorization]);
          }]]""")
        self.assertEqual(r["calls"][0], ["POST", "https://b.test/v1/scene/story", '{"marks":["a"],"chat":"play:abc"}', "Bearer k"])
        self.assertEqual(r["calls"][1], ["POST", "https://b.test/v1/scene/roam", '{"marks":["a"],"here":null,"chat":"play:abc"}', "Bearer k"])
        self.assertEqual(r["calls"][2], ["POST", "https://b.test/v1/scene/view", '{"mode":"vn"}', "Bearer k"])
        self.assertEqual(r["calls"][3], ["GET", "https://b.test/v1/scene/setup", None, "Bearer k"])

    def test_hostchat_false_closes_once(self):
        r = adapter_run("[[0, () => { const a = mk(); a.hostChat(true); a.hostChat(false); a.hostChat(false); result.closed = closed; }]]")
        self.assertEqual(r["closed"], 1)

    def test_settings_reads_key_each_time(self):
        r = adapter_run("""[[0, () => {
            result.a = settings.key; localStorage.setItem('smp-key', 'k2'); result.b = settings.key;
            localStorage.removeItem('smp-key'); result.c = settings.key;
            result.origin = settings.origin; result.mode = settings.mode;
            const live = makeSettings(localStorage); result.live = live.origin === location.origin;
          }]]""")
        self.assertEqual((r["a"], r["b"], r["c"]), ("k", "k2", ""))
        self.assertEqual((r["origin"], r["mode"], r["live"]), ("https://b.test", "vn", True))

    def test_layout_and_history_index(self):
        r = adapter_run(f"""[[0, async () => {{
            route = () => [200, {TURN_OK}];
            const a = mk(); await a.send('Hi');
            result.layout = a.layout; result.idx = a.history().map((h) => h.index);
            const b = mk({{name: 'Mira', user_name: 'Kai', play_id: 'abc', messages: [{{id: 'x', name: 'Mira', is_user: false, mes: 'odd'}}]}});
            result.odd = b.history();
          }}]]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["layout"], "stage")
        self.assertEqual(r["idx"], [0, None, None])  # only a reply that is not the last message can be redone
        self.assertEqual(r["odd"], [{"speaker": "Mira", "text": "odd"}])

    def test_rewind_and_load_restart_with_open_answer(self):
        r = adapter_run("""[[0, async () => {
            const answer = {name: 'Mira', user_name: 'Kai', play_id: 'abc', messages: [GREETING]};
            route = () => [200, answer];
            const a = mk(); await a.rewind(3); await a.loadSave('20261217-101010-ab12');
            result.calls = calls.map((c) => [c.method, c.url, c.body === undefined ? null : c.body, c.headers.Authorization]);
            result.restarts = restarts;
          }]]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["calls"], [["POST", FOLDER_URL + "/rewind", '{"index":3}', "Bearer k"],
                                      ["POST", FOLDER_URL + "/saves/20261217-101010-ab12/load", "{}", "Bearer k"]])
        self.assertEqual(len(r["restarts"]), 2)
        self.assertEqual(r["restarts"][0]["play_id"], "abc")

    def test_saves_album_and_branch(self):
        r = adapter_run("""[[0, async () => {
            const meta = {id: '20261217-101010-ab12', name: 'Quick', at: 1, messages: 2, picture: {url: '/i/a', layer: 'full'}, place: 'Cafe', time: 'Noon'};
            route = (m, url) => url.endsWith('/album') ? [200, [{url: '/i/a', layer: 'full'}]]
              : url.endsWith('/branch') ? [200, {folder: 'Mira (branch 1)'}] : [200, m === 'GET' ? [meta] : meta];
            const a = mk();
            result.list = await a.listSaves(); result.saved = await a.saveNow('Quick');
            result.album = await a.album(); await a.branchSave('20261217-101010-ab12');
            result.calls = calls.map((c) => [c.method, c.url, c.body === undefined ? null : c.body]);
            result.branched = branched;
          }]]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["list"][0]["picture"], {"url": "/i/a", "layer": "full"})
        self.assertEqual(r["album"], [{"url": "/i/a", "layer": "full"}])
        self.assertEqual(r["calls"], [["GET", FOLDER_URL + "/saves", None], ["POST", FOLDER_URL + "/saves", '{"name":"Quick"}'],
                                      ["GET", FOLDER_URL + "/album", None],
                                      ["POST", FOLDER_URL + "/saves/20261217-101010-ab12/branch", "{}"]])
        self.assertEqual(r["branched"], ["Mira (branch 1)"])

    def test_401_raises_key_error(self):
        r = adapter_run("""[[0, async () => {
            route = () => [401, {error: {message: 'bad key'}}];
            const a = mk(); result.msgs = [];
            for (const f of [() => a.send('Hi'), () => a.regenerate(), () => a.rewind(1), () => a.listSaves(), () => a.album()]) {
              try { await f(); result.msgs.push('no error'); } catch (e) { result.msgs.push(e.message); }
            }
            result.keyErrors = keyErrors;
          }]]""")
        self.assertEqual(r["msgs"], ["The bridge key is missing or wrong."] * 5)
        self.assertEqual(r["keyErrors"], 5)


class PlayPage(unittest.TestCase):
    ROWS = "[...document.querySelectorAll('#stories .story')].map((li) => [li.querySelector('.name').textContent, li.querySelector('.count').textContent])"

    def test_page_library_rows(self):
        r = page_run(f"""[[0, async () => {{
            const where = {{hostname: '127.0.0.1', origin: 'https://b.test'}};
            route = () => [200, [{{folder: 'Mira', name: 'Mira', messages: 2, played: '2026-12-16T21:40:00'}}, {{folder: 'Kai', name: 'Kai', messages: 1, played: 1765920000}}]];
            const page = startPlayPage({{fetchFn, storage: localStorage, loc: where}});
            await page.reload();
            result.rows = {self.ROWS}; result.url = calls[calls.length - 1].url; result.auth = calls[calls.length - 1].headers.Authorization;
            route = () => [401, {{error: {{message: 'bad key'}}}}];
            await page.reload(); result.badKey = document.getElementById('message').textContent; result.rows401 = {self.ROWS}.length;
            route = () => [200, []];
            await page.reload(); result.empty = document.getElementById('stories').textContent;
            result.linkLocal = importLink('127.0.0.1'); result.linkRemote = importLink('host.ts.net');
            localStorage.removeItem('smp-key'); const n = calls.length;
            await page.reload(); result.noKey = document.getElementById('message').textContent; result.noCall = calls.length === n;
          }}]]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["rows"], [["Mira", "2 messages"], ["Kai", "1 message"]])
        self.assertEqual((r["url"], r["auth"]), ("https://b.test/play/api/stories", "Bearer k"))
        self.assertEqual(r["badKey"], "The bridge key is missing or wrong.")
        self.assertEqual(r["rows401"], 0)
        self.assertIn("No stories yet. Import a card or chat at http://127.0.0.1:8197.", r["empty"])
        self.assertEqual(r["linkLocal"], {"href": "http://127.0.0.1:8197", "text": "http://127.0.0.1:8197"})
        self.assertEqual(r["linkRemote"], {"href": "", "text": "Import stories on the bridge PC."})
        self.assertEqual((r["noKey"], r["noCall"]), ("The bridge key is missing or wrong.", True))

    def test_page_remote_empty_text(self):
        r = page_run("""[[0, async () => {
            route = () => [200, []];
            const page = startPlayPage({fetchFn, storage: localStorage, loc: {hostname: 'host.ts.net', origin: 'https://b.test'}});
            await page.reload(); result.empty = document.getElementById('stories').textContent; result.foot = document.getElementById('import-link').textContent;
          }]]""")
        self.assertIn("Import stories on the bridge PC.", r["empty"])
        self.assertNotIn("8197", r["empty"] + r["foot"])

    def test_page_open_error_shown_on_library(self):
        r = page_run("""[[0, async () => {
            route = (m, url) => url.endsWith('/open') ? [404, {error: {message: 'no such story'}}] : [200, [{folder: 'Mira', name: 'Mira', messages: 2, played: 0}]];
            const page = startPlayPage({fetchFn, storage: localStorage, loc: {hostname: '127.0.0.1', origin: 'https://b.test'}});
            await page.reload();
            document.querySelector('#stories .story button').click();
            await new Promise((ok) => setTimeout(ok, 300));
            result.msg = document.getElementById('message').textContent; result.shown = !document.getElementById('library').hidden;
            result.open = calls.filter((c) => c.url.endsWith('/open')).map((c) => [c.url, c.method, c.headers.Authorization]);
          }], [1000, () => {}]]""")
        self.assertEqual(r["msg"], "no such story")
        self.assertTrue(r["shown"])
        self.assertEqual(r["open"], [["https://b.test/play/api/stories/Mira/open", "POST", "Bearer k"]])

    def test_page_open_story_then_close_returns_to_library(self):
        r = page_run("""[[0, async () => {
            route = (m, url) => {
              if (url.endsWith('/open')) return [200, {name: 'Mira', user_name: 'Kai', play_id: 'abc', messages: [GREETING]}];
              if (url.endsWith('/play/api/stories')) return [200, [{folder: 'Mira', name: 'Mira', messages: 1, played: 0}]];
              if (url.endsWith('/picture')) return [200, {state: 'kept', reason: '', step: ''}];
              return [200, {on: false}];
            };
            const page = startPlayPage({fetchFn, storage: localStorage, loc: {hostname: '127.0.0.1', origin: 'https://b.test'}});
            await page.reload();
            document.querySelector('#stories .story button').click();
            await new Promise((ok) => setTimeout(ok, 800));
            result.playing = {library: document.getElementById('library').hidden, panels: document.querySelectorAll('.smv-panel').length,
                              text: document.querySelector('.smv-text').textContent};
            document.querySelector('.smv-close').click();
            await new Promise((ok) => setTimeout(ok, 300));
            result.closed = {library: document.getElementById('library').hidden, panels: document.querySelectorAll('.smv-panel').length};
            result.chat = calls.filter((c) => c.url.endsWith('/v1/scene/story')).map((c) => JSON.parse(c.body).chat);
          }], [2500, () => {}]]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual((r["playing"]["library"], r["playing"]["panels"]), (True, 1))
        self.assertEqual(r["closed"], {"library": False, "panels": 0})
        self.assertEqual(set(r["chat"]), {"play:abc"})


    def test_page_library_tiles_and_continue(self):
        r = page_run("""[[0, async () => {
            const where = {hostname: '127.0.0.1', origin: 'https://b.test'};
            route = () => [200, [
              {folder: 'Old', name: 'Old', messages: 1, played: 50, cover: null, people: [], chapter: ''},
              {folder: 'New', name: 'New', messages: 3, played: '2026-12-16T21:40:00', cover: '/i/room', people: ['Mira', 'Kai'], chapter: 'Chapter 2'},
              {folder: 'Mid', name: 'Mid', messages: 2, played: 70, cover: null, people: ['Rin'], chapter: ''}]];
            const page = startPlayPage({fetchFn, storage: localStorage, loc: where});
            await page.reload();
            const tile = (n) => [...document.querySelectorAll('#stories .story')].find((li) => li.querySelector('.name').textContent === n);
            result.cover = [...tile('New').querySelectorAll('img.cover')].map((i) => i.getAttribute('src'));
            result.plain = [tile('Old').querySelectorAll('img').length, tile('Old').querySelector('.plain .name') !== null];
            result.people = tile('New').querySelector('.people').textContent; result.chapter = tile('New').querySelector('.chapter').textContent;
            const cont = document.getElementById('continue');
            result.cont = [cont.hidden, cont.textContent];
            calls.length = 0; cont.click(); await wait(300);
            result.opened = calls.filter((c) => c.url.endsWith('/open')).map((c) => c.url);
          }], [1500, () => {}]]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["cover"], ["/i/room"])
        self.assertEqual(r["plain"], [0, True])
        self.assertIn("Mira", r["people"])
        self.assertIn("Kai", r["people"])
        self.assertEqual(r["chapter"], "Chapter 2")
        self.assertEqual(r["cont"], [False, "Continue: New"])
        self.assertEqual(r["opened"], ["https://b.test/play/api/stories/New/open"])

    def test_page_continue_hidden_without_stories(self):
        r = page_run("""[[0, async () => {
            route = () => [200, []];
            const page = startPlayPage({fetchFn, storage: localStorage, loc: {hostname: '127.0.0.1', origin: 'https://b.test'}});
            await page.reload(); result.hidden = document.getElementById('continue').hidden;
          }]]""")
        self.assertTrue(r["hidden"])

    def test_page_import_posts_file_then_reloads(self):
        r = page_run("""[[0, async () => {
            const where = {hostname: '127.0.0.1', origin: 'https://b.test'};
            result.sizes = [];
            route = (m, url, body) => {
              if (url.indexOf('/play/api/import') >= 0) { result.sizes.push(body.size); return [200, {folder: 'Test Mia', name: 'Test Mia', kind: 'card', joined: false}]; }
              return [200, [{folder: 'Test Mia', name: 'Test Mia', messages: 1, played: 0}]];
            };
            const page = startPlayPage({fetchFn, storage: localStorage, loc: where});
            await page.reload();
            const input = document.getElementById('import-file');
            result.accept = input.getAttribute('accept'); result.hiddenInput = input.hidden;
            const dt = new DataTransfer(); dt.items.add(new File(['{"a":1}'], 'my card.json')); input.files = dt.files;
            input.dispatchEvent(new Event('change')); await wait(300);
            const imp = calls.find((c) => c.url.indexOf('/play/api/import') >= 0);
            result.import = [imp.url, imp.method, imp.headers.Authorization];
            result.msg = document.getElementById('message').textContent;
            result.rows = document.querySelectorAll('#stories .story').length;
            route = () => [400, {error: {message: 'Not a card.'}}];
            const dt2 = new DataTransfer(); dt2.items.add(new File(['x'], 'bad.txt')); input.files = dt2.files; input.dispatchEvent(new Event('change')); await wait(300);
            result.err = [document.getElementById('message').textContent, document.getElementById('message').classList.contains('err')];
          }], [1500, () => {}]]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["accept"], ".png,.json,.jsonl,.txt,.html")
        self.assertTrue(r["hiddenInput"])
        self.assertEqual(r["sizes"], [7])
        self.assertEqual(r["import"], ["https://b.test/play/api/import?filename=my%20card.json", "POST", "Bearer k"])
        self.assertEqual(r["msg"], "Imported Test Mia.")
        self.assertEqual(r["rows"], 1)
        self.assertEqual(r["err"], ["Not a card.", True])

    def test_page_restart_after_rewind_and_branch(self):
        r = page_run("""[[0, async () => {""" + PAGE_SETUP + """
            const adapters = [], cores = [];
            const makeCore = (a) => { adapters.push(a); const c = {started: 0, stopped: 0, start() { c.started++; }, stop() { c.stopped++; a.unmount(); }}; cores.push(c); return c; };
            const page = startPlayPage({fetchFn, storage: localStorage, loc: where, makeCore});
            await openFirst(page);
            route = (m, url) => url.endsWith('/rewind') ? [200, {name: 'Mira', user_name: 'Kai', play_id: 'abc', messages: []}] : base(m, url);
            await adapters[0].rewind(0); await wait(100);
            result.after = {adapters: adapters.length, stopped: cores[0].stopped, started: cores[1] && cores[1].started, hidden: document.getElementById('library').hidden,
                            first: adapters[1].lastCharacterMessage().id};
            route = (m, url) => url.endsWith('/branch') ? [200, {folder: 'Mira (branch 1)'}] : base(m, url);
            await adapters[1].branchSave('20261217-101010-ab12'); await wait(300);
            result.branch = {hidden: document.getElementById('library').hidden, msg: document.getElementById('message').textContent, stopped: cores[1].stopped};
          }], [2500, () => {}]]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["after"], {"adapters": 2, "stopped": 1, "started": 1, "hidden": True, "first": "start"})
        self.assertEqual(r["branch"], {"hidden": False, "msg": "Saved as Mira (branch 1).", "stopped": 1})

    def test_page_401_in_story_shows_key_form_and_resends(self):
        r = page_run("""[[0, async () => {""" + PAGE_SETUP + """
            const page = startPlayPage({fetchFn, storage: localStorage, loc: where});
            await openFirst(page);
            const input = document.querySelector('.smv-in'), form = document.getElementById('key-form');
            result.before = form.hidden;
            route = (m, url) => url.endsWith('/turn') ? [401, {error: {message: 'bad key'}}] : base(m, url);
            input.value = 'hello'; document.querySelector('.smv-send').click(); await wait(300);
            const cs = getComputedStyle(form);
            result.form = {hidden: form.hidden, visible: form.getBoundingClientRect().height > 0, z: Number(cs.zIndex), position: cs.position,
                           note: document.querySelector('.smv-note').textContent};
            document.getElementById('key').value = 'k2'; form.requestSubmit(); await wait(100);
            result.saved = [localStorage.getItem('smp-key'), form.hidden];
            route = (m, url) => url.endsWith('/turn') ? [200, {player: {id: 'm1s0', name: 'Kai', is_user: true, mes: 'again'}, reply: {id: 'm2s0', name: 'Mira', is_user: false, mes: 'Hello'}}] : base(m, url);
            input.value = 'again'; document.querySelector('.smv-send').click(); await wait(300);
            const turns = calls.filter((c) => c.url.endsWith('/turn'));
            result.turns = turns.map((c) => c.headers.Authorization);
            result.opens = calls.filter((c) => c.url.endsWith('/open')).length;
            result.text = document.querySelector('.smv-text').textContent;
          }], [3000, () => {}]]""")
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["before"])
        self.assertFalse(r["form"]["hidden"])
        self.assertTrue(r["form"]["visible"])
        self.assertGreater(r["form"]["z"], 2147483000)
        self.assertEqual(r["form"]["position"], "fixed")
        self.assertIn("key", r["form"]["note"])
        self.assertNotIn("401", r["form"]["note"])
        self.assertEqual(r["saved"], ["k2", True])
        self.assertEqual(r["turns"], ["Bearer k", "Bearer k2"])
        self.assertEqual(r["opens"], 1)

    def test_page_unreachable_bridge_keeps_text_and_says_so(self):
        r = page_run("""[[0, async () => {""" + PAGE_SETUP + """
            const page = startPlayPage({fetchFn, storage: localStorage, loc: where});
            await openFirst(page);
            const input = document.querySelector('.smv-in');
            route = (m, url) => { if (url.endsWith('/turn')) throw new TypeError('Failed to fetch'); return base(m, url); };
            input.value = 'hello'; document.querySelector('.smv-send').click(); await wait(300);
            result.note = document.querySelector('.smv-note').textContent; result.text = input.value;
          }], [2500, () => {}]]""")
        self.assertEqual(r["errors"], [])
        self.assertIn("Could not reach the bridge.", r["note"])
        self.assertNotIn("Failed to fetch", r["note"])
        self.assertEqual(r["text"], "hello")

    def test_adapter_unreachable_bridge_message(self):
        r = adapter_run("""[[0, async () => {
            route = () => { throw new TypeError('Failed to fetch'); };
            const a = mk(); result.msgs = [];
            for (const f of [() => a.send('Hi'), () => a.listSaves(), () => a.request({method: 'GET', url: 'https://b.test/v1/scene/last', headers: {}}),
                             () => a.request({method: 'POST', url: 'https://b.test/v1/scene/regen', headers: {}, body: '{}'})]) {
              try { await f(); result.msgs.push('no error'); } catch (e) { result.msgs.push(e.message); }
            }
          }]]""")
        self.assertEqual(r["msgs"], ["Could not reach the bridge."] * 4)

    # Cause: core.js sendLine clears the input before the send (line 642) and puts the text back only for a hosted adapter (line 645, "&& hosted"), so the page adapter loses it.
    def test_page_failed_send_keeps_typed_text(self):
        r = page_run("""[[0, async () => {""" + PAGE_SETUP + """
            const page = startPlayPage({fetchFn, storage: localStorage, loc: where});
            await openFirst(page);
            const input = document.querySelector('.smv-in');
            route = (m, url) => url.endsWith('/turn') ? [502, {error: {message: 'The AI did not answer. Your line was not sent.'}}] : base(m, url);
            input.value = 'hello'; document.querySelector('.smv-send').click(); await wait(300);
            result.a = [input.value, document.querySelector('.smv-note').textContent];
            route = (m, url) => url.endsWith('/turn') ? [401, {error: {message: 'bad key'}}] : base(m, url);
            input.value = 'again'; document.querySelector('.smv-send').click(); await wait(300);
            result.b = input.value;
          }], [2500, () => {}]]""")
        self.assertEqual(r["a"][0], "hello")
        self.assertIn("The AI did not answer", r["a"][1])
        self.assertEqual(r["b"], "again")

    def test_page_no_tour_on_first_open(self):
        r = page_run("""[[0, async () => {""" + PAGE_SETUP + """
            localStorage.removeItem('smv-tour-done');
            const page = startPlayPage({fetchFn, storage: localStorage, loc: where});
            await openFirst(page); await wait(1800);
            result.tours = [...document.querySelectorAll('.smv-tour')].filter((t) => !t.hidden && t.getBoundingClientRect().width > 0).length;
          }], [3500, () => {}]]""")
        self.assertEqual(r["tours"], 0)


if __name__ == "__main__":
    unittest.main()

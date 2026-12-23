"""Lore editor page (play/lore.html, lore.js) and the library's Lore link, in headless Chrome with fake bridge answers (no server, no network).

    python -m unittest discover -s extension/janitor_proxy/tests -p test_play_lore_page.py
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_userscript_readers import run_page
from test_play_adapter import page_run

PLAY = Path(__file__).resolve().parents[1] / "play"
LORE_URL = "https://b.test/play/api/stories/Caf%C3%A9%20(2)/lore"

ENTRY_A = {"id": "1", "label": "Mira", "keys": ["mira", "doctor"], "secondary_keys": [], "logic": 0, "content": "Mira is a doctor.",
           "enabled": True, "constant": False, "order": 10, "position": "depth", "depth": 3, "role": "user", "sticky": 2, "cooldown": 1,
           "delay": 0, "probability": 80, "case_sensitive": True, "whole_words": False, "regex": False, "scan_depth": 5,
           "exclude_recursion": True, "prevent_recursion": False, "use_probability": True}
ENTRY_B = {"id": "2", "label": "Harbor", "keys": ["harbor"], "secondary_keys": [], "logic": 0, "content": "The harbor is loud.",
           "enabled": False, "constant": False, "order": 0, "position": "after", "depth": 4, "role": "system", "sticky": 0, "cooldown": 0,
           "delay": 0, "probability": 100, "case_sensitive": False, "whole_words": True, "regex": False, "scan_depth": None,
           "exclude_recursion": False, "prevent_recursion": False, "use_probability": False}
BOOK = {"scan_depth": 2, "recursive": True, "token_budget": None, "budget_chars": 20000, "fired": ["1"], "entries": [ENTRY_A, ENTRY_B]}

FAKE = """
const errors = []; window.onerror = (m) => errors.push(String(m));
const result = {};
const calls = [];
const BOOK = __BOOK__;
let route = () => [200, BOOK];   // (method, url, body) -> [status, object | string]
const fetchFn = async (url, init = {}) => {
  calls.push({url, method: init.method || 'GET', headers: init.headers || {}, body: init.body});
  const [status, obj] = route(init.method || 'GET', url, init.body);
  const text = typeof obj === 'string' ? obj : JSON.stringify(obj);
  return {status, ok: status >= 200 && status < 300, text: async () => text, json: async () => JSON.parse(text)};
};
localStorage.setItem('smp-key', 'k');
const where = {origin: 'https://b.test', hostname: '127.0.0.1', search: '?story=' + encodeURIComponent('Café (2)')};
const wait = (ms) => new Promise((ok) => setTimeout(ok, ms));
const q = (n, f) => document.querySelector('#entries > li:nth-child(' + n + ') [data-field="' + f + '"]');
const edit = (n, f, v) => {
  const c = q(n, f);
  if (c.type === 'checkbox') { c.checked = v; c.dispatchEvent(new Event('change', {bubbles: true})); }
  else { c.value = v; c.dispatchEvent(new Event(c.tagName === 'SELECT' ? 'change' : 'input', {bubbles: true})); }
};
const posted = () => calls.filter((c) => c.method === 'POST').map((c) => JSON.parse(c.body));
const steps = __STEPS__;
let at = 0;
for (const [ms, fn] of steps) { at += ms; setTimeout(async () => { try { await fn(); } catch (e) { errors.push('step: ' + e.message); } }, at); }
setTimeout(() => { result.errors = errors; document.getElementById("out").textContent = JSON.stringify(result); }, at + 1500);
"""


def lore_run(steps, book=BOOK):
    """The real lore.html with home.js and lore.js inlined; startLorePage is called by the steps (with fake fetch)."""
    page = (PLAY / "lore.html").read_text(encoding="utf-8")
    inline = {
        '<script src="/play/files/home.js"></script>': f"<script>{(PLAY / 'home.js').read_text(encoding='utf-8').replace('</', '<' + chr(92) + '/')}</script>",
        '<script src="/play/files/lore.js"></script>': f"<script>{(PLAY / 'lore.js').read_text(encoding='utf-8').replace('</', '<' + chr(92) + '/')}</script>",
        "<script>startLorePage().reload();</script>": "",
    }
    for old, new in inline.items():
        if old not in page:
            raise AssertionError("lore.html lacks " + old)
        page = page.replace(old, new)
    page = page.replace('<link rel="stylesheet" href="/play/files/play.css">', f"<style>{(PLAY / 'play.css').read_text(encoding='utf-8')}</style>")
    page = page.replace("<body>", "<body><pre id=out>pending</pre>", 1)
    page = page.replace("</body>", f"<script>{FAKE.replace('__STEPS__', steps).replace('__BOOK__', json.dumps(book))}</script></body>")
    return run_page(page, budget=20000)


START = "const page = startLorePage({fetchFn, storage: localStorage, loc: where}); await page.reload();"


class LorePage(unittest.TestCase):
    def test_list_shows_labels_keys_and_fired_badge(self):
        r = lore_run("""[[0, async () => {""" + START + """
            const rows = [...document.querySelectorAll('#entries > li')];
            result.names = rows.map((li) => li.querySelector('.entry-name').textContent);
            result.keys = rows.map((li) => li.querySelector('.entry-keys').textContent);
            result.states = rows.map((li) => li.querySelector('.entry-state').textContent);
            result.badges = rows.map((li) => [...li.querySelectorAll('.badge')].map((b) => b.textContent));
            result.depthShown = rows.map((li) => !li.querySelector('.where-depth').hidden);
            result.scan = document.getElementById('scan-depth').value; result.rec = document.getElementById('recursive').checked;
            result.budget = document.getElementById('budget').textContent;
            result.back = document.querySelector('a[href="/play"]') !== null;
            result.get = [calls[0].url, calls[0].method, calls[0].headers.Authorization];
            result.keyForm = document.getElementById('key-form').hidden;
          }]]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["names"], ["Mira", "Harbor"])
        self.assertEqual(r["keys"], ["mira, doctor", "harbor"])
        self.assertEqual(r["states"], ["On", "Off"])
        self.assertEqual(r["badges"], [["Fired last turn"], []])
        self.assertEqual(r["depthShown"], [True, False])
        self.assertEqual((r["scan"], r["rec"]), ("2", True))
        self.assertIn("20000", r["budget"])
        self.assertTrue(r["back"])
        self.assertEqual(r["get"], [LORE_URL, "GET", "Bearer k"])
        self.assertTrue(r["keyForm"])

    def test_edit_keys_and_content_then_save_posts_editor_shape(self):
        r = lore_run("""[[0, async () => {""" + START + """
            edit(1, 'keys', 'mira\\n  the doctor \\n\\n'); edit(1, 'content', 'Mira runs the clinic.');
            document.getElementById('save').click(); await wait(200);
            result.calls = calls.filter((c) => c.method === 'POST').map((c) => [c.url, c.headers.Authorization]);
            result.post = posted();
            result.msg = document.getElementById('message').textContent; result.summary = document.querySelector('#entries > li .entry-keys').textContent;
          }]]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["calls"], [[LORE_URL, "Bearer k"]])
        self.assertEqual(len(r["post"]), 1)
        body = r["post"][0]
        self.assertEqual(body["scan_depth"], 2)
        self.assertIs(body["recursive"], True)
        self.assertEqual(body["entries"], [{**ENTRY_A, "keys": ["mira", "the doctor"], "content": "Mira runs the clinic."}, ENTRY_B])
        self.assertEqual(r["msg"], "Saved.")
        self.assertEqual(r["summary"], "mira, doctor")  # the server's answer is shown, not the typed text

    def test_each_field_edit_changes_only_that_field(self):
        r = lore_run("""[[0, async () => {""" + START + """
            edit(2, 'label', 'Harbor Town'); edit(2, 'secondary_keys', 'a\\nb'); edit(2, 'logic', '3');
            edit(2, 'enabled', true); edit(2, 'constant', true); edit(2, 'order', '7');
            edit(2, 'position', 'depth'); edit(2, 'depth', '6'); edit(2, 'role', 'assistant');
            edit(2, 'sticky', '3'); edit(2, 'cooldown', '4'); edit(2, 'delay', '5'); edit(2, 'probability', '50');
            edit(2, 'case_sensitive', true); edit(2, 'whole_words', false); edit(2, 'exclude_recursion', true); edit(2, 'prevent_recursion', true);
            document.getElementById('scan-depth').value = '4'; document.getElementById('scan-depth').dispatchEvent(new Event('input', {bubbles: true}));
            document.getElementById('recursive').checked = false; document.getElementById('recursive').dispatchEvent(new Event('change', {bubbles: true}));
            result.depthShown = !document.querySelectorAll('#entries > li')[1].querySelector('.where-depth').hidden;
            document.getElementById('save').click(); await wait(200);
            result.post = posted();
          }]]""")
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["depthShown"])
        body = r["post"][0]
        self.assertEqual((body["scan_depth"], body["recursive"]), (4, False))
        self.assertEqual(body["entries"][0], ENTRY_A)
        self.assertEqual(body["entries"][1], {**ENTRY_B, "label": "Harbor Town", "secondary_keys": ["a", "b"], "logic": 3, "enabled": True,
                                              "constant": True, "order": 7, "position": "depth", "depth": 6, "role": "assistant",
                                              "sticky": 3, "cooldown": 4, "delay": 5, "probability": 50, "use_probability": True,
                                              "case_sensitive": True, "whole_words": False, "exclude_recursion": True, "prevent_recursion": True})

    def test_add_entry_posts_new_entry_without_id(self):
        r = lore_run("""[[0, async () => {""" + START + """
            document.getElementById('add').click();
            const rows = document.querySelectorAll('#entries > li');
            result.count = rows.length; result.open = rows[2].querySelector('details').open;
            edit(3, 'label', 'Dock'); edit(3, 'keys', 'dock'); edit(3, 'content', 'The dock is wet.');
            const answer = JSON.parse(JSON.stringify(BOOK));
            answer.entries.push({...answer.entries[1], id: '3', label: 'Dock', keys: ['dock'], content: 'The dock is wet.'}); answer.fired = [];
            route = (m) => m === 'POST' ? [200, answer] : [200, BOOK];
            document.getElementById('save').click(); await wait(200);
            result.post = posted(); result.msg = document.getElementById('message').textContent;
            result.after = [...document.querySelectorAll('#entries > li .entry-name')].map((n) => n.textContent);
            result.badges = document.querySelectorAll('.badge').length; result.stillOpen = document.querySelectorAll('#entries > li')[2].querySelector('details').open;
          }]]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual((r["count"], r["open"]), (3, True))
        entries = r["post"][0]["entries"]
        self.assertEqual([e.get("id") for e in entries], ["1", "2", None])
        self.assertNotIn("id", entries[2])
        self.assertEqual({k: entries[2][k] for k in ("label", "keys", "content", "enabled", "constant", "position", "probability", "whole_words")},
                         {"label": "Dock", "keys": ["dock"], "content": "The dock is wet.", "enabled": True, "constant": False,
                          "position": "after", "probability": 100, "whole_words": True})
        self.assertEqual(r["msg"], "Saved.")
        self.assertEqual(r["after"], ["Mira", "Harbor", "Dock"])
        self.assertEqual((r["badges"], r["stillOpen"]), (0, True))

    def test_delete_removes_entry_from_post(self):
        r = lore_run("""[[0, async () => {""" + START + """
            document.querySelector('#entries > li:nth-child(1) .delete').click();
            result.names = [...document.querySelectorAll('#entries > li .entry-name')].map((n) => n.textContent);
            document.getElementById('save').click(); await wait(200);
            result.post = posted();
          }]]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["names"], ["Harbor"])
        self.assertEqual([e["id"] for e in r["post"][0]["entries"]], ["2"])

    def test_error_text_is_shown_and_edits_are_kept(self):
        r = lore_run("""[[0, async () => {""" + START + """
            edit(1, 'content', 'unsaved words');
            route = (m) => m === 'POST' ? [409, {error: 'a turn is still running'}] : [200, BOOK];
            document.getElementById('save').click(); await wait(200);
            const msg = document.getElementById('message');
            result.msg = [msg.textContent, msg.classList.contains('err')];
            result.kept = q(1, 'content').value; result.saveOn = !document.getElementById('save').disabled;
            route = (m) => m === 'POST' ? [400, {error: {message: 'bad lore'}}] : [200, BOOK];
            document.getElementById('save').click(); await wait(200);
            result.msg2 = msg.textContent;
            route = (m) => m === 'POST' ? [401, {error: 'no'}] : [200, BOOK];
            document.getElementById('save').click(); await wait(200);
            result.msg3 = [msg.textContent, document.getElementById('key-form').hidden];
          }]]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["msg"], ["a turn is still running", True])
        self.assertEqual((r["kept"], r["saveOn"]), ("unsaved words", True))
        self.assertEqual(r["msg2"], "bad lore")
        self.assertEqual(r["msg3"], ["The bridge key is missing or wrong.", False])

    def test_no_key_asks_for_key_and_makes_no_call(self):
        r = lore_run("""[[0, async () => {
            localStorage.removeItem('smp-key');""" + START + """
            result.calls = calls.length; result.msg = document.getElementById('message').textContent; result.keyForm = document.getElementById('key-form').hidden;
            document.getElementById('key').value = 'newkey'; document.getElementById('key-form').dispatchEvent(new Event('submit', {cancelable: true})); await wait(200);
            result.stored = localStorage.getItem('smp-key'); result.get = calls.map((c) => c.headers.Authorization);
          }]]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual((r["calls"], r["keyForm"]), (0, False))
        self.assertEqual(r["msg"], "The bridge key is missing or wrong.")
        self.assertEqual((r["stored"], r["get"]), ("newkey", ["Bearer newkey"]))

    def test_no_story_in_address_says_so(self):
        r = lore_run("""[[0, async () => {
            const page = startLorePage({fetchFn, storage: localStorage, loc: {origin: 'https://b.test', hostname: '127.0.0.1', search: ''}}); await page.reload();
            result.calls = calls.length; result.msg = document.getElementById('message').textContent;
          }]]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["calls"], 0)
        self.assertTrue(r["msg"])


class LibraryLink(unittest.TestCase):
    def test_lore_link_goes_to_lore_page_and_does_not_open_story(self):
        r = page_run("""[[0, async () => {
            route = (m, url) => url.endsWith('/open') ? [500, {}] : [200, [{folder: 'Café (2)', name: 'Mira', messages: 2, played: 0}, {folder: 'Kai', name: 'Kai', messages: 1, played: 0}]];
            const page = startPlayPage({fetchFn, storage: localStorage, loc: {hostname: '127.0.0.1', origin: 'https://b.test'}});
            await page.reload();
            document.addEventListener('click', (e) => { if (e.target.closest('a')) e.preventDefault(); }); // stay on this page
            const links = [...document.querySelectorAll('#stories .story .lore-link')];
            result.links = links.map((a) => [a.textContent, a.getAttribute('href')]);
            result.tag = links[0].tagName; result.firstButton = document.querySelector('#stories .story button').className;
            calls.length = 0; links[0].click(); await wait(300);
            result.opened = calls.filter((c) => c.url.endsWith('/open')).length; result.libraryShown = !document.getElementById('library').hidden;
            result.msg = document.getElementById('message').textContent;
          }], [1000, () => {}]]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["links"], [["Lore", "/play/files/lore.html?story=Caf%C3%A9%20(2)"], ["Lore", "/play/files/lore.html?story=Kai"]])
        self.assertEqual(r["firstButton"], "row")
        self.assertEqual((r["opened"], r["libraryShown"], r["msg"]), (0, True, ""))


if __name__ == "__main__":
    unittest.main()

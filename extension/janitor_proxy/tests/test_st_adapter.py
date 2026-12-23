"""SillyTavern add-on glue (adapter.js, setup.js) with a fake ST context, in headless Chrome (no npm, no network).

    python -m unittest discover -s extension/janitor_proxy/tests -p test_st_adapter.py
"""
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_userscript_readers import run_page

ADDON = Path(__file__).resolve().parents[2] / "sillytavern_addon"
CORE = Path(__file__).resolve().parents[2] / "scene_core" / "core.js"
U1 = "https://example.test/img/AAAAAAAAAAAAAAAAAAAAAAAA"


def modules():
    """adapter.js and setup.js as classic scripts (file:// pages cannot import modules)."""
    text = "\n".join((ADDON / n).read_text(encoding="utf-8") for n in ("adapter.js", "setup.js"))
    return re.sub(r"^export ", "", text, flags=re.M).replace("</", "<\\/")


FAKE = """
const errors = []; window.onerror = (m) => errors.push(String(m));
const listeners = {};
const eventSource = {
  on: (e, f) => (listeners[e] = listeners[e] || []).push(f),
  removeListener: (e, f) => { listeners[e] = (listeners[e] || []).filter((x) => x !== f); },
  emit: (e) => (listeners[e] || []).slice().forEach((f) => f()),
};
const count = () => Object.values(listeners).reduce((n, l) => n + l.length, 0);
const mkctx = (chat) => ({chat, characters: [{name: 'Mira', avatar: 'mira.png', description: 'Tall, silver hair.', personality: 'shy'}],
  characterId: 0, eventSource, eventTypes: {CHARACTER_MESSAGE_RENDERED: 'cmr', CHAT_CHANGED: 'cc'}});
const hi = {is_user: false, name: 'Mira', mes: 'Hello there, friend.'};
const chat = [{is_user: true, name: 'Kai', mes: 'hi'}, hi, {is_user: true, name: 'Kai', mes: 'how are you?'}];
const ctx = mkctx(chat);
const calls = [];
const PNG = new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10, 1, 2, 3]);
const fetchFn = async (url, init = {}) => {
  calls.push({url, method: init.method || 'GET', headers: init.headers || {}, body: init.body});
  if (url.endsWith('/v1/scene/last')) return {status: 200, text: async () => JSON.stringify({state: 'ok', reason: '', at: 4e9, url: '__U1__'})};
  if (url.startsWith('/characters/')) return {status: 200, headers: {get: () => 'image/png'}, arrayBuffer: async () => PNG.buffer};
  return {status: 200, text: async () => '{}'};
};
const settings = {enabled: true, origin: 'https://proxy.invalid', key: 'k1', mode: 'vn'};
const hits = [];
document.getElementById('send_but').onclick = () => hits.push(['send', document.getElementById('send_textarea').value]);
for (const c of ['swipe_left', 'swipe_right']) document.querySelector('.last_mes .' + c).onclick = () => hits.push([c]);
document.getElementById('option_regenerate').onclick = () => hits.push(['regenerate']);
const addon = createAddon({getCtx: () => ctx, settings, makeCore: createSceneCore, fetchFn, save: () => {}});
const result = {};
const text = () => document.querySelector('.smv-text').textContent;
const steps = __STEPS__;
let at = 0;
for (const [ms, fn] of steps) { at += ms; setTimeout(fn, at); }
setTimeout(() => { result.errors = errors; document.getElementById('out').textContent = JSON.stringify(result); }, at + 50);
"""


def st_run(steps):
    fake = FAKE.replace("__STEPS__", steps).replace("__U1__", U1)
    html = ("<!doctype html><meta charset=utf-8><pre id=out>pending</pre><div id=chat style='background-image:linear-gradient(red,red)'></div>"
            "<textarea id=send_textarea></textarea><div id=send_but></div><div id=form_sheld></div>"
            "<div class=last_mes><div class=swipe_left></div><div class=swipe_right></div></div><a id=option_regenerate></a>"
            f"<script>{CORE.read_text(encoding='utf-8')}{CORE.with_name('roam.js').read_text(encoding='utf-8')}</script><script>{modules()}</script><script>{fake}</script>")
    return run_page(html, budget=40000)



class StAdapter(unittest.TestCase):
    def test_last_character_message(self):
        r = st_run("""[
          [0, () => {
            const a = createStAdapter(ctx, settings);
            result.last = a.lastCharacterMessage();
            result.none = createStAdapter(mkctx([{is_user: true, name: 'Kai', mes: 'hi'}]), settings).lastCharacterMessage();
            result.empty = createStAdapter(Object.assign(mkctx([hi]), {characters: []}), settings).lastCharacterMessage();
          }],
        ]""")
        self.assertEqual((r["last"]["speaker"], r["last"]["text"], r["last"]["avatarUrl"]), ("Mira", "Hello there, friend.", "/characters/mira.png"))
        self.assertIsNone(r["none"])
        self.assertIsNone(r["empty"])

    def test_card_posted_on_character_change(self):
        r = st_run("""[
          [0, () => postCard(() => ctx, settings, fetchFn)],
          [500, () => { result.cards = calls.filter((c) => c.url.endsWith('/v1/scene/card')).map((c) => [c.url, c.headers.Authorization, JSON.parse(c.body)]);
                        result.refs = calls.filter((c) => c.url.endsWith('/v1/scene/reference')).map((c) => [c.headers.Authorization, JSON.parse(c.body)]); }],
        ]""")
        self.assertEqual(r["cards"], [["https://proxy.invalid/v1/scene/card", "Bearer k1",
                                       {"name": "Mira", "description": "Tall, silver hair.", "personality": "shy"}]])
        self.assertEqual(len(r["refs"]), 1)
        self.assertEqual(r["refs"][0][0], "Bearer k1")
        image = r["refs"][0][1]["images"][0]
        self.assertEqual((r["refs"][0][1]["character"], image["mime"], image["b64"]), ("Mira", "image/png", "iVBORw0KGgoBAgM="))

    def test_off_restores(self):
        r = st_run(("[[0, () => { settings.mode = 'chat'; addon.apply(); eventSource.emit('cmr'); result.on = count(); }],"
          """
          [6000, () => { result.bg = document.getElementById('chat').style.backgroundImage; settings.enabled = false; addon.apply(); }],
          [100, () => { result.off = {bg: document.getElementById('chat').style.backgroundImage, listeners: count(),
                                      panels: document.querySelectorAll('.smv-panel').length}; }],
        ]"""))
        self.assertGreater(r["on"], 0)
        self.assertIn(U1, r["bg"])
        self.assertEqual(r["off"], {"bg": "linear-gradient(red, red)", "listeners": 0, "panels": 0})

    def test_st_gets_the_stage_layout(self):
        r = st_run(("[[0, () => { result.layout = createStAdapter(ctx, settings).layout; addon.apply(); eventSource.emit('cmr'); }],"
          """
          [3000, () => { result.rail = !!document.querySelector('.smv-stage .smv-rail'); }],
        ]"""))
        self.assertEqual((r["layout"], r["rail"]), ("stage", True))

    def test_vn_mode_text_from_last_message(self):
        r = st_run(("[[0, () => { addon.apply(); eventSource.emit('cmr'); }],"
          """
          [3000, () => { result.text = text(); result.name = document.querySelector('.smv-name').textContent;
                         chat.push({is_user: true, name: 'Kai', mes: 'and then?'}); eventSource.emit('cmr'); }],
          [3000, () => { result.after = text(); }],
        ]"""))
        self.assertEqual((r["text"], r["name"], r["after"]), ("Hello there, friend.", "Mira", "Hello there, friend."))

    def test_mode_switch_keeps_one_stage(self):
        r = st_run(("[[0, () => { addon.apply(); }],"
          """
          [2000, () => { addon.setMode('chat'); result.chat = document.querySelectorAll('.smv-panel').length; addon.setMode('vn'); }],
          [100, () => { result.vn = document.querySelectorAll('.smv-panel').length; }],
        ]"""))
        self.assertEqual((r["chat"], r["vn"]), (1, 1))


class StControls(unittest.TestCase):
    def test_send_swipe_regenerate_click_st_controls(self):
        r = st_run("""[
          [0, async () => { const a = createStAdapter(ctx, settings);
                            await a.send('Hi there'); await a.swipe('right'); await a.swipe('left'); await a.regenerate(); result.hits = hits; }],
        ]""")
        self.assertEqual(r["hits"], [["send", "Hi there"], ["swipe_right"], ["swipe_left"], ["regenerate"]])

    def test_selftest_rows(self):
        r = st_run("""[
          [0, async () => { const a = createStAdapter(ctx, settings); result.ok = await a.selfTest();
                            document.getElementById('send_but').remove(); result.bad = (await a.selfTest()).filter((x) => !x.ok).map((x) => x.name); }],
        ]""")
        self.assertTrue(all(row["ok"] for row in r["ok"]))
        self.assertEqual(r["bad"], ["find send box"])

    def test_host_chat_class_removed_when_off(self):
        r = st_run("""[
          [0, () => { const a = createStAdapter(ctx, settings); a.hostChat(true); result.on = document.documentElement.classList.contains('smx-hide-host');
                      a.hostChat(false); result.off = document.documentElement.classList.contains('smx-hide-host'); }],
        ]""")
        self.assertEqual((r["on"], r["off"]), (True, False))


class StHistoryAndSettings(unittest.TestCase):
    def test_history_maps_chat(self):
        r = st_run("""[
          [0, () => { result.h = createStAdapter(mkctx([{is_user: false, name: 'Mira', mes: '*waves* Hello'}, {is_user: true, name: 'Kai', mes: 'hi'},
                                                        {is_system: true, name: 'SillyTavern System', mes: 'x'}, {is_user: true, name: 'Kai', mes: '  '}]), settings).history();
                      result.cap = createStAdapter(mkctx(Array.from({length: 250}, (_, i) => ({is_user: true, name: 'Kai', mes: 'm' + i}))), settings).history().map((x) => x.text); }],
        ]""")
        self.assertEqual(r["h"], [{"speaker": "Mira", "text": "waves Hello", "char": True}, {"speaker": "Kai", "text": "hi", "char": False}])
        self.assertEqual((len(r["cap"]), r["cap"][0], r["cap"][-1]), (200, "m50", "m249"))

    def test_st_history_marks_character_rows(self):
        r = st_run("""[
          [0, () => { result.h = createStAdapter(mkctx([{is_user: false, name: 'Mira', mes: 'Hello.'}, {is_user: true, name: 'Kai', mes: 'hi'}, {name: 'Mira', mes: 'No flag.'}]), settings).history().map((e) => e.char); }],
        ]""")
        self.assertEqual(r["h"], [True, False, True])

    def test_open_settings_opens_drawer(self):
        r = st_run("""[
          [0, async () => {
            document.body.insertAdjacentHTML('beforeend', '<div id=extensions-settings-button><div class=drawer-toggle></div></div><div id=rm_extensions_block class=closedDrawer></div>'
              + '<div id=scene_memory_settings><div class=inline-drawer-toggle></div><div class=inline-drawer-content style="display: none"></div></div>');
            const n = {drawer: 0, inline: 0, scroll: 0};
            document.querySelector('#extensions-settings-button .drawer-toggle').onclick = () => n.drawer++;
            document.querySelector('#scene_memory_settings .inline-drawer-toggle').onclick = () => n.inline++;
            document.getElementById('scene_memory_settings').scrollIntoView = () => n.scroll++;
            await createStAdapter(ctx, settings).openSettings();
            result.n = {...n};
            document.getElementById('rm_extensions_block').className = '';
            document.querySelector('#scene_memory_settings .inline-drawer-content').style.display = 'block';
            await createStAdapter(ctx, settings).openSettings();  // already open: no more clicks
            result.again = {...n};
            document.getElementById('extensions-settings-button').remove();
            try { await createStAdapter(ctx, settings).openSettings(); result.err = ''; } catch (e) { result.err = e.message; }
          }],
        ]""")
        self.assertEqual(r["n"], {"drawer": 1, "inline": 1, "scroll": 1})
        self.assertEqual(r["again"], {"drawer": 1, "inline": 1, "scroll": 2})
        self.assertEqual(r["err"], "settings not found")


class StBranch(unittest.TestCase):
    # a 250-message chat: the history window (200) does not reach index 3
    CHAT = """const msgs = Array.from({length: 250}, (_, i) => ({is_user: i % 2 === 0, name: i % 2 ? 'Mira' : 'Kai', mes: 'filler line number ' + i}));
              msgs[3] = {is_user: false, name: 'Mira', mes: '*She nods.* Target reply here.'};
              msgs[7] = {is_user: true, name: 'Kai', mes: 'Only the user said this.'};
              msgs[9] = {is_user: false, is_system: true, name: 'SillyTavern System', mes: 'System note text.'};
              const slash = [];
              let slashAnswer = () => ({pipe: 'Branch #1 - now'});
              const bctx = Object.assign(mkctx(msgs), {executeSlashCommandsWithOptions: async (c) => { slash.push(c); return slashAnswer(); }});
              const adapter = createStAdapter(bctx, settings, undefined, smvFingerprint);
              const mark = smvFingerprint('She nods. Target reply here.');"""

    def go(self, steps):
        return st_run("[" + steps.replace("__CHAT__", self.CHAT) + "]")

    def test_st_can_branch_whole_chat(self):
        r = self.go("""[0, () => { __CHAT__
            result.window = adapter.history().length;
            result.ok = adapter.canBranch(mark);
            result.unknown = adapter.canBranch('no such mark');
            result.user = adapter.canBranch(smvFingerprint('Only the user said this.'));
            result.system = adapter.canBranch(smvFingerprint('System note text.'));
            result.empty = adapter.canBranch('');
          }]""")
        self.assertEqual(r["window"], 200)  # the target (index 3) is outside the 200 messages history() returns
        self.assertIs(r["ok"], True)
        for key in ("unknown", "user", "system", "empty"):
            self.assertEqual(r[key], "This message is not in the chat.")  # only bot messages count

    def test_st_branch_runs_slash_command(self):
        r = self.go("""[0, async () => { __CHAT__ result.res = await adapter.branch(mark); result.slash = slash; }]""")
        self.assertEqual(r["slash"], ["/branch-create 3"])
        self.assertEqual(r["res"], {"ok": True})

    def test_st_branch_takes_the_last_match(self):
        r = self.go("""[0, async () => { __CHAT__ msgs[11] = {...msgs[3]}; result.res = await adapter.branch(mark); result.slash = slash; }]""")
        self.assertEqual(r["slash"], ["/branch-create 11"])

    def test_st_branch_failures_reported(self):
        r = self.go("""[0, async () => { __CHAT__
            result.unknown = await adapter.branch('no such mark'); result.calls = slash.length;
            slashAnswer = () => { throw new Error('boom'); }; result.thrown = await adapter.branch(mark);
            slashAnswer = () => ({pipe: ''}); result.empty = await adapter.branch(mark);
            slashAnswer = () => ({pipe: 'x', isError: true}); result.error = await adapter.branch(mark);
            slashAnswer = () => undefined; result.none = await adapter.branch(mark);
          }]""")
        self.assertEqual(r["unknown"], {"ok": False, "reason": "This message is not in the chat."})
        self.assertEqual(r["calls"], 0)
        self.assertEqual(r["thrown"], {"ok": False, "reason": "boom"})
        for key in ("empty", "error", "none"):  # ST answers with the new branch's name: none means it made no branch
            self.assertEqual(r[key], {"ok": False, "reason": "SillyTavern did not make the branch."})

    def test_st_adapter_without_fingerprint_has_no_branch(self):
        r = self.go("""[0, () => { const a = createStAdapter(ctx, settings); result.types = [typeof a.canBranch, typeof a.branch]; }]""")
        self.assertEqual(r["types"], ["undefined", "undefined"])  # the core then says "This site cannot go back."

    def test_addon_gives_the_adapter_the_core_fingerprint(self):
        r = self.go("""[0, () => {
            let seen = null;
            const make = Object.assign((a) => { seen = a; return createSceneCore(a); }, {fingerprint: createSceneCore.fingerprint});
            const add = createAddon({getCtx: () => ctx, settings, makeCore: make, fetchFn, save: () => {}});
            add.apply();
            result.same = createSceneCore.fingerprint === smvFingerprint;
            result.types = [typeof seen.canBranch, typeof seen.branch];
            add.setMode('vn'); settings.enabled = false; add.apply(); settings.enabled = true;
          }]""")
        self.assertTrue(r["same"])
        self.assertEqual(r["types"], ["function", "function"])


class SetupRows(unittest.TestCase):
    def test_row_states(self):
        r = st_run("""[
          [0, () => {
            const st = (rows) => Object.fromEntries(rows.map((x) => [x.id, x.state]));
            result.ok = st(setupRows({status: 200, json: {comfyui: true, ollama: false}}));
            result.key = st(setupRows({status: 401}));
            result.down = st(setupRows({status: 0}));
            result.links = setupRows({status: 0}).filter((x) => x.state !== 'have').map((x) => x.url);
            result.note = setupRows({status: 401}).find((x) => x.id === 'proxy').note;
          }],
        ]""")
        self.assertEqual(r["ok"]["node"], "have")
        self.assertEqual(r["ok"]["st"], "have")
        self.assertEqual((r["ok"]["proxy"], r["ok"]["comfyui"], r["ok"]["ollama"]), ("have", "have", "missing"))
        self.assertEqual((r["key"]["proxy"], r["note"]), ("missing", "wrong key"))
        self.assertEqual(r["down"]["proxy"], "missing")
        self.assertEqual(r["down"]["comfyui"], "check")  # unknown without the proxy
        for k in ("tampermonkey", "extension", "capture", "extractor"):
            self.assertEqual(r["ok"][k], "check")
        self.assertIn("https://greasyfork.org/scripts/573554", r["links"])

    def test_help_rows(self):
        r = st_run("""[
          [0, () => { const rows = helpRows(createSceneCore.help);
            result.labels = rows.map((x) => x.label);
            result.expected = createSceneCore.help.controls.map((c) => c.label).concat('Bridge model');
            result.first = rows[0]; result.last = rows[rows.length - 1]; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["labels"], r["expected"])
        self.assertEqual(r["first"], {"label": "Click or Space", "text": "Shows the next line of the reply."})
        self.assertEqual(r["last"]["label"], "Bridge model")
        self.assertIn("need the bridge model", r["last"]["text"])


if __name__ == "__main__":
    unittest.main()

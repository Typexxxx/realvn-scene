"""Shared scene core (scene_core/core.js) with a fake adapter, in headless Chrome (no npm, no network).

    python -m unittest discover -s extension/janitor_proxy/tests -p test_scene_core.py
"""
import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_userscript_readers import SCRIPT, run_page

CORE_DIR = Path(__file__).resolve().parents[2] / "scene_core"
CORE = CORE_DIR / "core.js"
ROAM = CORE_DIR / "roam.js"
GAME = CORE_DIR / "game_ui.js"
ADDON = Path(__file__).resolve().parents[2] / "sillytavern_addon" / "scene_core.js"
CASES = Path(__file__).resolve().parent / "fixtures" / "fingerprint_cases.json"
U1 = "https://example.test/img/AAAAAAAAAAAAAAAAAAAAAAAA"
U2 = "https://example.test/img/BBBBBBBBBBBBBBBBBBBBBBBB"

FAKE = """
const errors = []; window.onerror = (m) => errors.push(String(m));
const reqs = [];
let msg = {speaker: 'Maya', text: 'Hello there, friend.', avatarUrl: ''};
let cb = null, root = null, lastAt = 1, skew = 0;
const adapter = {
  lastCharacterMessage: () => msg,
  onNewMessage: (f) => { cb = f; return () => { cb = null; }; },
  mount: (el) => { root = el; document.body.append(el); },
  unmount: () => { if (root) root.remove(); root = null; },
  request: async (r) => {
    reqs.push(r);
    if (r.method === 'POST') return {status: 200, text: JSON.stringify({url: '__U2__'})};
    return {status: 200, text: JSON.stringify({state: 'ok', reason: '', at: 4e9, url: '__U1__'})};
  },
  settings: {origin: 'https://proxy.invalid', key: 'k1', mode: 'vn'},
  backgroundEl: () => document.getElementById('chat'),
};
const sent = [], swiped = [], redone = [], hostCalls = [];
let reads = 0, rows = [{name: 'read messages', ok: true}];
const lcm = adapter.lastCharacterMessage;
adapter.lastCharacterMessage = () => { reads++; return lcm(); };
if (!__BARE__) Object.assign(adapter, {
  send: async (t) => { sent.push(t); },
  swipe: async (d) => { swiped.push(d); },
  regenerate: async () => { redone.push(1); },
  hostChat: (h) => { hostCalls.push(h); },
  selfTest: async () => rows,
});
const core = createSceneCore(adapter);
const result = {};
const text = () => document.querySelector('.smv-text').textContent;
const $ = (s) => document.querySelector(s);
const views = () => reqs.filter((q) => q.url.endsWith('/v1/scene/view')).map((q) => [q.method, q.body, q.headers['Content-Type'], q.headers.Authorization]);
const TWO = {speaker: 'Maya', text: '', avatarUrl: '', lines: [{kind: 'speech', text: 'First line.'}, {kind: 'narration', text: 'Second line here.'}]};
const pic =(w, h) => { const c = document.createElement('canvas'); c.width = w; c.height = h; c.getContext('2d').fillRect(0, 0, w, h); return c.toDataURL(); };
const ROOM = pic(1216, 832), FULL = pic(1000, 700), SPRITE = pic(832, 1216), SPRITE2 = pic(800, 1200); // real pictures: they load, so layout can be measured
const $$ = (s) => [...document.querySelectorAll(s)];
const MAP = {on: true, current: 's3', scenes: [  // what POST /v1/scene/story answers (story.view)
  {id: 's1', title: 'Arrival', summary: 'They met at the inn.', chapter: 'c1', time: 'night', room: ROOM, mark: 'mark one'},
  {id: 's2', title: 'Tavern talk', summary: 'She told the old story.', chapter: 'c1', time: 'night', room: null, mark: 'mark two'},
  {id: 's3', title: 'Her room', summary: '', chapter: 'c2', time: 'late', room: null, mark: 'mark three'}],
  chapters: [{id: 'c1', name: 'The Rainy Inn', arc: ['Old step']}, {id: 'c2', name: 'The Letter', arc: ['Dawn at the gate', 'Who sent the letter', 'The old mill']}],
  next: ['I follow her to the bath', 'I ask about the letter'], beat: 1};
const branched = [];
const story = (j, status = 200) => { const ok = adapter.request; adapter.request = async (q) => {  // the fake proxy answers the story route, the rest as before
  if (q.url.endsWith('/v1/scene/story')) { reqs.push(q); return {status, text: typeof j === 'string' ? j : JSON.stringify(j)}; } return ok(q); }; };
const withHistory = () => { adapter.history = () => [{speaker: 'Kai', text: 'hi there'}, {speaker: 'Maya', text: 'Hello there, friend.'}, {speaker: 'Kai', text: 'How are you?'}]; };
const withBranch = (can = true, answer = {ok: true}) => { adapter.canBranch = () => can; adapter.branch = async (m) => { branched.push(m); return answer; }; };
const btn = (root, label) => [...root.querySelectorAll('button')].find((b) => b.textContent === label);
const stories = () => reqs.filter((q) => q.url.endsWith('/v1/scene/story'));
const shots = (last, regen) => { adapter.request = async (q) => { reqs.push(q); return {status: 200, text: JSON.stringify(q.method === 'POST' ? regen : {state: 'ok', reason: '', at: 4e9, ...last})}; }; }; // what the fake proxy answers: GET /v1/scene/last, POST (regen)
const steps = __STEPS__;
let at = 0;
for (const [ms, fn] of steps) { at += ms; setTimeout(fn, at); }
setTimeout(() => { result.errors = errors; document.getElementById('out').textContent = JSON.stringify(result); }, at + 50);
"""


def core_run(steps, bare=False):
    fake = FAKE.replace("__BARE__", "true" if bare else "false").replace("__STEPS__", steps).replace("__U1__", U1).replace("__U2__", U2)
    html = ("<!doctype html><meta charset=utf-8><pre id=out>pending</pre>"
            f"<div id=chat style='background-image:linear-gradient(red,red)'></div><script src='{CORE.as_uri()}'></script><script src='{ROAM.as_uri()}'></script><script src='{GAME.as_uri()}'></script><script>{fake}</script>")
    return run_page(html, budget=40000)


HOSTED = """
  window.overlay = null; window.pushStage = null; window.badPics = []; window.typed = [];
  window.hosted = (extra = {}) => createSceneCore({...adapter, settings: {origin: '', key: '', mode: 'vn'}, history: () => [],
    onStage: (f) => { pushStage = f; f({scene: ROOM, sprite: SPRITE}); return () => { pushStage = null; }; },
    onStageError: (u) => { badPics.push(u); }, mountOverlay: (el) => { overlay = el; }, ...extra});
"""


class HostedCore(unittest.TestCase):
    """A host that composes the stage itself (Heartmorrow): adapter.onStage."""

    def test_stage_comes_from_the_host_and_the_proxy_is_never_asked(self):
        r = core_run("""[
          [0, () => { __HOSTED__ msg = {id: 'm1', speaker: 'Mara', text: 'Hello.'}; window.c = hosted(); c.start(); }],
          [4000, () => { result.first = [$('.smv-panel > img').src === ROOM, $('.smv-sprite').src === SPRITE, $('.smv-sprite').hidden];
                         result.hiddenButtons = ['.smv-regen', '.smv-mapbtn'].map((q) => $(q).hidden); result.toggle = !!$('.smv-toggle');
                         result.newControls = ['.smv-strip', '.smv-choices', '.smv-chapcard'].map((q) => !!$(q));
                         pushStage({scene: FULL, sprite: ''}); }],
          [300, () => { result.event = [$('.smv-panel > img').src === FULL, $('.smv-sprite').hidden]; pushStage({scene: '', sprite: SPRITE2}); }],
          [300, () => { result.bare = [$('.smv-panel > img').hidden, $('.smv-sprite').src === SPRITE2, $('.smv-sprite').hidden];
                        pushStage({scene: 'data:image/png;base64,AAAA', sprite: 'data:image/png;base64,BBBB'}); }],
          [500, () => { result.bad = badPics; result.reqs = reqs.length; c.stop(); result.unsubscribed = pushStage === null; }],
        ]""".replace("__HOSTED__", HOSTED))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["first"], [True, True, False])
        self.assertEqual(r["hiddenButtons"], [True, True])
        self.assertEqual(r["newControls"], [False, False, False])
        self.assertFalse(r["toggle"])
        self.assertEqual(r["event"], [True, True])
        self.assertEqual(r["bare"], [True, True, False])
        self.assertEqual(sorted(r["bad"]), ["data:image/png;base64,AAAA", "data:image/png;base64,BBBB"])
        self.assertEqual(r["reqs"], 0)
        self.assertTrue(r["unsubscribed"])

    def test_a_saved_row_advances_once_and_a_new_row_with_the_same_words_is_new(self):
        r = core_run("""[
          [0, () => { __HOSTED__ msg = {id: 'm1', speaker: 'Mara', lines: [{kind: 'speech', text: 'One.'}, {kind: 'speech', text: 'Two.'}]};
                      window.c = hosted(); c.start(); }],
          [600, () => { result.quick = text(); $('.smv-panel').click(); }],
          [600, () => { result.second = text(); cb(); cb(); }],
          [600, () => { result.still = text(); msg = {...msg, id: 'm2'}; cb(); }],
          [600, () => { result.again = text(); }],
        ]""".replace("__HOSTED__", HOSTED))
        self.assertEqual([r[k] for k in ("quick", "second", "still", "again")], ["One.", "Two.", "Two.", "One."])
        self.assertEqual(r["errors"], [])

    def test_overlay_belongs_to_the_host_and_does_not_advance(self):
        r = core_run("""[
          [0, () => { __HOSTED__ msg = {id: 'm1', speaker: 'Mara', lines: [{kind: 'speech', text: 'One.'}, {kind: 'speech', text: 'Two.'}]};
                      window.c = hosted(); c.start(); }],
          [800, () => { const b = document.createElement('button'); overlay.append(b); b.click(); result.inPanel = !!overlay.closest('.smv-panel'); }],
          [600, () => { result.text = text(); c.setOpen(false); result.closed = !$('.smv-panel').offsetWidth; c.setOpen(true); result.open = !!$('.smv-panel').offsetWidth; }],
        ]""".replace("__HOSTED__", HOSTED))
        self.assertEqual([r["inPanel"], r["text"], r["closed"], r["open"]], [True, "One.", True, True])
        self.assertEqual(r["errors"], [])

    def test_the_bar_is_free_again_when_the_host_is_done_sending(self):
        r = core_run("""[
          [0, () => { __HOSTED__ msg = {id: 'm1', speaker: 'Mara', text: 'Hello.'};
                      window.c = hosted({send: (t) => { typed.push(t); return new Promise((ok, no) => { window.ok = ok; window.no = no; }); }}); c.start(); }],
          [600, () => { $('.smv-in').value = 'Hi'; $('.smv-send').click(); }],
          [100, () => { result.waiting = $('.smv-in').disabled; ok(); }],
          [100, () => { result.free = !$('.smv-in').disabled; result.empty = $('.smv-in').value; $('.smv-in').value = 'Wait'; $('.smv-send').click(); no(new Error('not now')); }],
          [100, () => { result.kept = $('.smv-in').value; result.note = $('.smv-note').textContent; result.typed = typed; }],
        ]""".replace("__HOSTED__", HOSTED))
        self.assertEqual([r["waiting"], r["free"], r["empty"], r["kept"]], [True, True, "", "Wait"])
        self.assertEqual(r["note"], "Not done: not now")
        self.assertEqual(r["typed"], ["Hi", "Wait"])

class SceneCore(unittest.TestCase):
    def test_vn_types_text(self):
        r = core_run("""[
          [0, () => core.start()],
          [3000, () => { result.text = text(); result.name = document.querySelector('.smv-name').textContent;
                         result.shown = !document.querySelector('.smv-panel').hidden; }],
        ]""")
        self.assertEqual(r["text"], "Hello there, friend.")
        self.assertEqual(r["name"], "Maya")
        self.assertTrue(r["shown"])
        self.assertEqual(r["errors"], [])

    def test_empty_message_shows_nothing(self):
        r = core_run("""[
          [0, () => { msg = null; core.start(); }],
          [500, () => cb()],
          [3000, () => { result.text = text(); result.hidden = document.querySelector('.smv-panel').hidden; }],
        ]""")
        self.assertEqual(r["text"], "")
        self.assertTrue(r["hidden"])
        self.assertEqual(r["errors"], [])

    def test_picture_shown_only_on_change(self):
        r = core_run("""[
          [0, () => { result.n = 0; new MutationObserver((m) => { result.n += m.length; })
                      .observe(document.body, {subtree: true, attributes: true, attributeFilter: ['src']}); core.start(); }],
          [6000, () => { msg = {speaker: 'Maya', text: 'A second reply arrives.', avatarUrl: ''}; cb(); }],
          [6000, () => { result.src = document.querySelector('.smv-panel > img').getAttribute('src');
                         result.gets = reqs.filter((q) => q.url.endsWith('/v1/scene/last')).length; }],
        ]""")
        self.assertEqual(r["src"], U1)
        self.assertEqual(r["gets"], 2)  # the same picture came back twice
        self.assertEqual(r["n"], 1)     # but the img src changed once

    def test_late_picture_is_still_shown_after_75_seconds(self):
        r = core_run("""[
          [0, () => { skew = 0; const now = Date.now.bind(Date), st = window.setTimeout.bind(window);
                      Date.now = () => now() + skew;  // fake clock: each 3 s poll wait costs 2 ms and moves the clock 3 s
                      window.setTimeout = (f, d, ...a) => d === 3000 ? (skew += 3000, st(f, 2, ...a)) : st(f, d, ...a);
                      adapter.request = async (q) => ({status: 200, text: JSON.stringify(skew >= 100000
                        ? {state: 'ok', reason: '', at: Date.now() / 1000 + 1, url: '__U1__'} : {state: 'none'})});
                      core.start(); }],
          [6000, () => { result.src = (document.querySelector('.smv-panel > img') || {}).src; result.skew = skew; }],
        ]""".replace("__U1__", U1))
        self.assertEqual(r["src"], U1)
        self.assertGreaterEqual(r["skew"], 100000)
        self.assertEqual(r["errors"], [])

    def test_very_late_picture_is_still_shown_after_15_minutes(self):
        # proxy limits: writer_timeout_s 300 + the render wait 600; the old 330 s window dropped this picture silently
        r = core_run("""[
          [0, () => { skew = 0; const now = Date.now.bind(Date), st = window.setTimeout.bind(window);
                      Date.now = () => now() + skew;  // fake clock: each 3 s poll wait costs 2 ms and moves the clock 3 s
                      window.setTimeout = (f, d, ...a) => d === 3000 ? (skew += 3000, st(f, 2, ...a)) : st(f, d, ...a);
                      adapter.request = async (q) => ({status: 200, text: JSON.stringify(skew >= 900000
                        ? {state: 'ok', reason: '', at: Date.now() / 1000 + 1, url: '__U1__'} : {state: 'none'})});
                      core.start(); }],
          [8000, () => { result.src = (document.querySelector('.smv-panel > img') || {}).src; result.skew = skew; }],
        ]""".replace("__U1__", U1))
        self.assertEqual(r["src"], U1)
        self.assertGreaterEqual(r["skew"], 900000)
        self.assertEqual(r["errors"], [])

    def test_regen_posts(self):
        r = core_run("""[
          [0, () => core.start()],
          [5000, () => { reqs.length = 0; document.querySelector('.smv-regen').click(); }],
          [500, () => { result.reqs = reqs.filter((q) => !q.url.endsWith('/v1/scene/setup')).map((q) => [q.method, q.url, q.headers.Authorization]); result.timeout = reqs[0].timeout; }],
        ]""")
        self.assertEqual(r["reqs"], [["POST", "https://proxy.invalid/v1/scene/regen", "Bearer k1"]])
        self.assertGreaterEqual(r["timeout"], 330000)  # the render may take as long as the proxy's writer_timeout_s

    def test_chat_mode_sets_and_restores_background(self):
        r = core_run("""[
          [0, () => { adapter.settings.mode = 'chat'; core.start(); result.before = document.getElementById('chat').style.backgroundImage; }],
          [6000, () => { result.chat = document.getElementById('chat').style.backgroundImage;
                         result.panelShown = getComputedStyle(document.querySelector('.smv-panel')).display; core.setMode('vn'); }],
          [100, () => { result.vn = document.getElementById('chat').style.backgroundImage; core.setMode('chat'); }],
          [100, () => { result.again = document.getElementById('chat').style.backgroundImage; core.stop(); }],
          [100, () => { result.stopped = document.getElementById('chat').style.backgroundImage; }],
        ]""")
        self.assertIn("linear-gradient", r["before"])
        self.assertIn(U1, r["chat"])
        self.assertEqual(r["panelShown"], "none")
        self.assertEqual(r["vn"], r["before"])
        self.assertIn(U1, r["again"])
        self.assertEqual(r["stopped"], r["before"])

    def test_send_once_with_typed_text(self):
        r = core_run("""[
          [0, () => core.start()],
          [3000, () => { const i = document.querySelector('.smv-in'); i.value = ' Hi there '; i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); }],
          [100, () => { const i = document.querySelector('.smv-in'); result.sent = sent.slice(); result.waiting = i.disabled; result.value = i.value; }],
          [100, () => { msg = {speaker: 'Maya', text: 'The reply.', avatarUrl: ''}; cb(); }],
          [3000, () => { result.after = document.querySelector('.smv-in').disabled; }],
        ]""")
        self.assertEqual(r["sent"], ["Hi there"])
        self.assertTrue(r["waiting"])
        self.assertEqual(r["value"], "")
        self.assertFalse(r["after"])

    def test_swipe_and_regenerate_reread(self):
        r = core_run("""[
          [0, () => core.start()],
          [3000, () => { result.r0 = reads; document.querySelector('.smv-next').click(); }],
          [50, () => { result.r1 = reads; result.swiped = swiped.slice(); document.querySelector('.smv-prev').click(); }],
          [50, () => { result.swiped2 = swiped.slice(); document.querySelector('.smv-redo').click(); }],
          [50, () => { result.redone = redone.length; result.r2 = reads; }],
        ]""")
        self.assertEqual(r["swiped"], ["right"])
        self.assertEqual(r["swiped2"], ["right", "left"])
        self.assertEqual(r["redone"], 1)
        self.assertGreater(r["r1"], r["r0"])
        self.assertGreater(r["r2"], r["r1"])

    def test_selftest_dot(self):
        r = core_run("""[
          [0, () => { rows = [{name: 'read messages', ok: true}, {name: 'find send box', ok: false}]; core.start(); }],
          [200, () => { const d = document.querySelector('.smv-dot'); result.red = [d.className, d.title, d.hidden]; rows = [{name: 'read messages', ok: true}]; }],
          [31000, () => { const d = document.querySelector('.smv-dot'); result.green = [d.className, d.title]; }],
        ]""")
        self.assertIn("smv-bad", r["red"][0])
        self.assertIn("find send box", r["red"][1])
        self.assertFalse(r["red"][2])
        self.assertIn("smv-good", r["green"][0])

    def test_missing_methods_hide_controls(self):
        r = core_run("""[
          [0, () => core.start()],
          [3000, () => { result.hidden = ['.smv-dot', '.smv-bar', '.smv-prev', '.smv-next', '.smv-redo', '.smv-log', '.smv-mapbtn', '.smv-set'].map((s) => $(s).hidden);
                         result.shown = ['.smv-auto', '.smv-skip', '.smv-hide', '.smv-close'].map((s) => !$(s).hidden); }],
        ]""", bare=True)
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["hidden"], [True] * 8)
        self.assertEqual(r["shown"], [True] * 4)

    def test_host_chat_hidden_while_screen_open(self):
        r = core_run("""[
          [0, () => core.start()],
          [1000, () => { result.before = hostCalls.slice(); }],
          [2500, () => { result.after = hostCalls.slice(); $('.smv-close').click(); }],
          [50, () => { result.closed = hostCalls.slice(); $('.smv-toggle').click(); }],
          [50, () => { result.reopened = hostCalls.slice(); core.setMode('chat'); }],
          [50, () => { result.chat = hostCalls.slice(); core.setMode('vn'); }],
          [50, () => { result.vn = hostCalls.slice(); core.stop(); }],
          [50, () => { result.stop = hostCalls.slice(); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertNotIn(True, r["before"])
        self.assertEqual([r[k][-1] for k in ("after", "closed", "reopened", "chat", "vn", "stop")], [True, False, True, False, True, False])

    def test_screen_fills_window(self):
        r = core_run("""[
          [0, () => core.start()],
          [3000, () => { const rect = (s) => { const b = $(s).getBoundingClientRect(); return [b.left, b.top, b.width, b.height]; };
                         result.panel = rect('.smv-panel'); result.box = rect('.smv-box'); result.win = [innerWidth, innerHeight];
                         result.menuInBox = $('.smv-box').contains($('.smv-menu')); result.tab = getComputedStyle($('.smv-name')).backgroundColor; }],
        ]""")
        self.assertEqual(r["errors"], [])
        w, h = r["win"]
        for got, want in zip(r["panel"], [0, 0, w, h]):
            self.assertAlmostEqual(got, want, delta=1)
        self.assertAlmostEqual(r["box"][0], w * 0.04, delta=2)
        self.assertAlmostEqual(r["box"][3], h * 0.27, delta=2)
        self.assertTrue(r["menuInBox"])
        self.assertEqual(r["tab"], "rgb(122, 63, 108)")

    def test_tall_picture_stands_with_blurred_sides(self):
        r = core_run("""[
          [0, () => { msg = null; core.start(); core.setScene(pic(832, 1216)); }],
          [500, () => { result.fill = $('.smv-panel > img').classList.contains('smv-fill'); result.blur = $('.smv-blur').style.backgroundImage.slice(0, 40); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertFalse(r["fill"])
        self.assertIn("data:image/png", r["blur"])

    def test_picture_close_to_window_shape_fills(self):
        r = core_run("""[
          [0, () => { msg = null; core.start(); core.setScene(pic(innerWidth, innerHeight)); }],
          [500, () => { result.fill = $('.smv-panel > img').classList.contains('smv-fill'); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["fill"])

    def test_window_resize_rechecks_the_shape(self):
        r = core_run("""[
          [0, () => { msg = null; core.start(); core.setScene(pic(832, 1216)); }],
          [500, () => { const img = $('.smv-panel > img'); result.tall = img.classList.contains('smv-fill');
                        Object.defineProperty(window, 'innerWidth', {value: 800, configurable: true});
                        Object.defineProperty(window, 'innerHeight', {value: 1100, configurable: true});
                        window.dispatchEvent(new Event('resize')); result.portrait = img.classList.contains('smv-fill'); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertFalse(r["tall"])
        self.assertTrue(r["portrait"])

    def test_new_picture_fades_in_once_loaded(self):
        r = core_run("""[
          [0, () => { msg = null; core.start(); const img = $('.smv-panel > img');
                      img.addEventListener('load', () => { const a = img.getAnimations()[0]; result.fade = a && [a.effect.getKeyframes().map((k) => k.opacity), a.effect.getTiming().duration]; });
                      core.setScene(pic(832, 1216)); }],
          [500, () => {}],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["fade"], [["0", "1"], 400])

    def test_sprite_shot_shows_room_and_sprite(self):
        r = core_run("""[
          [0, () => { shots({url: SPRITE, layer: 'sprite', room: ROOM}); core.start(); }],
          [3000, () => { const p = $('.smv-panel').getBoundingClientRect(), s = $('.smv-sprite'), b = s.getBoundingClientRect(), kids = [...$('.smv-panel').children];
                         result.room = $('.smv-panel > img').getAttribute('src') === ROOM; result.sprite = s.getAttribute('src') === SPRITE;
                         result.shown = !s.hidden && b.width > 0; result.position = getComputedStyle(s).position;
                         result.height = [b.height, p.height * 0.92]; result.centre = [b.left + b.width / 2, p.left + p.width / 2]; result.bottom = [b.bottom, p.bottom];
                         result.order = ['.smv-panel > img', '.smv-sprite', '.smv-box'].map((q) => kids.indexOf($(q))); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["room"])  # the room is the picture, never the cut-out alone
        self.assertTrue(r["sprite"])
        self.assertTrue(r["shown"])
        self.assertEqual(r["position"], "absolute")
        for got, want in (r["height"], r["centre"], r["bottom"]):
            self.assertAlmostEqual(got, want, delta=2)
        self.assertTrue(0 <= r["order"][0] < r["order"][1] < r["order"][2])  # picture, sprite, and the text box over both

    def test_full_shot_hides_sprite(self):
        r = core_run("""[
          [0, () => { shots({url: SPRITE, layer: 'sprite', room: ROOM}); core.start(); }],
          [6000, () => { result.before = !$('.smv-sprite').hidden; shots({url: FULL, layer: 'full'}); msg = {speaker: 'Maya', text: 'A second reply arrives.', avatarUrl: ''}; cb(); }],
          [5000, () => { const s = $('.smv-sprite'); result.hidden = [s.hidden, getComputedStyle(s).display]; result.picture = $('.smv-panel > img').getAttribute('src') === FULL; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["before"])
        self.assertEqual(r["hidden"], [True, "none"])
        self.assertTrue(r["picture"])

    def test_same_room_new_sprite_keeps_picture(self):
        r = core_run("""[
          [0, () => { window.n = 0; shots({url: SPRITE, layer: 'sprite', room: ROOM}); core.start(); }],
          [6000, () => { const img = $('.smv-panel > img'); result.first = [img.getAttribute('src') === ROOM, $('.smv-sprite').getAttribute('src') === SPRITE];
                         new MutationObserver((m) => { window.n += m.length; }).observe(img, {attributes: true, attributeFilter: ['src']});
                         shots({url: SPRITE2, layer: 'sprite', room: ROOM}); msg = {speaker: 'Maya', text: 'A second reply arrives.', avatarUrl: ''}; cb(); }],
          [6000, () => { result.second = [$('.smv-panel > img').getAttribute('src') === ROOM, $('.smv-sprite').getAttribute('src') === SPRITE2];
                         result.pictureChanges = window.n; result.gets = reqs.filter((q) => q.url.endsWith('/v1/scene/last')).length; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["first"], [True, True])
        self.assertEqual(r["second"], [True, True])
        self.assertEqual(r["pictureChanges"], 0)  # the room's src was not touched
        self.assertEqual(r["gets"], 2)            # one look per reply: the shot counted as seen, so polling stopped

    def test_regen_sprite_shows_over_room(self):
        r = core_run("""[
          [0, () => { shots({url: SPRITE, layer: 'sprite', room: ROOM}, {url: SPRITE2, layer: 'sprite', room: ROOM}); core.start(); }],
          [5000, () => $('.smv-regen').click()],
          [500, () => { const s = $('.smv-sprite'); result.room = $('.smv-panel > img').getAttribute('src') === ROOM; result.sprite = s.getAttribute('src') === SPRITE2;
                        result.shown = !s.hidden; result.regens = reqs.filter((q) => q.url.endsWith('/v1/scene/regen')).length; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["regens"], 1)
        self.assertTrue(r["room"])  # the new sprite stands over the same room, never the cut-out alone on black
        self.assertTrue(r["sprite"])
        self.assertTrue(r["shown"])

    def test_chat_picture_hides_sprite(self):
        r = core_run("""[
          [0, () => { shots({url: SPRITE, layer: 'sprite', room: ROOM}); core.start(); }],
          [4000, () => { result.before = !$('.smv-sprite').hidden; core.setScene(FULL); }],
          [100, () => { const s = $('.smv-sprite'); result.hidden = [s.hidden, getComputedStyle(s).display]; result.picture = $('.smv-panel > img').getAttribute('src') === FULL; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["before"])
        self.assertEqual(r["hidden"], [True, "none"])
        self.assertTrue(r["picture"])

    def test_sprite_not_shown_over_a_creator_picture_step(self):
        r = core_run("""[
          [0, () => { msg = {...TWO, pictures: [pic(50, 50)]}; shots({url: SPRITE, layer: 'sprite', room: ROOM}); core.start(); }],
          [3000, () => { result.onPicture = $('.smv-box').classList.contains('smv-cg'); result.hiddenThere = $('.smv-sprite').hidden; $('.smv-panel').click(); }],
          [100, () => { const s = $('.smv-sprite'); result.onText = !$('.smv-box').classList.contains('smv-cg'); result.hiddenAfter = s.hidden; result.sprite = s.getAttribute('src') === SPRITE;
                        msg = {speaker: 'Maya', text: 'Another reply.', avatarUrl: '', pictures: [pic(60, 60)]}; cb(); }],  // the old cut-out is still up when a reply with a creator picture loads
          [3000, () => { result.onPicture2 = $('.smv-box').classList.contains('smv-cg'); result.hiddenThere2 = $('.smv-sprite').hidden; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["onPicture"])
        self.assertTrue(r["hiddenThere"])  # a creator picture is shown full: no cut-out standing in front of it
        self.assertTrue(r["onText"])
        self.assertFalse(r["hiddenAfter"])
        self.assertTrue(r["sprite"])
        self.assertTrue(r["onPicture2"])
        self.assertTrue(r["hiddenThere2"])

    def test_new_sprite_fades_in_once_loaded(self):
        r = core_run("""[
          [0, () => { msg = null; shots({}, {url: SPRITE, layer: 'sprite', room: ROOM}); core.start(); const s = $('.smv-sprite');
                      s.addEventListener('load', () => { const a = s.getAnimations()[0]; result.fade = a && [a.effect.getKeyframes().map((k) => k.opacity), a.effect.getTiming().duration]; });
                      core.regen(); }],
          [500, () => {}],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["fade"], [["0", "1"], 400])

    def test_sprite_dropped_when_the_chat_is_gone(self):
        r = core_run("""[
          [0, () => { shots({url: SPRITE, layer: 'sprite', room: ROOM}); core.start(); }],
          [3000, () => { result.before = !$('.smv-sprite').hidden; msg = null; cb(); }],
          [2000, () => { result.gone = $('.smv-panel').hidden; shots({state: 'none'}); msg = {speaker: 'Maya', text: 'A new chat.', avatarUrl: ''}; cb(); }],
          [3000, () => { result.after = [$('.smv-panel').hidden, $('.smv-sprite').hidden]; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["before"])
        self.assertTrue(r["gone"])
        self.assertEqual(r["after"], [False, True])  # the new chat is on screen without the old chat's character

    def test_failed_turn_after_a_sprite_shot_shows_the_reason(self):
        r = core_run("""[
          [0, () => { shots({url: SPRITE, layer: 'sprite', room: ROOM}); core.start(); }],
          [6000, () => { shots({state: 'failed', reason: 'Input too long', url: SPRITE, layer: 'sprite', room: ROOM});  // the proxy keeps the last picture
                         msg = {speaker: 'Maya', text: 'A second reply arrives.', avatarUrl: ''}; cb(); }],
          [5000, () => { const n = $('.smv-note'); result.note = [n.hidden, n.textContent]; result.sprite = !$('.smv-sprite').hidden; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["note"], [False, "No picture: Input too long"])
        self.assertTrue(r["sprite"])

    def test_click_on_the_screen_advances_but_not_on_the_menu(self):
        r = core_run("""[
          [0, () => { msg = TWO; core.start(); }],
          [3000, () => { $('.smv-auto').click(); }],
          [50, () => { result.afterMenu = text(); $('.smv-auto').click(); $('.smv-panel').click(); }],
          [500, () => { result.afterScreen = text(); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["afterMenu"], "First line.")
        self.assertEqual(r["afterScreen"], "Second line here.")

    def test_close_and_reopen(self):
        r = core_run("""[
          [0, () => core.start()],
          [3000, () => { $('.smv-close').click(); result.closed = $('.smv-panel').offsetWidth; result.toggle = getComputedStyle($('.smv-toggle')).display;
                         result.saved = localStorage.getItem('smViewerPanel'); $('.smv-toggle').click();
                         result.open = $('.smv-panel').offsetWidth; result.toggleAfter = getComputedStyle($('.smv-toggle')).display; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["closed"], 0)
        self.assertNotEqual(r["toggle"], "none")
        self.assertEqual(r["saved"], "0")
        self.assertGreater(r["open"], 0)
        self.assertEqual(r["toggleAfter"], "none")

    def test_new_chat_opens_the_screen_even_after_an_earlier_close(self):
        r = core_run("""[
          [0, () => { localStorage.setItem('smViewerPanel', '0'); core.start(); }],
          [3000, () => { result.open = $('.smv-panel').offsetWidth; result.text = text(); result.saved = localStorage.getItem('smViewerPanel');
                         $('.smv-close').click(); result.closed = $('.smv-panel').offsetWidth; msg = {...msg, text: 'Same chat, new swipe.'}; cb(); }],
          [3000, () => { result.stillClosed = $('.smv-panel').offsetWidth; localStorage.removeItem('smViewerPanel'); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertGreater(r["open"], 0)
        self.assertEqual(r["text"], "Hello there, friend.")
        self.assertEqual(r["saved"], "1")
        self.assertEqual(r["closed"], 0)
        self.assertEqual(r["stillClosed"], 0)  # a close inside a chat stays closed

    def test_scene_button_stands_above_the_screen_and_the_site(self):
        r = core_run("""[
          [0, () => core.start()],
          [3000, () => { $('.smv-close').click(); const b = $('.smv-toggle').getBoundingClientRect();
                         result.top = document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2) === $('.smv-toggle');
                         result.z = +getComputedStyle($('.smv-toggle')).zIndex > +getComputedStyle($('.smv-panel')).zIndex; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["top"])
        self.assertTrue(r["z"])

    def test_new_chat_of_the_same_character_reopens_a_closed_screen(self):
        r = core_run("""[
          [0, () => core.start()],
          [3000, () => { $('.smv-close').click(); result.closed = $('.smv-panel').offsetWidth; msg = {speaker: 'Maya', text: 'Another reply.', avatarUrl: ''}; cb(); }],
          [3000, () => { result.stillClosed = $('.smv-panel').offsetWidth; msg = {speaker: 'Maya', text: 'Fresh greeting.', avatarUrl: ''}; cb({newChat: true}); }],
          [3000, () => { result.open = $('.smv-panel').offsetWidth; result.text = text(); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["closed"], 0)
        self.assertEqual(r["stillClosed"], 0)  # a plain new reply must not reopen what the user closed
        self.assertGreater(r["open"], 0)
        self.assertEqual(r["text"], "Fresh greeting.")

    def test_toggle_hidden_without_content_and_in_chat_mode(self):
        r = core_run("""[
          [0, () => { msg = null; core.start(); }],
          [500, () => { result.empty = getComputedStyle($('.smv-toggle')).display; msg = {speaker: 'Maya', text: 'Hello there, friend.', avatarUrl: ''}; cb(); }],
          [3000, () => { $('.smv-close').click(); result.closed = getComputedStyle($('.smv-toggle')).display; core.setMode('chat'); }],
          [100, () => { result.chat = getComputedStyle($('.smv-toggle')).display; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["empty"], "none")
        self.assertNotEqual(r["closed"], "none")  # sanity: VN mode, content, screen closed
        self.assertEqual(r["chat"], "none")

    def test_auto_reads_on(self):
        r = core_run("""[
          [0, () => { msg = TWO; core.start(); }],
          [3000, () => { result.first = text(); $('.smv-auto').click(); result.active = $('.smv-auto').classList.contains('smv-active'); }],
          [2500, () => { result.text = text(); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["first"], "First line.")
        self.assertTrue(r["active"])
        self.assertEqual(r["text"], "Second line here.")

    def test_auto_stops_at_last_line_and_carries_on_with_next_reply(self):
        r = core_run("""[
          [0, () => { msg = TWO; core.start(); }],
          [3000, () => $('.smv-auto').click()],
          [10000, () => { result.last = text(); msg = {speaker: 'Maya', text: '', avatarUrl: '', lines: [{kind: 'speech', text: 'Next one.'}, {kind: 'narration', text: 'And the end.'}]}; cb(); }],
          [5000, () => { result.next = text(); result.active = $('.smv-auto').classList.contains('smv-active'); $('.smv-auto').click(); }],
          [100, () => { result.off = $('.smv-auto').classList.contains('smv-active'); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["last"], "Second line here.")
        self.assertEqual(r["next"], "And the end.")
        self.assertTrue(r["active"])
        self.assertFalse(r["off"])

    def test_skip_shows_the_rest_at_once(self):
        r = core_run("""[
          [0, () => { msg = TWO; core.start(); }],
          [1600, () => { result.typing = text(); $('.smv-skip').click(); }],
          [50, () => { const t = $('.smv-text'); result.all = t.textContent; result.kinds = [...t.children].map((d) => d.className); result.more = $('.smv-more').hidden; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertTrue(0 < len(r["typing"]) < len("First line."))  # skipped while line 1 was still typing
        self.assertIn("First line.", r["all"])
        self.assertIn("Second line here.", r["all"])
        self.assertEqual(r["kinds"], ["smv-speech", "smv-narration"])
        self.assertTrue(r["more"])

    def test_log_lists_history(self):
        r = core_run("""[
          [0, () => { adapter.history = () => [{speaker: 'Kai', text: 'hi'}, {speaker: 'Maya', text: 'Hello there, friend.'}]; core.start(); }],
          [3000, () => { const v = $('.smv-logview'); result.btnHidden = $('.smv-log').hidden; result.before = v.hidden; $('.smv-log').click();
                         result.shown = !v.hidden; result.n = v.querySelectorAll('.smv-logline').length; result.first = v.querySelector('.smv-logline').textContent;
                         result.name = v.querySelector('.smv-logname').textContent; v.click(); result.closed = v.hidden; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertFalse(r["btnHidden"])
        self.assertTrue(r["before"])
        self.assertTrue(r["shown"])
        self.assertEqual(r["n"], 2)
        self.assertIn("Kai", r["first"])
        self.assertEqual(r["name"], "Kai")
        self.assertTrue(r["closed"])

    def test_log_reads_when_opened_scrolls_to_the_end_and_closes_by_log_or_escape(self):
        r = core_run("""[
          [0, () => { window.calls = 0; adapter.history = () => { window.calls++; return Array.from({length: 60}, (_, i) => ({speaker: 'Kai', text: 'Line number ' + i + ' of the log.'})); };
                      core.start(); }],
          [3000, () => { window.calls = 0; result.start = window.calls; $('.smv-log').click(); const v = $('.smv-logview');
                         result.atEnd = v.scrollTop > 0 && Math.abs(v.scrollHeight - v.clientHeight - v.scrollTop) < 2; $('.smv-log').click(); result.byLog = v.hidden; }],
          [50, () => { $('.smv-log').click(); result.reopened = window.calls; document.body.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true})); result.byEsc = $('.smv-logview').hidden; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["start"], 0)
        self.assertTrue(r["atEnd"])
        self.assertTrue(r["byLog"])
        self.assertEqual(r["reopened"], 2)
        self.assertTrue(r["byEsc"])

    def test_hide_then_any_click_restores_without_advancing(self):
        r = core_run("""[
          [0, () => { msg = TWO; core.start(); }],
          [3000, () => { const d = () => getComputedStyle($('.smv-box')).display; $('.smv-hide').click(); result.off = d(); $('.smv-panel').click(); result.on = d(); result.t1 = text();
                         $('.smv-hide').click(); document.body.dispatchEvent(new KeyboardEvent('keydown', {key: ' ', code: 'Space', bubbles: true}));
                         result.on2 = d(); result.t2 = text(); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["off"], "none")
        self.assertNotEqual(r["on"], "none")
        self.assertEqual(r["t1"], "First line.")
        self.assertNotEqual(r["on2"], "none")
        self.assertEqual(r["t2"], "First line.")

    def test_settings_closes_screen_and_opens_site_settings(self):
        r = core_run("""[
          [0, () => { window.opened = 0; adapter.openSettings = () => window.opened++; core.start(); }],
          [3000, () => { result.btnHidden = $('.smv-set').hidden; $('.smv-set').click(); }],
          [50, () => { result.opened = window.opened; result.w = $('.smv-panel').offsetWidth; result.saved = localStorage.getItem('smViewerPanel'); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertFalse(r["btnHidden"])
        self.assertEqual(r["opened"], 1)
        self.assertEqual(r["w"], 0)
        self.assertEqual(r["saved"], "0")

    def test_settings_failure_brings_the_screen_back_with_a_note(self):
        r = core_run("""[
          [0, () => { adapter.openSettings = () => { throw new Error('settings not found'); }; core.start(); }],
          [3000, () => $('.smv-set').click()],
          [50, () => { const n = $('.smv-note'); result.w = $('.smv-panel').offsetWidth; result.note = [n.hidden, n.textContent]; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertGreater(r["w"], 0)
        self.assertFalse(r["note"][0])
        self.assertIn("settings not found", r["note"][1])

    def test_enter_focuses_the_reply_bar_escape_blurs(self):
        r = core_run("""[
          [0, () => core.start()],
          [3000, () => { const i = $('.smv-in'); result.shown = !$('.smv-bar').hidden && !i.hidden; result.noOld = [$('.smv-reply'), $('.smv-typing')];
                         document.body.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', code: 'Enter', bubbles: true}));
                         result.focused = document.activeElement === i; result.textKept = getComputedStyle($('.smv-text')).display;
                         i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
                         result.blurred = document.activeElement !== i; result.sent = sent.slice(); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["shown"])
        self.assertEqual(r["noOld"], [None, None])
        self.assertTrue(r["focused"])
        self.assertNotEqual(r["textKept"], "none")
        self.assertTrue(r["blurred"])
        self.assertEqual(r["sent"], [])

    def test_reply_bar_stays_when_the_box_is_hidden_and_does_not_overlap_it(self):
        r = core_run("""[
          [0, () => core.start()],
          [3000, () => { const bar = () => $('.smv-bar').getBoundingClientRect(), box = () => $('.smv-box').getBoundingClientRect();
                         result.gap = bar().top - box().bottom; $('.smv-hide').click(); result.barOff = getComputedStyle($('.smv-bar')).display; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertGreaterEqual(r["gap"], 0)
        self.assertNotEqual(r["barOff"], "none")

    def test_send_button_sends_and_space_in_the_bar_does_not_advance(self):
        r = core_run("""[
          [0, () => { msg = TWO; window.seen = 0; document.addEventListener('keydown', () => window.seen++); core.start(); }],
          [3000, () => { const i = $('.smv-in'); i.dispatchEvent(new KeyboardEvent('keydown', {key: ' ', code: 'Space', bubbles: true}));
                         result.seen = window.seen; result.text = text(); i.value = ' Hi there '; $('.smv-send').click(); }],
          [100, () => { result.sent = sent.slice(); result.waiting = [$('.smv-in').disabled, $('.smv-send').disabled]; result.value = $('.smv-in').value;
                        $('.smv-send').click(); result.still = sent.length; msg = {speaker: 'Maya', text: 'The reply.', avatarUrl: ''}; cb(); }],
          [3000, () => { result.after = [$('.smv-in').disabled, $('.smv-send').disabled]; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["seen"], 0)
        self.assertEqual(r["text"], "First line.")
        self.assertEqual(r["sent"], ["Hi there"])
        self.assertEqual(r["waiting"], [True, True])
        self.assertEqual(r["value"], "")
        self.assertEqual(r["still"], 1)
        self.assertEqual(r["after"], [False, False])

    def test_new_reply_keeps_typed_text(self):
        r = core_run("""[
          [0, () => { msg = TWO; core.start(); }],
          [3000, () => { $('.smv-in').value = 'half'; msg = {speaker: 'Maya', text: 'The reply.', avatarUrl: ''}; cb(); }],
          [3000, () => { result.value = $('.smv-in').value; result.text = text(); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["value"], "half")
        self.assertEqual(r["text"], "The reply.")

    def test_enter_ignored_in_fields_and_when_screen_closed(self):
        r = core_run("""[
          [0, () => core.start()],
          [3000, () => { const t = document.createElement('textarea'); document.body.append(t);
                         t.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', code: 'Enter', bubbles: true})); result.field = document.activeElement === $('.smv-in');
                         $('.smv-close').click(); document.body.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', code: 'Enter', bubbles: true}));
                         result.closed = document.activeElement === $('.smv-in'); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertFalse(r["field"])
        self.assertFalse(r["closed"])

    def test_view_posted_after_each_reply_and_on_mode_change(self):
        r = core_run("""[
          [0, () => core.start()],
          [3000, () => { result.first = views(); msg = {speaker: 'Maya', text: 'A second reply arrives.', avatarUrl: ''}; cb(); }],
          [3000, () => { result.second = views(); core.setMode('chat'); }],
          [100, () => { result.third = views(); }],
        ]""")
        self.assertEqual(r["errors"], [])
        want = ["POST", '{"mode":"vn"}', "application/json", "Bearer k1"]
        self.assertEqual(r["first"], [want])
        self.assertEqual(r["second"], [want, want])
        self.assertEqual(r["third"], [want, want, ["POST", '{"mode":"chat"}', "application/json", "Bearer k1"]])

    def test_no_view_post_before_a_reply(self):
        r = core_run("""[
          [0, () => { window.originReads = 0; Object.defineProperty(adapter.settings, 'origin', {get() { window.originReads++; return 'https://proxy.invalid'; }});
                      msg = null; core.start(); }],
          [500, () => core.setMode('chat')],
          [500, () => { result.views = views(); result.reads = window.originReads; msg = {speaker: 'Maya', text: 'A reply arrives.', avatarUrl: ''}; cb(); }],
          [3000, () => { result.after = views().length; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["views"], [])
        self.assertEqual(r["reads"], 0)  # Janitor would ask for the proxy address here
        self.assertEqual(r["after"], 1)  # and the first reply posts the mode (chat, as set meanwhile)

    def test_view_failure_only_warns(self):
        r = core_run("""[
          [0, () => { window.warns = []; console.warn = (...a) => window.warns.push(a.join(' '));
                      const ok = adapter.request; adapter.request = async (q) => {
                        if (q.url.endsWith('/v1/scene/view')) { if (!window.warns.length) throw new Error('offline'); return {status: 404, text: 'no'}; }
                        return ok(q); };
                      core.start(); }],
          [3000, () => { msg = {speaker: 'Maya', text: 'A second reply arrives.', avatarUrl: ''}; cb(); }],
          [3000, () => { result.warns = window.warns.length; result.text = text(); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["warns"], 2)  # a thrown request and a 404 from an older proxy
        self.assertEqual(r["text"], "A second reply arrives.")

    def test_screen_hides_when_the_chat_is_gone_and_comes_back_with_a_reply(self):
        r = core_run("""[
          [0, () => core.start()],
          [3000, () => { result.shown = $('.smv-panel').offsetWidth > 0; msg = null; cb(); }],
          [2000, () => { result.hidden = $('.smv-panel').hidden; result.host = hostCalls.slice(-1)[0]; msg = {speaker: 'Maya', text: 'A new chat.', avatarUrl: ''}; cb(); }],
          [3000, () => { result.back = $('.smv-panel').offsetWidth > 0; result.text = text(); result.host2 = hostCalls.slice(-1)[0]; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["shown"])
        self.assertTrue(r["hidden"])
        self.assertIs(r["host"], False)
        self.assertTrue(r["back"])
        self.assertEqual(r["text"], "A new chat.")
        self.assertIs(r["host2"], True)

    def test_screen_stays_when_the_message_returns_within_a_moment(self):
        r = core_run("""[
          [0, () => core.start()],
          [3000, () => { msg = null; cb(); }],
          [800, () => { msg = {speaker: 'Maya', text: 'Hello there, friend.', avatarUrl: ''}; cb(); }],
          [2000, () => { result.hidden = $('.smv-panel').hidden; }],
        ]""")
        self.assertFalse(r["hidden"])

    def test_auto_moves_past_a_picture_step(self):
        r = core_run("""[
          [0, () => { msg = {...TWO, pictures: [pic(50, 50)]}; core.start(); }],
          [3000, () => { result.onPic = $('.smv-box').classList.contains('smv-cg'); $('.smv-auto').click(); }],
          [2500, () => { result.still = $('.smv-box').classList.contains('smv-cg'); }],
          [1000, () => { result.text = text(); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["onPic"])
        self.assertTrue(r["still"])
        self.assertEqual(r["text"], "First line.")

    def test_auto_waits_while_the_screen_is_closed_or_in_chat_mode(self):
        r = core_run("""[
          [0, () => { msg = TWO; core.start(); }],
          [3000, () => { $('.smv-auto').click(); $('.smv-close').click(); }],
          [3000, () => { result.closed = text(); $('.smv-toggle').click(); }],
          [2500, () => { result.reopened = text(); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["closed"], "First line.")
        self.assertEqual(r["reopened"], "Second line here.")

    def test_auto_does_not_advance_in_chat_mode(self):
        r = core_run("""[
          [0, () => { msg = TWO; core.start(); }],
          [3000, () => { $('.smv-auto').click(); core.setMode('chat'); }],
          [3000, () => { result.chat = text(); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["chat"], "First line.")

    def test_skip_twice_keeps_all_lines(self):
        r = core_run("""[
          [0, () => { msg = TWO; core.start(); }],
          [1600, () => $('.smv-skip').click()],
          [50, () => { $('.smv-skip').click(); result.all = $('.smv-text').textContent; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertIn("First line.", r["all"])
        self.assertIn("Second line here.", r["all"])

    def test_stop_during_typing_leaves_no_stale_typer(self):
        r = core_run("""[
          [0, () => { msg = TWO; core.start(); }],
          [1600, () => { core.stop(); core.start(); }],
          [100, () => $('.smv-panel').click()],
          [50, () => { result.text = text(); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertNotEqual(r["text"], "First line.")  # the click went to line 2, not to a dead typer

    def test_stop_removes_dom(self):
        r = core_run("""[
          [0, () => core.start()],
          [3000, () => core.stop()],
          [100, () => { document.body.dispatchEvent(new KeyboardEvent('keydown', {code: 'Space', bubbles: true}));
                        result.panels = document.querySelectorAll('.smv-panel, .smv-toggle').length; result.cb = cb; }],
        ]""")
        self.assertEqual(r["panels"], 0)
        self.assertIsNone(r["cb"])
        self.assertEqual(r["errors"], [])


class StoryMap(unittest.TestCase):
    def test_fingerprint_cases_js(self):
        cases = json.loads(CASES.read_text(encoding="utf-8"))
        r = core_run("[[0, () => { result.got = " + json.dumps(cases).replace("</", "<\\/") + ".map((c) => smvFingerprint(c.text)); }]]")
        self.assertEqual(r["got"], [c["mark"] for c in cases])

    def test_map_button_after_log(self):
        r = core_run("""[
          [0, () => { withHistory(); core.start(); }],
          [100, () => { result.order = [...$('.smv-menu').children].map((b) => b.className); result.hidden = $('.smv-mapbtn').hidden; result.label = $('.smv-mapbtn').textContent; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["order"].index("smv-mapbtn"), r["order"].index("smv-log") + 1)
        self.assertFalse(r["hidden"])
        self.assertEqual(r["label"], "MAP")

    def test_map_posts_marks(self):
        r = core_run("""[
          [0, () => { withHistory(); story(MAP); core.start(); }],
          [3000, () => { reqs.length = 0; $('.smv-mapbtn').click(); }],
          [200, () => { result.first = stories().map((q) => [q.method, q.url, q.headers.Authorization, q.headers['Content-Type'], JSON.parse(q.body)]);
                        adapter.history = () => Array.from({length: 60}, (_, i) => ({speaker: 'Kai', text: 'line number ' + i})); $('.smv-mapbtn').click(); }],
          [50, () => $('.smv-mapbtn').click()],
          [200, () => { result.n = stories().length; result.marks = JSON.parse(stories()[1].body).marks; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["first"], [["POST", "https://proxy.invalid/v1/scene/story", "Bearer k1", "application/json",
                                       {"marks": ["how are you", "hello there friend", "hi there"]}]])
        self.assertEqual(r["n"], 2)  # the second click closed the map, the third opened it again
        self.assertEqual(r["marks"][0], "line number 59")
        self.assertEqual(len(r["marks"]), 50)  # the newest 50, newest first

    def test_map_empty_message(self):
        r = core_run("""[
          [0, () => { withHistory(); story({on: true, current: null, scenes: [], chapters: [], next: [], beat: null}); core.start(); }],
          [3000, () => $('.smv-mapbtn').click()],
          [200, () => { const v = $('.smv-mapview'); result.empty = [v.offsetWidth > 0, v.textContent]; $('.smv-mapbtn').click(); }],
          [50, () => { result.closed = $('.smv-mapview').offsetWidth; story({on: false}); $('.smv-mapbtn').click(); }],
          [200, () => { result.off = $('.smv-mapview').textContent; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["empty"][0])
        self.assertIn("STORY MAP", r["empty"][1])
        self.assertIn("The map starts with the next scene.", r["empty"][1])
        self.assertEqual(r["closed"], 0)
        self.assertIn("The story map is off (proxy settings story_map or scene_state).", r["off"])

    def test_map_draws_line(self):
        r = core_run("""[
          [0, () => { withHistory(); story(MAP); core.start(); }],
          [3000, () => $('.smv-mapbtn').click()],
          [200, () => { const v = $('.smv-mapview'); const t = (s) => $$(s).map((e) => e.textContent);
                        result.chapters = t('.smv-chapter'); result.scenes = $$('.smv-scene').length;
                        result.now = $$('.smv-now').map((e) => [e.classList.contains('smv-scene'), e.textContent]);
                        result.ideas = t('.smv-nextidea'); result.plan = t('.smv-plan'); result.pics = $$('.smv-scene img').map((i) => i.getAttribute('src') === ROOM);
                        result.card = [$('.smv-scene').textContent]; result.cardShown = $('.smv-scenecard').offsetWidth; result.noticeShown = $('.smv-notice').offsetWidth;
                        const b = $('.smv-now').getBoundingClientRect(), p = v.getBoundingClientRect(); result.nowVisible = b.right > p.left && b.left < p.right; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["chapters"], ["The Rainy Inn", "The Letter"])
        self.assertEqual(r["scenes"], 3)
        self.assertEqual(len(r["now"]), 1)
        self.assertTrue(r["now"][0][0])
        self.assertIn("Her room", r["now"][0][1])
        self.assertEqual(r["ideas"], ["I follow her to the bath", "I ask about the letter"])
        self.assertEqual(r["plan"], ["Who sent the letter", "The old mill"])  # the arc from step 1 on: step 0 is behind us
        self.assertEqual(r["pics"], [True])  # only the first scene has a room picture
        self.assertIn("Arrival", r["card"][0])
        self.assertIn("They met at the inn.", r["card"][0])
        self.assertEqual((r["cardShown"], r["noticeShown"]), (0, 0))
        self.assertTrue(r["nowVisible"])

    def test_scenes_without_chapter_go_under_prologue(self):
        r = core_run("""[
          [0, () => { withHistory(); story({...MAP, scenes: [{...MAP.scenes[0], chapter: null}, MAP.scenes[2]], current: 's3', beat: null}); core.start(); }],
          [3000, () => $('.smv-mapbtn').click()],
          [200, () => { result.chapters = $$('.smv-chapter').map((e) => e.textContent); result.plan = $$('.smv-plan').map((e) => e.textContent); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["chapters"], ["Prologue", "The Letter"])
        self.assertEqual(r["plan"], ["Dawn at the gate", "Who sent the letter", "The old mill"])  # beat null: from the first step

    def test_arc_hidden_when_story_left_the_plan(self):
        r = core_run("""[
          [0, () => { withHistory(); story({...MAP, beat: 'off'}); core.start(); }],
          [3000, () => $('.smv-mapbtn').click()],
          [200, () => { result.plan = $$('.smv-plan').length; result.ideas = $$('.smv-nextidea').length; }],
        ]""")
        self.assertEqual((r["plan"], r["ideas"]), (0, 2))

    def test_next_idea_sends(self):
        r = core_run("""[
          [0, () => { withHistory(); story(MAP); core.start(); }],
          [3000, () => $('.smv-mapbtn').click()],
          [200, () => $('.smv-nextidea').click()],
          [100, () => { result.sent = sent.slice(); result.closed = $('.smv-mapview').offsetWidth; result.waiting = $('.smv-in').disabled; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["sent"], ["I follow her to the bath"])
        self.assertEqual(r["closed"], 0)
        self.assertTrue(r["waiting"])  # the same wait as a typed message, until the reply comes

    def test_next_ideas_hidden_without_send(self):
        r = core_run("""[
          [0, () => { withHistory(); story(MAP); core.start(); }],
          [3000, () => $('.smv-mapbtn').click()],
          [200, () => { result.hidden = $$('.smv-nextidea').map((b) => b.hidden); }],
        ]""", bare=True)
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["hidden"], [True, True])

    def test_go_back_greyed_with_reason(self):
        r = core_run("""[
          [0, () => { withHistory(); withBranch('Scroll up in the chat to load this part first.'); story(MAP); core.start(); }],
          [3000, () => $('.smv-mapbtn').click()],
          [200, () => $('.smv-scene').click()],
          [100, () => { const c = $('.smv-scenecard'), go = btn(c, 'Go back here'); result.shown = c.offsetWidth > 0; result.disabled = go.disabled; result.text = c.textContent; go.click(); }],
          [100, () => { result.notice = $('.smv-notice').offsetWidth; result.branched = branched.slice(); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["shown"])
        self.assertTrue(r["disabled"])
        self.assertIn("Scroll up in the chat to load this part first.", r["text"])
        self.assertEqual((r["notice"], r["branched"]), (0, []))

    def test_go_back_greyed_when_site_has_no_branch(self):
        r = core_run("""[
          [0, () => { withHistory(); story(MAP); core.start(); }],
          [3000, () => $('.smv-mapbtn').click()],
          [200, () => $('.smv-scene').click()],
          [100, () => { const c = $('.smv-scenecard'); result.disabled = btn(c, 'Go back here').disabled; result.text = c.textContent; }],
        ]""")
        self.assertTrue(r["disabled"])
        self.assertIn("This site cannot go back.", r["text"])

    def test_branch_notice_then_branch(self):
        r = core_run("""[
          [0, () => { withHistory(); withBranch(); story(MAP); core.start(); }],
          [3000, () => $('.smv-mapbtn').click()],
          [200, () => $('.smv-scene').click()],
          [100, () => { const c = $('.smv-scenecard'); result.card = c.textContent; result.go = !btn(c, 'Go back here').disabled; btn(c, 'Go back here').click(); }],
          [100, () => { const n = $('.smv-notice'); result.notice = [n.offsetWidth > 0, n.textContent, !!btn(n, 'Branch'), !!btn(n, 'Cancel'), !!n.querySelector('input[type=checkbox]')];
                        result.before = branched.slice(); btn(n, 'Branch').click(); }],
          [100, () => { result.branched = branched.slice(); result.closed = $('.smv-mapview').offsetWidth; result.flag = localStorage.getItem('smv-branch-notice-off'); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertIn("Arrival", r["card"])
        self.assertIn("They met at the inn.", r["card"])
        self.assertTrue(r["go"])
        self.assertTrue(r["notice"][0])
        self.assertIn("Going back makes a branch: the site copies this chat up to the start of this scene into a new chat and opens it. Your current chat stays as it is.", r["notice"][1])
        self.assertIn("Don't show this again", r["notice"][1])
        self.assertEqual(r["notice"][2:], [True, True, True])
        self.assertEqual(r["before"], [])  # nothing happens until Branch is pressed
        self.assertEqual(r["branched"], ["mark one"])
        self.assertEqual(r["closed"], 0)
        self.assertIsNone(r["flag"])  # the box was not ticked

    def test_cancel_in_notice_does_nothing(self):
        r = core_run("""[
          [0, () => { withHistory(); withBranch(); story(MAP); core.start(); }],
          [3000, () => $('.smv-mapbtn').click()],
          [200, () => $('.smv-scene').click()],
          [100, () => btn($('.smv-scenecard'), 'Go back here').click()],
          [100, () => btn($('.smv-notice'), 'Cancel').click()],
          [100, () => { result.branched = branched.slice(); result.notice = $('.smv-notice').offsetWidth; result.card = $('.smv-scenecard').offsetWidth > 0; result.map = $('.smv-mapview').offsetWidth > 0; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual((r["branched"], r["notice"], r["card"], r["map"]), ([], 0, True, True))

    def test_notice_silenced(self):
        r = core_run("""[
          [0, () => { withHistory(); withBranch(); story(MAP); core.start(); }],
          [3000, () => $('.smv-mapbtn').click()],
          [200, () => $('.smv-scene').click()],
          [100, () => btn($('.smv-scenecard'), 'Go back here').click()],
          [100, () => { const n = $('.smv-notice'); n.querySelector('input[type=checkbox]').checked = true; btn(n, 'Branch').click(); }],
          [100, () => { result.first = branched.slice(); result.flag = localStorage.getItem('smv-branch-notice-off'); $('.smv-mapbtn').click(); }],
          [200, () => $$('.smv-scene')[1].click()],
          [100, () => btn($('.smv-scenecard'), 'Go back here').click()],
          [100, () => { result.second = branched.slice(); result.notice = $('.smv-notice').offsetWidth; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["first"], ["mark one"])
        self.assertEqual(r["flag"], "1")
        self.assertEqual(r["second"], ["mark one", "mark two"])  # no notice the second time
        self.assertEqual(r["notice"], 0)

    def test_branch_failure_noted(self):
        r = core_run("""[
          [0, () => { localStorage.setItem('smv-branch-notice-off', '1'); withHistory(); withBranch(true, {ok: false, reason: 'nope'}); story(MAP); core.start(); }],
          [3000, () => $('.smv-mapbtn').click()],
          [200, () => $('.smv-scene').click()],
          [100, () => btn($('.smv-scenecard'), 'Go back here').click()],
          [100, () => { const n = $('.smv-note'); const b = n.getBoundingClientRect(), top = document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2);
                        result.note = [n.hidden, n.textContent]; result.noteOnTop = n.contains(top); result.map = $('.smv-mapview').offsetWidth > 0; result.branched = branched.slice(); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["note"], [False, "Not done: nope"])
        self.assertTrue(r["noteOnTop"])  # the note is not hidden behind the map
        self.assertTrue(r["map"])
        self.assertEqual(r["branched"], ["mark one"])

    def test_branch_throw_noted(self):
        r = core_run("""[
          [0, () => { localStorage.setItem('smv-branch-notice-off', '1'); withHistory(); withBranch(); adapter.branch = async () => { throw new Error('site broke'); }; story(MAP); core.start(); }],
          [3000, () => $('.smv-mapbtn').click()],
          [200, () => $('.smv-scene').click()],
          [100, () => btn($('.smv-scenecard'), 'Go back here').click()],
          [100, () => { const n = $('.smv-note'); result.note = [n.hidden, n.textContent]; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["note"], [False, "Not done: site broke"])

    def test_map_failure_noted(self):
        r = core_run("""[
          [0, () => { withHistory(); story('{"error": {"message": "bad key"}}', 401); core.start(); }],
          [3000, () => $('.smv-mapbtn').click()],
          [200, () => { const n = $('.smv-note'); result.note = [n.hidden, n.textContent]; result.map = $('.smv-mapview').offsetWidth; story('not json at all'); $('.smv-mapbtn').click(); }],
          [200, () => { const n = $('.smv-note'); result.note2 = [n.hidden, n.textContent]; result.map2 = $('.smv-mapview').offsetWidth; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["note"], [False, "Not done: bad key"])
        self.assertEqual(r["map"], 0)
        self.assertFalse(r["note2"][0])
        self.assertTrue(r["note2"][1].startswith("Not done: "))
        self.assertEqual(r["map2"], 0)

    def test_escape_and_keys_while_map_open(self):
        r = core_run("""[
          [0, () => { msg = TWO; withHistory(); withBranch(); story(MAP); core.start(); }],
          [3000, () => $('.smv-mapbtn').click()],
          [200, () => { const key = (k, code) => document.body.dispatchEvent(new KeyboardEvent('keydown', {key: k, code, bubbles: true}));
                        key(' ', 'Space'); key('Enter', 'Enter'); $('.smv-plan').click();
                        result.text = text(); result.focus = document.activeElement === $('.smv-in'); result.open = $('.smv-mapview').offsetWidth > 0;
                        $('.smv-scene').click(); btn($('.smv-scenecard'), 'Go back here').click();
                        const esc = () => { key('Escape', 'Escape'); return [$('.smv-notice').offsetWidth > 0, $('.smv-scenecard').offsetWidth > 0, $('.smv-mapview').offsetWidth > 0]; };
                        result.layers = [[$('.smv-notice').offsetWidth > 0, $('.smv-scenecard').offsetWidth > 0, $('.smv-mapview').offsetWidth > 0], esc(), esc(), esc()]; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["text"], "First line.")  # Space and clicks inside the map do not advance the line
        self.assertFalse(r["focus"])
        self.assertTrue(r["open"])
        self.assertEqual(r["layers"], [[True, True, True], [False, True, True], [False, False, True], [False, False, False]])  # notice, then card, then map

    def test_click_on_map_background_closes_it(self):
        r = core_run("""[
          [0, () => { withHistory(); story(MAP); core.start(); }],
          [3000, () => $('.smv-mapbtn').click()],
          [200, () => { $('.smv-scene').click(); $('.smv-scenecard').click(); result.card = $('.smv-scenecard').offsetWidth > 0; result.map = $('.smv-mapview').offsetWidth > 0;
                        btn($('.smv-scenecard'), 'Close').click(); result.cardClosed = $('.smv-scenecard').offsetWidth; $('.smv-mapview').click(); result.closed = $('.smv-mapview').offsetWidth; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual((r["card"], r["map"], r["cardClosed"], r["closed"]), (True, True, 0, 0))


    def test_map_closes_from_blank_space_or_the_title_cross(self):
        r = core_run("""[
          [0, () => { msg = TWO; withHistory(); story(MAP); core.start(); }],
          [3000, () => $('.smv-mapbtn').click()],
          [200, () => { const open = () => $('.smv-mapview').offsetWidth > 0; result.cross = [!!$('.smv-maptitle .smv-mapclose'), $('.smv-mapclose').textContent, $('.smv-mapclose').offsetWidth > 0];
                        $('.smv-scene').click(); $('.smv-scenecard').click(); btn($('.smv-scenecard'), 'Close').click(); $('.smv-plan').click(); result.stays = open();  // cards, plan steps: it stays
                        $('.smv-groups').click(); result.blank = open(); $('.smv-mapbtn').click(); }],
          [200, () => { const open = () => $('.smv-mapview').offsetWidth > 0; result.reopened = open(); $('.smv-maptitle').click(); result.title = open(); $('.smv-mapbtn').click(); }],
          [200, () => { const open = () => $('.smv-mapview').offsetWidth > 0; result.reopened2 = open(); $('.smv-mapclose').click(); result.cross2 = open(); result.text = text(); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["cross"], [True, "\u2715", True])  # a visible cross in the title row (the menu's own buttons sit under the map)
        self.assertTrue(r["stays"])
        self.assertFalse(r["blank"])      # blank space between the cards closes it
        self.assertTrue(r["reopened"])
        self.assertFalse(r["title"])      # so does the title row
        self.assertTrue(r["reopened2"])
        self.assertFalse(r["cross2"])
        self.assertEqual(r["text"], "First line.")  # and none of these clicks advanced the line

    def test_next_idea_waits_for_the_reply(self):
        r = core_run("""[
          [0, () => { withHistory(); story(MAP); core.start(); }],
          [3000, () => { const i = $('.smv-in'); i.value = 'Hello'; i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); $('.smv-mapbtn').click(); }],
          [200, () => { result.sent1 = sent.slice(); result.disabled = $$('.smv-nextidea').map((b) => b.disabled); result.dim = getComputedStyle($$('.smv-nextidea')[0]).opacity; $$('.smv-nextidea')[0].click(); }],
          [100, () => { result.sent2 = sent.slice(); result.open = $('.smv-mapview').offsetWidth > 0; msg = {speaker: 'Maya', text: 'The reply.', avatarUrl: ''}; cb(); }],
          [3000, () => { result.after = $$('.smv-nextidea').map((b) => b.disabled); result.lit = getComputedStyle($$('.smv-nextidea')[0]).opacity; $$('.smv-nextidea')[1].click(); }],
          [100, () => { result.sent3 = sent.slice(); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["sent1"], ["Hello"])
        self.assertEqual(r["disabled"], [True, True])  # a reply is pending: no second message
        self.assertEqual((r["dim"], r["lit"]), ("0.4", "1"))  # waiting ideas look dimmed
        self.assertEqual(r["sent2"], ["Hello"])
        self.assertTrue(r["open"])
        self.assertEqual(r["after"], [False, False])   # the reply came: the ideas work again, the map is still open
        self.assertEqual(r["sent3"], ["Hello", "I ask about the letter"])


    def test_map_answer_after_the_screen_closed_is_not_shown(self):
        r = core_run("""[
          [0, () => { withHistory(); story(MAP); const fast = adapter.request;  // the answer takes 500 ms
                      adapter.request = async (q) => { if (q.url.endsWith('/v1/scene/story')) await new Promise((d) => setTimeout(d, 500)); return fast(q); };
                      core.start(); }],
          [3000, () => { reqs.length = 0; $('.smv-mapbtn').click(); }],
          [100, () => $('.smv-close').click()],
          [800, () => { result.hidden = $('.smv-mapview').hidden; result.asked = stories().length; $('.smv-toggle').click(); }],
          [100, () => { result.reopened = [$('.smv-panel').offsetWidth > 0, $('.smv-mapview').offsetWidth]; $('.smv-mapbtn').click(); }],
          [800, () => { result.again = $('.smv-mapview').offsetWidth > 0; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["asked"], 1)
        self.assertTrue(r["hidden"])               # the answer came after the screen was closed: no map
        self.assertEqual(r["reopened"], [True, 0])  # and none when the screen comes back
        self.assertTrue(r["again"])                # a new click still works (the request flag was reset)

    def test_map_closes_in_chat_mode(self):
        r = core_run("""[
          [0, () => { withHistory(); story(MAP); core.start(); }],
          [3000, () => $('.smv-mapbtn').click()],
          [200, () => { result.open = $('.smv-mapview').offsetWidth > 0; core.setMode('chat'); }],
          [100, () => { result.chat = $('.smv-mapview').hidden; core.setMode('vn'); }],
          [100, () => { result.vn = [$('.smv-mapview').hidden, $('.smv-mapview').offsetWidth]; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["open"])
        self.assertTrue(r["chat"])
        self.assertEqual(r["vn"], [True, 0])  # back in VN mode the map does not come back by itself

    def test_storage_failure_does_not_stop_the_branch(self):
        r = core_run("""[
          [0, () => { withHistory(); withBranch(); story(MAP); core.start(); }],
          [3000, () => $('.smv-mapbtn').click()],
          [200, () => { Storage.prototype.getItem = () => { throw new Error('blocked'); }; Storage.prototype.setItem = () => { throw new Error('quota'); }; $('.smv-scene').click(); }],
          [100, () => btn($('.smv-scenecard'), 'Go back here').click()],
          [100, () => { const n = $('.smv-notice'); result.notice = n.offsetWidth > 0; n.querySelector('input[type=checkbox]').checked = true; btn(n, 'Branch').click(); }],
          [100, () => { result.branched = branched.slice(); result.closed = $('.smv-mapview').offsetWidth; }],
        ]""")
        self.assertEqual(r["errors"], [])             # no uncaught error from a blocked localStorage
        self.assertTrue(r["notice"])                  # a failed read counts as "not silenced"
        self.assertEqual(r["branched"], ["mark one"])  # a failed save does not stop the Branch click
        self.assertEqual(r["closed"], 0)


class NewLook(unittest.TestCase):
    """The proxy says a turn's new look is still being painted (/v1/scene/last new_look): the old sprite fades out."""
    FIRST = "shots({url: SPRITE, layer: 'sprite', room: ROOM}); core.start();"
    NEXT = "msg = {speaker: 'Maya', text: 'A second reply arrives.', avatarUrl: ''}; cb();"

    def test_the_sprite_fades_out_with_one_plain_line_until_the_proxy_stops_saying_so(self):
        r = core_run("""[
          [0, () => { __FIRST__ }],
          [6000, () => { shots({state: 'none', at: 0, new_look: true, url: SPRITE, layer: 'sprite', room: ROOM}); __NEXT__ }],
          [2500, () => { const n = $('.smv-note'); result.during = [n.hidden, n.textContent, $('.smv-sprite').style.opacity]; }],
          [100, () => { shots({state: 'none', at: 0, new_look: false, url: SPRITE, layer: 'sprite', room: ROOM}); }],
          [3500, () => { const n = $('.smv-note'); result.after = [n.hidden, $('.smv-sprite').style.opacity, $('.smv-sprite').hidden]; }],
        ]""".replace("__FIRST__", self.FIRST).replace("__NEXT__", self.NEXT))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["during"], [False, "Painting the new look\u2026", "0"])
        self.assertEqual(r["after"], [True, "", False])  # dropped: the line is gone and the old sprite is back

    def test_after_a_failure_the_old_sprite_comes_back_and_the_reason_shows(self):
        r = core_run("""[
          [0, () => { __FIRST__ }],
          [6000, () => { shots({state: 'none', at: 0, new_look: true, url: SPRITE, layer: 'sprite', room: ROOM}); __NEXT__ }],
          [2500, () => { result.during = $('.smv-sprite').style.opacity; }],
          [100, () => { shots({state: 'failed', reason: 'Input too long', new_look: false, url: SPRITE, layer: 'sprite', room: ROOM}); }],
          [3500, () => { const n = $('.smv-note'); result.after = [n.hidden, n.textContent, $('.smv-sprite').style.opacity, $('.smv-sprite').hidden]; }],
        ]""".replace("__FIRST__", self.FIRST).replace("__NEXT__", self.NEXT))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["during"], "0")
        self.assertEqual(r["after"], [False, "No picture: Input too long", "", False])

    def test_the_new_picture_replaces_the_line_and_shows_at_full_strength(self):
        r = core_run("""[
          [0, () => { __FIRST__ }],
          [6000, () => { shots({state: 'none', at: 0, new_look: true, url: SPRITE, layer: 'sprite', room: ROOM}); __NEXT__ }],
          [2500, () => { shots({url: SPRITE2, layer: 'full', new_look: false}); }],
          [3500, () => { const n = $('.smv-note'); result.after = [n.hidden, $('.smv-sprite').style.opacity, $('.smv-panel > img').getAttribute('src') === SPRITE2]; }],
        ]""".replace("__FIRST__", self.FIRST).replace("__NEXT__", self.NEXT))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["after"], [True, "", True])

    def test_a_picture_that_comes_with_a_reason_shows_both_until_the_next_one(self):
        r = core_run("""[
          [0, () => { shots({url: SPRITE, layer: 'sprite', room: ROOM, reason: 'Restart ComfyUI.'}); core.start(); }],
          [6000, () => { const n = $('.smv-note'); result.shown = [n.hidden, n.textContent, $('.smv-sprite').hidden]; }],
          [100, () => { shots({url: SPRITE2, layer: 'full'}); __NEXT__ }],
          [6000, () => { result.after = [$('.smv-note').hidden, $('.smv-panel > img').getAttribute('src') === SPRITE2]; }],
        ]""".replace("__NEXT__", self.NEXT))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["shown"], [False, "Restart ComfyUI.", False])
        self.assertEqual(r["after"], [True, True])

    def test_the_posed_pictures_switch_saves_and_is_posted_with_the_other_view_options(self):
        r = core_run("""[
          [0, () => { localStorage.setItem('smv-tour-done', '1'); localStorage.setItem('smv-hint', '0');
                      msg = {id: 'm1', speaker: 'Maya', text: 'Hi.', avatarUrl: ''};
                      withHistory(); story({on: false}); core.start(); }],
          [400, () => { reqs.length = 0; $('.smv-help').click();
                        const t = $$('.smv-opt').find((x) => x.textContent === 'Posed pictures');
                        result.exists = !!t; result.on = t.classList.contains('smv-active');
                        t.click(); result.saved = localStorage.getItem('smv-posed-pictures'); result.pressed = t.getAttribute('aria-pressed'); }],
          [100, () => { result.views = views().map((v) => JSON.parse(v[1])); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["exists"])
        self.assertTrue(r["on"])  # on by default
        self.assertEqual((r["saved"], r["pressed"]), ("0", "false"))
        self.assertTrue(any(v.get("posed_pictures") is False and v.get("hint") is False for v in r["views"]), r["views"])


class Build(unittest.TestCase):
    def test_build_copies_core(self):
        build = lambda: subprocess.run([sys.executable, str(CORE_DIR / "build.py")], check=True, capture_output=True)
        build()
        core = CORE.read_text(encoding="utf-8") + ROAM.read_text(encoding="utf-8") + GAME.read_text(encoding="utf-8")
        script, addon = SCRIPT.read_bytes().decode("utf-8").replace("\r\n", "\n"), ADDON.read_text(encoding="utf-8")
        self.assertEqual("\n" + core, script.split("// <scene_core>", 1)[1].split("// </scene_core>", 1)[0])
        self.assertEqual(addon, core + "export { createSceneCore };\n")
        before = (SCRIPT.read_bytes(), ADDON.read_bytes())
        build()
        self.assertEqual(before, (SCRIPT.read_bytes(), ADDON.read_bytes()))

    def test_help_block_is_copied_to_the_hub(self):
        import re
        build = lambda: subprocess.run([sys.executable, str(CORE_DIR / "build.py")], check=True, capture_output=True)
        build()
        core = CORE.read_text(encoding="utf-8")
        panels_path = Path(__file__).resolve().parents[2] / "janitor_extension" / "panels.js"
        panels = panels_path.read_text(encoding="utf-8")

        def help_obj(text):
            blocks = re.findall(r"// <help>(.*?)// </help>", text, re.S)
            self.assertEqual(len(blocks), 1)
            return json.loads(blocks[0][blocks[0].index("{"):blocks[0].rindex("}") + 1])

        self.assertEqual(help_obj(panels), help_obj(core))
        before = panels_path.read_bytes()
        build()
        self.assertEqual(before, panels_path.read_bytes())


if __name__ == "__main__":
    unittest.main()

"""Stage skin of the shared scene core (adapter.layout === 'stage'), in headless Chrome.

    python -m unittest discover -s extension/janitor_proxy/tests -p test_scene_stage.py
"""
import html as htmllib
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_scene_core as T

SWITCH = "const core = createSceneCore(adapter);"
STAGE_FAKE = T.FAKE.replace(SWITCH, "adapter.layout = 'stage'; " + SWITCH)
assert STAGE_FAKE != T.FAKE

STORY = ("story({...MAP, chapter: 'c2', time: 'night', fresh: true, place: 'Her room', next: ['[bold] Kiss her', 'Leave'],"
         " people: [{name: 'Maya', outfit: ''}, {name: 'Mai', outfit: ''}]});")
EXPECTED_COLOR = """window.colorOf = (hex) => { const i = document.createElement('i'); i.style.color = hex; document.body.append(i); return getComputedStyle(i).color; };"""


def in_phone(html, budget):
    """Run the page inside a 375x667 frame (the headless window is fixed at 1400x900)."""
    inner = html.replace("id=out", "id=inner").replace("getElementById('out')", "getElementById('inner')")
    outer = ("<!doctype html><meta charset=utf-8><style>body{margin:0}iframe{border:0;width:375px;height:667px}</style>"
             "<pre id=out>pending</pre>"
             f"<iframe id=f srcdoc=\"{htmllib.escape(inner, quote=True)}\"></iframe>"
             "<script>setInterval(() => { try { const t = f.contentDocument.getElementById('inner').textContent;"
             " if (t !== 'pending') document.getElementById('out').textContent = t; } catch (e) {} }, 100);</script>")
    return real_run_page(outer, budget)


real_run_page = T.run_page


def run(steps, stage=True, phone=False):
    fake = STAGE_FAKE if stage else T.FAKE
    with mock.patch.object(T, "FAKE", fake), mock.patch.object(T, "run_page", in_phone if phone else real_run_page):
        return T.core_run(steps)


class ClassicLayout(unittest.TestCase):
    def test_overlay_keeps_menu_and_bar_but_shows_outlined_subtitles(self):
        r = run("""[
          [0, () => { __COLOR__ core.start(); }],
          [3000, () => { const box = getComputedStyle($('.smv-box'));
            result.menu = $('.smv-menu').offsetWidth > 0; result.bar = $('.smv-bar').offsetWidth > 0;
            result.rail = !!$('.smv-rail'); result.side = !!$('.smv-side'); result.stage = $('.smv-panel').classList.contains('smv-stage');
            result.bg = [box.backgroundImage, box.backgroundColor]; result.shadow = getComputedStyle($('.smv-text')).textShadow;
            result.name = [getComputedStyle($('.smv-name')).color, colorOf(SceneStage.nameColor('Maya'))];
            result.buttons = $$('.smv-menu button').map((b) => b.textContent).includes('LOG'); }],
        ]""".replace("__COLOR__", EXPECTED_COLOR), stage=False)
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["menu"])
        self.assertTrue(r["bar"])
        self.assertFalse(r["rail"] or r["side"] or r["stage"])
        self.assertEqual(r["bg"], ["none", "rgba(0, 0, 0, 0)"])
        self.assertNotEqual(r["shadow"], "none")
        self.assertEqual(r["name"][0], r["name"][1])
        self.assertTrue(r["buttons"])


class StageLayout(unittest.TestCase):
    def test_rail_side_status_pill_and_hidden_classic_controls(self):
        r = run("""[
          [0, () => { __COLOR__ withHistory(); __STORY__ core.start(); }],
          [4000, () => {
            result.stage = $('.smv-panel').classList.contains('smv-stage');
            result.acts = $$('.smv-rail [data-act]').map((b) => b.dataset.act); result.titles = $$('.smv-rail [data-act]').every((b) => !!b.title);
            result.bar = $('.smv-bar').offsetWidth; result.menu = $('.smv-menu').offsetWidth; result.strip = $('.smv-strip').offsetWidth;
            result.rail = $('.smv-rail').offsetWidth > 0; result.side = $('.smv-side').offsetWidth > 0;
            result.inside = [!!$('.smv-side .smv-in'), !!$('.smv-side .smv-send'), !!$('.smv-side .smv-saydo'), !!$('.smv-side .smv-choices')];
            result.choices = $$('.smv-side .smv-choice').map((b) => [b.querySelector('.smv-tone') ? b.querySelector('.smv-tone').textContent : null, b.textContent]);
            result.pill = [$('.smv-pill').textContent, $('.smv-pill').offsetWidth > 0];
            result.status = $('.smv-status').textContent; result.people = $$('.smv-status .smv-stperson').map((e) => e.textContent);
            result.name = [getComputedStyle($('.smv-name')).color, colorOf(SceneStage.nameColor('Maya'))];
            $('.smv-side .smv-choice').click(); }],
          [100, () => { result.sent = sent; }],
        ]""".replace("__COLOR__", EXPECTED_COLOR).replace("__STORY__", STORY))
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["stage"])
        self.assertEqual(r["acts"], ["log", "save", "album", "map", "settings", "game", "help", "hide", "auto", "close"])
        self.assertTrue(r["titles"])
        self.assertEqual([r["bar"], r["menu"], r["strip"]], [0, 0, 0])
        self.assertTrue(r["rail"] and r["side"])
        self.assertEqual(r["inside"], [True, True, True, True])
        self.assertEqual(len(r["choices"]), 2)
        self.assertEqual(r["choices"][0][0], "bold")
        self.assertIn("Kiss her", r["choices"][0][1])
        self.assertIsNone(r["choices"][1][0])
        self.assertEqual(r["pill"], ["The Letter · Night", True])
        self.assertIn("Her room", r["status"])
        self.assertEqual(r["people"], ["Maya", "Mai"])
        self.assertEqual(r["name"][0], r["name"][1])
        self.assertEqual(r["sent"], ["Kiss her"])

    def test_rail_buttons_work_the_same_controls(self):
        r = run("""[
          [0, () => { withHistory(); core.start(); }],
          [3000, () => { $('.smv-rail [data-act=log]').click(); }],
          [100, () => { result.log = $('.smv-logview').offsetWidth > 0; $('.smv-rail [data-act=log]').click(); $('.smv-rail [data-act=auto]').click(); }],
          [100, () => { result.auto = [$('.smv-rail [data-act=auto]').classList.contains('smv-active'), $('.smv-autoside').classList.contains('smv-active')];
                        $('.smv-rail [data-act=hide]').click(); }],
          [100, () => { result.hidden = $('.smv-panel').classList.contains('smv-boxoff'); $('.smv-rail [data-act=close]').click(); }],
          [100, () => { result.closed = !$('.smv-panel').classList.contains('smv-on'); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["log"])
        self.assertEqual(r["auto"], [True, True])
        self.assertTrue(r["hidden"])
        self.assertTrue(r["closed"])

    def test_do_mode_wraps_the_line_in_stars_and_say_sends_it_as_typed(self):
        r = run("""[
          [0, () => { core.start(); }],
          [3000, () => { const sw = (t) => $$('.smv-saydo button').find((b) => b.textContent === t);
            result.modes = $$('.smv-saydo button').map((b) => b.textContent); sw('Do').click(); $('.smv-in').value = 'wave'; $('.smv-send').click(); }],
          [300, () => { result.afterDo = [...sent]; $$('.smv-saydo button').find((b) => b.textContent === 'Say').click(); $('.smv-in').disabled = $('.smv-send').disabled = false; $('.smv-in').value = 'hello'; $('.smv-send').click(); }],
          [300, () => { result.all = [...sent]; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["modes"], ["Say", "Do"])
        self.assertEqual(r["afterDo"], ["*wave*"])
        self.assertEqual(r["all"], ["*wave*", "hello"])

    def test_reading_settings_change_the_subtitles(self):
        r = run("""[
          [0, () => { msg = TWO; core.start(); }],
          [3000, () => { const s = getComputedStyle($('.smv-text')); result.fs1 = parseFloat(s.fontSize); result.shadow1 = s.textShadow;
            localStorage.setItem('smv-font-scale', '1.5'); localStorage.setItem('smv-outline', '0'); $('.smv-panel').click(); }],
          [1500, () => { const s = getComputedStyle($('.smv-text')); result.fs2 = parseFloat(s.fontSize); result.shadow2 = s.textShadow; localStorage.clear(); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertGreater(r["fs2"], r["fs1"] * 1.4)
        self.assertNotEqual(r["shadow1"], r["shadow2"])

    def test_long_line_on_a_phone_stays_inside_and_the_side_panel_drops_below(self):
        r = run("""[
          [0, () => { withHistory(); __STORY__ msg = {speaker: 'Maya', text: 'The rain kept falling over the old inn. '.repeat(16).trim()}; core.start(); core.setScene(ROOM); }],  // a picture that does not fit the phone's shape: the blurred copy behind it is wider than the screen
          [3000, () => { $('.smv-panel').click(); }],
          [200, () => { $('.smv-in').focus(); $('.smv-panel').scrollLeft = 60; $('.smv-panel').scrollTop = 40; }],
          [200, () => { const R = (s) => { const r = $(s).getBoundingClientRect(); return [r.top, r.bottom, r.left, r.right]; };
            result.scrolled = [$('.smv-panel').scrollLeft, $('.smv-panel').scrollTop];
            result.len = $('.smv-text').textContent.length; result.win = [innerWidth, innerHeight];
            result.box = R('.smv-box'); result.text = R('.smv-text'); result.side = R('.smv-side'); result.rail = R('.smv-rail');
            result.choices = $$('.smv-choice').length; }],
        ]""".replace("__STORY__", STORY), phone=True)
        self.assertEqual(r["errors"], [])
        self.assertGreaterEqual(r["len"], 600)
        width, height = r["win"]
        self.assertEqual((width, height), (375, 667))
        top, bottom, left, right = r["box"]
        self.assertLessEqual(bottom, height)
        self.assertLessEqual(r["text"][1], height)
        self.assertGreaterEqual(left, 0)
        self.assertLessEqual(right, width)
        self.assertEqual(r["scrolled"], [0, 0])  # focusing the input must not slide the screen sideways
        for name in ("text", "side", "rail"):
            self.assertGreaterEqual(r[name][2], 0)
            self.assertLessEqual(r[name][3], width)
        self.assertGreaterEqual(top, r["rail"][1] - 1)
        self.assertGreaterEqual(r["side"][0], bottom - 1)
        self.assertLessEqual(r["side"][1], height)
        self.assertEqual(r["choices"], 2)


CAST = ("story({...MAP, fresh: true, next: [], place: '__PLACE__', time: '__TIME__', people: [{name: 'Rin', outfit: '', sprite: SPRITE},"
        " {name: 'Kai', outfit: '', sprite: SPRITE2}, {name: 'Mia', outfit: '', sprite: null}]});")
WATCH = ("window.sawFx = new Set(); new MutationObserver(() => { for (const c of ['smv-shake', 'smv-bounce']) { const p = $('.smv-panel');"
         " if (p && p.classList.contains(c)) sawFx.add(c); } }).observe(document.body, {subtree: true, attributes: true, attributeFilter: ['class']});")


class Pictures(unittest.TestCase):
    """Spots, speaker focus, the never-blank wait, camera moves and weather: the display parts, in both layouts."""

    def cast_run(self, stage):
        return run("""[
          [0, () => { withHistory(); __CAST__ msg = {speaker: 'Rin', text: 'Hello there.'}; core.start(); }],
          [4000, () => { const who = () => $$('.smv-sprite[data-who]');
            window.want = SceneStage.spots(['Rin', 'Kai'], 'Rin', {});
            result.first = who().map((e) => [e.dataset.who, e.classList.contains('smv-speaking'), e.classList.contains('smv-dim'), e.classList.contains('smv-at-' + want[e.dataset.who]), e.getBoundingClientRect().left + e.getBoundingClientRect().width / 2]);
            result.single = $('.smv-sprite:not([data-who])').hidden; result.src = who().map((e) => e.src === SPRITE || e.src === SPRITE2);
            msg = {speaker: 'Kai', text: 'Hi Rin, long time.'}; cb(); }],
          [3500, () => { result.second = $$('.smv-sprite[data-who]').map((e) => [e.dataset.who, e.classList.contains('smv-speaking'), e.classList.contains('smv-dim'), e.classList.contains('smv-at-' + want[e.dataset.who])]); }],
        ]""".replace("__CAST__", CAST.replace("__PLACE__", "The inn").replace("__TIME__", "evening")), stage=stage)

    def check_cast(self, r):
        self.assertEqual(r["errors"], [])
        self.assertEqual([x[0] for x in r["first"]], ["Rin", "Kai"])
        self.assertEqual([x[1:4] for x in r["first"]], [[True, False, True], [False, True, True]])
        self.assertLess(r["first"][0][4], r["first"][1][4])
        self.assertTrue(r["single"])
        self.assertEqual(r["src"], [True, True])
        self.assertEqual(r["second"], [["Rin", False, True, True], ["Kai", True, False, True]])

    def test_sprites_stand_in_their_spots_and_the_speaker_is_lit_stage(self):
        self.check_cast(self.cast_run(True))

    def test_sprites_stand_in_their_spots_and_the_speaker_is_lit_classic(self):
        self.check_cast(self.cast_run(False))

    def test_a_person_who_leaves_slides_out_and_the_rest_keep_their_spots(self):
        r = run("""[
          [0, () => { withHistory(); __CAST__ msg = {speaker: 'Rin', text: 'Hello there.'}; core.start(); }],
          [4000, () => { result.before = $$('.smv-sprite[data-who]').map((e) => e.dataset.who);
            story({...MAP, fresh: true, next: [], people: [{name: 'Rin', outfit: '', sprite: SPRITE}]}); msg = {speaker: 'Rin', text: 'Now alone.'}; cb(); }],
          [3500, () => { result.after = $$('.smv-sprite[data-who]').map((e) => [e.dataset.who, e.classList.contains('smv-at-left')]); }],
        ]""".replace("__CAST__", CAST.replace("__PLACE__", "").replace("__TIME__", "")))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["before"], ["Rin", "Kai"])
        self.assertEqual(r["after"], [["Rin", False]])  # alone, she stands in the centre even though she stood left

    def test_a_sprite_from_the_last_picture_asks_the_story_again_at_once(self):
        r = run("""[
          [0, () => { withHistory(); shots({state: 'none'}, {}); story({...MAP, fresh: true, next: [], people: [{name: 'Kai', outfit: '', sprite: SPRITE2}]}); core.start(); }],
          [5000, () => { result.before = stories().length; shots({url: SPRITE, layer: 'sprite', room: ROOM}, {});
            story({...MAP, fresh: true, next: [], people: [{name: 'Kai', outfit: '', sprite: SPRITE2}, {name: 'Mia', outfit: '', sprite: SPRITE}]}); }],
          [8000, () => { result.after = stories().length; result.cast = $$('.smv-sprite[data-who]').map((e) => e.dataset.who); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["after"], r["before"] + 1)
        self.assertEqual(r["cast"], ["Kai", "Mia"])

    def test_no_people_sprites_keeps_the_single_sprite_from_the_last_picture(self):
        r = run("""[
          [0, () => { withHistory(); shots({url: SPRITE, layer: 'sprite', room: ROOM}, {});
            story({...MAP, fresh: true, next: [], people: [{name: 'Mia', outfit: '', sprite: null}]}); core.start(); }],
          [4000, () => { result.cast = $$('.smv-sprite[data-who]').length; const s = $('.smv-sprite:not([data-who])'); result.single = [s.hidden, s.src === SPRITE]; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["cast"], 0)
        self.assertEqual(r["single"], [False, True])

    def wait_run(self, stage):
        return run("""[
          [0, () => { shots({state: 'none', step: 'sampling'}, {}); core.start(); }],
          [2500, () => { const bl = $('.smv-blur'); const ring = $('.smv-ring');
            result.waiting = [$('.smv-panel').classList.contains('smv-waiting'), ring.offsetWidth > 0, getComputedStyle(bl).display, $('.smv-panel').offsetWidth > 0];
            result.ringIn = stage ? !!ring.closest('.smv-rail') : ring.parentElement === $('.smv-panel'); result.note = $('.smv-note').textContent;
            const q = ring.getBoundingClientRect(); result.corner = q.right > innerWidth - 80 && q.top < 80;
            shots({url: ROOM}, {}); }],
          [3500, () => { result.done = [$('.smv-panel').classList.contains('smv-waiting'), $('.smv-ring').offsetWidth]; }],
        ]""".replace("stage ?", "true ?" if stage else "false ?"), stage=stage)

    def test_a_painting_picture_shows_the_blurred_wait_and_a_ring_in_the_stage(self):
        r = self.wait_run(True)
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["waiting"], [True, True, "block", True])
        self.assertTrue(r["ringIn"])
        self.assertIn("Drawing", r["note"])
        self.assertEqual(r["done"], [False, 0])

    def test_a_painting_picture_shows_the_blurred_wait_and_a_ring_top_right_in_classic(self):
        r = self.wait_run(False)
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["waiting"], [True, True, "block", True])
        self.assertTrue(r["ringIn"])
        self.assertTrue(r["corner"])
        self.assertEqual(r["done"], [False, 0])

    def weather_run(self, stage, calm=False):
        return run("""[
          [0, () => { __CALM__ withHistory(); __CAST__ msg = {speaker: 'Rin', text: 'Hello there.'}; core.start(); }],
          [4000, () => { const w = $('canvas.smv-weather'), t = $('.smv-tint'); result.steam = [w.dataset.fx, t.dataset.tint, Number(w.dataset.count), w.offsetWidth > 0];
            const css = $('.smv-root style').textContent; result.camera = [css.includes('.smv-panel>img:not(.smv-sprite){position:absolute;inset:0;width:100%;height:100%;object-fit:contain;animation:smvkb 24s ease-in-out infinite alternate}'), css.includes('@keyframes smvkb{from{transform:scale(1)}to{transform:scale(1.08)}}'), css.includes('.smv-calm')];
            msg = {speaker: 'Rin', text: 'Rain poured down on the road.'}; story({...MAP, fresh: true, next: [], place: 'The road', time: 'noon', people: []}); cb(); }],
          [3500, () => { const w = $('canvas.smv-weather'); result.rain = [w.dataset.fx, $('.smv-tint').dataset.tint, Number(w.dataset.count)]; }],
        ]""".replace("__CAST__", CAST.replace("__PLACE__", "the hot spring").replace("__TIME__", "night")).replace(
            "__CALM__", "window.matchMedia = (q) => ({matches: %s, media: q, addEventListener() {}, removeEventListener() {}});" % ("/reduced-motion/.test(q)" if calm else "false")), stage=stage)

    def check_weather(self, r):
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["steam"][:2], ["steam", "night"])
        self.assertTrue(0 < r["steam"][2] <= 120)
        self.assertTrue(r["steam"][3])
        self.assertEqual(r["camera"], [True, True, True])  # the headless Chrome here may itself ask for reduced motion, so the CSS text is checked
        self.assertEqual(r["rain"][:2], ["rain", ""])
        self.assertTrue(0 < r["rain"][2] <= 120)

    def test_weather_and_tint_come_from_the_place_time_and_line_stage(self):
        self.check_weather(self.weather_run(True))

    def test_weather_and_tint_come_from_the_place_time_and_line_classic(self):
        self.check_weather(self.weather_run(False))

    def test_reduced_motion_draws_no_particles(self):
        r = self.weather_run(True, calm=True)
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["steam"][:3], ["steam", "night", 0])
        self.assertEqual(r["rain"][2], 0)

    def test_an_impact_line_shakes_the_picture_for_half_a_second(self):
        r = run("""[
          [0, () => { __WATCH__ msg = {speaker: 'Rin', text: 'BANG! The door flew open.'}; core.start(); }],
          [3000, () => { result.saw = [...sawFx]; }],
          [800, () => { result.gone = ['smv-shake', 'smv-bounce'].some((c) => $('.smv-panel').classList.contains(c)); }],
        ]""".replace("__WATCH__", WATCH))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["saw"], ["smv-shake"])
        self.assertFalse(r["gone"])

    def test_no_weather_means_no_animation_frames_and_a_closed_screen_stops_them(self):
        r = run("""[
          [0, () => { window.matchMedia = (q) => ({matches: false, media: q, addEventListener() {}, removeEventListener() {}}); window.frames = 0; const raf = window.requestAnimationFrame.bind(window); window.requestAnimationFrame = (f) => { frames++; return raf(f); };
            msg = {speaker: 'Rin', text: 'A plain line.'}; core.start(); }],
          [3000, () => { result.none = [frames, $('canvas.smv-weather').dataset.fx, $('.smv-tint').dataset.tint]; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["none"], [0, "", ""])
        r = run("""[
          [0, () => { window.matchMedia = (q) => ({matches: false, media: q, addEventListener() {}, removeEventListener() {}}); window.frames = 0; const raf = window.requestAnimationFrame.bind(window); window.requestAnimationFrame = (f) => { frames++; return raf(f); };
            msg = {speaker: 'Rin', text: 'Rain fell.'}; core.start(); }],
          [3000, () => { result.running = frames; $('.smv-close').click(); }],
          [200, () => { window.at1 = frames; }],
          [1500, () => { result.closed = frames - at1; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertGreater(r["running"], 0)  # the particles do draw while the screen is open
        self.assertEqual(r["closed"], 0)

NO_MOTION_QUERY = "window.matchMedia = (q) => ({matches: __M__, media: q, addEventListener() {}, removeEventListener() {}});"
KEY = "window.key = (k, target = document, extra = {}) => target.dispatchEvent(new KeyboardEvent('keydown', {key: k, bubbles: true, ...extra}));"
SAVES = ("window.saved = []; window.loaded = []; window.branched = [];"
         " adapter.saveNow = async (n) => { saved.push(n); }; adapter.loadSave = async (id) => { loaded.push(id); }; adapter.branchSave = async (id) => { branched.push(id); };"
         " adapter.listSaves = async () => [{id: 'a', name: 'Night one', at: 1700000000, picture: {url: ROOM}, place: 'The inn', time: 'night'},"
         " {id: 'b', name: 'Second', at: 1700001000, picture: null, place: '', time: ''}];")


class Panels(unittest.TestCase):
    """Settings, hotkeys, toasts, character card, log rewind, saves and album; help button, motion setting, failed sends."""

    def test_settings_sliders_save_per_device_and_apply_at_once(self):
        r = run("""[
          [0, () => { core.start(); }],
          [3000, () => { $('[data-act=settings]').click(); const s = $('.smv-settings'); result.shown = !s.hidden;
            result.keys = $$('.smv-settings input[type=range]').map((i) => i.dataset.key);
            result.slot = [!!$('.smv-story-settings'), $('.smv-story-settings').hidden, $('.smv-story-settings').children.length];
            result.fs1 = parseFloat(getComputedStyle($('.smv-text')).fontSize);
            const sl = $('.smv-settings input[data-key=smv-font-scale]'); sl.value = '1.4'; sl.dispatchEvent(new Event('input', {bubbles: true})); }],
          [100, () => { result.fs2 = parseFloat(getComputedStyle($('.smv-text')).fontSize); result.stored = localStorage.getItem('smv-font-scale'); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["shown"])
        self.assertEqual(r["keys"], ["smv-text-speed", "smv-auto-speed", "smv-font-scale", "smv-outline", "smv-panel-opacity"])
        self.assertEqual(r["slot"], [True, True, 0])
        self.assertEqual(r["stored"], "1.4")
        self.assertGreater(r["fs2"], r["fs1"] * 1.3)

    def test_classic_has_the_settings_view_from_the_help_view_but_no_hotkeys(self):
        r = run("""[
          [0, () => { __KEY__ withHistory(); __SAVES__ core.start(); }],
          [3000, () => { key('l'); key('s'); key('h'); }],
          [100, () => { result.keys = [$('.smv-logview').hidden, saved.length, $('.smv-panel').classList.contains('smv-boxoff'), $$('.smv-toast').length];
            result.view = !!$('.smv-settings'); $('.smv-help').click(); btn($('.smv-helpview'), 'Reading settings').click(); }],
          [100, () => { result.opened = !$('.smv-settings').hidden; }],
        ]""".replace("__KEY__", KEY).replace("__SAVES__", SAVES), stage=False)
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["keys"], [True, 0, False, 0])
        self.assertTrue(r["view"])
        self.assertTrue(r["opened"])

    def test_motion_setting_can_force_motion_on_or_off(self):
        def go(matches, motion):
            return run("""[
              [0, () => { __M__ localStorage.setItem('smv-motion', '__MOTION__'); msg = {speaker: 'Rin', text: 'Rain fell on the road.'}; core.start(); }],
              [3000, () => { result.now = [Number($('canvas.smv-weather').dataset.count), $('.smv-panel').classList.contains('smv-calm')]; }],
            ]""".replace("__M__", NO_MOTION_QUERY.replace("__M__", matches)).replace("__MOTION__", motion))
        r = go("true", "on")
        self.assertEqual(r["errors"], [])
        self.assertGreater(r["now"][0], 0)
        self.assertFalse(r["now"][1])
        r = go("false", "off")
        self.assertEqual(r["now"], [0, True])
        r = go("true", "auto")
        self.assertEqual(r["now"], [0, True])
        r = go("false", "auto")
        self.assertGreater(r["now"][0], 0)

    def test_motion_buttons_in_the_settings_view_apply_at_once(self):
        r = run("""[
          [0, () => { __M__ msg = {speaker: 'Rin', text: 'Rain fell on the road.'}; core.start(); }],
          [3000, () => { $('[data-act=settings]').click(); const b = (t) => [...$$('.smv-settings button')].find((x) => x.textContent.startsWith(t));
            result.labels = ['Auto', 'On', 'Off'].map((t) => !!b(t)); result.start = Number($('canvas.smv-weather').dataset.count); b('Off').click(); }],
          [100, () => { result.off = [Number($('canvas.smv-weather').dataset.count), $('.smv-panel').classList.contains('smv-calm'), localStorage.getItem('smv-motion')];
            [...$$('.smv-settings button')].find((x) => x.textContent === 'On').click(); }],
          [100, () => { result.on = [Number($('canvas.smv-weather').dataset.count) > 0, $('.smv-panel').classList.contains('smv-calm'), localStorage.getItem('smv-motion')]; }],
        ]""".replace("__M__", NO_MOTION_QUERY.replace("__M__", "false")))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["labels"], [True, True, True])
        self.assertGreater(r["start"], 0)
        self.assertEqual(r["off"], [0, True, "off"])
        self.assertEqual(r["on"], [True, False, "on"])

    def test_stage_hotkeys(self):
        r = run("""[
          [0, () => { __KEY__ withHistory(); __SAVES__ msg = TWO; core.start(); }],
          [3000, () => { key('S'); }],
          [100, () => { result.save = [[...saved], $$('.smv-toast').map((t) => t.textContent)]; $('.smv-in').focus(); key('s', $('.smv-in')); }],
          [100, () => { result.typing = saved.length; key('h'); }],
          [100, () => { result.hid = $('.smv-panel').classList.contains('smv-boxoff'); key('h'); key('l'); }],
          [100, () => { result.log = !$('.smv-logview').hidden; key('Escape'); }],
          [100, () => { result.esc = $('.smv-logview').hidden; $('[data-act=settings]').click(); }],
          [100, () => { result.set = !$('.smv-settings').hidden; key('Escape'); }],
          [100, () => { result.setClosed = $('.smv-settings').hidden; $('.smv-in').blur(); document.body.focus(); }],
          [2500, () => { result.line1 = text(); key(' ', document, {code: 'Space'}); }],
          [2500, () => { result.line2 = text(); }],
        ]""".replace("__KEY__", KEY).replace("__SAVES__", SAVES))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["save"], [["Quick save"], ["Saved"]])
        self.assertEqual(r["typing"], 1)
        self.assertTrue(r["hid"])
        self.assertTrue(r["log"] and r["esc"])
        self.assertTrue(r["set"] and r["setClosed"])
        self.assertEqual((r["line1"], r["line2"]), ("First line.", "Second line here."))

    def test_enter_reads_on_in_the_stage_and_ctrl_held_skips_lines(self):
        r = run("""[
          [0, () => { __KEY__ msg = {speaker: 'Maya', lines: [1, 2, 3, 4, 5].map((n) => ({kind: 'speech', text: 'Line ' + n}))}; core.start(); }],
          [3000, () => { key('Enter', document, {code: 'Enter'}); }],
          [1500, () => { result.enter = text(); key('Control', document, {ctrlKey: true}); }],
          [1500, () => { result.skipped = text(); document.dispatchEvent(new KeyboardEvent('keyup', {key: 'Control', bubbles: true})); }],
        ]""".replace("__KEY__", KEY))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["enter"], "Line 2")
        self.assertEqual(r["skipped"], "Line 5")

    def test_swipe_up_opens_the_log(self):
        r = run("""[
          [0, () => { withHistory(); core.start(); }],
          [3000, () => { const t = (type, x, y) => { const e = new Event(type, {bubbles: true}); e.changedTouches = [{clientX: x, clientY: y}]; $('.smv-panel').dispatchEvent(e); };
            t('touchstart', 200, 600); t('touchend', 205, 400); }],
          [100, () => { result.log = !$('.smv-logview').hidden; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["log"])

    def test_tapping_a_sprite_opens_the_character_card(self):
        r = run("""[
          [0, () => { withHistory(); story({...MAP, fresh: true, next: [], people: [{name: 'Rin', outfit: 'red kimono', sprite: SPRITE, expression: 'smiling'}, {name: 'Kai', outfit: '', sprite: SPRITE2}]});
            msg = {speaker: 'Rin', text: 'Hello.'}; core.start(); }],
          [4000, () => { result.before = $('.smv-charcard').hidden; $('.smv-sprite[data-who=Rin]').click(); }],
          [100, () => { const c = $('.smv-charcard'); result.card = [c.hidden, c.textContent, getComputedStyle(c.querySelector('.smv-cardname')).color, colorOf(SceneStage.nameColor('Rin')), text()];
            key('Escape'); }],
          [100, () => { result.closed = $('.smv-charcard').hidden; }],
        ]""".replace("{name: 'Rin'", "{name: 'Rin'").replace("withHistory();", EXPECTED_COLOR + KEY + " withHistory();"))
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["before"])
        self.assertFalse(r["card"][0])
        self.assertIn("Rin", r["card"][1])
        self.assertIn("red kimono", r["card"][1])
        self.assertIn("smiling", r["card"][1])
        self.assertEqual(r["card"][2], r["card"][3])
        self.assertEqual(r["card"][4], "Hello.")  # the tap did not read on
        self.assertTrue(r["closed"])

    def test_the_person_under_the_name_tag_and_subtitles_and_weather_is_really_clickable(self):
        r = run("""[
          [0, () => { withHistory(); story({...MAP, fresh: true, next: [], place: 'the hot spring', time: 'night', people: [{name: 'Rin', outfit: 'red kimono', sprite: SPRITE}]});
            msg = {speaker: 'Rin', text: 'The rain kept falling over the old inn and she did not say a word. '.repeat(3).trim()}; core.start(); }],
          [3000, () => { $('.smv-panel').click(); }],
          [400, () => { const sp = $('.smv-sprite[data-who=Rin]'); const r = sp.getBoundingClientRect();
            const mid = (q) => { const b = $(q).getBoundingClientRect(); return [b.left + b.width / 2, b.top + b.height / 2]; };
            result.layers = [!!$('canvas.smv-weather').offsetWidth, $('.smv-tint').dataset.tint];
            const pts = {centre: [r.left + r.width / 2, r.top + r.height / 2], name: mid('.smv-name'), text: mid('.smv-text'), upper: [r.left + r.width / 2, r.top + r.height * 0.2]};
            result.inside = Object.values(pts).map(([x, y]) => x > r.left && x < r.right && y > r.top && y < r.bottom);
            result.hits = Object.entries(pts).map(([k, [x, y]]) => { const e = document.elementFromPoint(x, y); return k + ':' + (e.closest('.smv-sprite[data-who]') ? 'sprite' : e.className); });
            document.elementFromPoint(...pts.name).click(); }],
          [200, () => { result.card = !$('.smv-charcard').hidden; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["layers"], [True, "night"])
        self.assertEqual(r["inside"], [True, True, True, True])  # the name tag and the subtitles really stand over the person
        self.assertEqual(r["hits"], ["centre:sprite", "name:sprite", "text:sprite", "upper:sprite"])
        self.assertTrue(r["card"])

    def rewind_run(self, stage):
        return run("""[
          [0, () => { window.rewound = []; adapter.rewind = async (i) => { rewound.push(i); };
            adapter.history = () => [{speaker: 'Kai', text: 'hi there', index: 1}, {speaker: 'Maya', text: 'Hello there, friend.', index: 3}, {speaker: 'Kai', text: 'no index'}];
            core.start(); }],
          [3000, () => { $('.smv-log').click(); }],
          [100, () => { const bs = $$('.smv-logline .smv-redofrom'); result.buttons = bs.length; result.log = !$('.smv-logview').hidden; if (bs.length) bs[1].click(); }],
          [100, () => { result.asked = [$('.smv-confirm').hidden, [...rewound]]; if (!$('.smv-confirm').hidden) $('.smv-confirm-no').click(); }],
          [100, () => { result.cancelled = [$('.smv-confirm').hidden, [...rewound]]; $$('.smv-logline .smv-redofrom')[1].click(); }],
          [100, () => { $('.smv-confirm-yes').click(); }],
          [100, () => { result.done = [$('.smv-confirm').hidden, [...rewound]]; }],
        ]""", stage=stage)

    def test_log_redo_from_here_asks_then_rewinds_in_the_stage(self):
        r = self.rewind_run(True)
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["buttons"], 2)
        self.assertEqual(r["asked"], [False, []])
        self.assertEqual(r["cancelled"], [True, []])
        self.assertEqual(r["done"], [True, [3]])

    def test_log_has_no_redo_buttons_in_classic(self):
        r = self.rewind_run(False)
        self.assertEqual(r["buttons"], 0)

    def test_save_and_album_rail_buttons_need_their_adapter_methods(self):
        r = run("""[
          [0, () => { core.start(); }],
          [1000, () => { result.hidden = ['save', 'album', 'help'].map((a) => $('[data-act=' + a + ']').hidden); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["hidden"], [True, True, False])

    def test_save_view_lists_tiles_with_load_and_branch_and_a_quick_save(self):
        r = run("""[
          [0, () => { __SAVES__ core.start(); }],
          [3000, () => { result.btn = $('[data-act=save]').hidden; $('[data-act=save]').click(); }],
          [200, () => { const v = $('.smv-saves'); result.shown = !v.hidden;
            result.tiles = $$('.smv-save').map((t) => [t.querySelector('.smv-savename').textContent, t.querySelector('.smv-savewhen').textContent, !!t.querySelector('img'), !!t.querySelector('.smv-savedate').textContent]);
            $$('.smv-save .smv-saveload')[0].click(); }],
          [100, () => { result.loaded = [...loaded]; $('.smv-saves').hidden = false; $$('.smv-save .smv-savebranch')[1].click(); }],
          [100, () => { result.branched = [...branched]; $('[data-act=save]').click(); }],
          [200, () => { $('.smv-quicksave').click(); }],
          [200, () => { result.quick = [[...saved], $$('.smv-toast').map((t) => t.textContent)]; }],
        ]""".replace("__SAVES__", SAVES))
        self.assertEqual(r["errors"], [])
        self.assertFalse(r["btn"])
        self.assertTrue(r["shown"])
        self.assertEqual(r["tiles"], [["Night one", "The inn · night", True, True], ["Second", "", False, True]])
        self.assertEqual(r["loaded"], ["a"])
        self.assertEqual(r["branched"], ["b"])
        self.assertEqual(r["quick"], [["Quick save"], ["Loaded", "Branched", "Saved"]])  # the earlier toasts are still showing

    def test_album_shows_pictures_and_a_click_zooms(self):
        r = run("""[
          [0, () => { adapter.album = async () => [{url: ROOM}, {url: FULL}]; core.start(); }],
          [3000, () => { result.btn = $('[data-act=album]').hidden; $('[data-act=album]').click(); }],
          [200, () => { result.pics = $$('.smv-album img').length; result.over0 = $$('.smv-over').length; $$('.smv-album img')[0].click(); }],
          [100, () => { result.over1 = $$('.smv-over').length; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertFalse(r["btn"])
        self.assertEqual((r["pics"], r["over0"], r["over1"]), (2, 0, 1))

    def test_help_button_opens_the_help_view_and_the_stage_starts_no_tour(self):
        r = run("""[
          [0, () => { core.start(); }],
          [2500, () => { result.tour = $('.smv-tour').hidden; $('[data-act=help]').click(); }],
          [100, () => { result.help = !$('.smv-helpview').hidden; result.again = !!btn($('.smv-helpview'), createSceneCore.help.again); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["tour"])
        self.assertTrue(r["help"] and r["again"])

    def failed_send(self, stage):
        return run("""[
          [0, () => { adapter.send = async () => { throw new Error('The bridge is down'); }; core.start(); }],
          [3000, () => { $('.smv-in').value = 'hello there'; $('.smv-send').click(); }],
          [200, () => { result.after = [$('.smv-in').value, $('.smv-note').textContent, !$('.smv-note').hidden, $('.smv-in').disabled]; }],
        ]""", stage=stage)

    def test_a_failed_send_keeps_the_typed_text_in_every_layout(self):
        for stage in (True, False):
            r = self.failed_send(stage)
            self.assertEqual(r["errors"], [])
            self.assertEqual(r["after"][0], "hello there")
            self.assertIn("The bridge is down", r["after"][1])
            self.assertEqual(r["after"][2:], [True, False])

    def test_a_failed_send_in_do_mode_keeps_what_was_typed_not_the_stars(self):
        r = run("""[
          [0, () => { adapter.send = async () => { throw new Error('down'); }; core.start(); }],
          [3000, () => { [...$$('.smv-saydo button')].find((b) => b.textContent === 'Do').click(); $('.smv-in').value = 'wave'; $('.smv-send').click(); }],
          [200, () => { result.v = $('.smv-in').value; }],
        ]""")
        self.assertEqual(r["v"], "wave")

    def test_toast_is_public_stacks_and_goes_away(self):
        for stage in (True, False):
            r = run("""[
              [0, () => { core.start(); }],
              [1000, () => { core.toast('One', 500); core.toast('Two'); }],
              [100, () => { result.now = $$('.smv-toast').map((t) => t.textContent); const b = $('.smv-toast').getBoundingClientRect(); result.corner = b.right > innerWidth / 2 && b.top < 100; }],
              [600, () => { result.later = $$('.smv-toast').map((t) => t.textContent); }],
              [2000, () => { result.gone = $$('.smv-toast').length; }],
            ]""", stage=stage)
            self.assertEqual(r["errors"], [])
            self.assertEqual(r["now"], ["One", "Two"])
            self.assertTrue(r["corner"])
            self.assertEqual(r["later"], ["Two"])
            self.assertEqual(r["gone"], 0)

    def test_text_speed_and_auto_speed_settings_are_used(self):
        r = run("""[
          [0, () => { localStorage.setItem('smv-text-speed', '0'); msg = {speaker: 'Maya', text: 'A line that would take a while to type out.'}; core.start(); }],
          [1700, () => { result.full = text(); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["full"], "A line that would take a while to type out.")


class ReadingOn(unittest.TestCase):
    """Choices come at the end of a reply, so a click on the person (who covers the middle of the stage) must read on."""

    FLOW = """[
      [0, () => { window.n = 1; withHistory(); __KEY__
        story({...MAP, fresh: true, next: ['[kind] I sit down', '[bold] I ask about the rain'], people: [{name: 'Rin', outfit: '', sprite: SPRITE}]});
        msg = {id: 'm1', speaker: 'Rin', lines: [{kind: 'speech', text: 'Hello there.'}]};
        adapter.send = async (t) => { sent.push(t); n++; msg = {id: 'm' + n, speaker: 'Rin', lines: [{kind: 'speech', text: 'One ' + n}, {kind: 'narration', text: 'Two ' + n}, {kind: 'speech', text: 'Three ' + n}]}; cb(); };
        window.mid = () => { const e = document.elementFromPoint(innerWidth * 0.4, innerHeight * 0.4); result.hit = e.tagName + '.' + e.className; return e; };
        core.start(); }],
      [3000, () => { __AUTO__ $('.smv-in').value = 'I wait'; $('.smv-send').click(); }],
      [2500, () => { result.read = text(); result.hidden = $('.smv-choices').hidden; mid().click(); }],
      [2500, () => { result.second = text(); mid().click(); }],
      [2500, () => { result.third = text(); result.card = $('.smv-charcard').hidden; }],
      [6000, () => { result.end = [$('.smv-choices').hidden, $$('.smv-choice').length, $('.smv-in').disabled]; }],
    ]"""

    def go(self, auto):
        return run(self.FLOW.replace("__KEY__", KEY).replace("__AUTO__", "$('[data-act=auto]').click();" if auto else ""))

    def test_clicking_the_person_reads_on_and_the_choices_come_at_the_last_line(self):
        r = self.go(False)
        self.assertEqual(r["errors"], [])
        self.assertIn("smv-sprite", r["hit"])  # the person really is under the click
        self.assertEqual((r["read"], r["hidden"]), ("One 2", True))
        self.assertEqual(r["second"], "Two 2")
        self.assertEqual(r["third"], "Three 2")
        self.assertTrue(r["card"])
        self.assertEqual(r["end"], [False, 2, False])

    def test_with_auto_on_the_choices_come_too(self):
        r = self.go(True)
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["end"], [False, 2, False])

    def test_tapping_the_person_at_the_end_of_a_reply_opens_the_card(self):
        r = run("""[
          [0, () => { withHistory(); story({...MAP, fresh: true, next: [], people: [{name: 'Rin', outfit: 'red kimono', sprite: SPRITE}]});
            msg = {speaker: 'Rin', lines: [{kind: 'speech', text: 'One'}, {kind: 'speech', text: 'Two'}]}; core.start(); }],
          [4000, () => { result.line = text(); $('.smv-sprite[data-who=Rin]').click(); }],
          [800, () => { result.after1 = [text(), $('.smv-charcard').hidden]; $('.smv-sprite[data-who=Rin]').click(); }],
          [300, () => { result.after2 = [text(), $('.smv-charcard').hidden, $('.smv-charcard').textContent.includes('red kimono')]; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["line"], "One")
        self.assertEqual(r["after1"], ["Two", True])
        self.assertEqual(r["after2"], ["Two", False, True])


class Review(unittest.TestCase):
    """Fixes found in review: tone tags, a lone sprite, exact speaker match, Ctrl+C."""

    def test_tone_tags_never_show_or_send_outside_the_stage_and_never_in_the_map(self):
        for stage in (False, True):
            r = run("""[
              [0, () => { withHistory(); story({...MAP, fresh: true, next: ['[bold] Kiss her', 'Leave']}); core.start(); }],
              [4000, () => { result.choices = $$('.smv-choice').map((b) => b.textContent); result.tones = $$('.smv-choice .smv-tone').length; $('.smv-choice').click(); }],
              [200, () => { result.sent = [...sent]; $('.smv-in').disabled = $('.smv-send').disabled = false; $('.smv-mapbtn').click(); }],
              [300, () => { result.ideas = $$('.smv-nextidea').map((b) => b.textContent); $('.smv-nextidea').click(); }],
              [100, () => { result.sent2 = [...sent]; }],
            ]""", stage=stage)
            self.assertEqual(r["errors"], [])
            if stage:
                self.assertEqual((r["choices"][1], r["tones"]), ("Leave", 1))
                self.assertIn("Kiss her", r["choices"][0])
            else:
                self.assertEqual((r["choices"], r["tones"]), (["[1] Kiss her", "[2] Leave"], 0))
            self.assertEqual(r["sent"], ["Kiss her"])
            self.assertEqual(r["ideas"], ["Kiss her", "Leave"])
            self.assertEqual(r["sent2"], ["Kiss her", "Kiss her"])

    def test_the_exact_name_is_the_speaker_before_a_shared_word(self):
        r = run("""[
          [0, () => { withHistory(); story({...MAP, fresh: true, next: [], people: [{name: 'Lady Mia', outfit: '', sprite: SPRITE}, {name: 'Lady Rin', outfit: '', sprite: SPRITE2}]});
            msg = {speaker: 'Lady Rin', text: 'Good evening.'}; core.start(); }],
          [4000, () => { result.lit = $$('.smv-sprite[data-who]').map((e) => [e.dataset.who, e.classList.contains('smv-speaking'), e.classList.contains('smv-dim')]); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["lit"], [["Lady Mia", False, True], ["Lady Rin", True, False]])

    def test_ctrl_c_does_not_skip_and_skip_waits_for_open_views(self):
        r = run("""[
          [0, () => { __KEY__ withHistory(); msg = {speaker: 'Maya', lines: [1, 2, 3, 4, 5].map((n) => ({kind: 'speech', text: 'Line ' + n}))}; core.start(); }],
          [3000, () => { key('Control', document, {ctrlKey: true}); }],
          [100, () => { key('c', document, {ctrlKey: true}); }],
          [1500, () => { result.copy = text(); document.dispatchEvent(new KeyboardEvent('keyup', {key: 'Control', bubbles: true}));
            $('[data-act=settings]').click(); }],
          [100, () => { key('Control', document, {ctrlKey: true}); }],
          [1500, () => { result.viewOpen = text(); document.dispatchEvent(new KeyboardEvent('keyup', {key: 'Control', bubbles: true})); }],
        ]""".replace("__KEY__", KEY))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["copy"], "Line 1")
        self.assertEqual(r["viewOpen"], "Line 1")


if __name__ == "__main__":
    unittest.main()

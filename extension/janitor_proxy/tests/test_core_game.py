"""The VN screen's story game part (scene_core/game_ui.js): MENU, risky answers, notices, THINK. Headless Chrome, made-up route answers."""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_scene_core import ADDON, core_run

EVIL = "<img src=x onerror=\"window.hacked=1\">"
VIEW = {
    "now": {"day": 3, "weekday": "Tuesday", "clock": "18:40", "part": "evening", "place": "Harbour", "roll": None},
    "statuses": [{"who": "You", "text": "tired", "left": "about 3 h"}],
    "stats": [{"key": "charm", "label": "Charm", "value": 3}, {"key": "wits", "label": "Wits", "value": 2}],
    "people": [{"name": EVIL, "main": True, "stands": "friend", "impression": "seems wary",
                "axes": [{"label": "Trust", "value": "high"}, {"label": "Desire", "value": "?"}], "likes": "tea", "note": ""}],
    "goals": [{"id": "g1", "text": "find the key", "kind": "goal", "state": "open"}],
    "codex": [{"subject": "Harbour Nine", "text": "the old dock"}], "places": [{"name": "Pier", "text": "wet planks"}],
    "recap": "You met at the inn.", "odds": {}}
ENGINE = Path(__file__).resolve().parents[2] / "engine" / "settings.js"
SETTINGS = [{"key": "game", "label": "Story game", "group": "Game", "kind": "switch", "value": True},
            {"key": "jealousy", "label": "Jealousy", "group": "Harsh", "kind": "switch", "harsh": True, "value": False},
            {"key": "pace", "label": "Pace", "group": "Director", "kind": "level", "value": 2}]
GAME = {"on": True, "rev": 1, "view": VIEW, "settings": SETTINGS, "notices": [], "odds": {"1": {"stat": "charm", "chance": 62}}}

SETUP = """
  window.game = __GAME__; window.code = 200; window.gameWait = 0; window.actAnswer = {}; window.actStatus = 200; window.actWait = 0;
  window.gets = []; window.acts = []; window.thinks = []; window.order = []; window.thinkStatus = 200;
  adapter.history = () => [{speaker: 'Maya', text: msg.text}];
  adapter.send = async (t) => { sent.push(t); order.push('send'); };
  adapter.regenerate = async () => { redone.push(1); order.push('regen'); };
  const plain = adapter.request;
  const wait = (ms) => new Promise((done) => setTimeout(done, ms));
  const reply = (status, body) => ({status, text: JSON.stringify(body)});
  adapter.request = async (q) => {
    if (q.url.endsWith('/v1/scene/story')) return reply(200, {on: true, fresh: true, next: ['I smile at her', 'I leave']});
    if (q.url.endsWith('/v1/scene/game')) { gets.push(JSON.parse(q.body)); const s = code, g = JSON.parse(JSON.stringify(game)); await wait(gameWait); return reply(s, s === 200 ? g : {}); }
    if (q.url.endsWith('/v1/scene/game/act')) { const b = JSON.parse(q.body); delete b.marks; acts.push(b); order.push('act'); await wait(actWait); return reply(actStatus, {...game, ...actAnswer}); }
    if (q.url.endsWith('/v1/scene/think')) { thinks.push(JSON.parse(q.body)); order.push('think'); return reply(thinkStatus, {}); }
    return plain(q);
  };
  window.tabs = () => $$('.smv-gtab').map((b) => b.textContent);
  window.page = () => $('.smv-gbody').textContent;
  window.tab = (name) => btn($('.smv-gtabs'), name).click();
  window.shown = (s) => !!$(s) && !$(s).hidden;
  window.press = (key, code) => (document.activeElement || document.body).dispatchEvent(new KeyboardEvent('keydown', {key, code: code || key, bubbles: true}));
""".replace("__GAME__", json.dumps(GAME))


def run(*steps, start="core.start();", before=""):
    all_steps = ["[0, () => { " + SETUP + before + start + " }]"] + [f"[{ms}, () => {{ {js} }}]" for ms, js in steps]
    return core_run("[" + ",".join(all_steps) + "]")


class Game(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node is not here")
    def test_every_setting_of_the_engine_has_its_own_line(self):
        code = f"import({json.dumps(ENGINE.as_uri())}).then(m => console.log(JSON.stringify(m.SETTINGS.map(d => ({{...d, value: d.def}})))))"
        real = json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=30, check=True).stdout)
        r = run((3000, "$('.smv-gamebtn').click();"),
                (100, "tab('Settings'); result.lines = $$('.smv-gset .smv-ghint').map((e) => e.textContent);"),
                before=f"game.settings = {json.dumps(real)};")
        self.assertEqual(r["errors"], [])
        self.assertEqual(len(r["lines"]), len(real))
        self.assertEqual([x for x in r["lines"] if x.startswith(("On: this is", "Normal leaves"))], [])

    def test_time_switched_off_and_odds_only_in_the_view(self):
        r = run((3000, "result.labels = $$('.smv-choice').map((b) => b.textContent); $('.smv-gamebtn').click();"),
                (100, "result.now = page(); result.set = !!$('.smv-gday');"),
                before="delete game.odds; game.view.odds = {2: {stat: 'wits', chance: 40}}; "
                       "Object.assign(game.view.now, {day: null, weekday: null, clock: null, part: null});")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["labels"], ["[1] I smile at her", "[2] I leave (40% Wits)"])
        self.assertNotIn("null", r["now"])
        self.assertFalse(r["set"])

    def test_a_bridge_without_the_routes_has_no_menu_and_no_think(self):
        r = run((8000, "result.a = [shown('.smv-gamebtn'), shown('.smv-think'), shown('.smv-redo'), gets.length];"),
                (10000, "result.n = gets.length;"), before="code = 404;")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["a"], [False, False, True, 1])
        self.assertEqual(r["n"], 1)

    def test_asked_after_a_reply_then_twice_more_and_never_on_a_timer(self):
        r = run((3000, "result.a = gets.length; result.marks = gets[0].marks.length;"),
                (4000, "result.b = gets.length;"),
                (9000, "result.c = gets.length;"),
                (12000, "result.d = gets.length; $('.smv-gamebtn').click();"),
                (100, "result.e = gets.length;"))
        self.assertEqual(r["errors"], [])
        self.assertEqual([r[k] for k in "abcde"], [1, 2, 3, 3, 4])
        self.assertEqual(r["marks"], 1)

    def test_pages_show_the_view_as_text_only(self):
        r = run((3000, "result.btn = [shown('.smv-gamebtn'), shown('.smv-think')]; $('.smv-gamebtn').click();"),
                (100, """result.tabs = tabs(); result.now = page(); tab('People'); result.people = page(); tab('Goals'); result.goals = page();
                         tab('Codex'); result.codex = page(); tab('News'); result.news = page();
                         result.safe = [!window.hacked, $$('.smv-game img').length];"""))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["btn"], [True, True])
        self.assertEqual(r["tabs"], ["Now", "People", "Goals", "Codex", "News", "Settings"])
        for word in ("Day 3", "Tuesday", "18:40", "Harbour", "tired", "about 3 h", "Charm"):
            self.assertIn(word, r["now"])
        for word in (EVIL, "friend", "seems wary", "Trust: high", "Desire: ?", "tea"):
            self.assertIn(word, r["people"])
        self.assertIn("find the key", r["goals"])
        self.assertIn("Harbour Nine", r["codex"])
        self.assertIn("Pier", r["codex"])
        self.assertIn("You met at the inn.", r["news"])
        self.assertEqual(r["safe"], [True, 0])

    def test_off_features_have_no_tab_and_empty_ones_say_how_they_fill(self):
        r = run((3000, "$('.smv-gamebtn').click();"),
                (100, "result.tabs = tabs(); tab('People'); result.people = page(); game.view = null; $('.smv-gclose').click(); $('.smv-gamebtn').click();"),
                (100, "result.unknown = [tabs(), (tab('Now'), page())]; game.on = false; $('.smv-gclose').click(); $('.smv-gamebtn').click();"),
                (100, "result.off = [tabs(), shown('.smv-gamebtn')];"),
                before="game.view.codex = game.view.places = game.view.goals = null; game.view.people = [];")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["tabs"], ["Now", "People", "News", "Settings"])
        self.assertIn("appear", r["people"])
        self.assertIn("after your next reply", r["unknown"][1])
        self.assertEqual(r["off"], [["Settings"], True])

    def test_keys_and_clicks_in_the_menu_stay_there(self):
        r = run((3000, "msg = TWO; cb();"),
                (3000, "result.first = text(); $('.smv-gamebtn').click();"),
                (100, """press(' ', 'Space'); press('1'); press('Enter'); $('.smv-gbody').click(); document.body.focus();
                         document.activeElement.blur(); press(' ', 'Space'); press('1'); tab('Goals'); $('.smv-gadd').focus(); press('1');"""),
                (500, "result.after = [text(), sent.length, shown('.smv-game')]; $('.smv-gadd').focus(); press('Escape');"),
                (100, "result.closed = !shown('.smv-game');"))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["after"], [r["first"], 0, True])
        self.assertTrue(r["closed"])

    def test_settings_have_a_line_each_and_send_acts(self):
        r = run((3000, "$('.smv-gamebtn').click();"),
                (100, """tab('Settings'); result.page = page(); result.lines = $$('.smv-gset').map((e) => e.querySelector('.smv-ghint').textContent.length > 10);
                         $('[data-set=jealousy]').click();"""),
                (100, "const s = $('[data-set=pace]'); s.value = '4'; s.dispatchEvent(new Event('change'));"),
                (100, "btn($('.smv-gbody'), 'Hard').click();"),
                (100, "result.acts = acts;"))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["lines"], [True, True, True])
        self.assertIn("can make the story harder", r["page"])
        self.assertEqual(r["acts"], [{"act": "setting", "key": "jealousy", "value": True},
                                     {"act": "setting", "key": "pace", "value": 4}, {"act": "preset", "name": "Hard"}])

    def test_the_menu_acts(self):
        r = run((3000, "$('.smv-gamebtn').click();"),
                (100, "btn($('.smv-gbody'), 'Skip 2 hours').click();"),
                (100, "btn($('.smv-gbody'), 'Next morning').click();"),
                (100, "$('.smv-gday').value = '5'; $('.smv-gclock').value = '07:30'; btn($('.smv-gbody'), 'Set time').click();"),
                (100, "const s = $('[data-stat=charm]'); s.value = '5'; s.dispatchEvent(new Event('change'));"),
                (100, "$('.smv-groll-stat').value = 'wits'; $('.smv-groll-level').value = 'hard'; $('.smv-groll-text').value = 'pick the lock'; "
                      "actAnswer = {roll: {stat: 'wits', chance: 20, rolled: 71, ok: false, text: 'pick the lock'}}; $('.smv-groll').click(); $('.smv-groll').click();"),
                (300, "result.toast = $('.smv-toasts').textContent; actAnswer = {}; tab('Goals'); $('.smv-gadd').value = 'buy bread'; btn($('.smv-gbody'), 'Add').click();"),
                (100, "btn($('.smv-gbody'), 'Done').click();"),
                (100, "btn($('.smv-gbody'), 'Remove').click();"),
                (100, "tab('Codex'); btn($('.smv-gbody'), 'Remove').click();"),
                (100, "tab('News'); btn($('.smv-gbody'), 'Recap now').click();"),
                (100, "result.acts = acts;"))
        self.assertEqual(r["errors"], [])
        self.assertIn("Rolled 71, needed 20: fails", r["toast"])
        self.assertEqual(r["acts"], [
            {"act": "time", "skip": "+2h"}, {"act": "time", "skip": "next morning"}, {"act": "time", "day": 5, "clock": "07:30"},
            {"act": "stat", "key": "charm", "value": 5}, {"act": "roll", "stat": "wits", "level": "hard", "text": "pick the lock"},
            {"act": "goal", "text": "buy bread"}, {"act": "goal", "id": "g1", "state": "done"}, {"act": "goal", "id": "g1", "remove": True},
            {"act": "fact", "subject": "Harbour Nine", "remove": True}, {"act": "recap"}])

    def test_a_line_from_an_act_goes_under_the_message_and_is_not_sent(self):
        r = run((3000, "$('.smv-in').value = 'Hi.'; $('.smv-gamebtn').click();"),
                (100, "actAnswer = {line: 'I wait until morning.'}; btn($('.smv-gbody'), 'Next morning').click();"),
                (300, "result.box = [$('.smv-in').value, sent.length];"))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["box"], ["Hi. I wait until morning.", 0])

    def test_the_act_menu_has_roll(self):
        r = run((3000, "$('.smv-act').click(); btn($('.smv-actmenu'), 'Roll dice').click();"),
                (100, "result.open = [shown('.smv-game'), !!$('.smv-groll'), $('.smv-actmenu').hidden];"))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["open"], [True, True, True])

    def test_a_risky_answer_rolls_once_then_is_sent(self):
        r = run((3000, "result.labels = $$('.smv-choice').map((b) => b.textContent); actWait = 500; "
                       "actAnswer = {roll: {stat: 'charm', chance: 62, rolled: 71, ok: false, text: ''}}; const b = $('.smv-choice'); b.click(); b.click(); press('1');"),
                (100, "result.mid = [acts.length, sent.length];"),
                (1000, "result.acts = acts; result.sent = sent; result.order = order; result.toast = $('.smv-toasts').textContent;"))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["labels"], ["[1] I smile at her (62% Charm)", "[2] I leave"])
        self.assertEqual(r["mid"], [1, 0])
        self.assertEqual(r["acts"], [{"act": "pick", "n": 1, "text": "I smile at her"}])
        self.assertEqual(r["sent"], ["I smile at her"])
        self.assertEqual(r["order"], ["act", "send"])
        self.assertIn("Rolled 71, needed 62: fails", r["toast"])

    def test_a_roll_that_fails_or_never_answers_still_sends(self):
        r = run((3000, "actStatus = 500; $('.smv-choice').click();"),
                (500, "result.failed = [sent.length, $('.smv-toasts').textContent]; msg = {speaker: 'Maya', text: 'Again.', avatarUrl: ''}; cb();"),
                (3000, "actStatus = 200; actWait = 1e9; $('.smv-choice').click();"),
                (7000, "result.silent = sent.length;"))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["failed"][0], 1)
        self.assertIn("without a roll", r["failed"][1])
        self.assertEqual(r["silent"], 2)

    def test_a_slow_bridge_blocks_nothing(self):
        r = run((3000, "result.a = [text(), $('.smv-in').disabled, shown('.smv-gamebtn')]; $('.smv-choice').click();"),
                (500, "result.sent = sent;"), before="gameWait = 1e9;")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["a"], ["Hello there, friend.", False, False])
        self.assertEqual(r["sent"], ["I smile at her"])

    def test_notices_one_at_a_time_two_per_reply_and_kept_in_news(self):
        notes = [{"id": f"n{i}", "kind": "info", "text": f"notice {i}"} for i in range(4)]
        r = run((3000, "result.first = $('.smv-toasts').textContent; game.notices = " + json.dumps(notes) + ";"),
                (3500, "result.a = $$('.smv-toast').map((t) => t.textContent);"),
                (4200, "result.b =$$('.smv-toast').map((t) => t.textContent);"),
                (8000, "result.c = $$('.smv-toast').length; $('.smv-gamebtn').click();"),
                (100, "tab('News'); result.news = page();"),
                before="game.notices = [{id: 'old', kind: 'info', text: 'old news'}];")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["first"], "")  # what was there when the page opened is not announced again
        self.assertEqual(r["a"], ["notice 0"])
        self.assertEqual(r["b"], ["notice 1"])
        self.assertEqual(r["c"], 0)
        for word in ("old news", "notice 0", "notice 3"):
            self.assertIn(word, r["news"])

    def test_think_arms_and_then_writes_again(self):
        r = run((3000, "$('.smv-think').click(); $('.smv-think').click();"),
                (500, "result.a = [thinks.length, order]; thinkStatus = 500; order = []; $('.smv-think').click();"),
                (500, "result.b = [order, $('.smv-toasts').textContent];"))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["a"], [1, ["think", "regen"]])
        self.assertEqual(r["b"][0], ["think"])
        self.assertIn("not", r["b"][1])

    def test_the_stage_layout_has_menu_in_the_rail(self):
        r = run((3000, "$('.smv-rail [data-act=game]').click();"),
                (100, "result.a = [shown('.smv-game'), tabs().length];"),
                start="adapter.layout = 'stage'; window.c2 = createSceneCore(adapter); c2.start();")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["a"], [True, 6])

    def test_a_small_window_scrolls_and_the_built_add_on_has_it(self):
        r = run((3000, "$('.smv-gamebtn').click();"), (100, "result.flow = getComputedStyle($('.smv-game')).overflow;"))
        self.assertEqual(r["flow"], "auto")
        self.assertIn("const SceneGame", ADDON.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()

"""VN interactions Part 1, task 1B: top bar, choices, chapter card (scene_core/core.js), in headless Chrome.

    python -m unittest discover -s extension/janitor_proxy/tests -p test_vn_interactions.py
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_scene_core import HOSTED, core_run

BASE = "{on: true, current: null, scenes: [], chapters: [], next: [], beat: null, fresh: false, place: '', time: '', chapter: null, people: [], places: []}"


class Strip(unittest.TestCase):
    def test_strip_shows_place_time_chapter_and_people(self):
        r = core_run("""[
          [0, () => { window.ANS = {on: true, current: 's2',
                        scenes: [{id: 's1', title: 'Arrival', summary: '', chapter: 'c1', time: 'evening', room: null, mark: 'm1'},
                                 {id: 's2', title: 'Her room', summary: '', chapter: 'c2', time: 'evening', room: null, mark: 'm2'}],
                        chapters: [{id: 'c1', name: 'The Rainy Inn', arc: []}, {id: 'c2', name: 'The Letter', arc: []}],
                        next: [], beat: null, fresh: false, place: 'Old Tavern', time: 'evening', chapter: 'c2',
                        people: [{name: 'Mira', outfit: 'red dress'}, {name: 'Tom', outfit: ''}], places: []};
                      msg = {id: 'm1', speaker: 'Mira', text: 'Hello there, friend.', avatarUrl: ''};
                      withHistory(); story(ANS); core.start(); }],
          [400, () => { const w = $('.smv-where'), p = $$('.smv-person');
                        result.where = [w.hidden, w.textContent]; result.people = p.map((e) => e.textContent);
                        result.title = p[0] && p[0].title; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["where"], [False, "Old Tavern \u00b7 evening \u00b7 Chapter 2"])
        self.assertEqual(r["people"], ["Mira", "Tom"])
        self.assertEqual(r["title"], "red dress")

    def test_strip_adds_the_speaker_when_no_outfit_is_known(self):
        r = core_run("""[
          [0, () => { window.ANS = {on: true, current: null, scenes: [], chapters: [], next: [], beat: null, fresh: false,
                                    place: 'Old Tavern', time: '', chapter: null, people: [], places: []};
                      msg = {id: 'm1', speaker: 'Maya', text: 'Hello there, friend.', avatarUrl: ''};
                      withHistory(); story(ANS); core.start(); }],
          [400, () => { result.people = $$('.smv-person').map((e) => e.textContent); result.where = $('.smv-where').textContent; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["people"], ["Maya"])
        self.assertEqual(r["where"], "Old Tavern")

    def test_strip_stays_empty_without_a_story(self):
        r = core_run("""[
          [0, () => { msg = {id: 'm1', speaker: 'Maya', text: 'Hello there, friend.', avatarUrl: ''};
                      withHistory(); story({on: false}); core.start(); }],
          [400, () => { result.where = [$('.smv-where').hidden, $('.smv-where').textContent];
                        result.people = $$('.smv-person').length; result.asked = stories().length; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["where"][0], True)
        self.assertEqual(r["people"], 0)
        self.assertEqual(r["asked"], 1)


class Choices(unittest.TestCase):
    ANSWER = "{on: true, current: null, scenes: [], chapters: [], next: ['a', 'b', 'c', 'd'], beat: null, fresh: true, place: '', time: '', chapter: null, people: [], places: []}"

    def test_choices_appear_at_the_last_line_with_numbers(self):
        r = core_run("""[
          [0, () => { msg = {id: 'm1', speaker: 'Maya', text: '', avatarUrl: '', lines: [{kind: 'speech', text: 'First line.'}, {kind: 'speech', text: 'Second line here.'}]};
                      withHistory(); story(""" + self.ANSWER + """); core.start(); }],
          [300, () => { result.atFirst = $$('.smv-choice').length; $('.smv-panel').click(); }],
          [400, () => { $('.smv-panel').click(); }],
          [100, () => { result.shown = $$('.smv-choice').map((b) => b.textContent); result.text = $('.smv-text').textContent; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["atFirst"], 0)
        self.assertEqual(r["text"], "Second line here.")
        self.assertEqual(r["shown"], ["[1] a", "[2] b", "[3] c"])

    def test_choice_click_and_key_send_the_text(self):
        r = core_run("""[
          [0, () => { msg = {id: 'm1', speaker: 'Maya', text: 'Hi there.', avatarUrl: ''};
                      withHistory(); story(""" + self.ANSWER + """); core.start(); }],
          [500, () => { result.choices = $$('.smv-choice').map((b) => b.textContent); $$('.smv-choice')[1].click(); }],
          [100, () => { result.sent1 = sent.slice(); result.waiting = $('.smv-in').disabled;
                        msg = {id: 'm2', speaker: 'Maya', text: 'Another reply.', avatarUrl: ''}; cb(); }],
          [800, () => { result.choices2 = $$('.smv-choice').length;
                        const i = $('.smv-in'); i.focus();
                        document.body.dispatchEvent(new KeyboardEvent('keydown', {key: '1', bubbles: true}));
                        result.guarded = sent.slice(); i.blur();
                        document.body.dispatchEvent(new KeyboardEvent('keydown', {key: '3', bubbles: true})); }],
          [100, () => { result.sent2 = sent.slice(); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["choices"], ["[1] a", "[2] b", "[3] c"])
        self.assertEqual(r["sent1"], ["b"])
        self.assertTrue(r["waiting"])
        self.assertEqual(r["choices2"], 3)
        self.assertEqual(r["guarded"], ["b"])
        self.assertEqual(r["sent2"], ["b", "c"])

    def test_choices_hidden_when_not_fresh_off_waiting_typing_hide_picture(self):
        r = core_run("""[
          [0, () => { window.ANS = {on: true, current: null, scenes: [], chapters: [], next: ['a', 'b', 'c'], beat: null, fresh: false, place: '', time: '', chapter: null, people: [], places: []};
                      msg = {id: 'm1', speaker: 'Maya', text: 'Hi.', avatarUrl: ''};
                      withHistory(); story(ANS); core.start(); }],
          [400, () => { result.notFresh = $$('.smv-choice').length;
                        ANS.fresh = true; localStorage.setItem('smv-choices', 'off');
                        msg = {id: 'm2', speaker: 'Maya', text: 'Hi.', avatarUrl: ''}; cb(); }],
          [400, () => { result.off = $$('.smv-choice').length;
                        localStorage.removeItem('smv-choices');
                        msg = {id: 'm3', speaker: 'Maya', text: 'Hi.', avatarUrl: ''}; cb(); }],
          [400, () => { result.shown = $$('.smv-choice').length;
                        $('.smv-in').value = 'X'; $('.smv-send').click(); }],
          [50, () => { result.waiting = [$$('.smv-choice').length, $('.smv-in').disabled];
                       msg = {id: 'm4', speaker: 'Maya', text: 'Hi.', avatarUrl: ''}; cb(); }],
          [400, () => { result.afterWaiting = $$('.smv-choice').length;
                        $('.smv-hide').click(); }],
          [50, () => { result.hiddenBox = $$('.smv-choice').length; $('.smv-panel').click(); }],
          [200, () => { result.restored = $$('.smv-choice').length;
                        msg = {id: 'm5', speaker: 'Maya', text: '', avatarUrl: '', pictures: [pic(50, 50)]}; cb(); }],
          [400, () => { result.picture = [$$('.smv-choice').length, $('.smv-box').classList.contains('smv-cg')];
                        msg = {id: 'm6', speaker: 'Maya', text: 'Hello there, friend.', avatarUrl: ''}; cb(); }],
          [100, () => { result.typing = $$('.smv-choice').length; }],
          [600, () => { result.afterTyping = $$('.smv-choice').length; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["notFresh"], 0)
        self.assertEqual(r["off"], 0)
        self.assertEqual(r["shown"], 3)
        self.assertEqual(r["waiting"], [0, True])
        self.assertEqual(r["afterWaiting"], 3)
        self.assertEqual(r["hiddenBox"], 0)
        self.assertEqual(r["restored"], 3)
        self.assertEqual(r["picture"], [0, True])
        self.assertEqual(r["typing"], 0)
        self.assertEqual(r["afterTyping"], 3)

    def test_auto_stops_at_choices_and_skip_jumps_to_them(self):
        r = core_run("""[
          [0, () => { msg = {id: 'm1', speaker: 'Maya', text: '', avatarUrl: '', lines: [{kind: 'speech', text: 'First line.'}, {kind: 'speech', text: 'Second line here.'}]};
                      withHistory(); story(""" + self.ANSWER + """); core.start(); }],
          [300, () => { $('.smv-auto').click(); }],
          [2500, () => { result.auto = [$('.smv-auto').classList.contains('smv-active'), text(), $$('.smv-choice').length];
                         msg = {id: 'm2', speaker: 'Maya', text: '', avatarUrl: '', lines: [{kind: 'speech', text: 'First line.'}, {kind: 'speech', text: 'Second line here.'}]}; cb(); }],
          [200, () => { $('.smv-skip').click(); }],
          [100, () => { result.skipped = [$('.smv-text').textContent, $$('.smv-choice').length]; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["auto"], [False, "Second line here.", 3])
        self.assertIn("First line.", r["skipped"][0])
        self.assertIn("Second line here.", r["skipped"][0])
        self.assertEqual(r["skipped"][1], 3)

    def test_a_swiped_reply_drops_old_choices_until_the_new_answer(self):
        r = core_run("""[
          [0, () => { window.ANS = {on: true, current: null, scenes: [], chapters: [], next: ['a', 'b', 'c'], beat: null, fresh: true, place: '', time: '', chapter: null, people: [], places: []};
                      msg = {id: 'm1', speaker: 'Maya', text: 'Hi there.', avatarUrl: ''};
                      withHistory(); story(ANS); core.start(); }],
          [500, () => { result.before = $$('.smv-choice').length;
                        const base = adapter.request;
                        adapter.request = async (q) => {
                          if (q.url.endsWith('/v1/scene/story')) { await new Promise((d) => setTimeout(d, 600)); reqs.push(q); return {status: 200, text: JSON.stringify(ANS)}; }
                          return base(q);
                        };
                        msg = {id: 'm2', speaker: 'Maya', text: 'A different reply.', avatarUrl: ''}; cb(); }],
          [300, () => { result.during = $$('.smv-choice').length; }],
          [500, () => { result.after = $$('.smv-choice').length; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["before"], 3)
        self.assertEqual(r["during"], 0)
        self.assertEqual(r["after"], 3)

    def test_story_answer_for_an_old_reply_is_ignored(self):
        r = core_run("""[
          [0, () => { window.OLD = {on: true, current: null, scenes: [], chapters: [], next: [], beat: null, fresh: false, place: 'Old Place', time: '', chapter: null, people: [], places: []};
                      window.NEW = {on: true, current: null, scenes: [], chapters: [], next: [], beat: null, fresh: false, place: 'New Place', time: '', chapter: null, people: [], places: []};
                      msg = {id: 'm1', speaker: 'Maya', text: 'Hi.', avatarUrl: ''};
                      withHistory();
                      const base = adapter.request; let n = 0;
                      adapter.request = async (q) => {
                        if (q.url.endsWith('/v1/scene/story')) {
                          n++; const j = n === 1 ? OLD : NEW; const delay = n === 1 ? 4000 : 100;
                          await new Promise((d) => setTimeout(d, delay)); reqs.push(q); return {status: 200, text: JSON.stringify(j)};
                        }
                        return base(q);
                      };
                      core.start(); }],
          [500, () => { result.early = [$('.smv-where').hidden, $('.smv-where').textContent];
                        msg = {id: 'm2', speaker: 'Maya', text: 'Hi.', avatarUrl: ''}; cb(); }],
          [500, () => { result.newShown = [$('.smv-where').hidden, $('.smv-where').textContent]; }],
          [4000, () => { result.oldIgnored = $('.smv-where').textContent; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["early"][0], True)
        self.assertEqual(r["newShown"], [False, "New Place"])
        self.assertEqual(r["oldIgnored"], "New Place")

    def test_click_that_cannot_send_leaves_its_text_in_the_box(self):
        r = core_run("""[
          [0, () => { msg = {id: 'm1', speaker: 'Maya', text: 'Hi.', avatarUrl: ''};
                      withHistory(); story(""" + self.ANSWER + """); core.start(); }],
          [400, () => { result.choices = $$('.smv-choice').length;
                        adapter.send = async () => { throw new Error('send failed'); };
                        $$('.smv-choice')[0].click(); }],
          [100, () => { result.value = $('.smv-in').value; result.note = [$('.smv-note').hidden, $('.smv-note').textContent];
                        result.enabled = [$('.smv-in').disabled, $('.smv-send').disabled];
                        result.choicesAfter = $$('.smv-choice').length; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["choices"], 3)
        self.assertEqual(r["value"], "a")
        self.assertFalse(r["note"][0])
        self.assertTrue(r["note"][1].startswith("Not done"))
        self.assertEqual(r["enabled"], [False, False])
        self.assertEqual(r["choicesAfter"], 0)

    def test_post_view_carries_the_choice_settings(self):
        r = core_run("""[
          [0, () => { localStorage.setItem('smv-choices', 'scenes'); localStorage.setItem('smv-hint', '0');
                      msg = {id: 'm1', speaker: 'Maya', text: 'Hi.', avatarUrl: ''}; core.start(); }],
          [400, () => { result.views = views(); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["views"], [["POST", '{"mode":"vn","choices":"scenes","hint":false}', "application/json", "Bearer k1"]])


class Chapter(unittest.TestCase):
    def test_chapter_card_on_change(self):
        chapters = "[{id: 'c1', name: 'The Rainy Inn', arc: []}, {id: 'c2', name: 'The Letter', arc: []}]"
        r = core_run("""[
          [0, () => { window.C1 = {on: true, current: 's1', scenes: [{id: 's1', title: 'Arrival', summary: '', chapter: 'c1', time: '', room: null, mark: 'm1'}],
                                  chapters: """ + chapters + """, next: [], beat: null, fresh: false, place: '', time: '', chapter: 'c1', people: [], places: []};
                      window.C2 = {...C1, current: 's2', chapter: 'c2', scenes: [C1.scenes[0], {id: 's2', title: 'Her room', summary: '', chapter: 'c2', time: '', room: null, mark: 'm2'}]};
                      msg = {id: 'm1', speaker: 'Maya', text: 'Hi.', avatarUrl: ''};
                      withHistory(); story(C1); core.start(); }],
          [400, () => { const c = $('.smv-chapcard'); result.first = [c.offsetWidth > 0, c.textContent]; }],
          [2800, () => { result.firstGone = $('.smv-chapcard').offsetWidth;
                         story(C2); msg = {id: 'm2', speaker: 'Maya', text: 'Hi.', avatarUrl: ''}; cb(); }],
          [400, () => { const c = $('.smv-chapcard'); result.second = [c.offsetWidth > 0, c.textContent]; c.click(); result.clicked = c.offsetWidth; }],
          [100, () => { msg = {id: 'm3', speaker: 'Maya', text: 'Hi.', avatarUrl: ''}; cb(); }],
          [400, () => { result.same = $('.smv-chapcard').offsetWidth; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["first"][0])
        self.assertIn("Chapter 1", r["first"][1])
        self.assertIn("The Rainy Inn", r["first"][1])
        self.assertEqual(r["firstGone"], 0)
        self.assertTrue(r["second"][0])
        self.assertIn("Chapter 2", r["second"][1])
        self.assertIn("The Letter", r["second"][1])
        self.assertEqual(r["clicked"], 0)
        self.assertEqual(r["same"], 0)


class Act(unittest.TestCase):
    def test_act_menu_lists_items_and_sends(self):
        r = core_run("""[
          [0, () => { msg = {id: 'm1', speaker: 'Maya', text: 'Hi.', avatarUrl: ''}; core.start(); }],
          [400, async () => {
            $('.smv-act').click();
            result.labels = $$('.smv-actitem').map((b) => b.textContent);
            result.open = !$('.smv-actmenu').hidden;
            result.closed = true;
            $('.smv-act').click();
            const got = [];
            for (const [i, label] of ['Look around', 'Wait a while', 'Until evening', 'Next morning', 'Leave'].entries()) {
              $('.smv-act').click();
              $$('.smv-actitem').find((x) => x.textContent === label).click();
              got.push(sent[sent.length - 1]);
              if (!$('.smv-actmenu').hidden) result.closed = false;
              await new Promise((d) => setTimeout(d, 50));
              msg = {id: 'n' + i, speaker: 'Maya', text: 'Hi.', avatarUrl: ''}; cb();
              await new Promise((d) => setTimeout(d, 120));
            }
            result.got = got;
          }],
          [1500, () => {}],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["labels"], ["Talk to Maya", "Look around", "Wait a while", "Until evening", "Next morning", "Leave", "Explore"])
        self.assertTrue(r["open"])
        self.assertTrue(r["closed"])
        self.assertEqual(r["got"], ["I look around.", "I wait a while.", "I wait until evening.",
                                    "I let the night pass until the next morning.", "I leave this place."])

    def test_talk_to_fills_the_box(self):
        r = core_run("""[
          [0, () => { msg = {id: 'm1', speaker: 'Maya', text: 'Hi.', avatarUrl: ''}; core.start(); }],
          [400, () => { $('.smv-act').click();
                        $$('.smv-actitem').find((x) => x.textContent === 'Talk to Maya').click();
                        const i = $('.smv-in');
                        result.value = i.value; result.sent = sent.slice();
                        result.focused = document.activeElement === i;
                        result.caret = [i.selectionStart, i.selectionEnd]; result.len = i.value.length;
                        result.closed = $('.smv-actmenu').hidden; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["value"], 'I turn to Maya. "')
        self.assertEqual(r["sent"], [])
        self.assertTrue(r["focused"])
        self.assertEqual(r["caret"], [r["len"], r["len"]])
        self.assertTrue(r["closed"])

    def test_act_hidden_without_send_disabled_while_waiting(self):
        r = core_run("""[
          [0, () => { msg = {id: 'm1', speaker: 'Maya', text: 'Hi.', avatarUrl: ''}; core.start(); }],
          [400, () => { result.hidden = $('.smv-act').hidden; }],
        ]""", bare=True)
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["hidden"])
        r = core_run("""[
          [0, () => { msg = {id: 'm1', speaker: 'Maya', text: 'Hi.', avatarUrl: ''}; core.start(); }],
          [400, () => { $('.smv-act').click();
                        result.before = $$('.smv-actitem:not(.smv-explore)').length > 0 && $$('.smv-actitem:not(.smv-explore)').every((b) => !b.disabled);
                        $('.smv-act').click(); }],
          [50, () => { $('.smv-in').value = 'X'; $('.smv-send').click(); }],
          [100, () => { $('.smv-act').click();
                        result.during = $$('.smv-actitem:not(.smv-explore)').length > 0 && $$('.smv-actitem:not(.smv-explore)').every((b) => b.disabled); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["before"])
        self.assertTrue(r["during"])

    def test_act_menu_closes_on_escape_and_outside_click(self):
        r = core_run("""[
          [0, () => { msg = {id: 'm1', speaker: 'Maya', text: 'Hi.', avatarUrl: ''}; core.start(); }],
          [400, () => { $('.smv-act').click(); result.open = !$('.smv-actmenu').hidden;
                        document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
                        result.esc = $('.smv-actmenu').hidden; }],
          [50, () => { $('.smv-act').click(); result.reopen = !$('.smv-actmenu').hidden;
                       $('.smv-panel').click(); result.out = $('.smv-actmenu').hidden; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["open"])
        self.assertTrue(r["esc"])
        self.assertTrue(r["reopen"])
        self.assertTrue(r["out"])

    def test_act_works_without_the_bridge_story(self):
        r = core_run("""[
          [0, () => { story({on: false}); msg = {id: 'm1', speaker: 'Maya', text: 'Hi.', avatarUrl: ''}; core.start(); }],
          [500, () => { $('.smv-act').click();
                        result.labels = $$('.smv-actitem').map((b) => b.textContent);
                        $$('.smv-actitem').find((x) => x.textContent === 'Look around').click();
                        result.sent = sent.slice(); result.closed = $('.smv-actmenu').hidden; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertIn("Look around", r["labels"])
        self.assertEqual(r["sent"], ["I look around."])
        self.assertTrue(r["closed"])


class Places(unittest.TestCase):
    def test_places_cards_and_go(self):
        r = core_run("""[
          [0, () => { window.ANS = {on: true, current: null, scenes: [], chapters: [], next: [], beat: null, fresh: false,
                                    place: 'Forest', time: '', chapter: null, people: [],
                                    places: [{name: 'Old Tavern', room: ROOM}, {name: 'Forest', room: null}]};
                      msg = {id: 'm1', speaker: 'Maya', text: 'Hi.', avatarUrl: ''};
                      withHistory(); story(ANS); core.start(); }],
          [500, () => { $('.smv-where').click();
                        const cards = $$('.smv-placesview .smv-scene');
                        result.count = cards.length;
                        result.titles = cards.map((c) => c.querySelector('.smv-scenetitle').textContent);
                        const forest = cards.find((c) => c.textContent.includes('Forest'));
                        result.now = [forest.classList.contains('smv-now'), forest.textContent.includes('You are here')];
                        result.pics = cards.map((c) => !!c.querySelector('.smv-roompic'));
                        cards.find((c) => c.textContent.includes('Old Tavern')).click();
                        result.sent = sent.slice(); result.closed = $('.smv-placesview').hidden; }],
          [200, () => {}],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["count"], 2)
        self.assertEqual(r["titles"], ["Old Tavern", "Forest"])
        self.assertEqual(r["now"], [True, True])
        self.assertEqual(r["pics"], [True, False])
        self.assertEqual(r["sent"], ["I head to the Old Tavern."])
        self.assertTrue(r["closed"])

    def test_go_line_wording(self):
        r = core_run("""[
          [0, () => { window.ANS = {on: true, current: null, scenes: [], chapters: [], next: [], beat: null, fresh: false,
                                    place: 'Elsewhere', time: '', chapter: null, people: [],
                                    places: [{name: 'the riverbank', room: null}, {name: "Mira's room", room: null}, {name: 'Forest', room: null}]};
                      msg = {id: 'm1', speaker: 'Maya', text: 'Hi.', avatarUrl: ''};
                      withHistory(); story(ANS); core.start(); }],
          [500, async () => {
            const got = [];
            for (const [i, name] of ['the riverbank', "Mira's room", 'Forest'].entries()) {
              $('.smv-where').click();
              $$('.smv-placesview .smv-scene').find((c) => c.querySelector('.smv-scenetitle').textContent === name).click();
              got.push(sent[sent.length - 1]);
              await new Promise((d) => setTimeout(d, 50));
              msg = {id: 'r' + i, speaker: 'Maya', text: 'Hi.', avatarUrl: ''}; cb();
              await new Promise((d) => setTimeout(d, 200));
            }
            result.got = got;
          }],
          [1800, () => {}],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["got"], ["I head to the riverbank.", "I head to Mira's room.", "I head to the Forest."])

    def test_show_places_is_reusable(self):
        r = core_run("""[
          [0, () => { msg = {id: 'm1', speaker: 'Maya', text: 'Hi.', avatarUrl: ''}; core.start(); }],
          [400, () => { const picked = [];
                        core.showPlaces([{name: 'Gate', room: null}], (n) => picked.push(n));
                        result.count = $$('.smv-placesview .smv-scene').length;
                        $('.smv-placesview .smv-scene').click();
                        result.picked = picked; result.sent = sent.slice(); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["count"], 1)
        self.assertEqual(r["picked"], ["Gate"])
        self.assertEqual(r["sent"], [])

    def test_places_escape_and_blank_click_close(self):
        r = core_run("""[
          [0, () => { window.ANS = {on: true, current: null, scenes: [], chapters: [], next: [], beat: null, fresh: false,
                                    place: 'Forest', time: '', chapter: null, people: [],
                                    places: [{name: 'old tavern', room: null}, {name: 'Forest', room: null}]};
                      msg = {id: 'm1', speaker: 'Maya', text: 'Hi.', avatarUrl: ''};
                      withHistory(); story(ANS); core.start(); }],
          [500, () => { $('.smv-where').click();
                        result.open1 = !$('.smv-placesview').hidden;
                        document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
                        result.esc = $('.smv-placesview').hidden;
                        $('.smv-where').click();
                        result.open2 = !$('.smv-placesview').hidden;
                        $('.smv-placesview').click();
                        result.blank = $('.smv-placesview').hidden; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["open1"])
        self.assertTrue(r["esc"])
        self.assertTrue(r["open2"])
        self.assertTrue(r["blank"])


class Learning(unittest.TestCase):
    def test_help_card_lists_every_control_once(self):
        r = core_run("""[
          [0, () => { localStorage.setItem('smv-tour-done', '1');
                      msg = {id: 'm1', speaker: 'Maya', text: 'Hi.', avatarUrl: ''};
                      withHistory(); story({on: false}); core.start(); }],
          [400, () => { $('.smv-help').click();
                        const rows = $$('.smv-helpview dl dt').map((dt) => [dt.textContent, dt.nextElementSibling.textContent]);
                        const want = createSceneCore.help.controls.filter((c) => c.id !== 'export').map((c) => [c.label, c.text]);
                        result.bare = JSON.stringify(rows) === JSON.stringify(want);
                        result.shown = !$('.smv-helpview').hidden;
                        result.exportBare = rows.some((x) => x[0] === 'Export to ST');
                        document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
                        result.closed = $('.smv-helpview').hidden;
                        adapter.exportToSt = async () => 'ok';
                        $('.smv-help').click();
                        const rows2 = $$('.smv-helpview dl dt').map((dt) => [dt.textContent, dt.nextElementSibling.textContent]);
                        result.full = JSON.stringify(rows2) === JSON.stringify(createSceneCore.help.controls.map((c) => [c.label, c.text]));
                        result.exportWith = rows2.some((x) => x[0] === 'Export to ST'); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["bare"])
        self.assertTrue(r["shown"])
        self.assertFalse(r["exportBare"])
        self.assertTrue(r["closed"])
        self.assertTrue(r["full"])
        self.assertTrue(r["exportWith"])

    def test_help_settings_save_and_post(self):
        r = core_run("""[
          [0, () => { localStorage.setItem('smv-tour-done', '1');
                      msg = {id: 'm1', speaker: 'Maya', text: 'Hi.', avatarUrl: ''};
                      withHistory(); story({on: false}); core.start(); }],
          [400, () => { reqs.length = 0; $('.smv-help').click();
                        const b = (label) => btn($('.smv-helpview'), label);
                        result.defaultActive = b('After every reply').classList.contains('smv-active');
                        b('Off').click(); result.choicesSaved = localStorage.getItem('smv-choices');
                        const hint = $$('.smv-opt').find((x) => x.textContent === createSceneCore.help.hint);
                        result.hintOn = hint.classList.contains('smv-active');
                        hint.click(); result.hintSaved = localStorage.getItem('smv-hint'); }],
          [100, () => { result.views = views().map((v) => JSON.parse(v[1])); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["defaultActive"])
        self.assertEqual(r["choicesSaved"], "off")
        self.assertTrue(r["hintOn"])
        self.assertEqual(r["hintSaved"], "0")
        self.assertTrue(any(v.get("choices") == "off" for v in r["views"]))
        self.assertTrue(any(v.get("hint") is False for v in r["views"]))

    def test_tour_runs_once_and_remembers(self):
        r = core_run("""[
          [0, () => { msg = {id: 'm1', speaker: 'Maya', text: 'Hi.', avatarUrl: ''};
                      withHistory(); story({on: false}); core.start(); }],
          [1500, () => { result.first = [$('.smv-tour').hidden, $('.smv-tourtxt').textContent];
                         const seen = [];
                         for (let k = 0; k < 4; k++) { btn($('.smv-tour'), 'Next').click(); seen.push($('.smv-tourtxt').textContent); }
                         result.texts = seen;
                         btn($('.smv-tour'), 'Done').click();
                         result.done = [localStorage.getItem('smv-tour-done'), $('.smv-tour').hidden]; }],
          [100, () => { msg = {id: 'm2', speaker: 'Maya', text: 'Again.', avatarUrl: ''}; cb(); }],
          [1300, () => { result.second = $('.smv-tour').hidden;
                         $('.smv-help').click(); btn($('.smv-helpview'), createSceneCore.help.again).click();
                         result.again = [$('.smv-tour').hidden, $('.smv-tourtxt').textContent]; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["first"], [False, self.tour("tour", 0)])
        self.assertEqual(r["texts"], [self.tour("tour", i) for i in (1, 2, 3, 4)])
        self.assertEqual(r["done"], ["1", True])
        self.assertTrue(r["second"])
        self.assertEqual(r["again"], [False, self.tour("tour", 0)])

    def test_tour_skip_remembers(self):
        r = core_run("""[
          [0, () => { msg = {id: 'm1', speaker: 'Maya', text: 'Hi.', avatarUrl: ''};
                      story({on: false}); core.start(); }],
          [1500, () => { result.shown = !$('.smv-tour').hidden;
                         btn($('.smv-tour'), 'Skip tour').click();
                         result.done = [localStorage.getItem('smv-tour-done'), $('.smv-tour').hidden]; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["shown"])
        self.assertEqual(r["done"], ["1", True])

    def test_tour_skips_steps_whose_control_is_hidden(self):
        r = core_run("""[
          [0, () => { msg = {id: 'm1', speaker: 'Maya', text: 'Hi.', avatarUrl: ''};
                      story({on: false}); core.start(); }],
          [1500, () => { const seen = [$('.smv-tourtxt').textContent];
                         let b;
                         while ((b = btn($('.smv-tour'), 'Next'))) { b.click(); seen.push($('.smv-tourtxt').textContent); }
                         result.seen = seen; }],
        ]""")
        self.assertEqual(r["errors"], [])
        t = self.tour
        self.assertEqual(r["seen"], [t("tour", 0), t("tour", 1), t("tour", 2), t("tour", 4)])

    def test_plain_titles(self):
        r = core_run("""[
          [0, () => { localStorage.setItem('smv-tour-done', '1');
                      msg = {id: 'm1', speaker: 'Maya', text: 'Hi.', avatarUrl: ''};
                      withHistory(); story({on: false}); core.start(); }],
          [400, () => { const T = {
                          '.smv-auto': 'Read on by itself; stops when you can choose',
                          '.smv-skip': 'Show the rest of this reply at once',
                          '.smv-log': 'Read the lines so far',
                          '.smv-mapbtn': 'See the story so far and go back to an earlier scene',
                          '.smv-act': 'Quick actions: talk, look around, wait, leave',
                          '.smv-regen': 'Draw a new picture for this scene',
                          '.smv-hide': 'Hide the text box (a click brings it back)',
                          '.smv-set': 'Open the REALVN Scene settings',
                          '.smv-close': 'Close this screen',
                          '.smv-prev': 'Show the previous version of this reply',
                          '.smv-next': 'Show the next version of this reply (on the newest, write a new one)',
                          '.smv-redo': 'Write this reply again',
                          '.smv-help': 'What every button does',
                          '.smv-where': 'Show the places' };
                        result.bad = Object.entries(T).filter(([s, t]) => !$(s) || $(s).title !== t); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["bad"], [])

    @staticmethod
    def tour(key, i):
        data = Path(__file__).resolve().parents[2] / "scene_core" / "core.js"
        import json
        import re
        text = data.read_text(encoding="utf-8")
        block = re.search(r"// <help>(.*?)// </help>", text, re.S).group(1)
        help_obj = json.loads(block[block.index("{"):block.rindex("}") + 1])
        return help_obj[key][i]


class Rewind(unittest.TestCase):
    """Part 2, task 2A: a Go back here button on each character row of the LOG."""
    START = "msg = {id: 'm1', speaker: 'Maya', text: 'Hello there, friend.', avatarUrl: ''}; withHistory(); __BRANCH__ core.start();"

    def test_log_shows_go_back_on_character_rows_only(self):
        r = core_run("""[
          [0, () => { """ + self.START.replace("__BRANCH__", "withBranch();") + """ }],
          [600, () => { $('.smv-log').click(); const rows = $$('.smv-logline');
                        result.rows = rows.map((row) => [row.querySelector('.smv-logname').textContent, !!row.querySelector('.smv-logback')]);
                        const b = $('.smv-logback'); result.label = b.textContent; result.disabled = b.disabled; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["rows"], [["Kai", False], ["Maya", True], ["Kai", False]])
        self.assertEqual((r["label"], r["disabled"]), ("Go back here", False))

    def test_log_back_uses_the_branch_notice_then_branches(self):
        r = core_run("""[
          [0, () => { """ + self.START.replace("__BRANCH__", "withBranch();") + """ }],
          [600, () => { $('.smv-log').click(); $('.smv-logback').click();
                        result.notice = [!$('.smv-notice').hidden, $('.smv-notice').parentElement === $('.smv-panel'), $('.smv-logview').hidden]; result.before = text(); }],
          [100, () => { $('.smv-noticetext').click(); result.stillThere = !$('.smv-notice').hidden; result.same = text() === result.before; $('.smv-branchyes').click(); }],
          [100, () => { result.branched = branched; result.fp = smvFingerprint('Hello there, friend.'); result.closed =[$('.smv-logview').hidden, $('.smv-notice').hidden]; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["notice"], [True, True, False])  # the notice shows over the open LOG, as a child of the screen
        self.assertTrue(r["stillThere"] and r["same"])
        self.assertEqual(r["branched"], [r["fp"]])
        self.assertEqual(r["closed"], [True, True])

    def test_log_back_disabled_with_reason_and_absent_without_branch(self):
        r = core_run("""[
          [0, () => { """ + self.START.replace("__BRANCH__", "withBranch('Scroll up first.');") + """ }],
          [600, () => { $('.smv-log').click(); const b = $('.smv-logback'); result.b = [b.disabled, b.title]; b.click(); result.notice = $('.smv-notice').hidden; $('.smv-log').click();
                        delete adapter.branch; $('.smv-log').click(); result.without = $$('.smv-logback').length; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["b"], [True, "Scroll up first."])
        self.assertTrue(r["notice"])
        self.assertEqual(r["without"], 0)

    def test_log_row_click_still_closes_the_log(self):
        r = core_run("""[
          [0, () => { """ + self.START.replace("__BRANCH__", "withBranch();") + """ }],
          [600, () => { $('.smv-log').click(); $('.smv-logback').click(); $('.smv-branchno').click(); result.openAfterBack = !$('.smv-logview').hidden;
                        $$('.smv-logline')[1].querySelector('.smv-logname').click(); result.closed = $('.smv-logview').hidden; }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["openAfterBack"])
        self.assertTrue(r["closed"])

    def test_rows_without_char_fall_back_to_the_speaker(self):
        r = core_run("""[
          [0, () => { """ + self.START.replace("withHistory();", "adapter.history = () => [{speaker: 'Maya', text: 'One.'}, {speaker: 'Maya', text: 'Two.', char: false}, {speaker: 'Kai', text: 'Three.', char: true}, {speaker: 'Kai', text: 'Four.'}];").replace("__BRANCH__", "withBranch();") + """ }],
          [600, () => { $('.smv-log').click(); result.rows = $$('.smv-logline').map((row) => !!row.querySelector('.smv-logback')); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["rows"], [True, False, True, False])


class ReadingSettings(unittest.TestCase):
    """Part 2, task 2B: text speed, AUTO delay and text size, saved in localStorage['smv-read']."""
    LONG = "abcdefghi " * 20

    @staticmethod
    def preset(read):
        return "" if read is None else "localStorage.setItem('smv-read', " + json.dumps(read) + ");"

    def typed(self, read, hosted=False):  # how many letters are on screen 300 ms after the first one
        lines = "lines: [{kind: 'speech', text: '" + self.LONG + "'}]"
        start = ("__HOSTED__ msg = {id: 'm1', speaker: 'Mara', " + lines + "}; window.c = hosted(); c.start();").replace("__HOSTED__", HOSTED) if hosted else (
            "msg = {id: 'm1', speaker: 'Maya', text: '', avatarUrl: '', " + lines + "}; core.start();")
        r = core_run("""[
          [0, () => { """ + self.preset(read) + start + """
                      const watch = setInterval(() => { if (text()) { clearInterval(watch); setTimeout(() => { result.n = text().length; }, 300); } }, 5); }],
          [3000, () => {}],
        ]""")
        self.assertEqual(r["errors"], [])
        return r["n"]

    def test_text_speed(self):
        n = {k: self.typed(v) for k, v in [("default", None), ("slow", '{"speed":"slow"}'), ("normal", '{"speed":"normal"}'), ("fast", '{"speed":"fast"}'), ("instant", '{"speed":"instant"}')]}
        self.assertEqual(n["instant"], len(self.LONG))  # the whole line in the first tick
        self.assertLess(n["slow"], n["normal"])
        self.assertLess(n["normal"], n["fast"])
        self.assertLess(n["fast"], len(self.LONG))
        self.assertEqual(n["default"], n["normal"])

    def shown_after_auto(self, read):  # what is on screen 1000 ms after AUTO was switched on at the end of a 4-letter line
        r = core_run("""[
          [0, () => { """ + self.preset(read) + """
                      msg = {id: 'm1', speaker: 'Maya', text: '', avatarUrl: '', lines: [{kind: 'speech', text: 'Four'}, {kind: 'speech', text: 'Second line here.'}]}; core.start();
                      const watch = setInterval(() => { if (text() === 'Four') { clearInterval(watch); $('.smv-auto').click(); setTimeout(() => { result.text = text(); }, 1000); } }, 5); }],
          [3000, () => {}],
        ]""")
        self.assertEqual(r["errors"], [])
        return r["text"]

    def test_auto_delay(self):
        self.assertTrue(self.shown_after_auto('{"delay":"short"}').startswith("S"))  # 0.5 x 1300 ms: the next line is already showing
        self.assertEqual(self.shown_after_auto('{"delay":"normal"}'), "Four")
        self.assertEqual(self.shown_after_auto('{"delay":"long"}'), "Four")

    def sizes(self, read):
        r = core_run("""[
          [0, () => { """ + self.preset(read) + """ msg = {id: 'm1', speaker: 'Maya', text: 'Hello there, friend.', avatarUrl: ''}; core.start(); }],
          [600, () => { result.fs = $('.smv-panel').style.getPropertyValue('--smv-fs');
                        result.box = parseFloat(getComputedStyle($('.smv-box')).fontSize); result.bar = parseFloat(getComputedStyle($('.smv-bar')).fontSize); }],
        ]""")
        self.assertEqual(r["errors"], [])
        return r

    def test_text_size(self):
        normal, large, small = self.sizes(None), self.sizes('{"size":"large"}'), self.sizes('{"size":"small"}')
        self.assertEqual((small["fs"], normal["fs"], large["fs"]), ("0.85", "1", "1.25"))
        for key in ("box", "bar"):
            self.assertLess(small[key], normal[key])
            self.assertLess(normal[key], large[key])

    def test_settings_saved_from_the_card_and_bad_json_gives_defaults(self):
        card = """const row = (label) => $$('.smv-helpgroup').find((g) => g.querySelector('.smv-helphead').textContent === label);
                  const active = () => ['Text speed', 'AUTO delay', 'Text size'].map((l) => [...row(l).querySelectorAll('.smv-opt.smv-active')].map((b) => b.textContent));"""
        r = core_run("""[
          [0, () => { localStorage.setItem('smv-tour-done', '1'); msg = {id: 'm1', speaker: 'Maya', text: 'Hello there, friend.', avatarUrl: ''}; core.start(); }],
          [400, () => { """ + card + """ $('.smv-help').click();
                        result.heads = $$('.smv-helpview .smv-helphead').map((h) => h.textContent); result.before = active();
                        btn(row('Text speed'), 'Slow').click(); btn(row('AUTO delay'), 'Long').click(); btn(row('Text size'), 'Large').click();
                        result.saved = JSON.parse(localStorage.getItem('smv-read')); result.after = active();
                        result.fs = $('.smv-panel').style.getPropertyValue('--smv-fs'); }],
        ]""")
        self.assertEqual(r["errors"], [])
        for label in ("Reading", "Text speed", "AUTO delay", "Text size"):
            self.assertIn(label, r["heads"])
        self.assertEqual(r["before"], [["Normal"], ["Normal"], ["Normal"]])
        self.assertEqual(r["saved"], {"speed": "slow", "delay": "long", "size": "large"})
        self.assertEqual(r["after"], [["Slow"], ["Long"], ["Large"]])
        self.assertEqual(r["fs"], "1.25")  # applied at once
        for bad in ('{oops', 'null', '"slow"', '{"speed":"warp","delay":7,"size":"huge"}'):
            r = core_run("""[
              [0, () => { localStorage.setItem('smv-tour-done', '1'); """ + self.preset(bad) + """
                          msg = {id: 'm1', speaker: 'Maya', text: 'Hello there, friend.', avatarUrl: ''}; core.start(); }],
              [600, () => { """ + card + """ $('.smv-help').click(); result.active = active(); result.fs = $('.smv-panel').style.getPropertyValue('--smv-fs'); result.text = text(); }],
            ]""")
            self.assertEqual(r["errors"], [], bad)
            self.assertEqual(r["active"], [["Normal"], ["Normal"], ["Normal"]], bad)
            self.assertEqual((r["fs"], r["text"]), ("1", "Hello there, friend."), bad)
        # letters typed in a fixed wall-clock time: a busy machine shifts the count by a letter or two
        self.assertAlmostEqual(self.typed('{oops'), self.typed(None), delta=2)  # unreadable: the normal speed

    def test_help_lists_reading_after_the_dot(self):
        r = core_run("""[[0, () => { result.ids = createSceneCore.help.controls.map((c) => c.id); result.reading = createSceneCore.help.controls.find((c) => c.id === 'reading'); }]]""")
        self.assertEqual(r["ids"][r["ids"].index("dot") + 1], "reading")
        self.assertEqual(r["reading"], {"id": "reading", "label": "Reading", "text": "Sets the text speed, the AUTO delay and the text size."})

    def test_hosted_keeps_the_normal_speed_and_has_no_card(self):
        self.assertEqual(self.typed('{"speed":"instant","size":"large"}', hosted=True), self.typed(None, hosted=True))
        r = core_run("""[
          [0, () => { __HOSTED__ localStorage.setItem('smv-read', '{"speed":"instant","size":"large"}'); msg = {id: 'm1', speaker: 'Mara', text: 'Hello.'}; window.c = hosted(); c.start(); }],
          [800, () => { result.card = !!$('.smv-helpview'); result.fs = $('.smv-panel').style.getPropertyValue('--smv-fs'); }],
        ]""".replace("__HOSTED__", HOSTED))
        self.assertEqual(r["errors"], [])
        self.assertFalse(r["card"])
        self.assertEqual(r["fs"], "1")


class Hosted(unittest.TestCase):
    def test_hosted_log_has_no_go_back_here(self):
        r = core_run("""[
          [0, () => { __HOSTED__ msg = {id: 'm1', speaker: 'Mara', text: 'Hello.'};
                      window.c = hosted({history: () => [{speaker: 'Mara', text: 'Hello.', char: true}], branch: async () => ({ok: true}), canBranch: () => true}); c.start(); }],
          [800, () => { $('.smv-log').click(); result.rows = $$('.smv-logline').length; result.back = $$('.smv-logback').length; }],
        ]""".replace("__HOSTED__", HOSTED))
        self.assertEqual(r["errors"], [])
        self.assertEqual((r["rows"], r["back"]), (1, 0))

    def test_hosted_core_has_none_of_the_new_controls(self):
        r = core_run("""[
          [0, () => { __HOSTED__ msg = {id: 'm1', speaker: 'Mara', text: 'Hello.'};
                      window.c = hosted({send: (t) => typed.push(t)}); c.start(); }],
          [800, () => { result.controls = ['.smv-strip', '.smv-choices', '.smv-chapcard', '.smv-act', '.smv-placesview', '.smv-help', '.smv-helpview', '.smv-tour'].map((q) => !!$(q));
                        document.body.dispatchEvent(new KeyboardEvent('keydown', {key: '1', bubbles: true}));
                        result.typed = typed.slice(); result.reqs = reqs.length; result.text = text(); }],
        ]""".replace("__HOSTED__", HOSTED))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["controls"], [False] * 8)
        self.assertEqual(r["typed"], [])
        self.assertEqual(r["reqs"], 0)
        self.assertEqual(r["text"], "Hello.")


if __name__ == "__main__":
    unittest.main()

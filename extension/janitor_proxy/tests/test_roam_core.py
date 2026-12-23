"""Free roam: EXPLORE in ACT and on the MAP, and the roam screen (scene_core/roam.js) opened by the core, in headless Chrome.

    python -m unittest discover -s extension/janitor_proxy/tests -p test_roam_core.py
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_scene_core import core_run

SETUP = """
  withHistory(); story(MAP);
  const place = (id, name, links, ready) => ({id, name, look: '', links, out: id === 'a1.hall', picture: ready ? 'ready' : 'queued', seen: false, url: ready ? ROOM : null});
  window.ROAMV = (ready) => ({areas: {a1: {id: 'a1', name: 'House', entrance: 'a1.hall', places: {
    'a1.hall': place('a1.hall', 'Hall', {north: 'a1.kitchen', east: 'a1.garden'}, true),
    'a1.kitchen': place('a1.kitchen', 'Kitchen', {south: 'a1.hall'}, true),
    'a1.garden': place('a1.garden', 'Garden', {west: 'a1.hall'}, ready)}}}, here: 'a1.hall', people: [], ready});
  window.roamAnswer = ROAMV(true);
  const before = adapter.request;
  adapter.request = async (q) => { if (q.url.endsWith('/v1/scene/roam')) { reqs.push(q); return {status: 200, text: JSON.stringify(roamAnswer)}; } return before(q); };
  window.roams = () => reqs.filter((q) => q.url.endsWith('/v1/scene/roam')).map((q) => JSON.parse(q.body).here);
  window.key = (k) => document.dispatchEvent(new KeyboardEvent('keydown', {key: k, code: k === ' ' ? 'Space' : k, bubbles: true}));
  msg = {id: 'm1', speaker: 'Maya', text: '', avatarUrl: '', lines: [{kind: 'speech', text: 'First line.'}, {kind: 'speech', text: 'Second line.'}]};
  core.start();
"""


class Explore(unittest.TestCase):
    def test_explore_needs_the_bridge_model(self):
        r = core_run("""[
          [0, () => { __SETUP__ story({...MAP, scenes: []}); }],
          [700, () => { $('.smv-act').click(); const b = $('.smv-actmenu .smv-explore'); result.act = [b.disabled, b.title]; }],
          [300, () => { $('.smv-act').click(); $('.smv-mapbtn').click(); }],
          [500, () => { const b = $('.smv-mapview .smv-explore'); result.map = [!!b, b && b.disabled]; }],
        ]""".replace("__SETUP__", SETUP))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["act"], [True, "Free roam needs the bridge model"])
        self.assertEqual(r["map"], [True, True])

    def test_explore_waits_for_painted_rooms(self):
        r = core_run("""[
          [0, () => { __SETUP__ roamAnswer = ROAMV(false); roamAnswer.ready = false; roamAnswer.areas.a1.places['a1.kitchen'].picture = 'queued'; }],
          [700, () => { $('.smv-act').click(); }],
          [300, () => { const b = $('.smv-actmenu .smv-explore'); result.act = [b.disabled, b.title]; b.click(); result.open = !!$('.smv-roam'); }],
        ]""".replace("__SETUP__", SETUP))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["act"], [True, "The rooms are still being painted: 1 of 3 rooms ready"])
        self.assertFalse(r["open"])

    def test_explore_opens_the_roam_screen_and_walking_sends_nothing(self):
        r = core_run("""[
          [0, () => { __SETUP__ }],
          [700, () => { $('.smv-act').click(); }],
          [300, () => { const b = $('.smv-actmenu .smv-explore'); result.enabled = !b.disabled; b.click();
                        result.open = [!!$('.smv-roam'), $('.smv-actmenu').hidden]; result.text = text(); key(' '); }],
          [300, () => { result.textAfterSpace = text(); key('ArrowUp'); }],
          [400, () => { result.roams = roams(); result.sent = sent.slice();
                        [...$('.smv-roam').querySelectorAll('button')].find((b) => b.textContent === 'BACK TO STORY').click(); }],
          [200, () => { result.closed = !$('.smv-roam'); key(' '); }],
          [300, () => { result.textAfterBack = text(); }],
        ]""".replace("__SETUP__", SETUP))
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["enabled"])
        self.assertEqual(r["open"], [True, True])
        self.assertEqual(r["textAfterSpace"], r["text"])  # the core's Space waits while roaming
        self.assertIn("a1.kitchen", r["roams"])           # ArrowUp walked north along the link
        self.assertEqual(r["sent"], [])                   # walking adds nothing to the chat
        self.assertTrue(r["closed"])
        self.assertNotEqual(r["textAfterBack"], r["text"])  # back in the story, Space reads on again

    def test_explore_lights_up_while_the_act_menu_stays_open(self):
        r = core_run("""[
          [0, () => { __SETUP__ roamAnswer = ROAMV(false); roamAnswer.ready = false; roamAnswer.areas.a1.places['a1.kitchen'].picture = 'queued'; }],
          [700, () => { $('.smv-act').click(); }],
          [300, () => { const b = $('.smv-actmenu .smv-explore'); result.before = [b.disabled, b.title]; roamAnswer = ROAMV(true); }],
          [9000, () => { const b = $('.smv-actmenu .smv-explore'); result.after = [b.disabled, b.title, $('.smv-actmenu').hidden]; }],
        ]""".replace("__SETUP__", SETUP))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["before"], [True, "The rooms are still being painted: 1 of 3 rooms ready"])
        self.assertEqual(r["after"], [False, "Walk room to room in this place", False])

    def test_explore_on_the_map_lights_up_too(self):
        r = core_run("""[
          [0, () => { __SETUP__ roamAnswer = ROAMV(false); roamAnswer.ready = false; }],
          [700, () => { $('.smv-mapbtn').click(); }],
          [300, () => { const b = $('.smv-mapview .smv-explore'); result.before = [!!b, b && b.disabled]; roamAnswer = ROAMV(true); }],
          [9000, () => { const b = $('.smv-mapview .smv-explore'); result.after = [b.disabled, b.title, $('.smv-mapview').hidden]; }],
        ]""".replace("__SETUP__", SETUP))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["before"], [True, True])
        self.assertEqual(r["after"], [False, "Walk room to room in this place", False])

    def test_no_poll_while_menus_are_closed_or_when_ready(self):
        r = core_run("""[
          [0, () => { __SETUP__ roamAnswer = ROAMV(false); roamAnswer.ready = false; window.n = () => reqs.filter((q) => q.url.endsWith('/v1/scene/roam')).length; }],
          [1500, () => { result.closedStart = n(); }],
          [9000, () => { result.closedEnd = n(); $('.smv-act').click(); }],
          [400, () => { result.opened = n(); roamAnswer = ROAMV(true); }],
          [9000, () => { result.readyAt = n(); }],
          [9000, () => { result.readyEnd = n(); roamAnswer = {on: false}; $('.smv-act').click(); $('.smv-act').click(); }],
          [400, () => { result.offAt = n(); }],
          [9000, () => { result.offEnd = n(); }],
        ]""".replace("__SETUP__", SETUP))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["closedEnd"], r["closedStart"])   # both menus closed: no request
        self.assertEqual(r["readyEnd"], r["readyAt"])        # ready: the poll stopped by itself
        self.assertEqual(r["offEnd"], r["offAt"])            # {on:false}: nothing to wait for
        self.assertGreater(r["readyAt"], r["opened"])        # it did ask while the menu was open and not ready


PERSON = """
  roamAnswer.people = [{name: 'Mira', place: 'a1.hall', sprite: null, bang: null, follows: false}];
  window.inRoam = (t) => [...$('.smv-roam').querySelectorAll('*')].find((e) => e.textContent === t && !e.children.length);
  window.explore = () => { $('.smv-act').click(); setTimeout(() => $('.smv-actmenu .smv-explore').click(), 300); };
"""


class People(unittest.TestCase):
    def test_talk_sends_exact_line(self):
        r = core_run("""[
          [0, () => { __SETUP__ __PERSON__ }],
          [700, () => { explore(); }],
          [700, () => { inRoam('Mira').click(); }],
          [200, () => { inRoam('Talk').click(); }],
          [300, () => { result.sent = sent.slice(); result.closed = !$('.smv-roam'); }],
        ]""".replace("__SETUP__", SETUP).replace("__PERSON__", PERSON))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["sent"], ["I find Mira in the hall and say hello."])
        self.assertTrue(r["closed"])

    def test_come_along_and_greet_send_nothing(self):
        r = core_run("""[
          [0, () => { __SETUP__ __PERSON__ }],
          [700, () => { explore(); }],
          [700, () => { inRoam('Mira').click(); }],
          [200, () => { inRoam('Greet and walk on').click(); }],
          [200, () => { result.menuGone = !inRoam('Talk'); inRoam('Mira').click(); }],
          [200, () => { inRoam('Ask to come along').click(); }],
          [400, () => { result.follow = reqs.filter((q) => q.url.endsWith('/v1/scene/roam')).map((q) => JSON.parse(q.body).followers).filter(Boolean);
                        result.sent = sent.slice(); }],
        ]""".replace("__SETUP__", SETUP).replace("__PERSON__", PERSON))
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["menuGone"])
        self.assertEqual(r["follow"], [["Mira"]])
        self.assertEqual(r["sent"], [])

    def test_talk_drops_a_leading_the_from_the_place(self):
        r = core_run("""[
          [0, () => { __SETUP__ __PERSON__ roamAnswer.areas.a1.places['a1.hall'].name = 'The Old Hall'; }],
          [700, () => { explore(); }],
          [700, () => { inRoam('Mira').click(); }],
          [200, () => { inRoam('Talk').click(); }],
          [300, () => { result.sent = sent.slice(); }],
        ]""".replace("__SETUP__", SETUP).replace("__PERSON__", PERSON))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["sent"], ["I find Mira in the old hall and say hello."])

    def test_talk_waits_while_a_reply_is_pending(self):
        r = core_run("""[
          [0, () => { __SETUP__ __PERSON__ }],
          [700, () => { explore(); }],
          [700, () => { $('.smv-in').value = 'Hi'; $('.smv-send').click(); }],
          [200, () => { result.waiting = $('.smv-in').disabled; inRoam('Mira').click(); }],
          [200, () => { inRoam('Talk').click(); }],
          [300, () => { result.sent = sent.slice(); result.open = !!$('.smv-roam');
                        const n = $('.smv-roam .smv-roam-note'); result.note = n && n.textContent; }],
        ]""".replace("__SETUP__", SETUP).replace("__PERSON__", PERSON))
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["waiting"])
        self.assertEqual(r["sent"], ["Hi"])  # Talk added nothing to the chat
        self.assertTrue(r["open"])
        self.assertEqual(r["note"], "Not done: wait for the reply first")


class Pictures(unittest.TestCase):
    def test_a_failed_room_says_could_not_paint_and_a_queued_one_still_says_painting(self):
        r = core_run("""[
          [0, () => { __SETUP__ const ps = roamAnswer.areas.a1.places;
                      ps['a1.kitchen'].picture = 'queued'; ps['a1.kitchen'].url = null;
                      ps['a1.garden'].picture = 'failed'; ps['a1.garden'].url = null; }],
          [700, () => { $('.smv-act').click(); }],
          [300, () => { $('.smv-actmenu .smv-explore').click(); }],
          [500, () => { const r = $('.smv-roam'); const bs = [...r.querySelectorAll('button')];
                        result.dirs = bs.filter((b) => /^[↑→]/.test(b.textContent)).map((b) => [b.textContent, b.disabled, b.title]);
                        bs.find((b) => b.textContent === 'MAP').click(); }],
          [200, () => { result.map = [...$('.smv-roam-map').querySelectorAll('button')].map((b) => b.textContent); }],
        ]""".replace("__SETUP__", SETUP))
        self.assertEqual(r["errors"], [])
        dirs = {d[0]: d for d in r["dirs"]}
        self.assertEqual(sorted(dirs), ["↑ painting", "→ could not paint"])
        self.assertTrue(dirs["→ could not paint"][1])
        self.assertNotIn("being painted", dirs["→ could not paint"][2])
        self.assertIn("being painted", dirs["↑ painting"][2])
        self.assertIn("Kitchen (painting)", r["map"])
        self.assertIn("Garden (could not paint)", r["map"])

    def test_the_room_text_says_could_not_paint_for_a_failed_room(self):
        r = core_run("""[
          [0, () => { __SETUP__ const ps = roamAnswer.areas.a1.places;
                      ps['a1.garden'].picture = 'failed'; ps['a1.garden'].url = null; roamAnswer.here = 'a1.garden'; }],
          [700, () => { $('.smv-act').click(); }],
          [300, () => { $('.smv-actmenu .smv-explore').click(); }],
          [500, () => { result.text = $('.smv-roam .smv-roam-paint').textContent; result.pic = !!$('.smv-roam-pic'); }],
        ]""".replace("__SETUP__", SETUP))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["text"], "Could not paint this room")
        self.assertFalse(r["pic"])

    def test_a_room_picture_that_will_not_load_says_picture_missing(self):
        r = core_run("""[
          [0, () => { __SETUP__ roamAnswer.areas.a1.places['a1.hall'].url = 'data:image/png;base64,AAAA'; }],
          [700, () => { $('.smv-act').click(); }],
          [300, () => { $('.smv-actmenu .smv-explore').click(); }],
          [800, () => { const p = $('.smv-roam .smv-roam-paint'); result.text = p && p.textContent; result.pic = !!$('.smv-roam-pic'); }],
        ]""".replace("__SETUP__", SETUP))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["text"], "picture missing")
        self.assertFalse(r["pic"])


TRAVEL = """
  window.TRAV = (state, to) => { const v = ROAMV(true); v.areas.a1.exits = [{name: 'Street', to: to || null, state}];
    if (to) v.areas.a2 = {id: 'a2', name: 'Main Street', entrance: 'a2.street', exits: [{name: 'House', to: 'a1', state: 'ready'}], places: {
      'a2.street': {...place('a2.street', 'Street', {north: 'a2.park'}, true), out: true}, 'a2.park': place('a2.park', 'Park', {south: 'a2.street'}, true)}};
    return v; };
  window.exitBtn = (t) => [...($('.smv-roam-exits') ? $('.smv-roam-exits').querySelectorAll('button') : [])].find((b) => b.textContent.startsWith(t));
  window.explore = () => { $('.smv-act').click(); setTimeout(() => $('.smv-actmenu .smv-explore').click(), 300); };
  window.roamBodies = () => reqs.filter((q) => q.url.endsWith('/v1/scene/roam')).map((q) => JSON.parse(q.body));
"""


class Travel(unittest.TestCase):
    def run_steps(self, first, steps):
        script = "[[0, () => { __SETUP__ __TRAVEL__ " + first + " }],\n" + steps + "]"
        return core_run(script.replace("__SETUP__", SETUP).replace("__TRAVEL__", TRAVEL))

    def test_exit_buttons_only_at_the_entrance(self):
        r = self.run_steps("roamAnswer = TRAV('new');", """
          [700, () => { explore(); }],
          [700, () => { result.hall = [!!exitBtn('Street'), $('.smv-roam-exits') && $('.smv-roam-exits').children.length]; key('ArrowUp'); }],
          [500, () => { result.kitchen = !$('.smv-roam-exits'); }],""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["hall"], [True, 1])
        self.assertTrue(r["kitchen"])

    def test_new_exit_click_sends_go_and_shows_writing(self):
        r = self.run_steps("roamAnswer = TRAV('new');", """
          [700, () => { explore(); }],
          [700, () => { roamAnswer = TRAV('writing'); exitBtn('Street').click(); const b = exitBtn('Street'); result.now = [b.textContent, b.disabled]; }],
          [400, () => { const b = exitBtn('Street'); result.after = [b.textContent, b.disabled];
                        result.go = roamBodies().map((x) => x.go).filter(Boolean); result.sent = sent.slice(); }],""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["now"], ["Street (writing...)", True])
        self.assertEqual(r["after"], ["Street (writing...)", True])
        self.assertEqual(r["go"], [{"area": "a1", "exit": 0}])
        self.assertEqual(r["sent"], [])

    def test_a_rejected_go_restores_the_exit(self):
        r = self.run_steps("""roamAnswer = TRAV('new');
          const prev = adapter.request;
          adapter.request = async (q) => { if (q.url.endsWith('/v1/scene/roam') && JSON.parse(q.body).go) throw new Error('down'); return prev(q); };""", """
          [700, () => { explore(); }],
          [700, () => { exitBtn('Street').click(); }],
          [150, () => { const b = exitBtn('Street'); result.after = [b.textContent, b.disabled]; result.msg = $('.smv-roam').textContent.includes('Not done'); }],""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["after"], ["Street", False])
        self.assertTrue(r["msg"])

    def test_ready_exit_moves_to_the_other_areas_entrance(self):
        r = self.run_steps("roamAnswer = TRAV('ready', 'a2');", """
          [700, () => { explore(); }],
          [700, () => { exitBtn('Street').click(); result.title = $('.smv-roam-name').textContent; }],
          [400, () => { const b = roamBodies(); result.last = b[b.length - 1]; result.sent = sent.slice(); result.arrows = [...$('.smv-roam').querySelectorAll('button')].map((x) => x.textContent); }],""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["title"], "Street")
        self.assertEqual(r["last"]["here"], "a2.street")
        self.assertNotIn("go", r["last"])
        self.assertEqual(r["sent"], [])
        self.assertIn("\u2191 Park", r["arrows"])

    def test_back_exit_returns_to_the_first_area(self):
        r = self.run_steps("roamAnswer = TRAV('ready', 'a2'); roamAnswer.here = 'a2.street';", """
          [700, () => { explore(); }],
          [700, () => { result.name = $('.smv-roam-name').textContent; exitBtn('House').click(); result.title = $('.smv-roam-name').textContent; }],
          [400, () => { const b = roamBodies(); result.last = b[b.length - 1]; }],""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["name"], "Street")
        self.assertEqual(r["title"], "Hall")
        self.assertEqual(r["last"]["here"], "a1.hall")
        self.assertNotIn("go", r["last"])

    def test_exit_disabled_while_painting_or_full(self):
        r = self.run_steps("roamAnswer = TRAV('painting', 'a2'); roamAnswer.areas.a1.exits.push({name: 'Beach', to: null, state: 'full'});", """
          [700, () => { explore(); }],
          [700, () => { result.btns = [...$('.smv-roam-exits').querySelectorAll('button')].map((b) => [b.textContent, b.disabled, !!b.title]);
                        exitBtn('Street').click(); exitBtn('No room').click(); }],
          [400, () => { result.go = roamBodies().map((x) => x.go).filter(Boolean); }],""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["btns"], [["Street (painting)", True, True], ["No room for more places", True, True]])
        self.assertEqual(r["go"], [])

    def test_poll_is_faster_while_an_exit_is_writing(self):
        steps = """
          [700, () => { explore(); }],
          [700, () => { window.n0 = roamBodies().length; }],
          [6000, () => { result.more = roamBodies().length - n0; }],"""
        writing = self.run_steps("roamAnswer = TRAV('writing');", steps)
        quiet = self.run_steps("roamAnswer = TRAV('new');", steps)
        self.assertEqual(writing["errors"], [])
        self.assertEqual(quiet["errors"], [])
        self.assertGreaterEqual(writing["more"], 1)  # every 5 s
        self.assertEqual(quiet["more"], 0)           # every 20 s

    def test_a_follower_comes_through_the_exit(self):
        r = self.run_steps("roamAnswer = TRAV('ready', 'a2'); roamAnswer.people = [{name: 'Mira', place: 'a1.hall', sprite: null, bang: null, follows: true}];", """
          [700, () => { explore(); }],
          [700, () => { exitBtn('Street').click(); result.title = $('.smv-roam-name').textContent;
                        result.mira = [...$('.smv-roam').querySelectorAll('.smv-roam-tag')].map((e) => e.textContent); }],""")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["title"], "Street")
        self.assertEqual(r["mira"], ["Mira"])


class Keys(unittest.TestCase):
    def test_a_name_tag_opens_its_menu_from_the_keyboard(self):
        r = core_run("""[
          [0, () => { __SETUP__ __PERSON__ }],
          [700, () => { explore(); }],
          [700, () => { const t = $('.smv-roam .smv-roam-tag'); result.attrs = [t.getAttribute('tabindex'), t.getAttribute('role')];
                        t.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); }],
          [200, () => { result.open = !!inRoam('Talk'); $('.smv-roam .smv-roam-tag').dispatchEvent(new KeyboardEvent('keydown', {key: ' ', bubbles: true})); }],
          [200, () => { result.closed = !inRoam('Talk'); }],
        ]""".replace("__SETUP__", SETUP).replace("__PERSON__", PERSON))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["attrs"], ["0", "button"])
        self.assertTrue(r["open"])
        self.assertTrue(r["closed"])

    def test_escape_typed_in_a_text_field_does_not_leave_the_roam(self):
        r = core_run("""[
          [0, () => { __SETUP__ }],
          [700, () => { $('.smv-act').click(); }],
          [300, () => { $('.smv-actmenu .smv-explore').click(); }],
          [300, () => { const esc = (t) => t.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
                        const ed = document.createElement('div'); ed.setAttribute('contenteditable', 'true'); document.body.append(ed);
                        const ta = document.createElement('textarea'); document.body.append(ta);
                        esc($('.smv-in')); esc(ta); esc(ed);
                        result.stayed = !!$('.smv-roam'); esc(document.body); }],
          [300, () => { result.left = !$('.smv-roam'); }],
        ]""".replace("__SETUP__", SETUP))
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["stayed"])
        self.assertTrue(r["left"])


class Settings(unittest.TestCase):
    def test_paint_rooms_switch_saves_and_is_posted_with_the_other_view_options(self):
        r = core_run("""[
          [0, () => { localStorage.setItem('smv-tour-done', '1'); localStorage.setItem('smv-hint', '0');
                      msg = {id: 'm1', speaker: 'Maya', text: 'Hi.', avatarUrl: ''};
                      withHistory(); story({on: false}); core.start(); }],
          [400, () => { reqs.length = 0; $('.smv-help').click();
                        const t = $$('.smv-opt').find((x) => x.textContent === 'Paint rooms in the background');
                        result.exists = !!t; result.on = t.classList.contains('smv-active');
                        t.click(); result.saved = localStorage.getItem('smv-roam-painting'); result.pressed = t.getAttribute('aria-pressed'); }],
          [100, () => { result.views = views().map((v) => JSON.parse(v[1])); }],
        ]""")
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["exists"])
        self.assertTrue(r["on"])  # the bridge paints by default
        self.assertEqual(r["saved"], "0")
        self.assertEqual(r["pressed"], "false")
        self.assertTrue(any(v.get("roam_painting") is False and v.get("hint") is False for v in r["views"]), r["views"])


if __name__ == "__main__":
    unittest.main()

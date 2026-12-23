"""Janitor chat adapter and VN text box, in headless Chrome (no npm, no network).

    python -m unittest discover -s extension/janitor_proxy/tests -p test_userscript_vn.py
"""
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_userscript_readers import FIXTURE_PLATFORM, PAGES, SCRIPT, VIEWER_TAG, run_page

CHAT = (PAGES / "janitor_chat.html").read_text(encoding="utf-8")


def js(value):
    return json.dumps(value).replace("</", "<\\/")


def adapter_results():
    html = ("<!doctype html><meta charset=utf-8><pre id=out>pending</pre>"
            f"{VIEWER_TAG}<script>"
            f"const chat = {js(CHAT)};"
            """
            const parse = () => new DOMParser().parseFromString(chat, 'text/html');
            const last = parse();
            const withUser = parse();
            const anyLi = withUser.querySelector('li[class*="_messageDisplayWrapper_"]');
            const user = withUser.createElement('li');
            user.className = anyLi.className;
            user.innerHTML = '<div class="_messageBody_x"><div class="_nameText_x">Kai</div><p>hi</p></div>';
            anyLi.parentElement.parentElement.append(user);
            const firstOnly = parse();
            [...firstOnly.querySelectorAll('li[class*="_messageDisplayWrapper_"]')].slice(1).forEach((li) => li.remove());
            const r = smReaders.readJanitorChat;
            document.getElementById('out').textContent = JSON.stringify({
              last: r(last), withUser: r(withUser), firstOnly: r(firstOnly),
              empty: r(new DOMParser().parseFromString('<p>x</p>', 'text/html'))});
            </script>""")
    return run_page(html)


def box_run(timeline, pre=""):
    """Chat markup from the fixture, then the real script, then a timeline of steps (ms, js) that fills `result`."""
    html = ("<!doctype html><meta charset=utf-8><pre id=out>pending</pre><textarea id=reply></textarea>"
            f"<script>const chat = new DOMParser().parseFromString({js(CHAT)}, 'text/html');"
            "document.body.append(document.importNode(chat.querySelector('[class*=\"_messagesWrapper_\"]'), true));"
            "</script>"
            f"<script>{FIXTURE_PLATFORM}{pre}</script><script src='{SCRIPT.as_uri()}'></script><script>"
            """
            const result = {};
            const text = () => document.querySelector('.smv-text').textContent;
            const name = () => document.querySelector('.smv-name');
            const lastP = () => document.querySelector('[class*="_botChoicesSlider_"] li p');  // swipe 1, the one on screen
            const lines = () => smReaders.readJanitorChat(document).lines;
            const space = (el) => el.dispatchEvent(new KeyboardEvent('keydown', {key: ' ', code: 'Space', bubbles: true}));
            const steps = """ + timeline + """;
            let at = 0;
            for (const [ms, fn] of steps) { at += ms; setTimeout(fn, at); }
            setTimeout(() => { document.getElementById('out').textContent = JSON.stringify(result); }, at + 50);
            </script>""")
    return run_page(html, budget=40000)


class JanitorAdapter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = adapter_results()

    def test_janitor_chat_last_bot_message(self):
        last = self.r["last"]
        self.assertEqual(last["speaker"], "Maya")
        # swipe 1 of 2 is on screen (slider at translateX(0%)); 8 paragraphs, mixed ones split by kind
        self.assertEqual(len(last["lines"]), 13)
        self.assertEqual([l["kind"] for l in last["lines"][:5]], ["narration", "speech", "narration", "speech", "narration"])
        self.assertTrue(last["lines"][0]["text"].startswith("Maya looks up from the chain"))
        self.assertTrue(last["lines"][1]["text"].startswith("\"Oh, nice work."))
        self.assertTrue(last["lines"][4]["text"].startswith("She walks around the stand"))
        thought = self.r["firstOnly"]["lines"][2]
        self.assertEqual(thought["kind"], "thought")
        self.assertTrue(thought["text"].startswith("I should smile less."))

    def test_user_message_after_bot_is_ignored(self):
        self.assertEqual(self.r["withUser"], self.r["last"])

    def test_reads_the_swipe_on_screen(self):
        swipes = (PAGES / "janitor_chat_swipes.html").read_text(encoding="utf-8")
        r = run_page("<!doctype html><meta charset=utf-8><pre id=out>pending</pre>"
                     f"{VIEWER_TAG}<script>"
                     f"const d = new DOMParser().parseFromString({js(swipes)}, 'text/html');"
                     """
                     const shown = smReaders.readJanitorChat(d);  // slider at translateX(-300%): swipe 4 of 8
                     d.querySelector('[class*="_botChoicesSlider_"]').style.transform = 'translateX(-100%)';
                     document.getElementById('out').textContent = JSON.stringify({shown, second: smReaders.readJanitorChat(d)});
                     </script>""")
        self.assertEqual(r["shown"]["speaker"], "Odette")
        self.assertTrue(r["shown"]["lines"][0]["text"].startswith("The shop is closing."))
        self.assertTrue(r["second"]["lines"][0]["text"].startswith("The back room is quiet"))

    def test_mixed_paragraph_splits_into_kinds(self):
        # Action, speech and thought inside one paragraph become separate lines.
        body = ('<li class="_messageDisplayWrapper_x"><img alt="Character Icon"><div class="_messageBody_x">'
                '<p><em>She smiles.</em> "Welcome home." <strong>He looks tired.</strong>, '
                '<em>she adds</em></p></div></li>')
        r = run_page("<!doctype html><meta charset=utf-8><pre id=out>pending</pre>"
                     f"{VIEWER_TAG}<script>"
                     f"const d = new DOMParser().parseFromString({js(body)}, 'text/html');"
                     "document.getElementById('out').textContent = JSON.stringify(smReaders.readJanitorChat(d).lines);"
                     "</script>")
        self.assertEqual([(l["kind"], l["text"]) for l in r], [
            ("narration", "She smiles."), ("speech", '"Welcome home."'),
            ("thought", "He looks tired.,"), ("narration", "she adds")])

    def test_no_bot_message_gives_null(self):
        self.assertIsNone(self.r["empty"])


class JanitorHistory(unittest.TestCase):
    def history(self, page):
        html = (PAGES / page).read_text(encoding="utf-8")
        return run_page("<!doctype html><meta charset=utf-8><pre id=out>pending</pre>"
                        f"{VIEWER_TAG}<script>"
                        f"const d = new DOMParser().parseFromString({js(html)}, 'text/html');"
                        """
                        const wrappers = [...d.querySelectorAll('li[class*="_messageDisplayWrapper_"]')];
                        const sliders = [...d.querySelectorAll('[class*="_botChoicesSlider_"]')];
                        const hidden = sliders.reduce((n, s) => n + s.children.length - 1, 0);
                        document.getElementById('out').textContent = JSON.stringify({
                          h: smReaders.readJanitorHistory(d), wrappers: wrappers.length, hidden,
                          first: smReaders.readJanitorChat(d).lines[0].text,
                          names: wrappers.filter((li) => !li.closest('[class*="_botChoicesSlider_"]')).map((li) => li.querySelector('[class*="_nameText_"]').textContent.trim()),
                          slider: sliders.map((s) => s.children.length)});
                        </script>""")

    def test_history_reads_all_messages_in_order(self):
        r = self.history("janitor_chat.html")
        self.assertEqual(len(r["h"]), r["wrappers"] - r["hidden"])
        self.assertEqual([e["speaker"] for e in r["h"]][:len(r["names"])], r["names"])
        self.assertIn(r["first"], r["h"][-1]["text"])
        self.assertTrue(all(e["text"] and "  " not in e["text"] for e in r["h"]))

    def test_history_takes_only_the_shown_swipe(self):
        r = self.history("janitor_chat_swipes.html")
        self.assertEqual(len(r["h"]), r["wrappers"] - (r["slider"][0] - 1))
        self.assertIn(r["first"], r["h"][-1]["text"])

    def test_history_is_capped_at_200(self):
        r = run_page("<!doctype html><meta charset=utf-8><pre id=out>pending</pre>"
                     f"{VIEWER_TAG}<script>"
                     """
                     const body = '<ul>' + Array.from({length: 250}, (_, i) =>
                       `<li class="_messageDisplayWrapper_x"><div class="_nameText_x">N${i}</div><div class="_messageBody_x"><p>t${i}</p></div></li>`).join('') + '</ul>';
                     const d = new DOMParser().parseFromString(body, 'text/html');
                     const h = smReaders.readJanitorHistory(d);
                     document.getElementById('out').textContent = JSON.stringify([h.length, h[0], h[199]]);
                     </script>""")
        self.assertEqual(r, [200, {"speaker": "N50", "text": "t50", "char": False}, {"speaker": "N249", "text": "t249", "char": False}])

    def test_history_marks_character_rows(self):
        r = run_page("<!doctype html><meta charset=utf-8><pre id=out>pending</pre>"
                     f"{VIEWER_TAG}<script>"
                     """
                     const body = '<ul><li class="_messageDisplayWrapper_x"><div class="_nameText_x">Mira</div><div class="_messageBody_x"><p>Hello.</p></div><img alt="Character Icon"></li>'
                       + '<li class="_messageDisplayWrapper_x"><div class="_nameText_x">Kai</div><div class="_messageBody_x"><p>Hi.</p></div></li></ul>';
                     const h = smReaders.readJanitorHistory(new DOMParser().parseFromString(body, 'text/html'));
                     document.getElementById('out').textContent = JSON.stringify(h.map((e) => [e.speaker, e.char]));
                     </script>""")
        self.assertEqual(r, [["Mira", True], ["Kai", False]])

    def test_adapter_history_and_no_settings(self):
        r = box_run("""[[500, () => { const a = smReaders.adapter; result.n = a.history().length; result.set = typeof a.openSettings; }]]""")
        self.assertGreater(r["n"], 1)
        self.assertEqual(r["set"], "undefined")


class VNBox(unittest.TestCase):
    def test_box_plays_lines(self):
        r = box_run("""[
          [1000, () => { result.early = text(); result.panelShown = !document.querySelector('.smv-panel').hidden; }],
          [9000, () => { result.line1 = text(); result.want1 = lines()[0].text; result.name1Hidden = name().hidden;
                         result.kind1 = document.querySelector('.smv-text').className; }],
          [100, () => document.querySelector('.smv-box').click()],
          [100, () => { result.typing2 = text(); result.name2 = name().textContent; result.name2Hidden = name().hidden; }],
          [50, () => document.querySelector('.smv-box').click()],
          [50, () => { result.line2 = text(); result.want2 = lines()[1].text; }],
        ]""")
        self.assertEqual(r["early"], "")
        self.assertEqual(r["line1"], r["want1"])
        self.assertTrue(r["name1Hidden"])
        self.assertIn("smv-narration", r["kind1"])
        self.assertTrue(r["want2"].startswith(r["typing2"]) and 0 < len(r["typing2"]) < len(r["want2"]))
        self.assertEqual(r["name2"], "Maya")
        self.assertFalse(r["name2Hidden"])
        self.assertEqual(r["line2"], r["want2"])

    def test_box_shows_without_scene_image(self):
        r = box_run("[[3000, () => { result.shown = !document.querySelector('.smv-panel').hidden; }]]")
        self.assertTrue(r["shown"])

    def test_space_in_textarea_does_not_advance(self):
        r = box_run("""[
          [9000, () => { const t = document.getElementById('reply'); t.focus(); space(t); }],
          [100, () => { result.afterTextarea = text(); result.want1 = lines()[0].text; document.activeElement.blur(); space(document.body); }],
          [100, () => { result.afterBody = text(); result.want2 = lines()[1].text; }],
          [9000, () => {
            const b = document.createElement('button'); document.body.append(b); b.focus(); space(b); b.blur();
            document.body.dispatchEvent(new KeyboardEvent('keydown', {key: ' ', code: 'Space', bubbles: true, repeat: true}));
            document.body.dispatchEvent(new KeyboardEvent('keydown', {key: ' ', code: 'Space', bubbles: true, ctrlKey: true}));
          }],
          [100, () => { result.afterIgnored = text(); }],
        ]""")
        self.assertEqual(r["afterIgnored"], r["want2"])  # button, held and Ctrl+Space leave line 2 as it was
        self.assertEqual(r["afterTextarea"], r["want1"])
        self.assertTrue(r["afterBody"] and r["want2"].startswith(r["afterBody"]))

    def test_streaming_waits_until_stable_and_regenerate_reloads(self):
        r = box_run("""[
          ...[1, 2, 3, 4, 5, 6].map((n) => [500, () => { lastP().textContent = 'Streaming chunk ' + n; }]),
          [1000, () => { result.during = text(); }],
          [5000, () => { result.after = text(); }],
          [100, () => { lastP().textContent = 'Regenerated reply.'; }],
          [6000, () => { result.regen = text(); }],
        ]""")
        self.assertEqual(r["during"], "")
        self.assertEqual(r["after"], "Streaming chunk 6")
        self.assertEqual(r["regen"], "Regenerated reply.")


def controls_run(timeline):
    """Janitor's real send box, send button and swipe button (from the saved chat page) next to the script's adapter."""
    html = ("<!doctype html><meta charset=utf-8><pre id=out>pending</pre>"
            f"<script>const chat = new DOMParser().parseFromString({js(CHAT)}, 'text/html');"
            "document.body.append(document.importNode(chat.querySelector('[class*=\"_messagesWrapper_\"]'), true));"
            "for (const s of ['textarea[class*=\"_chatTextarea_\"]', 'button[class*=\"_sendButton_\"]', 'button[aria-label=\"Next\"]'])"
            " document.body.append(document.importNode(chat.querySelector(s), true));"
            "</script>"
            f"{VIEWER_TAG}<script>"
            """
            const result = {hits: []};
            const a = smReaders.adapter;
            const box = document.querySelector('textarea[class*="_chatTextarea_"]');
            const send = document.querySelector('button[class*="_sendButton_"]');
            box.addEventListener('input', () => { send.disabled = !box.value; });  // what Janitor's page does
            send.onclick = () => result.hits.push(['send', box.value]);
            document.querySelectorAll('button[aria-label="Next"]').forEach((b) => { b.onclick = () => result.hits.push(['next']); });
            (async () => { """ + timeline + """
              document.getElementById('out').textContent = JSON.stringify(result); })();
            </script>""")
    return run_page(html, budget=5000)


class JanitorControls(unittest.TestCase):
    def test_send_and_swipe_use_the_saved_page_controls(self):
        r = controls_run("await a.send('Hello'); await a.swipe('right'); result.rows = await a.selfTest();")
        self.assertEqual(r["hits"], [["send", "Hello"], ["next"]])
        self.assertEqual({x["name"]: x["ok"] for x in r["rows"]},
                         {"read messages": True, "find send box": True, "find swipe buttons": True, "find regenerate control": True})

    def test_regenerate_clicks_the_last_next_arrow(self):
        # Janitor has no Regenerate control: the newest reply's Next arrow generates a new one
        r = controls_run("for (const id of ['first', 'newest']) { const b = document.createElement('button');"
                         " b.className = '_botChoiceButton_x'; b.setAttribute('aria-label', 'Next'); b.onclick = () => result.hits.push([id]); document.body.append(b); }"
                         "await a.regenerate();")
        self.assertEqual(r["hits"], [["newest"]])

    def test_regenerate_without_next_arrow_rejects_and_selftest_red(self):
        r = controls_run("document.querySelectorAll('button[aria-label=\"Next\"]').forEach((b) => b.remove());"
                         "result.rows = await a.selfTest(); try { await a.regenerate(); } catch (e) { result.err = e.message; }")
        self.assertFalse({x["name"]: x["ok"] for x in r["rows"]}["find regenerate control"])
        self.assertEqual(r["err"], "regenerate control not found")

    def test_missing_control_fails_selftest_and_rejects(self):
        r = controls_run("document.querySelector('textarea[class*=\"_chatTextarea_\"]').remove();"
                         "result.rows = await a.selfTest(); try { await a.send('x'); } catch (e) { result.err = e.message; }")
        self.assertFalse({x["name"]: x["ok"] for x in r["rows"]}["find send box"])
        self.assertIn("not found", r["err"])

    def test_host_chat_toggles_a_class(self):
        r = controls_run("a.hostChat(true); result.on = document.documentElement.classList.contains('smv-hide-host');"
                         "a.hostChat(false); result.off = document.documentElement.classList.contains('smv-hide-host');")
        self.assertEqual((r["on"], r["off"]), (True, False))


class StepLine(unittest.TestCase):
    def test_step_shows_while_drawing_and_picture_hides_it(self):
        r = self.run_steps("room")
        self.assertEqual(r["during"], {"hidden": False, "text": "Drawing: room…"})
        self.assertEqual(r["after"], {"hidden": True, "src": "https://proxy.invalid/img/P"})

    def test_waiting_for_the_slot_shows_picture_queued(self):
        r = self.run_steps("waiting")
        self.assertEqual(r["during"], {"hidden": False, "text": "Picture queued…"})
        self.assertEqual(r["after"], {"hidden": True, "src": "https://proxy.invalid/img/P"})

    @staticmethod
    def run_steps(step):
        # GET /v1/scene/last answers {state: "none", step: ...} while the proxy works, then the picture
        pre = (f"window.answer = {{state: 'none', reason: '', at: 0, step: '{step}'}};"
               "window.smPlatform = fixturePlatform({tunnel: 'https://proxy.invalid', key: 'k'}, "
               "d => setTimeout(() => d.onload({status: 200, responseText: JSON.stringify(answer)}), 0));")
        return box_run("""[
          [0, () => {}],
          [6000, () => { const n = document.querySelector('.smv-note'); result.during = {hidden: n.hidden, text: n.textContent};
                         window.answer = {state: 'ok', reason: '', at: Date.now() / 1000 + 1, step: '',
                                          url: 'https://proxy.invalid/img/P', layer: 'full'}; }],
          [5000, () => { result.after = {hidden: document.querySelector('.smv-note').hidden,
                                         src: document.querySelector('.smv-panel > img').getAttribute('src')}; }],
        ]""", pre)


CORE_JS = (Path(__file__).resolve().parents[2] / "scene_core" / "core.js").read_text(encoding="utf-8")  # smvFingerprint for the page (the script keeps its own copy inside)
PICK = """const a = smReaders.adapter;
          const lis = [...document.querySelectorAll('li[class*="_messageDisplayWrapper_"]')];
          const fp = (li) => smvFingerprint(li.querySelector('[class*="_messageBody_"]').textContent);
          const target = 1, mark = fp(lis[target]);
          result.unique = lis.filter((li) => fp(li) === mark).length === 1;
          result.clicked = [];
          lis.forEach((li, i) => li.querySelector('[aria-label="More actions"]').addEventListener('click', () => result.clicked.push(i)));"""


NOT_FOUND = "This reply is not in the chat on this page, even after scrolling to the top."
TOO_LONG = "Looking for this reply took too long. Scroll up in the chat and try again."


class JanitorBranch(unittest.TestCase):
    def test_janitor_branch_clicks_fork(self):
        r = box_run("""[
          [3000, async () => { """ + PICK + """
            lis[target].querySelector('[aria-label="More actions"]').addEventListener('click', () => {
              const menu = document.createElement('div');
              menu.innerHTML = '<div role="menu"><div role="menuitem" id="copy">Copy message</div><div role="menuitem" id="fork"><span>Fork into new chat</span></div></div>';
              document.body.append(menu);
              menu.querySelector('#fork').onclick = () => { result.forked = true; location.hash = 'forked-' + Math.random(); };
              menu.querySelector('#copy').onclick = () => { result.copied = true; };
            });
            result.can = a.canBranch(mark);
            result.res = await a.branch(mark);
          }],
        ]""", CORE_JS)
        self.assertTrue(r["unique"])
        self.assertIs(r["can"], True)
        self.assertEqual(r["res"], {"ok": True})
        self.assertTrue(r["forked"])
        self.assertNotIn("copied", r)
        self.assertEqual(r["clicked"], [1])  # only that message's More actions button

    def test_janitor_branch_waits_for_a_late_menu(self):
        r = box_run("""[
          [3000, () => { """ + PICK + """
            lis[target].querySelector('[aria-label="More actions"]').addEventListener('click', () => setTimeout(() => {
              const item = document.createElement('button'); item.textContent = 'Fork into new chat'; item.onclick = () => { result.forked = true; location.hash = 'late'; }; document.body.append(item); }, 700));
            a.branch(mark).then((x) => { result.res = x; });
          }],
          [1500, () => {}],
        ]""", CORE_JS)
        self.assertEqual(r["res"], {"ok": True})
        self.assertTrue(r["forked"])

    def test_janitor_branch_reports_missing_menu(self):
        # the phrase sits in page data (a script, a hidden element) but no menu opens: not a menu item
        r = box_run("""[
          [3000, () => { """ + PICK + """
            document.body.insertAdjacentHTML('beforeend', '<script type="application/json">{"menu": "Fork into new chat"}<' + '/script><div style="display:none">Fork into new chat</div>');
            a.branch(mark).then((x) => { result.res = x; });
          }],
          [2600, () => {}],
        ]""", CORE_JS)
        self.assertEqual(r["res"], {"ok": False, "reason": "Janitor's 'Fork into new chat' was not found."})
        self.assertEqual(r["clicked"], [1])

    def test_janitor_can_branch_reason(self):
        r = box_run("""[
          [3000, async () => { """ + PICK + """
            result.unknown = a.canBranch('no such mark'); result.empty = a.canBranch('');
            result.res = await a.branch('no such mark');
          }],
          [3000, () => {}],
        ]""", CORE_JS)
        self.assertIs(r["unknown"], True)  # any real mark: branch scrolls up to look for it
        self.assertEqual(r["empty"], NOT_FOUND)
        self.assertEqual(r["res"], {"ok": False, "reason": NOT_FOUND})
        self.assertEqual(r["clicked"], [])  # nothing was clicked

    # Part 2, task 2A: the reply is not on the page yet: scroll the chat to the top until Janitor loads it, then fork
    FORK_MENU = """lis[target].querySelector('[aria-label="More actions"]').addEventListener('click', () => {
              const menu = document.createElement('div');
              menu.innerHTML = '<div role="menuitem" id="fork">Fork into new chat</div>';
              document.body.append(menu);
              menu.querySelector('#fork').onclick = () => { result.forked = true; location.hash = 'forked-' + Math.random(); };
            });"""
    UNLOADED = """const list = document.querySelector('[class*="_messagesWrapper_"]');
          list.style.cssText = 'height:150px;overflow-y:auto';
          const holder = lis[target].parentElement, after = lis[target].nextSibling;
          lis[target].remove(); list.scrollTop = list.scrollHeight;
          const t0 = Date.now(), took = () => Date.now() - t0;"""

    def test_janitor_branch_scrolls_up_until_the_reply_is_loaded(self):
        r = box_run("""[
          [3000, async () => { """ + PICK + self.UNLOADED + self.FORK_MENU + """
            const watch = setInterval(() => { if (list.scrollTop === 0) { clearInterval(watch); setTimeout(() => holder.insertBefore(lis[target], after), 500); } }, 50);  // the older messages come in half a second after the list reaches the top
            result.can = a.canBranch(mark);
            result.res = await a.branch(mark);
          }],
          [3000, () => {}],
        ]""", CORE_JS)
        self.assertIs(r["can"], True)
        self.assertEqual(r["res"], {"ok": True})
        self.assertTrue(r["forked"])
        self.assertEqual(r["clicked"], [1])  # only that message's More actions button

    def test_janitor_branch_gives_up_at_the_top(self):
        r = box_run("""[
          [3000, async () => { """ + PICK + self.UNLOADED + """
            const hiding = () => document.documentElement.classList.contains('smv-hide-host');
            a.hostChat(true);
            result.res = await a.branch(mark);
            result.ms = took(); result.restored = hiding();
          }],
          [3000, () => {}],
        ]""", CORE_JS)
        self.assertEqual(r["res"], {"ok": False, "reason": NOT_FOUND})
        self.assertLess(r["ms"], 5000)
        self.assertEqual(r["clicked"], [])
        self.assertTrue(r["restored"])  # the VN screen has the chat hidden again

    def test_janitor_branch_stops_after_the_time_limit(self):
        r = box_run("""[
          [3000, async () => { """ + PICK + self.UNLOADED + """
            smReaders.searchMs = 1500;
            const grow = setInterval(() => list.prepend(lis[0].cloneNode(true)), 100);  // the list keeps getting older messages: it never reaches the top
            result.res = await a.branch(mark);
            clearInterval(grow);
            result.ms = took();
          }],
          [3000, () => {}],
        ]""", CORE_JS)
        self.assertEqual(r["res"], {"ok": False, "reason": TOO_LONG})
        self.assertGreaterEqual(r["ms"], 1500)
        self.assertLess(r["ms"], 5000)
        self.assertEqual(r["clicked"], [])

    def test_janitor_branch_second_call_is_refused(self):
        r = box_run("""[
          [3000, async () => { """ + PICK + self.UNLOADED + """
            const first = a.branch(mark);
            result.second = await a.branch(mark);
            result.first = await first;
          }],
          [3000, () => {}],
        ]""", CORE_JS)
        self.assertEqual(r["second"], {"ok": False, "reason": "Already looking for a reply."})
        self.assertEqual(r["first"], {"ok": False, "reason": NOT_FOUND})


    def test_janitor_branch_shows_the_hidden_chat_while_it_looks_for_the_menu(self):
        # the VN screen hides Janitor's message list (visibility:hidden): a menu drawn inside it is only found while the list is shown again
        r = box_run("""[
          [3000, async () => { """ + PICK + """
            a.hostChat(true);
            lis[target].querySelector('[aria-label="More actions"]').addEventListener('click', () => {
              const menu = document.createElement('div');
              menu.innerHTML = '<div role="menuitem" id="copy">Copy message</div><div role="menuitem" id="fork">Fork into new chat</div>';
              lis[target].append(menu);
              menu.querySelector('#fork').onclick = () => { result.forked = true; location.hash = 'forked-' + Math.random(); };
              menu.querySelector('#copy').onclick = () => { result.copied = true; };
            });
            const listShown = () => getComputedStyle(document.querySelector('[class*="_messagesWrapper_"]')).visibility !== 'hidden';
            result.hiddenBefore = !listShown();
            result.res = await a.branch(mark);
            result.restored = document.documentElement.classList.contains('smv-hide-host');
            result.hiddenAfter = !listShown();
          }],
          [2600, () => {}],
        ]""", CORE_JS)
        self.assertTrue(r["hiddenBefore"])  # the set-up is real: the list is hidden
        self.assertEqual(r["res"], {"ok": True})
        self.assertTrue(r["forked"])
        self.assertNotIn("copied", r)
        self.assertTrue(r["restored"])
        self.assertTrue(r["hiddenAfter"])  # the VN screen has the chat hidden again

    def test_janitor_branch_puts_the_chat_hiding_back_when_no_menu_comes(self):
        r = box_run("""[
          [3000, async () => { """ + PICK + """
            const hiding = () => document.documentElement.classList.contains('smv-hide-host');
            a.hostChat(true);
            result.res1 = await a.branch(mark); result.restored1 = hiding();
            a.hostChat(false);
            result.res2 = await a.branch(mark); result.restored2 = hiding();
          }],
          [4600, () => {}],
        ]""", CORE_JS)
        self.assertFalse(r["res1"]["ok"])
        self.assertTrue(r["restored1"])    # it was hiding before: hiding again
        self.assertFalse(r["res2"]["ok"])
        self.assertFalse(r["restored2"])   # it was not hiding before: not hiding after


    def test_janitor_branch_reports_a_fork_that_opened_no_chat(self):
        # the item was clicked but the page stays where it is (for example Janitor asks "are you sure?" behind the VN screen)
        r = box_run("""[
          [3000, async () => { """ + PICK + """
            const item = document.createElement('button'); item.textContent = 'Fork into new chat'; item.onclick = () => { result.forked = true; };
            lis[target].querySelector('[aria-label="More actions"]').addEventListener('click', () => document.body.append(item));
            result.before = location.href;
            result.res = await a.branch(mark);
            result.after = location.href;
          }],
          [5600, () => {}],
        ]""", CORE_JS)
        self.assertTrue(r["forked"])
        self.assertEqual(r["after"], r["before"])
        self.assertEqual(r["res"], {"ok": False, "reason": "Janitor did not open a new chat (it may be asking to confirm: close the VN screen to see it)."})

    def test_janitor_branch_waits_for_the_new_chat_address(self):
        r = box_run("""[
          [3000, async () => { """ + PICK + """
            const item = document.createElement('button'); item.textContent = 'Fork into new chat';
            item.onclick = () => { result.forked = true; setTimeout(() => { location.hash = 'chat-2'; }, 1500); };  // the page switches a moment later
            lis[target].querySelector('[aria-label="More actions"]').addEventListener('click', () => document.body.append(item));
            result.res = await a.branch(mark);
            result.hash = location.hash;
          }],
          [2500, () => {}],
        ]""", CORE_JS)
        self.assertTrue(r["forked"])
        self.assertEqual(r["hash"], "#chat-2")
        self.assertEqual(r["res"], {"ok": True})

    def popup_run(self, escape_closes):
        # a menu with no Fork item: branch gives up and must not leave Janitor's popup open for the next click
        return box_run("""[
          [3000, async () => { """ + PICK + """
            const more = lis[target].querySelector('[aria-label="More actions"]');
            let menu = null; result.moreClicks = 0;
            const shut = () => { if (menu) menu.remove(); menu = null; more.setAttribute('aria-expanded', 'false'); };
            more.addEventListener('click', () => {
              result.moreClicks++;
              if (menu) { shut(); return; }
              menu = document.createElement('div'); menu.innerHTML = '<div role="menuitem">Copy message</div>'; document.body.append(menu); more.setAttribute('aria-expanded', 'true');
            });
            if (""" + escape_closes + """) document.addEventListener('keydown', (e) => { if (e.key === 'Escape') shut(); });
            result.res = await a.branch(mark);
            result.popup = !!menu; result.expanded = more.getAttribute('aria-expanded');
          }],
          [2600, () => {}],
        ]""", CORE_JS)

    def test_janitor_branch_closes_the_popup_with_escape_when_the_item_is_missing(self):
        r = self.popup_run("true")
        self.assertEqual(r["res"], {"ok": False, "reason": "Janitor's 'Fork into new chat' was not found."})
        self.assertFalse(r["popup"])
        self.assertEqual((r["expanded"], r["moreClicks"]), ("false", 1))  # Escape was enough: More actions was not clicked again

    def test_janitor_branch_closes_a_stubborn_popup_with_a_second_click(self):
        r = self.popup_run("false")
        self.assertEqual(r["res"], {"ok": False, "reason": "Janitor's 'Fork into new chat' was not found."})
        self.assertFalse(r["popup"])
        self.assertEqual((r["expanded"], r["moreClicks"]), ("false", 2))  # Escape did nothing, the second click on More actions shut it


class TestHostHideKeepsChatRendered(unittest.TestCase):
    def test_hide_host_rule_uses_visibility_not_display(self):
        # Seen live: display:none on Janitor's message list made the page drop its messages, the VN found none,
        # closed after 1.5 s, the list came back and the VN reopened: an endless on/off loop
        src = SCRIPT.read_text(encoding="utf-8")
        rule = re.search(r"html\.smv-hide-host[^']*", src).group(0)
        self.assertNotIn("display:none", rule)
        self.assertIn("visibility:hidden", rule)


if __name__ == "__main__":
    unittest.main()

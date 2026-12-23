"""Creator pictures (v0.6): reader, VN picture step, chat-page look references. Headless Chrome, no network.

    python -m unittest discover -s extension/janitor_proxy/tests -p test_userscript_creator.py
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_userscript_readers import FIXTURE_PLATFORM, PAGES, SCRIPT, VIEWER_TAG, run_page
from test_userscript_vn import CHAT, box_run, js

PIC = "https://ella.janitorai.com/media-approved/x.webp"
SCENE = "https://example.ts.net/img/AAAAAAAAAAAAAAAAAAAAAAAA"
# Put into the shown message body: a creator picture, a scene link and a picture from another host.
ADD_PICTURE = ("const body = document.querySelector('[class*=\"_botChoicesSlider_\"] li [class*=\"_messageBody_\"]');"
               f"body.insertAdjacentHTML('afterbegin', '<img src=\"{PIC}\"><img src=\"https://other.example.com/y.png\">');")
ADD_SCENE = ("document.querySelector('[class*=\"_botChoicesSlider_\"] li [class*=\"_messageBody_\"]')"
             f".insertAdjacentHTML('beforeend', '<a href=\"{SCENE}\">scene</a>');")


class CreatorReader(unittest.TestCase):
    def test_pictures_are_janitor_hosted_images_in_the_shown_body(self):
        r = run_page("<!doctype html><meta charset=utf-8><pre id=out>pending</pre>"
                     f"{VIEWER_TAG}<script>"
                     f"const d = new DOMParser().parseFromString({js(CHAT)}, 'text/html');"
                     """
                     const before = smReaders.readJanitorChat(d).pictures;
                     const body = d.querySelector('[class*="_botChoicesSlider_"] li [class*="_messageBody_"]');
                     body.insertAdjacentHTML('afterbegin', '<img src="__PIC__"><img src="https://other.example.com/y.png">'
                       + '<img src="https://example.ts.net/img/AAAAAAAAAAAAAAAAAAAAAAAA">');
                     document.getElementById('out').textContent = JSON.stringify({before, after: smReaders.readJanitorChat(d).pictures});
                     </script>""".replace("__PIC__", PIC))
        self.assertEqual(r["before"], [])  # avatars and the badge are not pictures
        self.assertEqual(r["after"], [PIC])


class CreatorVN(unittest.TestCase):
    def test_picture_step_hides_text_box_then_restores_scene(self):
        r = box_run(f"""[
          [0, () => {{ {ADD_PICTURE} {ADD_SCENE} }}],
          [9000, () => {{ const p = document.querySelector('.smv-panel > img');
                         result.pic = {{src: p.src, boxHidden: document.querySelector('.smv-box').classList.contains('smv-cg')}}; p.click(); }}],
          [100, () => {{ const p = document.querySelector('.smv-panel > img');
                         result.text = {{boxHidden: document.querySelector('.smv-box').classList.contains('smv-cg'), src: p.src}}; }}],
        ]""")
        self.assertEqual(r["pic"], {"src": PIC, "boxHidden": True})
        self.assertFalse(r["text"]["boxHidden"])
        self.assertEqual(r["text"]["src"], SCENE)

    def test_space_advances_from_picture_and_text_follows(self):
        r = box_run(f"""[
          [0, () => {{ {ADD_PICTURE} }}],
          [9000, () => {{ result.boxHidden = document.querySelector('.smv-box').classList.contains('smv-cg'); space(document.body); }}],
          [2000, () => {{ result.after = {{hidden: document.querySelector('.smv-box').classList.contains('smv-cg'), text: text()}}; result.want = lines()[0].text; }}],
        ]""")
        self.assertTrue(r["boxHidden"])
        self.assertFalse(r["after"]["hidden"])
        self.assertEqual(r["after"]["text"], r["want"])


def note_run(state):
    """The proxy answers GET /v1/scene/last with this state (a render finished just after the message appeared)."""
    pre = ("window.asked = []; window.smPlatform = fixturePlatform({tunnel: 'https://proxy.invalid', key: 'k'}, "
           "(d) => { asked.push(d.url); setTimeout(() => d.onload({status: 200, responseText: "
           f"JSON.stringify({{state: '{state}', reason: 'Input too long', at: Date.now() / 1000 + 1}})}}), 0); }});")
    return box_run(f"""[
      [0, () => {{}}],
      [9000, () => {{ const n = document.querySelector('.smv-note');
                     result.shown = {{hidden: n.hidden, text: n.textContent, asked}}; {ADD_SCENE} }}],
      [1000, () => {{ result.afterScene = document.querySelector('.smv-note').hidden; }}],
    ]""", pre)


class NoPictureNote(unittest.TestCase):
    def test_failed_render_shows_reason_and_scene_link_hides_it(self):
        r = note_run("failed")
        self.assertFalse(r["shown"]["hidden"])
        self.assertEqual(r["shown"]["text"], "No picture: Input too long")
        self.assertIn("https://proxy.invalid/v1/scene/last", r["shown"]["asked"])
        self.assertTrue(r["afterScene"])

    def test_kept_picture_shows_no_note(self):
        r = note_run("kept")
        self.assertTrue(r["shown"]["hidden"])


class ChatReferences(unittest.TestCase):
    def test_chat_page_sends_pictures_avatar_and_description_images_once(self):
        swipes = (PAGES / "janitor_chat_swipes.html").read_text(encoding="utf-8")
        script = json.dumps(SCRIPT.read_text(encoding="utf-8")).replace("</", "<\\/")
        r = run_page("<!doctype html><meta charset=utf-8><pre id=out>pending</pre>"
                     f"<script>{FIXTURE_PLATFORM}const script = {script}; const swipes = {js(swipes)};"
                     """
                     const src = new DOMParser().parseFromString(swipes, 'text/html');
                     document.body.append(document.importNode(src.querySelector('[class*="_messagesWrapper_"]'), true));
                     for (const m of src.head.querySelectorAll('meta[property="og:description"], meta[name="description"]'))
                       document.head.append(document.importNode(m, true));
                     const li = document.querySelector('[class*="_botChoicesSlider_"]').children[3];
                     li.querySelector('[class*="_messageBody_"]').insertAdjacentHTML('afterbegin', '<img src="__PIC__">');
                     li.querySelector('img[class*="_messageAvatarImage_"]').src = 'https://ella.janitorai.com/bot-avatars/a.jpg';
                     const posts = [];
                     window.smPlatform = fixturePlatform({tunnel: 'https://proxy.invalid', key: 'k'}, (q) => {
                       if (q.method === 'GET') q.onload({status: 200, responseHeaders: 'Content-Type: image/png',
                         response: new Uint8Array([137, 80, 78, 71]).buffer});
                       else if (q.url === 'https://proxy.invalid/v1/scene/reference') {
                         const b = JSON.parse(q.data);
                         posts.push({source: b.source, character: b.character, urls: b.images.map((i) => i.url), text: b.card_text});
                         q.onload({status: 200});
                       }
                     });
                     const loc = new URL('https://janitorai.com/chats/123');
                     let poll;
                     new Function('location', 'setInterval', script)(loc, (cb) => { poll = cb; });
                     const wait = () => new Promise((res) => setTimeout(res, 50));
                     (async () => {
                       await wait();
                       const first = posts.splice(0);
                       poll(); await wait();
                       document.getElementById('out').textContent = JSON.stringify({first, again: posts.splice(0)});
                     })();
                     </script>""".replace("__PIC__", PIC))
        self.assertEqual(len(r["first"]), 1)
        post = r["first"][0]
        self.assertEqual(post["character"], "Odette")
        self.assertEqual(post["source"], "janitor")
        for url in (PIC, "https://ella.janitorai.com/bot-avatars/a.jpg",
                    "https://ella.janitorai.com/media-approved/example-banner.webp"):
            self.assertEqual(post["urls"].count(url), 1, url)
        self.assertIn("THE BICYCLE SHOP", post["text"])
        self.assertEqual(r["again"], [])


class RefLogging(unittest.TestCase):
    def test_silent_exit_logs_its_reason_once_per_page_load(self):
        script = json.dumps(SCRIPT.read_text(encoding="utf-8")).replace("</", "<\\/")
        r = run_page("<!doctype html><meta charset=utf-8><pre id=out>pending</pre>"
                     f"<script>{FIXTURE_PLATFORM}const script = {script};"
                     """
                     const logs = [];
                     console.log = (...a) => logs.push(a.join(' '));
                     let poll;
                     new Function('location', 'setInterval', script)(new URL('https://janitorai.com/chats/123'), (cb) => { poll = cb; });
                     poll(); poll(); poll();
                     document.getElementById('out').textContent = JSON.stringify({logs});
                     </script>""")
        self.assertEqual(r["logs"], ["REALVN Scene ref: no bot message"])


if __name__ == "__main__":
    unittest.main()

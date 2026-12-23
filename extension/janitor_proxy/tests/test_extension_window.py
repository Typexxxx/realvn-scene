"""Document-level checks for the film-strip window in headless Chrome."""
import re
import unittest

from test_extension_transport import EXT
from test_userscript_readers import run_page


def window_page(script):
    html = (EXT / "frame.html").read_text(encoding="utf-8")
    html = html.replace('href="hub.css"', f'href="{(EXT / "hub.css").as_uri()}"')
    html = re.sub(r'<script src="[^"]+"></script>', '', html)
    return html.replace("</body>", f"""
      <style>#out {{display:none}}</style><pre id="out">pending</pre>
      <script src="{(EXT / 'window.js').as_uri()}"></script><script>{script}</script>
      </body>""")


class ExtensionWindow(unittest.TestCase):
    def test_remember_move_resize_tabs_and_restore_seal_focus(self):
        self.assertTrue((EXT / "window.js").is_file(), "missing window controller")
        r = run_page(window_page("""
const history = [], results = [], saved = [];
const root = document.getElementById('hub');
const seal = document.getElementById('seal');
const shell = smWindow.create({root, seal, place: value => history.push(value), save: value => saved.push(value)});
const task = () => history.at(-1);
const key = (selector, value) => root.querySelector(selector).dispatchEvent(
  new KeyboardEvent('keydown', {key: value, bubbles: true}),
);
shell.restore(null, {width: 1200, height: 800});
results.push(task().width, root.hidden);
seal.click();
results.push(task().width, task().left);
key('#move', 'ArrowLeft');
results.push(task().left);
key('#resize', 'ArrowLeft');
results.push(task().width);
const tab = root.querySelector('[aria-selected=true]');
tab.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowRight', bubbles: true}));
results.push(root.querySelector('[aria-selected=true]').textContent.trim());
const recalled = saved.at(-1);
shell.restore(recalled, {width: 260, height: 410});
results.push(task().width, task().left, task().height);
shell.resetGeometry();
shell.collapse();
results.push(root.hidden, document.activeElement.id, task().width);
document.getElementById('out').textContent = JSON.stringify(results);
"""))
        self.assertEqual(r[:8], [44, True, 380, 812, 804, 372, "Chats", 260])
        self.assertEqual(r[8:10], [0, 410])
        self.assertEqual(r[10:], [True, "seal", 44])

    def test_film_strip_tab_markup_motion_and_offline_fonts(self):
        self.assertTrue((EXT / "hub.css").is_file(), "missing film-strip CSS")
        source = (EXT / "hub.css").read_text(encoding="utf-8")
        self.assertIn("prefers-reduced-motion", source)
        self.assertIn("#14110f", source)
        self.assertIn("#efe6d6", source)
        self.assertIn("#e0452b", source)
        self.assertIn("#c9a45c", source)
        for name in ("DejaVuSerif.ttf", "DejaVuSansMono.ttf", "LICENSE_DEJAVU"):
            self.assertTrue((EXT / "fonts" / name).is_file())
        r = run_page(window_page("""
document.getElementById('out').textContent = JSON.stringify({
  tabs: [...document.querySelectorAll('[role=tab]')].map(e => e.textContent.trim()),
  holes: document.querySelectorAll('.sprockets i').length,
});
"""))
        self.assertEqual(r["tabs"], ["Characters", "Chats", "Pictures", "Bridge", "Settings"])
        self.assertGreaterEqual(r["holes"], 4)

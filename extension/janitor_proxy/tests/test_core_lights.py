"""The VN screen's three connection lights (Chat model, Bridge, Pictures), in headless Chrome with a fake bridge."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_scene_core import ADDON, core_run

OK = {"state": "ok", "why": ""}
GOOD = {"comfyui": True, "ollama": True, "model": OK, "pictures": OK}

SETUP = """
  window.answer = [200, __GOOD__]; window.checks = []; window.flying = 0; window.most = 0; window.wait = 0; window.pageHidden = false;
  Object.defineProperty(document, 'hidden', { configurable: true, get: () => window.pageHidden });
  window.hide = (h) => { pageHidden = h; document.dispatchEvent(new Event('visibilitychange')); };
  const plain = adapter.request;
  adapter.request = async (q) => {
    if (!q.url.endsWith('/v1/scene/setup')) return plain(q);
    checks.push([q.method, q.headers.Authorization]); most = Math.max(most, ++flying);
    const [status, body] = answer;
    if (wait) await new Promise((done) => setTimeout(done, wait));
    flying--;
    if (!status) throw new Error('no answer');
    return { status, text: typeof body === 'string' ? body : JSON.stringify(body) };
  };
  window.states = () => ['model', 'bridge', 'pictures'].map((k) => $('[data-light=' + k + ']').dataset.state);
  window.card = () => $('.smv-lightcard').hidden ? '' : $('.smv-lightcard').textContent;
  window.fast = () => { const st = window.setTimeout.bind(window); window.setTimeout = (f, d, ...a) => st(f, d === 30000 ? 1000 : d, ...a); };
""".replace("__GOOD__", json.dumps(GOOD))


def run(*steps):
    """Steps (ms, js body) after the screen is up with the fake bridge."""
    all_steps = ["[0, () => { " + SETUP + " }]"] + [f"[{ms}, () => {{ {js} }}]" for ms, js in steps]
    return core_run("[" + ",".join(all_steps) + "]")


def answer(status=200, **over):
    return f"answer = [{status}, {json.dumps({**GOOD, **over})}];"


class Lights(unittest.TestCase):
    def test_all_green_once_the_screen_opens_with_words_beside_the_colour(self):
        r = run((0, "core.start();"), (8000, """
            result.states = states(); result.n = checks.length; result.first = checks[0];
            result.aria = $$('.smv-light').map((b) => [b.getAttribute('aria-label'), b.title, b.textContent]);
            $('[data-light=pictures]').click();"""),
                (500, "result.card = card(); result.after = checks.length;"))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["states"], ["ok", "ok", "ok"])
        self.assertEqual((r["n"], r["after"]), (2, 3))  # opening, its picture arriving, the click; no timer while green
        self.assertEqual(r["first"], ["GET", "Bearer k1"])
        self.assertEqual(r["aria"][0], ["Chat model: works", "Chat model: works", "● Chat model"])
        self.assertIn("All three work.", r["card"])

    def test_each_red_says_what_to_do(self):
        cases = [("model", {"model": {"state": "failed", "why": why}}, words) for why, words in (
            ("key", "refused the key"), ("credit", "no credit"), ("limit", "too many"), ("timeout", "too long"),
            ("down", "did not answer"), ("other", "refused the last message"), ("toString", "refused the last message"))]
        cases += [("pictures", {"comfyui": False},
                   "No answer from ComfyUI. Start ComfyUI on your main PC, then press Try again.")]
        cases += [("pictures", {"pictures": {"state": "failed", "why": why}}, words) for why, words in (
            ("busy", "still busy"), ("restart", "Restart ComfyUI"), ("failed", "picture failed"))]
        steps = [(0, "core.start();"), (8000, "result.cards = []; $('[data-light=bridge]').click();")]
        for _, over, _words in cases:
            steps += [(100, answer(**over) + " $('.smv-lightretry').click();"), (100, "result.cards.push([states(), card()]);")]
        r = run(*steps)
        self.assertEqual(r["errors"], [])
        for (light, _, words), (states, card) in zip(cases, r["cards"]):
            self.assertEqual(states, ["failed" if k == light else "ok" for k in ("model", "bridge", "pictures")], words)
            self.assertIn(words, card)

    def test_bridge_gone_wrong_key_error_and_old_bridge(self):
        r = run((0, "answer = [0, '']; core.start();"),
                (8000, "result.gone = states(); $('[data-light=bridge]').click();"),
                (100, "result.goneCard = card(); answer = [401, {}]; $('.smv-lightretry').click();"),
                (100, "result.key = [states(), card()]; answer = [500, 'oops']; $('.smv-lightretry').click();"),
                (100, "result.error = states(); answer = [200, {comfyui: true, ollama: true}]; $('.smv-lightretry').click();"),
                (100, "result.old = [states(), card()];"))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["gone"], ["unknown", "failed", "unknown"])
        self.assertIn("The bridge does not answer. On your main PC run Start Janitor Bridge.cmd.", r["goneCard"])
        self.assertEqual(r["key"][0], ["unknown", "failed", "unknown"])
        self.assertIn("The bridge key is wrong", r["key"][1])
        self.assertEqual(r["error"], ["unknown", "failed", "unknown"])
        self.assertEqual(r["old"][0], ["unknown", "ok", "unknown"])
        self.assertNotIn("All three work", r["old"][1])

    def test_red_is_checked_again_every_30_seconds_only_while_the_page_is_seen(self):
        r = run((0, "fast(); answer = [0, '']; core.start();"),
                (6000, "result.a = checks.length;"),
                (3000, "result.b = checks.length; hide(true);"),
                (3000, "result.c = checks.length; hide(false);"),
                (100, "result.d = checks.length; " + answer()),
                (2000, "result.e = checks.length;"),
                (3000, "result.f = checks.length;"))
        self.assertEqual(r["errors"], [])
        self.assertGreaterEqual(r["b"] - r["a"], 2)
        self.assertEqual(r["c"], r["b"])
        self.assertEqual(r["d"], r["c"] + 1)
        self.assertEqual(r["f"], r["e"])  # green: the timer stops

    def test_one_check_at_a_time_and_a_bridge_that_never_answers_is_red(self):
        r = run((0, "wait = 3000; core.start();"),
                (6000, "const b = $('[data-light=bridge]'); b.click(); b.click(); b.click();"),
                (8000, "result.most = most; wait = 1e9; $('.smv-lightretry').click();"),
                (11000, "result.states = states();"))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["most"], 1)
        self.assertEqual(r["states"], ["unknown", "failed", "unknown"])

    def test_switch_off_means_no_lights_and_no_checks(self):
        r = run((0, "localStorage.setItem('smv-lights', '0'); core.start();"),
                (6000, """result.off = [checks.length, !!$('.smv-lights').offsetParent];
                          $('.smv-help').click(); btn($('.smv-helpview'), 'Connection lights').click();"""),
                (500, """result.on = [checks.length, $('.smv-lights').hidden, localStorage.getItem('smv-lights')];
                         btn($('.smv-helpview'), 'Connection lights').click();"""),
                (500, """result.again = [$('.smv-lights').hidden, localStorage.getItem('smv-lights')];
                         localStorage.removeItem('smv-lights');"""))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["off"], [0, False])
        self.assertEqual(r["on"], [1, False, "1"])
        self.assertEqual(r["again"], [True, "0"])

    def test_a_new_reply_a_failed_picture_and_the_play_layout(self):
        r = run((0, "adapter.layout = 'stage'; window.c2 = createSceneCore(adapter); c2.start();"),
                (8000, """result.where = !!$('.smv-side .smv-lights'); result.n = checks.length;
                          msg = {speaker: 'Maya', text: 'A second reply arrives.', avatarUrl: ''}; cb();"""),
                (6000, """result.reply = checks.length - result.n; result.m = checks.length;
                          adapter.request = ((inner) => async (q) =>
                            q.url.endsWith('/v1/scene/regen') ? {status: 500, text: '{}'} : inner(q))(adapter.request);
                          $('.smv-regen').hidden = false; $('.smv-regen').click();"""),
                (500, "result.picture = checks.length - result.m;"))
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["where"])
        self.assertGreaterEqual(r["reply"], 1)
        self.assertEqual(r["picture"], 1)

    def test_the_built_add_on_has_the_lights(self):
        self.assertIn("smv-lights", ADDON.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()

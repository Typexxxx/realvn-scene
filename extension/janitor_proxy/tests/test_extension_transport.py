"""Exercise the MV3 transport with synthetic settings and a recording browser double."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from test_userscript_readers import run_page

EXT = Path(__file__).resolve().parents[2] / "janitor_extension"
NODE = shutil.which("node")


def run_js(script, *files):
    """Run local scripts in one Node VM, with browser APIs supplied by the fixture."""
    proc = subprocess.run(
        [NODE, "-e", "const fs = require('node:fs'), vm = require('node:vm');\n" + script,
         *map(lambda f: str(EXT / f), files)], capture_output=True, text=True, encoding="utf-8", timeout=15,
    )
    if proc.returncode:
        raise AssertionError(proc.stderr)
    return json.loads(proc.stdout)


class ExtensionEntry(unittest.TestCase):
    RENEW = """
    const calls = [], heard = {}, kept = {};
    const on = name => ({addListener: fn => { heard[name] = fn; }});
    const chrome = {
      runtime: {getURL: p => 'ext:/' + p, getManifest: () => ({version: '1.0.0'}), reload: () => calls.push('reload'),
        onMessage: on('message'), onInstalled: on('installed')},
      action: {onClicked: on('click')},
      tabs: {onRemoved: on('removed'), reload: async id => calls.push('tab ' + id)},
      storage: {session: {get: async () => ({}), set: async () => {}, remove: async () => {}},
        local: {get: async () => ({...kept}), set: async v => Object.assign(kept, v), remove: async k => { delete kept[k]; }}},
    };
    const fetch = async () => ({json: async () => ({version: '%s'})});
    vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), {chrome, fetch});
    heard.message({type: 'sm-ready'}, {tab: {id: 7}, frameId: 0, url: 'https://janitorai.com/chats/1'}, () => {});
    setTimeout(async () => { await heard.installed(); await heard.installed(); console.log(JSON.stringify(calls)); }, 20);
    """

    def test_newer_files_in_the_folder_load_by_themselves(self):
        self.assertEqual(run_js(self.RENEW % "1.0.1", "worker.js"), ["reload", "tab 7"])
        self.assertEqual(run_js(self.RENEW % "1.0.0", "worker.js"), [])

    def test_manifest_installs_the_isolated_entry_and_toolbar(self):
        self.assertTrue((EXT / "manifest.json").is_file(), "missing MV3 entry")
        manifest = json.loads((EXT / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["manifest_version"], 3)
        self.assertEqual(manifest["permissions"], ["storage"])
        self.assertEqual(manifest["background"], {"service_worker": "worker.js"})
        self.assertIn("http://127.0.0.1:8790/*", manifest["host_permissions"])
        self.assertEqual(manifest["optional_host_permissions"], ["https://*.ts.net/*"])
        content = manifest["content_scripts"][0]
        self.assertEqual(content["matches"], ["https://janitorai.com/*", "https://www.janitorai.com/*",
                                               "https://chub.ai/characters/*"])
        self.assertEqual(content["run_at"], "document_idle")
        self.assertEqual(content["js"][0], "platform.js")
        self.assertEqual(content["js"][-1], "viewer.js")
        self.assertNotIn("default_popup", manifest["action"])


@unittest.skipUnless(NODE, "Node is required for the recording browser double")
class ExtensionRequests(unittest.TestCase):
    def test_toolbar_delivers_pending_open_after_worker_restart(self):
        self.assertTrue((EXT / "worker.js").is_file(), "missing background worker")
        r = run_js("""
const source = fs.readFileSync(process.argv[1], 'utf8'), state = {}, seen = [];
let click, receive;
const session = {
  get: async key => ({[key]: state[key]}), set: async values => Object.assign(state, values),
  remove: async key => { delete state[key]; },
};
const chrome = {
  action: {onClicked: {addListener: f => { click = f; }}},
  tabs: {create: async ({url}) => (seen.push(url), {id: 2}),
         sendMessage: async (id, message) => {seen.push([id, message.type]);},
         onRemoved: {addListener() {}}},
  runtime: {getURL: () => 'chrome-extension://fixture/frame.html',
            onMessage: {addListener: f => { receive = f; }}},
  storage: {session, local: {}},
};
const run = () => vm.runInNewContext(source, {chrome, URL, console});
const ready = () => new Promise(resolve => receive({type: 'sm-ready'},
  {url: 'https://janitorai.com/', tab: {id: 2}, frameId: 0}, resolve));
(async () => {
  run();
  await click({id: 1});
  run();
  const first = await ready(), second = await ready();
  await click({id: 2, url: 'https://janitorai.com/'});
  console.log(JSON.stringify({seen, first, second}));
})().catch(e => {console.error(e); process.exitCode = 1;});
""", "worker.js")
        self.assertEqual(r, {"seen": ["https://janitorai.com/", [2, "sm-toggle"]],
                             "first": {"open": True}, "second": {"open": False}})

class ExtensionDocument(unittest.TestCase):
    def test_frame_fetches_local_bridge_with_key_and_rebuilds_png(self):
        r = frame_probe("""
const calls = [];
globalThis.fetch = async (url, options) => {
  const file = options.body.get('card');
  calls.push([String(url), options.method, new Headers(options.headers).get('Authorization'),
              options.credentials, file.name, [...new Uint8Array(await file.arrayBuffer())]]);
  return new Response('wrong key', {status: 401});
};
(async () => {
  const reply = await runtime.request({kind: 'bridge', method: 'POST', path: '/v1/scene/reference',
    card: {name: 'test.png', type: 'image/png', chunks: ['iVBORw==', 'DQoaCg==']}});
  done({reply, calls});
})().catch(error => done({error: error.message}));
""")
        self.assertEqual(r["calls"], [["http://127.0.0.1:8790/v1/scene/reference", "POST",
                                       "Bearer bridge-fixture", "omit", "test.png",
                                       [137, 80, 78, 71, 13, 10, 26, 10]]])
        self.assertEqual(r["reply"]["status"], 401)
        self.assertEqual(r["reply"]["text"], "wrong key")



    def test_settings_hydrate_once_and_pagehide_unmounts(self):
        platform, viewer = ((EXT / name).read_text(encoding="utf-8").replace("</", "<\\/")
                            for name in ("platform.js", "viewer.js"))
        r = run_page("""
<!doctype html><meta charset=utf-8><pre id=out>pending</pre><script>
const callbacks = () => {
  const listeners = new Set();
  return {listeners, addListener: f => listeners.add(f), removeListener: f => listeners.delete(f),
          emit: (...args) => listeners.forEach(f => f(...args))};
};
const chrome = {
  runtime: {getURL: () => 'about:blank', onConnect: callbacks(), onMessage: callbacks(),
            sendMessage: async () => ({open: false})},
  storage: {local: {get: async () => ({smSettings: {mode: 'chat'}})}, onChanged: callbacks()},
};
</script><script>""" + platform + "</script><script>" + viewer + """</script><script>
setTimeout(() => {
  const roots = document.querySelectorAll('.smv-root');
  const before = [roots.length, roots[0].dataset.mode, document.querySelectorAll('iframe').length];
  dispatchEvent(new PageTransitionEvent('pagehide'));
  const after = [document.querySelectorAll('.smv-root').length, document.querySelectorAll('iframe').length,
                 chrome.runtime.onMessage.listeners.size];
  document.getElementById('out').textContent = JSON.stringify({before, after});
}, 50);
</script>""")
        self.assertEqual(r, {"before": [1, "chat", 1], "after": [0, 0, 0]})

    def test_retained_frame_finishes_one_regen_after_worker_unloads(self):
        r = frame_probe("""
let finish, timeout;
const calls = [];
AbortSignal.timeout = ms => (timeout = ms, new AbortController().signal);
globalThis.fetch = (url, options) => {
  calls.push([url, options.method, new Headers(options.headers).get('Authorization')]);
  return new Promise(resolve => { finish = resolve; });
};
(async () => {
  await tick();
  const regen = runtime.request({kind: 'bridge', method: 'POST', path: '/v1/scene/regen', timeout: 330000});
  const result = regen.catch(error => ({error: error.message}));
  await tick();
  workerAlive = false;
  // Advance the fixture beyond the worker idle window with the request pending.
  await new Promise(resolve => setTimeout(resolve, 31000));
  finish?.(new Response('{"state":"ok"}'));
  done({reply: await result, calls, timeout, workerMessages});
})().catch(error => done({error: error.message}));
""", budget=34000)
        self.assertEqual(r, {"reply": {"status": 200, "mime": "text/plain;charset=UTF-8", "text": '{"state":"ok"}'},
                             "calls": [["http://127.0.0.1:8790/v1/scene/regen", "POST", "Bearer bridge-fixture"]],
                             "timeout": 330000, "workerMessages": ["sm-frame"]})


def frame_probe(probe, budget=3000):
    """Exercise the frame entry with a worker available only for initial attachment."""
    order = re.findall(r'<script src="([^"]+)"></script>', (EXT / "frame.html").read_text(encoding="utf-8"))
    scripts = "".join("<script>" + (EXT / path).read_text(encoding="utf-8").replace("</", "<\\/") + "</script>"
                      for path in order if path not in {"bridge.js", "window.js", "panels.js"})
    return run_page("""
<!doctype html><meta charset=utf-8><pre id=out>pending</pre><button id=seal></button><section id=hub></section>
<script>
let workerAlive = true, runtime;
const workerMessages = [];
const event = () => ({addListener() {}});
const chrome = {
  runtime: {
    getURL: name => 'chrome-extension://fixture/' + name,
    async sendMessage(message) {
      workerMessages.push(message.type);
      if (workerAlive && message.type === 'sm-frame') return {id: 1};
      throw new Error('Worker unavailable');
    },
  },
  storage: {local: {get: async () => ({smSettings: {key: 'bridge-fixture'}})}},
  tabs: {connect: () => ({onMessage: event(), onDisconnect: event()})},
};
const smBridge = {create() { return {}; }};
const smWindow = {create() { return {}; }};
const smPanels = {create(value) { runtime = value; return {}; }};
const done = result => document.getElementById('out').textContent = JSON.stringify(result);
const tick = () => new Promise(resolve => setTimeout(resolve, 0));
</script>""" + scripts + "<script>" + probe + "</script>", budget=budget)

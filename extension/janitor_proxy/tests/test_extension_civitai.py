"""Civitai badges (own extension, civitai_extension/): summary logic, worker handler, tile strip; no bridge or ComfyUI link."""
import json
import unittest

from test_extension_transport import EXT, NODE, run_js
from test_userscript_readers import run_page

CIV = EXT.parent / "civitai_extension"
CORE = """
vm.runInThisContext(fs.readFileSync(process.argv[1], 'utf8'));
"""


def core(script):
    return run_js(CORE + script, str(CIV / "civitai_core.js"))


@unittest.skipUnless(NODE, "Node is required")
class Summary(unittest.TestCase):
    def test_image_id_from_tile_links(self):
        r = core("""
const ids = ['/images/123', 'https://civitai.com/images/45?postId=9', '/images/77/', '/models/5', '/images/abc', '/images/12345678901234567890', '/posts/1']
  .map(smCivitai.imageId);
console.log(JSON.stringify(ids));""")
        self.assertEqual(r, ["123", "45", "77", None, None, None, None])

    def test_full_info_is_usable_and_each_gap_clears_it(self):
        r = core("""
const mk = (extra = {}, base = 'Anima') => ({id: 1, baseModel: base,
  meta: {prompt: '1girl', sampler: 'euler', steps: 20, cfgScale: 4,
    civitaiResources: [{type: 'checkpoint', modelVersionId: 1}, {type: 'lora', modelVersionId: 3116962}, {type: 'lora', modelVersionId: 4}],
    ...extra}});
const noLora = mk(); noLora.meta.civitaiResources.splice(1);
const noCkpt = mk(); noCkpt.meta.civitaiResources.splice(0, 1);
console.log(JSON.stringify({full: smCivitai.summarize(mk()), noLora: smCivitai.summarize(noLora), noCkpt: smCivitai.summarize(noCkpt),
  byModel: smCivitai.summarize({baseModel: 'X', meta: {Model: 'foo', prompt: 'p', sampler: 's', steps: 1, cfgScale: 1, hashes: {'lora:a': 'abcdef0123'}}}),
  noPrompt: smCivitai.summarize(mk({prompt: ''})), noSampler: smCivitai.summarize(mk({sampler: undefined}))}));""")
        self.assertEqual((r["full"]["prompt"], r["full"]["meta"], r["full"]["checkpoint"]), (True, True, True))
        self.assertEqual(r["full"]["loras"], {"total": 2})
        self.assertTrue(r["full"]["usable"])
        self.assertEqual(r["full"]["base"], {"name": "Anima", "ok": True})
        self.assertEqual(r["noLora"]["loras"], {"total": 0})
        for key in ("noLora", "noCkpt", "noPrompt", "noSampler"):
            self.assertFalse(r[key]["usable"], key)
        self.assertFalse(r["noCkpt"]["checkpoint"])
        self.assertTrue(r["byModel"]["usable"])

    def test_base_name_is_kept_and_highlighted_only_for_anima_krea_moss(self):
        r = core("""
const b = baseModel => smCivitai.summarize({baseModel, meta: null}).base;
console.log(JSON.stringify({krea: b('Krea 2 Turbo'), moss: b('MOSS Image'), other: b('Illustrious'),
  animagine: b('Animagine XL'), none: b(null), nometa: smCivitai.summarize({baseModel: 'Anima', meta: null})}));""")
        self.assertEqual(r["krea"], {"name": "Krea 2 Turbo", "ok": True})
        self.assertEqual(r["moss"], {"name": "MOSS Image", "ok": True})
        self.assertEqual(r["other"], {"name": "Illustrious", "ok": False})
        self.assertEqual(r["animagine"]["ok"], False)
        self.assertEqual(r["none"], {"name": None, "ok": False})
        n = r["nometa"]
        self.assertEqual((n["prompt"], n["meta"], n["checkpoint"], n["usable"]), (False, False, False, False))

    def test_lookup_caps_concurrency_and_caches_but_not_failures(self):
        r = core("""
let live = 0, peak = 0, calls = {}, fail = true;
const lookup = smCivitai.createLookup({max: 4,
  fetchItem: async id => { calls[id] = (calls[id] || 0) + 1; live++; peak = Math.max(peak, live);
    await new Promise(r => setTimeout(r, 5)); live--;
    if (id === '99' && fail) throw new Error('HTTP 500');
    return {id, baseModel: 'Anima', meta: null}; }});
(async () => {
  const ids = Array.from({length: 10}, (_, i) => String(i));
  await Promise.all([...ids, ...ids].map(id => lookup.info(id)));
  const bad = await lookup.info('99').catch(e => e.message);
  fail = false;
  const good = await lookup.info('99');
  console.log(JSON.stringify({peak, once: Object.values(calls).every(n => n === 1 || n === 2), bad, good: good.base}));
})();""")
        self.assertLessEqual(r["peak"], 4)
        self.assertTrue(r["once"])
        self.assertEqual(r["bad"], "HTTP 500")
        self.assertEqual(r["good"], {"name": "Anima", "ok": True})


WORKER = """
const calls = [];
let receive;
const script = fs.readFileSync(process.argv[1], 'utf8') + '\\n' + fs.readFileSync(process.argv[2], 'utf8');
const answers = %s;
const fetch = async (url, options = {}) => {
  calls.push([options.method || 'GET', String(url)]);
  const hit = answers.find(([match]) => String(url).includes(match));
  if (!hit) throw new TypeError('Failed to fetch');
  const [, status, body] = hit;
  return {ok: status < 400, status, json: async () => body};
};
const chrome = {runtime: {onMessage: {addListener: f => { receive = f; }}}};
vm.runInNewContext(script, {chrome, fetch, console, URL, JSON, Promise});
const ask = message => new Promise(resolve => receive(message, {tab: {id: 3}, url: 'https://civitai.com/images'}, resolve));
"""


@unittest.skipUnless(NODE, "Node is required")
class Worker(unittest.TestCase):
    def worker(self, answers, body):
        return run_js(WORKER % json.dumps(answers) + body, str(CIV / "civitai_core.js"), str(CIV / "civitai_worker.js"))

    GEN = {"result": {"data": {"json": {"type": "image", "meta": {"prompt": "1girl", "sampler": "Euler a", "steps": 28, "cfgScale": 4.5, "seed": 1},
        "resources": [
            {"imageId": 5, "modelVersionId": 11, "modelId": 1, "modelName": "Krea Base", "modelType": "Checkpoint", "baseModel": "Krea 2 Turbo", "strength": None},
            {"imageId": 5, "modelVersionId": 12, "modelId": 2, "modelName": "Style A", "modelType": "LORA", "baseModel": "Krea 2 Turbo", "strength": 0.8},
            {"imageId": 5, "modelVersionId": 13, "modelId": 3, "modelName": "Style B", "modelType": "LORA", "baseModel": "Krea 2 Turbo", "strength": 1}]}}}}

    def test_info_reads_generation_data_first(self):
        r = self.worker([["image.getGenerationData", 200, self.GEN]], """
(async () => {
  const reply = await ask({type: 'sm-civitai-info', id: '5'});
  console.log(JSON.stringify({reply, calls}));
})();""")
        s = r["reply"]["summary"]
        self.assertEqual((s["prompt"], s["meta"], s["checkpoint"], s["loras"], s["usable"]), (True, True, True, {"total": 2}, True))
        self.assertEqual(s["base"], {"name": "Krea 2 Turbo", "ok": True})
        self.assertEqual(len(r["calls"]), 1)
        self.assertIn("/api/trpc/image.getGenerationData?input=" + "%7B%22json%22%3A%7B%22id%22%3A5%7D%7D", r["calls"][0][1])

    def test_info_falls_back_to_the_public_api_when_generation_data_is_missing(self):
        r = self.worker([["image.getGenerationData", 401, {}], ["/api/v1/images", 200, {"items": [{"id": 5, "baseModel": "Anima", "meta": {"prompt": "p", "sampler": "e", "steps": 1, "cfgScale": 1}}]}]], """
(async () => {
  const reply = await ask({type: 'sm-civitai-info', id: '5'});
  console.log(JSON.stringify({reply, calls}));
})();""")
        self.assertEqual(r["reply"]["summary"]["base"], {"name": "Anima", "ok": True})
        self.assertEqual(r["calls"][-1], ["GET", "https://civitai.com/api/v1/images?imageId=5&nsfw=X&withMeta=true"])

    def test_failures_are_explained_and_import_is_gone(self):
        r = self.worker([["image.getGenerationData", 401, {}], ["/api/v1/images", 429, {}]], """
(async () => {
  const busy = await ask({type: 'sm-civitai-info', id: '5'});
  const imp = receive({type: 'sm-civitai-import', id: '5'}, {tab: {id: 3}}, () => {});
  console.log(JSON.stringify({busy, imp: imp === undefined}));
})();""")
        self.assertIn("busy", r["busy"]["error"])
        self.assertTrue(r["imp"])

    def test_other_messages_and_bad_ids_are_ignored_or_refused(self):
        r = self.worker([], """
(async () => {
  const other = receive({type: 'sm-ready'}, {tab: {id: 3}}, () => {});
  const bad = await ask({type: 'sm-civitai-info', id: '../x'});
  console.log(JSON.stringify({other: other === undefined, bad, calls: calls.length}));
})();""")
        self.assertEqual(r["other"], True)
        self.assertIn("error", r["bad"])
        self.assertEqual(r["calls"], 0)


class Manifest(unittest.TestCase):
    def test_own_extension_civitai_only_no_bridge_no_options(self):
        m = json.loads((CIV / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual((m["manifest_version"], m["name"]), (3, "REALVN Scene Civitai Badges"))
        self.assertEqual(m["host_permissions"], ["https://civitai.com/*"])
        for key in ("optional_host_permissions", "options_ui", "permissions", "action"):
            self.assertNotIn(key, m)
        self.assertEqual(m["background"], {"service_worker": "worker.js"})
        self.assertEqual(len(m["content_scripts"]), 1)
        script = m["content_scripts"][0]
        self.assertEqual(script["matches"], ["https://civitai.com/*", "https://www.civitai.com/*", "https://civitai.red/*", "https://www.civitai.red/*", "https://civitai.green/*", "https://www.civitai.green/*"])
        self.assertEqual((script["js"], script["css"]), (["civitai_core.js", "civitai.js"], ["civitai.css"]))
        self.assertIn("importScripts('civitai_core.js', 'civitai_worker.js')", (CIV / "worker.js").read_text(encoding="utf-8"))
        for name in [script["js"][0], script["js"][1], script["css"][0], "civitai_worker.js"]:
            self.assertTrue((CIV / name).is_file(), name)
        self.assertFalse((CIV / "options.html").exists())
        for name in ("civitai_worker.js", "civitai.js", "worker.js"):
            text = (CIV / name).read_text(encoding="utf-8")
            for banned in ("8790", "8188", "ts.net", "storage", "bridge"):
                self.assertNotIn(banned, text, name)

    def test_the_janitor_extension_carries_nothing_from_the_badges(self):
        manifest = (EXT / "manifest.json").read_text(encoding="utf-8")
        self.assertNotIn("civitai", manifest)
        self.assertNotIn("8188", manifest)
        self.assertNotIn("importScripts", (EXT / "worker.js").read_text(encoding="utf-8"))
        self.assertEqual(sorted(p.name for p in EXT.glob("civitai*")), [])


PAGE = """<!doctype html><meta charset=utf-8><style>body{margin:0}.t{display:block;width:200px;height:150px}</style>
<pre id=out>pending</pre>
<div id=a><a class=t href="/images/11"><img width=200 height=150></a></div>
<div id=b><a class=t href="/images/12"><img width=200 height=150></a></div>
<div id=c><a class=t href="/models/9"><img width=200 height=150></a></div>
<div id=d data-offscreen><a class=t href="/images/13"><img width=200 height=150></a></div>
<script>
const sent = [], copied = [];
const summaries = {
  '11': {prompt: true, meta: true, checkpoint: true, base: {name: 'Anima', ok: true}, loras: {total: 3}, usable: true},
  '12': {prompt: false, meta: false, checkpoint: false, base: {name: 'Illustrious', ok: false}, loras: {total: 0}, usable: false},
};
globalThis.chrome = {runtime: {sendMessage: async message => { sent.push(message); return {summary: summaries[message.id]}; }}};
globalThis.IntersectionObserver = class {
  constructor(callback) { this.callback = callback; }
  observe(target) {
    const isIntersecting = !target.closest('[data-offscreen]');
    queueMicrotask(() => this.callback([{target, isIntersecting}]));
  }
};
Object.defineProperty(navigator, 'clipboard', {value: {writeText: async text => { copied.push(text); }}});
</script>
<script src="%s"></script><script src="%s"></script>
<script>
(async () => {
  const loaded = () => ['a', 'b'].every(id => document.querySelector('#' + id + ' .sm-cv')?.textContent.includes('Prompt'));
  for (let i = 0; i < 60 && !loaded(); i++) await new Promise(r => setTimeout(r, 100));
  const strip = id => document.querySelector('#' + id + ' .sm-cv');
  const text = id => strip(id)?.textContent.replace(/\\s+/g, ' ').trim();
  const first = {a: text('a'), b: text('b'), c: !!strip('c'), d: text('d'), tile: document.querySelector('#a').classList.contains('sm-cv-full'),
    tileB: document.querySelector('#b').classList.contains('sm-cv-full'),
    hotA: !!strip('a').querySelector('.sm-cv-hot'), hotB: !!strip('b').querySelector('.sm-cv-hot')};
  strip('a').querySelector('[data-act=copy]').click();
  for (let i = 0; i < 30 && !copied.length; i++) await new Promise(r => setTimeout(r, 100));
  first.copied = copied;
  first.buttons = [...strip('a').querySelectorAll('button')].map(b => b.dataset.act);
  first.sent = sent.map(m => m.type);
  first.asked = sent.map(m => m.id).sort();
  document.getElementById('out').textContent = JSON.stringify(first);
})();
</script>"""


class TileStrip(unittest.TestCase):
    def test_strip_per_image_tile_badges_green_border_and_copy_only(self):
        r = run_page(PAGE % ((CIV / "civitai_core.js").as_uri(), (CIV / "civitai.js").as_uri()))
        for text in ("Prompt ✓", "Metadata ✓", "Checkpoint ✓", "LoRAs: 3", "Base: Anima", "Usable"):
            self.assertIn(text, r["a"])
        for text in ("Prompt ✗", "Metadata ✗", "Checkpoint ✗", "LoRAs ✗", "Base: Illustrious"):
            self.assertIn(text, r["b"])
        self.assertNotIn("Usable", r["b"])
        self.assertFalse(r["c"])
        self.assertEqual(r["d"], "Copy link")  # off screen: button only, no lookup
        self.assertEqual(r["asked"], ["11", "12"])
        self.assertEqual(r["sent"], ["sm-civitai-info", "sm-civitai-info"])
        self.assertEqual(r["buttons"], ["copy"])
        self.assertTrue(r["tile"])
        self.assertFalse(r["tileB"])
        self.assertTrue(r["hotA"])
        self.assertFalse(r["hotB"])
        self.assertEqual(r["copied"], ["https://civitai.com/images/11"])


if __name__ == "__main__":
    unittest.main()

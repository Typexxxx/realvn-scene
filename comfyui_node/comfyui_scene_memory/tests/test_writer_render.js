// Test-render submit regressions for writer_render.js. Stubs the page; queues nothing.
//     node ComfyUI/custom_nodes/comfyui_scene_memory/tests/test_writer_render.js
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const source = fs.readFileSync(path.join(__dirname, '..', 'writer_render.js'), 'utf8');
const html = fs.readFileSync(path.join(__dirname, '..', 'writer_preview.html'), 'utf8');
const storedDraft = {
  id:'ab'.repeat(16), profile:'Anima', idea:'returning to the dock', prompt:'rowing a boat',
  checkpoint:'model.safetensors', context:'{}', settings:'{"render_profile":"writer-restored"}',
};
const settle = async () => { for (let i = 0; i < 50; i++) await new Promise(done => setImmediate(done)); };

function element() {
  const node = {value:'', checked:false, disabled:false, textContent:'', options:[]};
  node.replaceChildren = (...children) => { node.options = children; };
  node.append = () => {};
  node.setAttribute = () => {};
  return node;
}

// One page load. `storage` and `server` survive a reload.
async function open(storage, server, noCatalog, restoredDraft) {
  const fields = {};
  const field = id => fields[id] ||= element();
  // Reading a textarea's value normalizes its line endings in the browser.
  let draftText = '';
  Object.defineProperty(field('draft'), 'value', {
    get: () => draftText.replace(/\r\n?/g, '\n'),
    set: value => { draftText = value; },
  });
  const read = async (url, payload) => {
    if (url === 'model-catalog' && noCatalog) throw new Error('catalog failed');
    if (url === 'model-catalog') return {assets:[], families:['Anima','Krea 2','General still'], samplers:[], schedulers:[], profiles:[]};
    if (url.startsWith('guidance?')) return {settings:{}, history:[]};
    if (url.startsWith('drafts?')) return {drafts:[restoredDraft]};
    if (restoredDraft && url === 'drafts/' + restoredDraft.id) return restoredDraft;
    if (url === 'plan-recipe') {
      server.plans.push(payload);
      const id = String(++server.planned).padStart(32, '0');
      return {id, profile_id:'writer-1', stack:[], positive:'boat'};
    }
    const render = url.match(/^recipes\/(\w+)\/render$/);
    if (render && payload) return server.submit(render[1]);
    if (render) return {state:server.queued.has(render[1]) ? 'queued' : 'not queued'};
    return {id:url.split('/')[1], profile_id:'writer-1', stack:[], positive:'boat'};
  };
  const window = {};
  const context = vm.createContext({
    field, read, draftRenderProfile:'writer-1', draftId:'', draftOriginal:'', window, URLSearchParams,
    document:{createElement:element, createTextNode:element},
    Option:function (title, value) { this.value = value; },
    localStorage:{getItem:k => storage.get(k) ?? null, setItem:(k, v) => storage.set(k, String(v)),
                  removeItem:k => storage.delete(k)},
    setTimeout:() => 0, clearTimeout:() => {},
  });
  vm.runInContext(source, context);
  await settle();
  field('writerPrimary').value = 'auto';
  field('draft').value = 'boat';
  if (restoredDraft) {
    Object.assign(context, {defaultWriterModel:'writer:latest', refreshWriterModels:async () => {},
      showContext:() => {}, status:text => { field('status').textContent = text; }});
    const history = [];
    field('draftHistory').append = button => history.push(button);
    const start = html.indexOf('async function load()');
    await vm.runInContext(html.slice(start, html.indexOf("field('profile').onchange", start)) + '\nload()', context);
    await history[0].onclick();
    assert.strictEqual(field('draft').value, restoredDraft.prompt.replace(/\r\n?/g, '\n'));
  }
  return {field, window, click:async () => { field('generateImage').onclick(); await settle(); }};
}

function server(first) {
  const state = {planned:0, plans:[], queued:new Set(), calls:0};
  state.submit = async id => {
    if (++state.calls === 1 && first) return first(state, id);
    state.queued.add(id);
    return {prompt_id:id};
  };
  return state;
}

const lostReply = (state, id) => { state.queued.add(id); throw new TypeError('Failed to fetch'); };

const tests = {
  async 'planning an unchanged restored draft sends its ID'() {
    const backend = server();
    const page = await open(new Map(), backend, false, storedDraft);
    await page.field('planRecipe').onclick();
    assert.strictEqual(backend.plans.length, 1);
    assert.strictEqual(backend.plans[0].scene, 'rowing a boat');
    assert.strictEqual(backend.plans[0].writer_profile, 'writer-restored');
    assert.strictEqual(backend.plans[0].draft_id, storedDraft.id);
  },
  async 'textarea line endings preserve the original multiline draft and ID'() {
    const backend = server();
    const draft = {...storedDraft, prompt:'rowing a boat\r\narriving at sunset'};
    const page = await open(new Map(), backend, false, draft);
    await page.field('planRecipe').onclick();
    assert.strictEqual(backend.plans[0].draft_id, draft.id);
    assert.strictEqual(backend.plans[0].scene, draft.prompt);
  },
  async 'replacement text does not send the restored draft ID'() {
    const backend = server();
    const page = await open(new Map(), backend, false, storedDraft);
    page.field('draft').value = 'a forest path';
    await page.field('planRecipe').onclick();
    assert.strictEqual(backend.plans.length, 1);
    assert.strictEqual(backend.plans[0].scene, 'a forest path');
    assert.strictEqual(Object.hasOwn(backend.plans[0], 'draft_id'), false);
  },
  async 'a second click after a lost reply does not queue a second render'() {
    const backend = server(lostReply);
    const page = await open(new Map(), backend);
    await page.click();
    assert.strictEqual(page.field('generateImage').disabled, false);
    await page.click();
    assert.strictEqual(backend.queued.size, 1);
    assert.strictEqual(backend.planned, 1);
  },
  async 'a reload during submit does not queue a second render'() {
    const storage = new Map();
    // The server received the job, but the page goes away before the reply.
    const backend = server((state, id) => { state.queued.add(id); return new Promise(() => {}); });
    await (await open(storage, backend)).click();
    backend.queued.clear();   // not listed in the queue yet
    const reloaded = await open(storage, backend);
    await reloaded.click();
    assert.strictEqual(backend.planned, 1);
    assert.deepStrictEqual([...backend.queued], ['1'.padStart(32, '0')]);
  },
  async 'a refused submit lets the next click plan a new render'() {
    const backend = server(() => { throw Object.assign(new Error('Batch running'), {status:409}); });
    const page = await open(new Map(), backend);
    await page.click();
    await page.click();
    assert.strictEqual(backend.planned, 2);
  },
  async 'an acknowledged submit lets the next click plan a new render'() {
    const backend = server();
    const page = await open(new Map(), backend);
    await page.click();
    backend.queued.clear();
    page.field('generateImage').disabled = false;
    await page.click();
    assert.strictEqual(backend.planned, 2);
  },
  async 'a text-only family picks no render model and keeps the chosen family'() {
    for (const family of ['Wan 2.2', 'Other video', 'MOSS-Image']) {
      const page = await open(new Map(), server());
      page.field('writerPrimary').value = '1';
      page.field('profile').value = family;
      assert.strictEqual(await page.window.sceneMemoryWriterSelection(), null);
      assert.strictEqual(page.field('profile').value, family);
    }
  },
  async 'an image family still asks for a render model'() {
    const page = await open(new Map(), server());
    page.field('profile').value = 'Anima';
    assert.strictEqual((await page.window.sceneMemoryWriterSelection()).writer_auto, true);
  },
  async 'a render found after a reload no longer counts as unconfirmed'() {
    const storage = new Map();
    const backend = server((state, id) => { state.queued.add(id); return new Promise(() => {}); });
    await (await open(storage, backend)).click();
    const reloaded = await open(storage, backend);   // still queued, so the page finds it
    backend.queued.clear();
    reloaded.field('generateImage').disabled = false;
    await reloaded.click();
    assert.strictEqual(backend.planned, 2);
  },
  async 'a server error with nothing queued does not trap the button'() {
    const backend = server(() => { throw Object.assign(new Error('Server error'), {status:500}); });
    const page = await open(new Map(), backend);
    await page.click();
    await page.click();
    assert.strictEqual(backend.planned, 2);
  },
  async 'a server error after the job was queued does not queue it twice'() {
    const backend = server((state, id) => {
      state.queued.add(id);
      throw Object.assign(new Error('Server error'), {status:500});
    });
    const page = await open(new Map(), backend);
    await page.click();
    await page.click();
    assert.strictEqual(backend.planned, 1);
    assert.strictEqual(backend.queued.size, 1);
  },
  async 'a text-only family does not depend on the model list'() {
    const page = await open(new Map(), server(), true);
    page.field('profile').value = 'Wan 2.2';
    assert.strictEqual(await page.window.sceneMemoryWriterSelection(), null);
  },
  async 'the page reports HTTP status on a refused request'() {
    const start = html.indexOf('async function read(');
    const context = {base:'', fetch:async () => ({ok:false, status:409, text:async () => 'busy'})};
    vm.runInNewContext(html.slice(start, html.indexOf('function controls', start)) + ';this.read=read', context);
    await assert.rejects(context.read('x'), error => error.status === 409);
  },
};

(async () => {
  let failed = 0;
  for (const [name, run] of Object.entries(tests)) {
    try { await run(); console.log('ok   ' + name); }
    catch (error) { failed++; console.log('FAIL ' + name + ': ' + error.message.split('\n')[0]); }
  }
  console.log(`${Object.keys(tests).length - failed} passed, ${failed} failed`);
  process.exitCode = failed ? 1 : 0;
})();

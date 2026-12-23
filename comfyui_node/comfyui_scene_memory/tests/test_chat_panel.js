// Chat box regressions. Stubs the page and the server; writes and renders nothing.
//     node ComfyUI/custom_nodes/comfyui_scene_memory/tests/test_chat_panel.js
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const root = path.join(__dirname, '..');
const source = fs.readFileSync(path.join(root, 'chat_panel.js'), 'utf8');
const settle = async () => { for (let i = 0; i < 50; i++) await new Promise(done => setImmediate(done)); };

function element(tag = 'div') {
  const node = {tag, value:'', textContent:'', disabled:false, hidden:false, children:[]};
  node.append = (...children) => { node.children.push(...children); };
  node.after = child => { node.image = child; };
  return node;
}

// One page load. `storage` and `server` survive a reload.
async function open(storage, server) {
  const fields = {};
  const field = id => fields[id] ||= element();
  const read = async (url, payload) => {
    if (url === 'make') { server.made.push(payload); return server.make(payload); }
    return server.status ? server.status() : {state:'complete', images:['SceneMemory/boat.png']};
  };
  const timers = [];
  vm.runInNewContext(source, {
    field, read, URLSearchParams, Uint8Array, setTimeout:run => timers.push(run),
    crypto:{getRandomValues:bytes => { server.ids++; return bytes.fill(server.ids); }},
    window:{sceneMemoryWriterSelection:async () => ({writer_profile:'writer-9'}),
            SceneMemoryRating:{mount:(container, options) => server.mounts.push({container, options})}},
    document:{createElement:element},
    localStorage:{getItem:k => storage.get(k) ?? null, setItem:(k, v) => storage.set(k, String(v)),
                  removeItem:k => storage.delete(k)},
  });
  await settle();
  const lines = () => field('chatLog').children;
  return {field, lines, timers, text:() => lines().map(line => line.textContent).join('\n'),
          picture:() => lines().map(line => line.image).find(Boolean),
          tick:async () => { timers.splice(0).forEach(run => run()); await settle(); },
          send:async text => { if (text !== undefined) field('chatInput').value = text; field('chatSend').onclick(); await settle(); }};
}

const reply = {recipe_id:'a'.repeat(32), prompt:'safe, 1girl, boat', checkpoint:'model.safetensors'};
const server = (make = () => reply) => ({made:[], mounts:[], ids:0, make});
const failing = status => () => { throw Object.assign(new Error(status ? 'Writer busy.' : 'Failed to fetch'), status ? {status} : {}); };

const tests = {
  async 'a shown image gets rating buttons for its recipe'() {
    const backend = server(() => ({...reply, second_model:'b.safetensors'}));
    const page = await open(new Map(), backend);
    await page.send('a woman on a boat');
    assert.strictEqual(backend.mounts.length, 1);
    assert.deepStrictEqual(JSON.parse(JSON.stringify(backend.mounts[0].options)),
                           {image_name:'boat.png', subfolder:'SceneMemory', recipe_id:'a'.repeat(32), model_b:'b.safetensors'});
  },
  async 'one message shows the checkpoint, the prompt and then the image'() {
    const backend = server();
    const page = await open(new Map(), backend);
    await page.send('a woman on a boat');
    assert.deepStrictEqual([backend.made[0].idea, backend.made[0].request_id.length, backend.made[0].render_selection.writer_profile],
                           ['a woman on a boat', 32, 'writer-9']);
    assert.match(page.text(), /a woman on a boat/);
    assert.match(page.text(), /model\.safetensors/);
    assert.match(page.text(), /safe, 1girl, boat/);
    const picture = page.lines().map(line => line.image).find(Boolean);
    assert.match(picture.src, /filename=boat\.png/);
    assert.strictEqual(page.field('chatInput').value, '');
  },
  async 'the reply names the writer pick reason and the tier when it has them'() {
    const page = await open(new Map(), server(() => ({...reply, reason:'lace and velvet suit it', tier:'quick'})));
    await page.send('a woman on a couch');
    assert.match(page.text(), /model\.safetensors \(quick\) — chosen because lace and velvet suit it/);
    const plain = await open(new Map(), server());
    await plain.send('a woman on a boat');
    assert.doesNotMatch(plain.text(), /chosen because/);
  },
  async 'after a lost reply the next send repeats the same request'() {
    let lost = true;
    const backend = server(() => { if (lost) { lost = false; failing()(); } return reply; });
    const page = await open(new Map(), backend);
    await page.send('first idea');
    assert.match(page.text(), /will not be rendered twice/);
    await page.send('second idea');
    assert.strictEqual(backend.made[1].request_id, backend.made[0].request_id);
    assert.strictEqual(backend.made[1].idea, 'first idea');
    assert.strictEqual(page.field('chatInput').value, 'second idea');
  },
  async 'a reload keeps the unconfirmed request'() {
    const storage = new Map();
    await (await open(storage, server(failing()))).send('first idea');
    const backend = server();
    const page = await open(storage, backend);
    await page.send('');
    assert.strictEqual(backend.made[0].idea, 'first idea');
  },
  async 'a refused request gives the text back and starts fresh next time'() {
    let refused = true;
    const backend = server(() => { if (refused) { refused = false; failing(409)(); } return reply; });
    const page = await open(new Map(), backend);
    await page.send('first idea');
    assert.match(page.text(), /Writer busy\./);
    assert.strictEqual(page.field('chatInput').value, 'first idea');
    await page.send();
    assert.notStrictEqual(backend.made[1].request_id, backend.made[0].request_id);
  },
  async 'discard drops the unconfirmed request'() {
    let lost = true;
    const backend = server(() => { if (lost) { lost = false; failing(500)(); } return reply; });
    const page = await open(new Map(), backend);
    await page.send('first idea');
    page.field('chatDiscard').onclick();
    await page.send('second idea');
    assert.strictEqual(backend.made[1].idea, 'second idea');
  },
  async 'an empty message sends nothing'() {
    const backend = server();
    await (await open(new Map(), backend)).send('   ');
    assert.strictEqual(backend.made.length, 0);
  },
  async 'a failed status check keeps watching the image'() {
    let checks = 0;
    const backend = server();
    backend.status = () => { if (!checks++) failing()(); return {state:'complete', images:['SceneMemory/boat.png']}; };
    const page = await open(new Map(), backend);
    await page.send('a woman on a boat');
    await page.tick();
    assert.ok(page.picture());
  },
  async 'a reload during a render brings the image back once'() {
    const storage = new Map();
    const slow = server();
    slow.status = () => ({state:'rendering'});
    await (await open(storage, slow)).send('a woman on a boat');
    assert.ok((await open(storage, server())).picture());
    assert.strictEqual((await open(storage, server())).lines().length, 0);
  },
  async 'a refused status check stops watching'() {
    const storage = new Map();
    const backend = server();
    backend.status = failing(404);
    const page = await open(storage, backend);
    await page.send('a woman on a boat');
    assert.strictEqual(page.timers.length, 0);
    assert.strictEqual((await open(storage, server())).lines().length, 0);
  },
  async 'two tabs sending at once share one request'() {
    const storage = new Map(), backend = server();
    const first = await open(storage, backend), second = await open(storage, backend);
    first.field('chatInput').value = 'first idea';
    second.field('chatInput').value = 'second idea';
    first.field('chatSend').onclick();
    second.field('chatSend').onclick();
    await settle();
    assert.deepStrictEqual(backend.made.map(made => made.idea), ['first idea', 'first idea']);
    assert.strictEqual(backend.made[1].request_id, backend.made[0].request_id);
    assert.strictEqual(second.field('chatInput').value, 'second idea');
  },
  async 'an answer removes only its own pending request'() {
    const storage = new Map();
    const other = JSON.stringify({idea:'other tab', request_id:'f'.repeat(32)});
    const backend = server(() => { storage.set('sceneMemoryChatPending', other); return reply; });
    await (await open(storage, backend)).send('first idea');
    assert.strictEqual(storage.get('sceneMemoryChatPending'), other);
  },
  async 'the chat box says it makes Anima images only'() {
    assert.match(fs.readFileSync(path.join(root, 'writer_preview.html'), 'utf8'), /Anima images only/);
  },
  async 'the chat box takes its own row and a wide child cannot stretch a column'() {
    const html = fs.readFileSync(path.join(root, 'writer_preview.html'), 'utf8');
    assert.ok(html.includes('#write>section[aria-label=Chat],#write>section[aria-label="Chat renders"]{grid-column:1/-1}'));
    assert.match(html, /#write>section\{min-width:0\}/);
  },
  async 'the page has the chat box and loads its script after the picker script'() {
    const html = fs.readFileSync(path.join(root, 'writer_preview.html'), 'utf8');
    for (const id of ['chatLog', 'chatInput', 'chatSend', 'chatDiscard']) assert.ok(html.includes(`id="${id}"`), id);
    assert.ok(html.indexOf('/scene-memory/writer/chat.js') > html.indexOf('/scene-memory/writer/render-controls.js'));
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

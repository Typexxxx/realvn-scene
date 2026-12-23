// Rating buttons: keep/skip/stars. Fake page and server; nothing is saved.
//     node ComfyUI/custom_nodes/comfyui_scene_memory/tests/test_rating_buttons.js
const assert = require('assert');
const path = require('path');
const {mount} = require(path.join(__dirname, '..', 'rating_buttons.js'));

function element(tag) {
  const node = {tag, children:[], attrs:{}, textContent:'', disabled:false};
  node.append = (...kids) => node.children.push(...kids);
  node.setAttribute = (key, value) => { node.attrs[key] = value; };
  return node;
}
const doc = {createElement: element};
const settle = async () => { for (let i = 0; i < 20; i++) await new Promise(done => setImmediate(done)); };
const image = {image_name:'boat_00001_.png', subfolder:'SceneMemory', recipe_id:'a'.repeat(32)};

(async () => {
  // one click posts once, even when clicked again while the reply is pending
  let sent = [], release;
  const slow = body => { sent.push(body); return new Promise(done => { release = done; }); };
  let view = mount(element('div'), {...image, post:slow}, doc);
  const [keep, skip, ...stars] = view.buttons;
  stars[2].onclick(); stars[2].onclick(); keep.onclick();
  assert.strictEqual(sent.length, 1);
  assert.deepStrictEqual(sent[0], {...image, rating:6});
  assert(view.buttons.every(button => button.disabled), 'buttons wait for the reply');
  release({rating:6}); await settle();
  assert(view.buttons.every(button => !button.disabled));
  assert.strictEqual(view.status.textContent, ' Saved 6/10');
  stars[2].onclick(); assert.strictEqual(sent.length, 1, 'same value is not posted again');

  // keep = 8, skip = 2
  sent = []; view = mount(element('div'), {...image, post:async body => { sent.push(body); return {}; }}, doc);
  view.buttons[0].onclick(); await settle(); view.buttons[1].onclick(); await settle();
  assert.deepStrictEqual(sent.map(body => body.rating), [8, 2]);

  // retry after a lost reply sends the same body, so the server finds the same row
  sent = []; let fail = true;
  view = mount(element('div'), {...image, post:async body => { sent.push(body); if (fail) throw new Error('lost'); return {}; }}, doc);
  view.buttons[6].onclick(); await settle();
  assert.strictEqual(view.status.textContent, ' Save failed, press again');
  assert(view.buttons.every(button => !button.disabled));
  fail = false; view.buttons[6].onclick(); await settle();
  assert.deepStrictEqual(sent[0], sent[1]);
  assert.strictEqual(sent[1].rating, 10);
  assert.strictEqual(view.status.textContent, ' Saved 10/10');

  // saved state shown after reload
  view = mount(element('div'), {...image, rating:6, post:async () => assert.fail('no post on load')}, doc);
  assert.strictEqual(view.status.textContent, ' Saved 6/10');
  assert.deepStrictEqual(view.buttons.slice(2).map(button => button.attrs['aria-pressed']), ['true', 'true', 'true', 'false', 'false']);
  view = mount(element('div'), {...image, rating:2, post:async () => {}}, doc);
  assert.strictEqual(view.buttons[1].attrs['aria-pressed'], 'true');
  console.log('rating buttons ok');
})().catch(error => { console.error(error); process.exit(1); });

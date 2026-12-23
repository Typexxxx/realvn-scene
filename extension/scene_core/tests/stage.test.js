const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const src = fs.readFileSync(path.join(__dirname, '..', 'core.js'), 'utf8');
const S = new Function(src + '\nreturn SceneStage;')();

const COLORS = ['#f0a6ca','#9fd0ff','#ffd27f','#a8e6a3','#c9a7ff','#ff9f8a','#7fe0d6','#f5e17a','#ffb3e6','#b0c4ff'];

test('nameColor', () => {
  assert.equal(S.nameColor('Rin'), S.nameColor(' rin '));
  assert.equal(S.nameColor(''), '#f0a6ca');
  for (const n of ['Rin', 'Kai', 'a', 'Some Long Name', '']) assert.ok(COLORS.includes(S.nameColor(n)));
});

test('spots', () => {
  assert.deepEqual(S.spots(['Rin'], 'Rin', {}), { Rin: 'center' });
  assert.deepEqual(S.spots(['Rin'], 'Rin', { Rin: 'left' }), { Rin: 'center' });
  assert.deepEqual(S.spots(['Rin', 'Kai'], 'Rin', {}), { Rin: 'left', Kai: 'right' });
  const four = S.spots(['A', 'B', 'C', 'D'], 'D', {});
  assert.equal(Object.keys(four).length, 3);
  assert.ok('D' in four);
  const prev = S.spots(['Rin', 'Kai'], 'Kai', { Kai: 'center' });
  assert.equal(prev.Kai, 'center');
  assert.equal(prev.Rin, 'left');
  const both = S.spots(['Kai'], 'Rin', {});
  assert.ok('Kai' in both && 'Rin' in both);
});

test('weather', () => {
  assert.deepEqual(S.weather({ place: 'the hot spring', time: 'night' }), { fx: 'steam', tint: 'night' });
  assert.deepEqual(S.weather({ text: 'Rain hammered the roof', time: 'evening' }), { fx: 'rain', tint: 'dusk' });
  assert.deepEqual(S.weather({ place: 'library', time: 'noon' }), { fx: '', tint: '' });
  assert.equal(S.weather({ text: 'the brainstorm' }).fx, '');
});

test('lineFx', () => {
  assert.equal(S.lineFx('BANG! The door flew open.'), 'shake');
  assert.equal(S.lineFx('Wait?! Really?'), 'bounce');
  assert.equal(S.lineFx('She gasps.'), 'bounce');
  assert.equal(S.lineFx('Hello.'), '');
  assert.equal(S.lineFx('bangle'), '');
});

test('splitTone', () => {
  assert.deepEqual(S.splitTone('[Flirty] Kiss her'), { tone: 'flirty', text: 'Kiss her' });
  assert.deepEqual(S.splitTone('(bold) Push the door'), { tone: 'bold', text: 'Push the door' });
  assert.deepEqual(S.splitTone('[angry] go'), { tone: '', text: '[angry] go' });
  assert.deepEqual(S.splitTone('Leave'), { tone: '', text: 'Leave' });
});

test('sayDo', () => {
  assert.equal(S.sayDo('do', '*waves*'), '*waves*');
  assert.equal(S.sayDo('do', 'wave'), '*wave*');
  assert.equal(S.sayDo('say', ' hi '), 'hi');
  assert.equal(S.sayDo('do', '  '), '');
});

test('readSettings', () => {
  const defs = { textSpeed: 18, autoSpeed: 1800, fontScale: 1, outline: 2, panelOpacity: 0.55 };
  assert.deepEqual(S.readSettings(() => null), defs);
  assert.equal(S.readSettings(() => 'abc').fontScale, 1);
  assert.equal(S.readSettings((k) => (k === 'smv-text-speed' ? '99' : null)).textSpeed, 80);
  assert.deepEqual(S.readSettings(() => { throw new Error('x'); }), defs);
});

test('pillText', () => {
  assert.equal(S.pillText({ chapter: 'The Letter', time: 'night' }), 'The Letter · Night');
  assert.equal(S.pillText({ chapter: '', time: '' }), '');
  assert.equal(S.pillText({ time: 'dawn' }), 'Dawn');
});

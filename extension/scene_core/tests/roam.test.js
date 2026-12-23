const test = require('node:test');
const assert = require('node:assert/strict');
const R = require('../roam.js');

const area = {
  id: 'a',
  name: 'Area',
  entrance: 'hall',
  places: {
    hall: {
      id: 'hall',
      name: 'Hall',
      look: '',
      links: { north: 'kitchen', east: 'garden', down: 'cellar', west: 'nowhere' },
      out: false,
      picture: 'ready',
      seen: true,
    },
    kitchen: {
      id: 'kitchen',
      name: 'Kitchen',
      look: '',
      links: {},
      out: false,
      picture: 'ready',
      seen: true,
    },
    cellar: {
      id: 'cellar',
      name: 'Cellar',
      look: '',
      links: {},
      out: false,
      picture: 'failed',
      seen: false,
    },
    garden: {
      id: 'garden',
      name: 'Garden',
      look: '',
      links: {},
      out: true,
      picture: 'queued',
      seen: false,
    },
  },
};

test('step follows links', () => {
  assert.equal(R.step(area, 'hall', 'ArrowUp', null), 'kitchen');
  assert.equal(R.step(area, 'hall', 'w', null), 'kitchen');
  assert.equal(R.step(area, 'hall', 'PageDown', null), 'cellar');
});

test('step ignores keys from inputs', () => {
  for (const target of [{ tagName: 'INPUT' }, { tagName: 'textarea' }, { isContentEditable: true }]) {
    assert.equal(R.step(area, 'hall', 'ArrowUp', target), null);
  }
});

test('step returns null without link', () => {
  assert.equal(R.step(area, 'hall', 'ArrowDown', null), null);
  assert.equal(R.step(area, 'hall', 'ArrowLeft', null), null);
  assert.equal(R.step(area, 'hall', 'x', null), null);
  assert.equal(R.step(null, 'hall', 'ArrowUp', null), null);
});

test('tint is empty by day', () => {
  for (const v of ['day', 'morning', '', undefined]) assert.equal(R.tint(v), '');
  const night = R.tint('night');
  const evening = R.tint('Evening');
  assert.notEqual(night, '');
  assert.notEqual(evening, '');
  assert.notEqual(night, evening);
});

test('tint: only whole words night, midnight and tonight are dark', () => {
  const night = R.tint('night');
  for (const v of ['late afternoon', 'Late morning', 'late', 'nightly', 'latest']) assert.equal(R.tint(v), '', v);
  for (const v of ['late at night', 'Midnight', 'tonight', 'deep NIGHT']) assert.equal(R.tint(v), night, v);
});

test('peopleHere puts followers first', () => {
  const data = {
    people: [
      { name: 'A', place: 'hall', follows: false },
      { name: 'B', place: 'kitchen', follows: true },
      { name: 'C', place: 'hall', follows: true },
      { name: 'D', place: 'hall', follows: false },
    ],
  };
  assert.deepEqual(R.peopleHere(data, 'hall').map((p) => p.name), ['C', 'A', 'D']);
});

test('peopleHere is empty without people', () => {
  assert.deepEqual(R.peopleHere({}, 'hall'), []);
  assert.deepEqual(R.peopleHere(null, 'hall'), []);
});

test('mount is browser-only', () => {
  assert.equal(typeof R.mount, 'function');
});

test('progressText counts ready', () => {
  const three = {
    places: {
      a: { picture: 'ready' },
      b: { picture: 'ready' },
      c: { picture: 'queued' },
    },
  };
  assert.equal(R.progressText(three), '2 of 3 rooms ready');
  assert.equal(R.progressText({ places: {} }), '0 of 0 rooms ready');
});

test('exitsAt lists exits only at the entrance', () => {
  const house = {
    exits: [{ name: 'Street', to: null, state: 'new' }],
    places: { hall: { out: true }, kitchen: { out: false } },
  };
  assert.deepEqual(R.exitsAt(house, 'hall'), house.exits);
  assert.deepEqual(R.exitsAt(house, 'kitchen'), []);
  assert.deepEqual(R.exitsAt(house, 'nowhere'), []);
  assert.deepEqual(R.exitsAt({ places: { hall: { out: true } } }, 'hall'), []);
  assert.deepEqual(R.exitsAt(null, 'hall'), []);
});

test('exitLabel says writing, painting, failed and full', () => {
  const area = {};
  const at = (state) => R.exitLabel({ name: 'Street', state }, area);
  assert.equal(at('new'), 'Street');
  assert.equal(at('ready'), 'Street');
  assert.equal(at('writing'), 'Street (writing...)');
  assert.equal(at('painting'), 'Street (painting)');
  assert.equal(at('failed'), 'Street (could not write, try again)');
  assert.equal(at('full'), 'No room for more places');
});

test('no follow button without host.follow', () => {
  assert.equal(R.canFollow({}), false);
  assert.equal(R.canFollow({ follow: 'x' }), false);
});

test('follow button with host.follow', () => {
  assert.equal(R.canFollow({ follow: () => {} }), true);
});

test('leave button uses host.leaveLabel', () => {
  assert.equal(R.leaveLabel({ leaveLabel: 'BACK TO TOWN' }), 'BACK TO TOWN');
});

test('leave button defaults to BACK TO STORY', () => {
  assert.equal(R.leaveLabel({}), 'BACK TO STORY');
  assert.equal(R.leaveLabel({ leaveLabel: '' }), 'BACK TO STORY');
  assert.equal(R.leaveLabel({ leaveLabel: 5 }), 'BACK TO STORY');
});

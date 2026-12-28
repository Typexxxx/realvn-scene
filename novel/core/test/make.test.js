import test from 'node:test'
import assert from 'node:assert/strict'
import { newGame } from '../../../extension/engine/index.js'
import { act, hear, pages, tell } from '../features/index.js'
import { have } from '../features/money.js'

const story = { card: { name: 'Mira' }, settings: {}, plan: { setting: 'modern', premise: 'A cafe.' } }
const save = () => hear(story, { id: 's', game: newGame({ seed: 1, main: 'Mira' }), turns: [] }, 'item: +flour | item: +eggs | item: +ribbon', 0).save
const view = s => pages(story, s).find(p => p.key === 'make').data
const says = o => ({ askAi: async () => typeof o === 'string' ? o : JSON.stringify(o), rng: () => 0 })
const cake = { name: 'Sponge cake', type: 'food', note: 'Soft.', used: [1, 2], value: 99999, stat: 'senses', level: 'easy', minutes: 90 }
const make = (s, opts, more = {}) => act(story, s, 'make', { type: 'make', parts: view(s).bag.slice(0, 2).map(i => i.id), wish: 'a cake', kind: 'cook', ...more }, opts)

test('an old save: the bag is on the table, nothing made yet', () => {
  const v = view(save())
  assert.deepEqual(v.bag.map(i => i.name), ['flour', 'eggs', 'ribbon'])
  assert.equal(v.last, null)
  assert.equal(pages({ ...story, settings: { off: ['shop'] } }, save()).some(p => p.key === 'make'), false)
})
test('two to five things of your own and a wish, or nothing is asked', async () => {
  const s = save(), askAi = async () => assert.fail('asked')
  const id = view(s).bag[0].id
  for (const bad of [{ parts: [id] }, { parts: [id, id] }, { parts: [id, 'nope'] }, { wish: ' ' }, { wish: 'a pipe bomb' }]) {
    const got = await make(s, { askAi }, bad)
    assert.ok(got.error)
    assert.equal(got.save, s)
  }
})
test('used parts go, one bounded result comes, time passes', async () => {
  const s = save()
  const got = await make(s, says(cake))
  assert.deepEqual(view(got.save).bag.map(i => i.name), ['ribbon', 'Sponge cake'])
  // parts are worth 12 each: 1.5 * 24 + half of 120
  assert.equal(got.save.world.shop.bag[1].value, 96)
  assert.equal(got.save.game.mins, s.game.mins + 90)
  assert.equal(view(got.save).last.quality, 'good')
  assert.match(tell(story, got.save), /made Sponge cake/)
  assert.equal(have(got.save), have(s))
})
test('the roll decides plain or spoiled', async () => {
  const plain = await make(save(), { ...says(cake), rng: () => 0.6 })
  assert.equal(plain.save.world.shop.bag.at(-1).value, 67)
  const bad = await make(save(), { ...says(cake), rng: () => 0.999 })
  assert.equal(bad.save.world.shop.bag.at(-1).name, 'spoiled Sponge cake')
  assert.equal(bad.save.world.shop.bag.at(-1).value, 0)
})
test('junk, a refusal or a weapon from the AI changes nothing; odd fields are tamed', async () => {
  const s = save()
  for (const answer of ['sorry', '{', '[]', { name: '' }, { no: 'That cannot be done here.' }, { ...cake, name: 'Nerve gas bomb' }]) {
    const got = await make(s, says(answer))
    assert.ok(got.error, JSON.stringify(answer))
    assert.equal(got.save, s)
  }
  const odd = await make(s, says({ name: 'Paste', used: ['x', 9], value: -4, minutes: 1e9 }))
  assert.deepEqual(view(odd.save).bag.map(i => i.name), ['ribbon', 'Paste'])
  assert.equal(odd.save.world.shop.bag.at(-1).value, 0)
  assert.equal(odd.save.game.mins, s.game.mins + 720)
})

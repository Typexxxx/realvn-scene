import test from 'node:test'
import assert from 'node:assert/strict'
import { newGame } from '../../../extension/engine/index.js'
import { act, hear, pages, tell, FEATURES } from '../features/index.js'
import { pay, have } from '../features/money.js'

const story = { card: { name: 'Mira' }, plan: { setting: 'modern' }, settings: {} }
const save = () => ({ id: 's', game: newGame({ seed: 1, main: 'Mira' }), turns: [] })

test('money moves only as the hidden line says, never below nothing', () => {
  const a = hear(story, save(), 'feel: Mira up | money: -30 coffee and cake | money: +$10 a tip', 0)
  assert.equal(have(a.save), 460)
  assert.deepEqual(a.notices, ['−30 dollars: coffee and cake', '+10 dollars: a tip'])
  assert.equal(have(hear(story, a.save, 'money: -9999 a car', 0).save), 0)
  assert.equal(pay(a.save, 461, 'x'), false)
  assert.equal(pay(a.save, -5, 'x'), false)
})
test('the save that came in is not changed, and a switched-off feature is silent', () => {
  const s = save()
  hear(story, s, 'money: -30 coffee', 0)
  assert.equal(s.world, undefined)
  const off = { ...story, settings: { off: ['money'] } }
  assert.equal(pages(off, s).some(p => p.key === 'money'), false)
  assert.doesNotMatch(tell(off, s), /carries/)
})
test('a feature may ask the AI, can refuse, and a broken one does not cost the turn', async () => {
  const f = { key: 'try', start: () => ({ n: 0 }), act: (c, a) => a.bad ? { error: 'No.' } : { ask: { system: '', prompt: 'p', max: 9 } },
    answer: (c, a, text) => { c.save.world.try.n = text; return { happened: 'It rained.', turn: 'I leave.' } }, hear() { throw new Error('x') } }
  FEATURES.push(f)
  try {
    const got = await act(story, save(), 'try', {}, { askAi: async () => 'seven' })
    assert.equal(got.save.world.try.n, 'seven')
    assert.equal(got.turn, 'I leave.')
    assert.match(tell(story, got.save), /It rained\./)
    assert.equal((await act(story, save(), 'try', { bad: 1 })).error, 'No.')
    assert.equal(have(hear(story, got.save, 'money: -30 tea', 5).save), 450)
  } finally { FEATURES.pop() }
})
test('an act that takes story time moves the clock and every feature', async () => {
  const seen = []
  const f = { key: 'try', start: () => ({}), act: () => ({ minutes: 240 }), tick: (c, m) => { seen.push([c.mins, m]) } }
  FEATURES.push(f)
  try {
    const got = await act(story, save(), 'try', {})
    assert.equal(got.save.game.mins, 540 + 240)
    assert.deepEqual(seen, [[780, 240]])
  } finally { FEATURES.pop() }
})

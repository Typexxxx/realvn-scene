import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readTag, step, note, view, newGame } from '../index.js'

test('reads every entry', () => {
  const f = readTag('time +2h | feel Heather: trust up, warmth up a lot, because he kept his word | goal new: find the key | fact Harbour Nine: the old smugglers\' dock | bond Heather: friends | status Heather: +tired 4h | place Dock: wet boards | saw Mira: you kissed Heather | risk 2: charm hard | promise Sam: bring the map')
  assert.equal(f.time, 120)
  assert.deepEqual(f.feel[0], { name: 'Heather', why: 'he kept his word', changes: [{ axis: 'trust', delta: 4 }, { axis: 'warmth', delta: 8 }] })
  assert.deepEqual(f.goals[0], { op: 'new', text: 'find the key' })
  assert.equal(f.facts[0].subject, 'Harbour Nine')
  assert.deepEqual(f.bond[0], { name: 'Heather', to: 'friends' })
  assert.deepEqual(f.status[0], { name: 'Heather', add: true, word: 'tired', mins: 240 })
  assert.equal(f.places[0].text, 'wet boards')
  assert.equal(f.saw[0].name, 'Mira')
})

test('twelve entries at most', () => {
  assert.equal(readTag(Array.from({ length: 30 }, (_, i) => `fact S${i}: t`).join(' | ')).facts.length, 12)
})

test('sloppy writing', () => {
  const f = readTag('[[GAME: TIME next Morning\n"Feel Dr. Heather  Trust +, WARMTH down a little because  rude"\n| bond Heather Close Friends | status you -tired | goal find the   key | risk 1 Wits |\n time: +1h 30m ]]')
  assert.equal(f.time, 90)
  assert.deepEqual(f.feel[0].changes, [{ axis: 'trust', delta: 4 }, { axis: 'warmth', delta: -2 }])
  assert.equal(f.bond[0].to, 'close')
  assert.equal(f.status[0].add, false)
  assert.equal(f.goals[0].op, 'new')
  assert.deepEqual(f.risks[0], { n: 1, stat: 'wits', level: 'normal' })
  assert.equal(readTag('time next morning').time, 'next morning')
  assert.equal(readTag('time +2h').time, 120)
  assert.equal(readTag('time +3d').time, 1440)
  assert.equal(readTag('feel Heather: trust −').feel[0].changes[0].delta, -4)
})

test('the example words echoed back are ignored', () => {
  const f = readTag('time +20m | feel NAME: trust up a little, because REASON | goal new: TEXT | fact SUBJECT: TEXT')
  assert.deepEqual([f.time, f.feel.length, f.goals.length, f.facts.length], [20, 0, 0, 0])
})

test('junk never throws', () => {
  for (const junk of [undefined, null, 5, {}, [], '', '|||', 'bananas 4 | feel | bond : | fact | risk 99 | status', '\u0000'.repeat(50)]) {
    assert.doesNotThrow(() => readTag(junk))
    assert.doesNotThrow(() => step(newGame({ seed: 1, main: 'A', player: 'B' }), { type: 'reply', facts: junk }))
    assert.doesNotThrow(() => step(junk, junk))
    assert.doesNotThrow(() => note(junk, junk))
    assert.doesNotThrow(() => view(junk))
    assert.doesNotThrow(() => newGame(junk))
  }
  const bad = { feel: [null, { name: 5 }], goals: 'x', status: [{}], bond: [{ name: null }] }
  assert.doesNotThrow(() => step(newGame({ main: 'A' }), { type: 'reply', facts: bad, present: 'no', place: 4 }))
})

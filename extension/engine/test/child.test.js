import test from 'node:test'
import assert from 'node:assert/strict'
import { soundsUnderage } from '../text.js'
import { newGame, note, step } from '../index.js'

test('ages: real children are found, look-alike wording is not', () => {
  for (const t of ['She is 16.', "I'm 15, from Ohio", 'He is only 12', 'sixteen years old', 'a 17-year-old girl', 'Age: 9', 'She is a minor.', 'He is still a kid.'])
    assert.equal(soundsUnderage(t), true, t)
  for (const t of ['Age: 1,200', 'Aged 1,000 years', 'She is a minor noble', 'He is a minor celebrity', 'She is still a kid at heart', 'She is a child of the forest', 'She is 10 minutes late', 'He is 18.', 'She is 26', 'She is 16,000 years old', 'nineteen years old'])
    assert.equal(soundsUnderage(t), false, t)
})

const LINE = /never anything romantic or sexual/
const kid = extra => {
  const s = newGame({ seed: 1, main: 'Ann', player: 'Sam', ...extra })
  s.people.lily = { ...structuredClone(s.people.ann), name: 'Lily', main: false, child: true }
  return s
}
test('the child line is there with bonds off, people off, or as the fourth person', () => {
  for (const key of ['bonds', 'people']) {
    const s = step(kid(), { type: 'act', act: 'setting', key, value: false }).state
    assert.match(note(s, { present: ['Ann', 'Lily'] }), LINE, key)
  }
  const s = kid()
  for (const n of ['bea', 'cat', 'dee']) s.people[n] = { ...structuredClone(s.people.ann), name: n, main: false }
  assert.match(note(s, { present: ['Ann', 'bea', 'cat', 'dee', 'Lily'] }), LINE)
})
test('the child line is there when the player is the child, and never for adults only', () => {
  assert.match(note(newGame({ main: 'Ann', player: 'Sam', persona: 'Sam is 15 years old' }), { present: ['Ann'] }), /Sam is a child/)
  assert.doesNotMatch(note(kid(), { present: ['Ann'] }), LINE)
})

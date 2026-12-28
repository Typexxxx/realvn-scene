import test from 'node:test'
import assert from 'node:assert/strict'
import { newGame } from '../../../extension/engine/index.js'
import { person } from '../../../extension/engine/state.js'
import { pages, hear, act } from '../features/index.js'

const story = { card: { name: 'Mira' }, settings: {}, plan: { setting: 'modern', cast: [{ name: 'Mira', age: 52, role: 'runs the cafe' }, { name: 'Tomas Reed', age: 34, role: 'dock worker' }] } }
const turn = (place, present, time = 'evening') => ({ you: '', beats: [{ scene: { place, time, present } }, { text: 'Rain.' }] })
const save = (turns = []) => ({ id: 's', place: '', game: newGame({ seed: 1, main: 'Mira' }), turns })
const data = s => pages(story, s).find(p => p.key === 'people').data

test('nobody is shown before being met', () => {
  const d = data(save())
  assert.deepEqual(d.people, [])
  assert.equal(d.others, true)
  assert.doesNotMatch(JSON.stringify(d), /Tomas|Mira|dock/)
})
test('a met person has cast age and role, hidden numbers stay hidden, last meeting from the scenes', () => {
  const s = save([turn('Harbour', ['Mira']), turn('Cafe', ['Mira'], 'night'), turn('Flat', [])])
  Object.assign(s.game.people.mira, { likes: 'rain', secret: 'owes money' })
  const d = data(s), [mira] = d.people
  assert.deepEqual([mira.age, mira.role, mira.impression, mira.axes, mira.likes], [52, 'runs the cafe', 'seems wary', null, ''])
  assert.deepEqual(mira.last, { place: 'Cafe', time: 'night', ago: 1, day: null })
  assert.equal(d.others, true)
  assert.doesNotMatch(JSON.stringify(d), /owes money|Tomas/)
})
test('the story day of the last meeting is written down after a turn', () => {
  const s = save([turn('Cafe', ['Mira'])])
  s.game.mins = 2 * 1440 + 600
  assert.equal(data(hear(story, s, '', 0).save).people[0].last.day, 3)
})
test('twelve people, matched to the cast by part of the name', () => {
  const s = save([turn('Cafe', ['Mira'])])
  for (const n of ['Tomas', ...'BCDEFGHIJK'.split('').map(x => 'Guest ' + x)]) s.game.people[n.toLowerCase()] = person(n)
  const d = data(s)
  assert.equal(d.people.length, 12)
  assert.equal(d.people.find(p => p.name === 'Tomas').role, 'dock worker')
  assert.equal(d.others, false)
})
test('somebody met in only one scene is in the album, without numbers', () => {
  const s = save([turn('Cafe', ['Mira', 'Tomas', 'Alex']), turn('Cafe', ['Mira'])])
  s.game.player = 'Alex'
  const d = data(s), tomas = d.people.find(p => p.name === 'Tomas')
  assert.deepEqual([tomas.axes, tomas.stands, tomas.impression, tomas.role, tomas.last.ago], [null, null, '', 'dock worker', 1])
  assert.deepEqual(d.people.map(p => p.name), ['Mira', 'Tomas'])
  assert.equal(d.others, false)
})

const ofMira = (over, game = {}) => {
  const s = save([turn('Cafe', ['Mira'])])
  Object.assign(s.game.people.mira, over)
  Object.assign(s.game, { present: ['Mira'] }, game)
  return s
}
const states = l => l.steps.map(x => x.state)

test('the ladder shows what was reached and says what comes next', () => {
  const l = data(ofMira({ bond: 'friend' })).people[0].ladder
  assert.deepEqual(states(l), ['reached', 'reached', 'here', 'ahead', 'ahead', 'ahead'])
  assert.match(l.next, /Close friends/)
})
test('a breakup is shown as what was lost', () => {
  const l = data(ofMira({ bond: 'close friend', track: 'broken', exBond: 'partner' })).people[0].ladder
  assert.deepEqual(states(l), ['reached', 'reached', 'reached', 'here', 'lost', 'lost'])
  assert.match(l.next, /broken up/)
})
test('a child has no dating steps and no shift', () => {
  const p = data(ofMira({ bond: 'friend', child: true })).people[0]
  assert.deepEqual(p.ladder.steps.map(x => x.name), ['stranger', 'acquaintance', 'friend', 'close friend'])
  assert.deepEqual(p.can, ['hour'])
})
test('time together is offered only with somebody here who is known', () => {
  assert.deepEqual(data(ofMira({ bond: 'acquaintance' })).people[0].can, ['shift', 'hour'])
  assert.deepEqual(data(ofMira({ bond: 'stranger' })).people[0].can, [])
  assert.deepEqual(data(ofMira({ bond: 'friend' }, { present: [] })).people[0].can, [])
})
test('time together gives the story a line and leaves the clock to it', async () => {
  const s = ofMira({ bond: 'friend' })
  const got = await act(story, s, 'people', { type: 'together', how: 'shift', name: 'Mira' })
  assert.equal(got.save.game.mins, s.game.mins)
  assert.match(got.turn, /shift.*Mira/)
  assert.deepEqual(got.save.game.people.mira.axes, s.game.people.mira.axes)
  const no = await act(story, ofMira({ bond: 'friend', child: true }), 'people', { type: 'together', how: 'shift', name: 'Mira' })
  assert.ok(no.error)
  assert.equal(no.turn, '')
})

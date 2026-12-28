import test from 'node:test'
import assert from 'node:assert/strict'
import { newGame } from '../../../extension/engine/index.js'
import { pages, act, hear, tell } from '../features/index.js'

const story = { card: { name: 'Mira' }, settings: {}, plan: { setting: 'modern' } }
const save = () => ({ id: 's', place: 'Cafe', game: newGame({ seed: 1, main: 'Mira' }), turns: [] })
const data = s => pages(story, s).find(p => p.key === 'calendar').data
function play(s, day, text, place = 'Cafe') {
  const next = { ...s, place, game: { ...s.game, mins: (day - 1) * 1440 + 600 },
    turns: [...s.turns, { you: '', beats: [{ scene: { place, present: ['Mira'] } }, { text }, { who: 'Tomas', say: 'Hi.' }] }] }
  return hear(story, next, '', 10).save
}

test('each story day keeps where you were, who you met and one line cut at a word', () => {
  let s = play(save(), 1, 'The rain ' + 'keeps falling '.repeat(20))
  s = play(s, 1, 'Later.', 'Harbour')
  const [d] = data(s).days
  assert.deepEqual([d.day, d.places, d.met], [1, ['Cafe', 'Harbour'], ['Mira', 'Tomas']])
  assert.ok(d.line.length <= 121 && /(keeps|falling)…$/.test(d.line), d.line)
  assert.equal(data(s).today, 1)
})
test('a closed promise is the line of its day', () => {
  let s = play(save(), 1, 'Morning.')
  s.game.goals = [{ id: 'g1', text: 'Bring bread', kind: 'promise', state: 'open', who: '' }]
  assert.deepEqual(data(s).promises, ['Bring bread'])
  s.game.goals = [{ ...s.game.goals[0], state: 'done' }]
  s = play(s, 2, 'Noon.')
  assert.equal(data(s).days[1].line, 'Promise done: Bring bread')
})
test('at most 200 days are kept', () => {
  let s = save()
  for (let day = 1; day <= 205; day++) s = play(s, day, 'x')
  assert.equal(data(s).days.length, 200)
  assert.equal(data(s).days[0].day, 6)
})
test('a reminder reaches the AI on its day only', async () => {
  const a = await act(story, save(), 'calendar', { remind: { day: 3, text: 'Mira\'s birthday' } })
  assert.equal(data(a.save).reminders[0].day, 3)
  assert.doesNotMatch(tell(story, a.save), /birthday/)
  a.save.game.mins = 2 * 1440 + 60
  assert.match(tell(story, a.save), /birthday/)
  a.save.game.mins = 3 * 1440 + 60
  assert.doesNotMatch(tell(story, a.save), /birthday/)
  const b = await act(story, a.save, 'calendar', { remove: data(a.save).reminders[0].id })
  assert.deepEqual(data(b.save).reminders, [])
})
test('a refused reminder changes nothing', async () => {
  const s = save()
  s.game.mins = 5 * 1440
  for (const action of [{ remind: { day: 2, text: 'x' } }, { remind: { day: 9.5, text: 'x' } }, { remind: { day: 9999, text: 'x' } }, { remind: { day: 9, text: ' ' } }, { remove: 1 }, {}]) {
    const got = await act(story, s, 'calendar', action)
    assert.ok(got.error, JSON.stringify(action))
    assert.equal(got.save, s)
  }
})

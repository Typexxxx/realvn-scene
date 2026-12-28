import test from 'node:test'
import assert from 'node:assert/strict'
import { newGame } from '../../../extension/engine/index.js'
import { person } from '../../../extension/engine/state.js'
import { pages, act, hear, tell } from '../features/index.js'

const story = { card: { name: 'Mira', description: 'Runs the cafe.' }, settings: {}, plan: { setting: 'modern', cast: [{ name: 'Mira', age: 52, role: 'runs the cafe' }, { name: 'Tomas', age: 34, role: 'dock worker' }] } }
const old = { ...story, plan: { ...story.plan, setting: 'fantasy' } }
const rng = () => 0.5
function save(present = []) {
  const s = { id: 's', place: 'Harbour', game: newGame({ seed: 1, main: 'Mira', player: 'Alex' }),
    turns: [{ you: '', beats: [{ scene: { place: 'Cafe', present: ['Mira'] } }, { text: 'Rain.' }] }] }
  Object.assign(s.game, { mins: 12 * 60, place: 'Harbour', present })
  return s
}
const data = (s, st = story) => pages(st, s).find(p => p.key === 'phone').data
const mira = (s, st) => data(s, st).contacts.find(c => c.name === 'Mira')
const numbered = (s = save()) => hear(story, s, 'number: Mira', 0).save
const write = (s, reply, st = story, text = 'Are you up?') => act(st, s, 'phone', { send: 'Mira', text },
  { rng, askAi: async () => typeof reply === 'string' ? reply : JSON.stringify(reply) })
const later = (s, mins, st = story) => hear(st, { ...s, game: { ...s.game, mins: s.game.mins + mins } }, '', mins)

test('a phone needs a number, a letter only a meeting', async () => {
  assert.equal(mira(save()).number, false)
  assert.match((await write(save(), { reply: 'x' })).error, /number/)
  assert.equal(mira(numbered()).number, true)
  assert.equal(mira(save(), old).number, true)
  assert.equal(data(save(), old).title, 'Letters')
})
test('asking for the number is a turn, and only from an acquaintance', async () => {
  const no = await act(story, save(), 'phone', { ask: 'Mira' })
  assert.ok(no.error)
  const s = save()
  s.game.people.mira.bond = 'friend'
  assert.match((await act(story, s, 'phone', { ask: 'Mira' })).turn, /Mira.*number/)
})
test('an answer comes, unread until opened, and the writing AI knows of it', async () => {
  const got = await write(numbered(), { reply: 'Yes, come by.', wait: 0 })
  assert.deepEqual(mira(got.save).msgs.map(m => [m.from, m.text]), [['you', 'Are you up?'], ['them', 'Yes, come by.']])
  assert.equal(pages(story, got.save).find(p => p.key === 'phone').badge, 1)
  assert.match(tell(story, got.save), /Yes, come by\./)
  const read = await act(story, got.save, 'phone', { read: 'Mira' })
  assert.equal(data(read.save).badge, 0)
})
test('asleep or cross, the answer comes after story time and is not seen before', async () => {
  const s = numbered()
  s.game.mins = 2 * 60
  const got = await write(s, { reply: 'Morning.' })
  assert.doesNotMatch(JSON.stringify(data(got.save)), /Morning/)
  assert.deepEqual(later(got.save, 60).notices, [])
  const next = later(got.save, 8 * 60)
  assert.deepEqual(next.notices, ['A message from Mira.'])
  assert.equal(mira(next.save).msgs.at(-1).text, 'Morning.')
  const cross = numbered()
  cross.game.people.mira.axes.hurt = 60
  assert.equal(mira((await write(cross, { reply: 'What.' })).save).msgs.length, 1)
})
test('they may not answer', async () => {
  assert.equal(mira((await write(numbered(), { reply: '' })).save).msgs.length, 1)
})
test('somebody in the same room looks up and talks, no AI is asked', async () => {
  const s = numbered(save(['Mira']))
  const got = await act(story, s, 'phone', { send: 'Mira', text: 'Psst' }, { askAi: async () => assert.fail('asked') })
  assert.ok(got.notices.includes('They are right beside you.'))
  assert.match(got.turn, /Psst/)
})
test('junk from the AI changes nothing or is cut to shape', async () => {
  const s = numbered()
  for (const junk of ['', 'sure!', '[1]', '{"reply": 5']) {
    const got = await write(s, junk)
    assert.ok(got.error, junk)
    assert.equal(got.save, s)
  }
  const got = await write(s, { reply: 'a'.repeat(999), wait: -50, meet: { place: 5, time: '99:99', day: 'x' } })
  assert.equal(mira(got.save).msgs.at(-1).text.length, 300)
  assert.deepEqual(mira(got.save).dates, [])
})
test('a date agreed by message reaches the story when due, and a missed one too', async () => {
  const got = await write(numbered(), { reply: 'Yes.', meet: { place: 'the pier', time: '18:00', day: 0 } })
  assert.deepEqual(mira(got.save).dates.map(d => [d.place, d.at, d.state]), [['the pier', 18 * 60, 'set']])
  assert.doesNotMatch(tell(story, got.save), /is due/)
  const due = later(got.save, 5.5 * 60).save
  assert.match(tell(story, due), /meet Mira at the pier.*is due/)
  const gone = later(due, 4 * 60).save
  assert.equal(mira(gone).dates[0].state, 'missed')
  assert.match(tell(story, gone), /missed/)
  assert.doesNotMatch(tell(story, later(gone, 10).save), /missed/)
  const kept = later({ ...due, place: 'The Pier', game: { ...due.game, present: ['Mira'] }, turns: [...due.turns, { you: '', beats: [] }] }, 30).save
  assert.equal(mira(kept).dates[0].state, 'kept')
})
test('people write first, only people the story knows', () => {
  const got = hear(story, save(), 'text: Mira: you left your scarf here | text: Nobody Atall: hi', 0)
  assert.deepEqual(got.notices, ['A message from Mira.'])
  assert.equal(mira(got.save).number, true)
  assert.equal(mira(got.save).msgs[0].text, 'you left your scarf here')
  assert.deepEqual(data(got.save).contacts.map(c => c.name), ['Mira'])
})
test('how to write first is said at most once in a few turns', () => {
  let s = save(), said = 0
  for (let i = 0; i < 12; i++) { s = hear(story, s, '', 5).save; said += /text: NAME:/.test(tell(story, s)) }
  assert.ok(said >= 1 && said <= 3, String(said))
})
test('a child gets no private messages and nothing romantic', async () => {
  const s = save()
  s.game.people.lily = Object.assign(person('Lily'), { child: true })
  s.turns.push({ you: '', beats: [{ scene: { place: 'Cafe', present: ['Lily'] } }] })
  const got = hear(story, s, 'number: Lily | text: Lily: can we kiss | text: Lily: I found a shell', 0).save
  assert.deepEqual(data(got).contacts.find(c => c.name === 'Lily').msgs.map(m => m.text), ['I found a shell'])
  const no = await act(story, got, 'phone', { send: 'Lily', text: 'hello' }, { askAi: async () => assert.fail('asked') })
  assert.ok(no.error)
})
test('refused acts change nothing', async () => {
  const s = numbered()
  for (const action of [{ send: 'Mira', text: ' ' }, { send: 'Bob', text: 'x' }, { read: 'Bob' }, { ask: 'Bob' }, {}]) {
    const got = await act(story, s, 'phone', action)
    assert.ok(got.error)
    assert.equal(got.save, s)
  }
})
test('writing again before the answer came loses nothing', async () => {
  const s = numbered()
  s.game.mins = 2 * 60
  const first = await write(s, { reply: 'The first.' })
  const got = await write(first.save, { reply: 'The second.' }, story, 'Hello?')
  assert.deepEqual(got.notices, ['A message from Mira.'])
  assert.deepEqual(mira(later(got.save, 9 * 60).save).msgs.map(m => m.text), ['Are you up?', 'Hello?', 'The first.', 'The second.'])
})
test('a date is made when the answer arrives, and never answered after its hour', async () => {
  const night = numbered()
  night.game.mins = 2 * 60
  const got = await write(night, { reply: 'Noon.', meet: { place: 'the pier', time: '12:00', day: 0 } })
  assert.deepEqual(mira(got.save).dates, [])
  assert.equal(mira(later(got.save, 8 * 60).save).dates[0].state, 'set')
  const soon = await write(night, { reply: 'Come at seven.', meet: { place: 'the pier', time: '07:00', day: 0 } })
  assert.equal(mira(soon.save).msgs.at(-1).text, 'Come at seven.')
  assert.equal(mira(soon.save).dates[0].state, 'set')
})
test('an answer at once is announced', async () => {
  assert.deepEqual((await write(numbered(), { reply: 'Yes.', wait: 0 })).notices, ['A message from Mira.'])
})

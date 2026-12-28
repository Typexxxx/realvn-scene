// What the first run with the real writer showed.
import test from 'node:test'
import assert from 'node:assert/strict'
import { game, reply, run, act, set, at, answer, heather, noteFor, view, note, step, readTag } from './help.js'
import { NOTE_MAX } from '../note.js'

const clockOf = s => [view(s).now.day, view(s).now.clock]

test('the player becoming known drops the person made from their name', () => {
  let s = game({ player: '' })
  for (const place of ['Quay', 'Dock']) s = reply(s, '', { present: ['Heather', 'Alex'], place }).state
  s = run(s, 'status Alex: +tired 4h')
  assert.ok(view(s).people.some(p => p.name === 'Alex'))
  s = step(s, { type: 'player', name: 'Alex' }).state
  assert.equal(s.player, 'Alex')
  assert.deepEqual(view(s).people.map(p => p.name), ['Heather Vale'])
  assert.equal(s.seen.alex, undefined)
  assert.deepEqual(view(s).statuses.map(x => x.who), ['You'])
  assert.equal(step(s, { type: 'player', name: 'Heather' }).state.player, 'Alex') // a known name stays
})

test('every reply is asked for the line, with a reminder after one without it', () => {
  const on = noteFor(game())
  assert.match(on, /End EVERY reply with this hidden line, last of all\. Always give time, .*; the rest only for what changed: \[\[game: time/)
  const off = noteFor(set(game(), 'time', false))
  assert.match(off, /End EVERY reply/)
  assert.match(off, /none when nothing changed/)
  assert.doesNotThrow(() => readTag('none'))
  assert.deepEqual(readTag('none'), readTag(''))
  const late = note(game(), { present: ['Heather'], missing: true })
  assert.match(late, /left the hidden line out/)
  assert.doesNotMatch(on, /left the hidden line out/)
  assert.ok(late.length <= NOTE_MAX)
})

test('risk has its own sentence, only when ideas are asked for', () => {
  const s = game()
  assert.match(noteFor(s), /For each suggested next idea that could fail .*give its risk, with the number of that idea\./)
  assert.doesNotMatch(note(s, { present: ['Heather'], ideas: false }), /risk/)
  assert.doesNotMatch(noteFor(set(s, 'dice', false)), /risk/)
})

test('a risk copied with the placeholder words is still read', () => {
  assert.deepEqual(readTag('risk 1: STAT wits LEVEL hard').risks, [{ n: 1, stat: 'wits', level: 'hard' }])
  assert.deepEqual(readTag('risk NUMBER: STAT LEVEL').risks, [])
  assert.match(noteFor(game()), /risk 2: STAT LEVEL\]\].*Like: risk 2: wits hard\./s)
})

test('the clock follows the words for the time of day', () => {
  const say = (s, time, tag = '') => reply(s, tag, { time }).state
  let s = say(game(), 'Monday morning') // 9:00 and ten minutes
  assert.deepEqual(clockOf(s), [1, '09:10'])
  s = say(s, 'just after sunset')
  assert.deepEqual(clockOf(s), [1, '18:00'])
  s = say(s, 'just after sunset') // the same word again does not push
  assert.deepEqual(clockOf(s), [1, '18:10'])
  s = say(s, 'early afternoon') // earlier today: left alone
  assert.deepEqual(clockOf(s), [1, '18:20'])
  s = say(s, 'dawn')
  assert.deepEqual(clockOf(s), [2, '06:00'])
  s = say(s, 'midnight')
  assert.deepEqual(clockOf(s), [3, '00:00'])
  s = say(s, 'the morning') // already past midnight: the same calendar day
  assert.deepEqual(clockOf(s), [3, '09:00'])
  s = say(s, 'noon', 'time +1h')
  assert.deepEqual(clockOf(s), [3, '12:00'])
  s = say(s, '', 'time +1h')
  assert.deepEqual(clockOf(say(s, 'noon')), [3, '13:10']) // an empty line keeps the last word
})

test('a promise or goal said to be kept or broken closes, never adds', () => {
  for (const [end, state] of [['— kept', 'done'], ['- fulfilled', 'done'], ['(done)', 'done'], ['kept', 'done'], ['- broken', 'failed'], ['(failed)', 'failed']]) {
    let s = run(game(), 'goal new: rebuild the pump by tonight')
    s = run(s, `promise Heather: rebuild the pump by tonight ${end}`)
    assert.deepEqual(view(s).goals.map(g => g.state), [state], end)
  }
  const s = run(game(), 'promise Heather: bring the sails - kept', 'goal new: find the key (done)')
  assert.deepEqual(view(s).goals, [])
})

test('a list for likes, nature or secret is joined', () => {
  const s = at({ likes: ['clear water', 'good seals'], nature: ['dry', 'watchful'], secret: ['she ran the dock'] })
  assert.deepEqual([heather(s).likes, heather(s).nature, heather(s).secret], ['clear water, good seals', 'dry, watchful', 'she ran the dock'])
})

test('entries split by semicolons, as the writer does beside the story tag', () => {
  const f = readTag('time +4h | feel Jonas: trust up, because it came off; and it was clean; feel Petra: respect up; status Alex: +tired 4h; risk 1: senses normal')
  assert.deepEqual([f.time, f.feel.map(x => x.name), f.status.length, f.risks.length], [240, ['Jonas', 'Petra'], 1, 1])
  assert.equal(f.feel[0].why, 'it came off; and it was clean') // a semicolon inside a sentence stays
})

test('the place the story is already in is not announced as new', () => {
  let r = reply(game(), 'place Low Tide: a bar', { place: 'Low Tide' })
  assert.deepEqual(r.notices.filter(n => n.kind === 'place'), [])
  assert.equal(r.state.places.length, 1)
  let s = run(game(), '')
  r = reply(s, 'place The Harbour: wet stone', { place: 'Low Tide' })   // the one just left
  assert.deepEqual(r.notices.filter(n => n.kind === 'place'), [])
  r = reply(s, 'place Old Mill: dusty', { place: 'Old Mill' })
  assert.deepEqual(r.notices.filter(n => n.kind === 'place').map(n => n.text), ['New place: Old Mill'])
})

test('the recap is asked for the reader: short, what happened, no advice', () => {
  const r = step(run(game(), ''), { type: 'act', act: 'recap', reply: 'Heather sold the boat.' })
  assert.match(r.asks[0].prompt, /reader/)
  assert.match(r.asks[0].prompt, /no advice/i)
  assert.match(r.asks[0].prompt, /Heather sold the boat\./)
})

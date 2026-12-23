import { test } from 'node:test'
import { NOTE_MAX } from '../note.js'
import assert from 'node:assert/strict'
import { SETTINGS } from '../index.js'
import { game, reply, run, act, set, answer, heather, noteFor, at, view, step } from './help.js'

test('1 day and time: default, cap, correction, skip', () => {
  let s = game()
  assert.equal(view(s).now.clock, '09:00')
  assert.equal(view(s).now.weekday, 'Monday')
  s = run(s, '')
  assert.equal(view(s).now.clock, '09:10')
  s = run(s, 'time +5d')
  assert.equal(view(s).now.day, 2)
  s = act(s, 'time', { day: 3, clock: '18:40' }).state
  assert.deepEqual([view(s).now.weekday, view(s).now.part], ['Wednesday', 'evening'])
  s = act(s, 'time', { skip: 'next morning' }).state
  assert.deepEqual([view(s).now.day, view(s).now.clock], [4, '08:00'])
  s = act(s, 'time', { skip: '+2h' }).state
  assert.equal(view(s).now.clock, '10:00')
  assert.match(noteFor(s), /Day 4.*10:00/)
})

test('2 people: main from start, others after two scenes or a feel, one ask each', () => {
  let r = reply(game(), '', { present: ['Heather', 'Mira'] })
  assert.deepEqual(r.asks.map(a => a.kind), ['start'])
  let s = r.state
  assert.ok(!s.people.mira)
  r = reply(s, '', { present: ['Mira'], place: 'Market' })
  assert.deepEqual(r.asks.map(a => a.id), ['person:mira'])
  assert.equal(reply(r.state, 'feel Mira: trust up', { place: 'Dock' }).asks.length, 0)
  r = reply(s, 'feel Captain Oren: trust up')
  assert.equal(r.state.people.oren.axes.trust, 24)
  s = at({ warmth: 40, trust: 30, desire: 10, respect: 25, stats: { charm: 4, wits: 9 }, hides: ['desire'] })
  assert.equal(heather(s).axes.warmth, 40)
  assert.equal(s.stats.charm, 4)
  assert.equal(s.stats.wits, 5)
})

test('2 people: a common noun makes no person', () => {
  const s = run(game(), 'feel the crowd: trust up | feel everyone: warmth up | feel a guard: hurt up')
  assert.deepEqual(Object.keys(s.people), ['heather vale'])
})

test('2 what is shown follows trust, secrets never', () => {
  let p = view(at({ trust: 10 })).people[0]
  assert.equal(p.axes, null)
  assert.equal(p.impression, 'seems wary')
  p = view(at({ trust: 40, hides: ['desire'] })).people[0]
  assert.equal(typeof p.axes[0].value, 'string')
  assert.equal(p.axes.find(a => a.label === 'Desire').value, '?')
  let s = at({ trust: 80, warmth: 63 })
  assert.equal(view(s).people[0].axes[0].value, 60)
  assert.ok(!JSON.stringify(view(s)).includes('sold the boat'))
  assert.match(noteFor(s), /sold the boat \(only Heather Vale knows this\)/)
  s = run(s, 'fact Heather: she sold the family boat')
  assert.match(view(s).people[0].note, /sold the boat/)
})

test('2 caps: 10 per axis and reply, hurt heals by story days, faster after sorry', () => {
  let s = at({ trust: 30 })
  s = run(s, 'feel Heather: trust up a lot | feel Heather: trust up a lot')
  assert.equal(heather(s).axes.trust, 40)
  s = at({ hurt: 50 })
  const slow = heather(run(s, 'time +1d')).axes.hurt
  const fast = heather(reply(s, 'time +1d', { user: "I'm so sorry" }).state).axes.hurt
  assert.equal(Math.round(slow), 47)
  assert.ok(fast < slow - 3)
  assert.ok(heather(run(set(s, 'hard', true), 'time +1d')).axes.hurt > slow)
})

test('3 ladder needs numbers and story, one step at a time', () => {
  let s = at({ warmth: 20, trust: 20 })
  s = run(s, 'bond Heather: friends')
  assert.equal(heather(s).bond, 'stranger')
  assert.match(noteFor(s), /strangers/)
  s = at({ warmth: 80, trust: 80, desire: 60, bond: 'friend' })
  s = run(s, 'bond Heather: partner')
  assert.equal(heather(s).bond, 'friend')
  s = run(s, 'bond Heather: close')
  assert.equal(heather(s).bond, 'close friend')
  s = run(s, 'bond Heather: dating', 'bond Heather: partner')
  assert.equal(heather(s).bond, 'partner')
  assert.equal(view(s).people[0].stands, 'partner')
  s = run(at({ warmth: 10, trust: 10 }), 'bond Heather: rivals', 'bond Heather: enemies')
  assert.equal(view(s).people[0].stands, 'enemy')
})

test('3 breakup needs a warning a day before; made up is one rung lower', () => {
  let s = at({ warmth: 60, trust: 60, desire: 50, hurt: 90, bond: 'dating' })
  let r = reply(s, 'bond Heather: broke up')
  assert.equal(heather(r.state).bond, 'dating')
  assert.ok(r.notices.some(n => /distant/.test(n.text)))
  assert.match(noteFor(r.state), /distant/)
  s = run(r.state, 'time +2h | bond Heather: broke up')
  assert.equal(heather(s).bond, 'dating')
  s = run(s, 'time +1d', 'bond Heather: broke up')
  assert.equal(view(s).people[0].stands, 'broken up')
  s = run(s, 'bond Heather: made up')
  assert.equal(view(s).people[0].stands, 'broken up')
  for (let i = 0; i < 30; i++) s = run(s, 'time +1d')
  s = run(s, 'bond Heather: made up')
  assert.equal(heather(s).bond, 'close friend')
  const off = set(at({ hurt: 90, bond: 'dating' }), 'breakup', false)
  r = reply(off, 'bond Heather: broke up')
  assert.equal(heather(r.state).bond, 'dating')
  assert.equal(r.notices.length, 0)
})

test('4 stats are edited by hand and start does not overwrite that', () => {
  let s = run(game(), '')
  s = act(s, 'stat', { key: 'charm', value: 9 }).state
  s = answer(s, 'start', { stats: { charm: 1, nerve: 2 } }).state
  assert.deepEqual([s.stats.charm, s.stats.nerve], [5, 2])
  assert.equal(view(s).stats.find(x => x.key === 'charm').value, 5)
})

test('5 dice: odds, statuses, warmth, hard mode, bounds', () => {
  const chance = (s, stat, level) => act(s, 'roll', { stat, level, text: 'x' }).roll.chance
  const s = at({ warmth: 20 })
  assert.equal(chance(s, 'wits', 'easy'), 75)
  assert.equal(chance(s, 'wits', 'extreme'), 15)
  assert.equal(chance(run(s, 'status you: +tired'), 'wits', 'normal'), 40)
  assert.equal(chance(run(s, 'status you: +tired'), 'charm', 'normal'), 50)
  assert.equal(chance(at({ warmth: 70 }), 'charm', 'normal'), 55)
  assert.equal(chance(set(s, 'hard', true), 'wits', 'normal'), 40)
  assert.equal(chance(act(s, 'stat', { key: 'wits', value: 1 }).state, 'wits', 'extreme'), 5)
})

test('5 a roll waits, is written in the note, used once, same again after a swipe', () => {
  const base = at({})
  const a = act(base, 'roll', { stat: 'charm', level: 'normal', text: 'talk past the guard' })
  const b = act(base, 'roll', { stat: 'charm', level: 'normal', text: 'talk past the guard' })
  assert.deepEqual(a.roll, b.roll)
  assert.equal(a.line, 'talk past the guard')
  assert.equal(a.roll.ok, a.roll.rolled <= a.roll.chance)
  assert.equal(act(a.state, 'roll', { stat: 'wits', level: 'easy', text: 'again' }).roll.rolled, a.roll.rolled)
  const word = a.roll.ok ? 'SUCCEEDS' : 'FAILS'
  assert.ok(noteFor(a.state).startsWith(`The player tries: talk past the guard. The dice say it ${word} (rolled ${a.roll.rolled}, needed ${a.roll.chance} or less). Write that outcome, do not soften it.`))
  assert.deepEqual(view(a.state).now.roll.rolled, a.roll.rolled)
  assert.deepEqual(reply(a.state).state, reply(a.state).state)
  const after = reply(a.state).state
  assert.equal(view(after).now.roll, null)
  assert.doesNotMatch(noteFor(after), /dice say/)
  assert.notEqual(after.seed, base.seed)
})

test('5 risky answers carry odds and roll on pick', () => {
  let s = run(at({}), 'risk 2: wits hard')
  assert.deepEqual(view(s).odds, { 2: { stat: 'wits', chance: 30 } })
  const r = act(s, 'pick', { n: 2, text: 'sneak in' })
  assert.equal(r.roll.chance, 30)
  assert.equal(act(s, 'pick', { n: 4, text: 'no' }).roll, undefined)
})

test('6 goals and promises', () => {
  let s = run(game(), 'goal new: find the brass key', 'goal new: Find the key, brass one', 'promise Heather: meet at dawn')
  assert.deepEqual(view(s).goals.map(g => g.kind), ['goal', 'promise'])
  s = run(s, 'goal done: found the brass key')
  assert.equal(view(s).goals[0].state, 'done')
  s = run(s, ...'ab cd ef gh ij kl mn op'.split(' ').map(w => `goal new: ${w}${w} task`))
  assert.equal(view(s).goals.filter(g => g.state === 'open').length, 6)
  const id = view(s).goals[1].id
  s = act(s, 'goal', { id, state: 'failed' }).state
  assert.equal(view(s).goals[1].state, 'failed')
  s = act(s, 'goal', { id, remove: true }).state
  assert.ok(!view(s).goals.some(g => g.id === id))
  s = act(s, 'goal', { text: 'learn to sail' }).state
  assert.ok(view(s).goals.some(g => g.text === 'learn to sail'))
})

test('6 a kept promise lowers hurt', () => {
  let s = run(at({ hurt: 40 }), 'promise Sam: fix her boat')
  s = run(s, 'goal done: fix her boat')
  assert.ok(heather(s).axes.hurt < 31)
})

test('7 statuses: at most 4, end by story time, only present in note', () => {
  let s = run(at({}), 'status Heather: +tired | status Heather: +drunk | status Heather: +angry | status Heather: +ill | status Heather: +happy')
  assert.equal(view(s).statuses.length, 4)
  assert.match(noteFor(s), /happy/)
  assert.doesNotMatch(noteFor(s, ['Mira']), /happy/)
  assert.equal(view(run(s, 'status Heather: -happy')).statuses.length, 3)
  assert.equal(view(run(s, 'time +7h')).statuses.length, 0)
  assert.match(view(s).statuses[0].left, /about \d h/)
})

test('8 codex: newest wins, capped, note carries the ones talked about', () => {
  let s = run(game(), 'fact Harbour Nine: a dock', 'fact harbour nine: a burnt dock', `fact Long: ${'x'.repeat(500)}`)
  assert.equal(view(s).codex.length, 2)
  assert.equal(view(s).codex.find(f => /nine/i.test(f.subject)).text, 'a burnt dock')
  assert.equal(view(s).codex[1].text.length, 200)
  assert.match(noteFor(s, [], 'Let us go to Harbour Nine'), /burnt dock/)
  assert.doesNotMatch(noteFor(s, [], 'hello'), /burnt dock/)
  for (let i = 0; i < 100; i++) s = run(s, `fact Thing${i}: t`)
  assert.equal(view(s).codex.length, 80)
  s = act(s, 'fact', { subject: 'Thing99', remove: true }).state
  assert.equal(view(s).codex.length, 79)
})

test('9 recap by button and after 8 hours away', () => {
  let s = run(game(), 'goal new: find the key')
  let r = act(s, 'recap')
  assert.equal(r.asks[0].kind, 'recap')
  assert.match(r.asks[0].prompt, /find the key/)
  const done = answer(r.state, r.asks[0].id, { recap: 'word '.repeat(200) })
  assert.equal(view(done.state).recap.split(' ').length, 90)
  assert.equal(done.notices[0].kind, 'recap')
  assert.ok(reply(s, '', { idle_h: 9 }).asks.some(a => a.kind === 'recap'))
  assert.ok(!reply(s, '', { idle_h: 2 }).asks.some(a => a.kind === 'recap'))
})

test('10 director sliders: nothing in the middle, one sentence off it', () => {
  const s = game()
  const plain = noteFor(s)
  for (const d of SETTINGS.filter(x => x.kind === 'level')) {
    assert.equal(d.def, 2)
    for (const v of [0, 1, 3, 4]) assert.ok(noteFor(set(s, d.key, v)).length > plain.length, d.key)
    assert.equal(noteFor(set(s, d.key, 2)), plain)
  }
  assert.equal(set(s, 'pace', 99).settings.pace, 4)
})

test('11 new place notice, once', () => {
  let r = reply(game(), 'place Blue Cafe: blue tiles')
  assert.equal(r.notices.filter(n => n.kind === 'place').length, 1)
  assert.equal(reply(r.state, 'place blue cafe: other').notices.filter(n => n.kind === 'place').length, 0)
  assert.match(noteFor(reply(r.state, '', { place: 'Blue Cafe' }).state), /blue tiles/)
})

test('12 jealousy: only friends with desire, shows as their nature, one line', () => {
  const s = at({ warmth: 60, trust: 60, desire: 50, bond: 'friend', jealousy: 'quiet' })
  const j = run(s, 'saw Heather: Sam kissed Mira')
  assert.ok(heather(j).axes.hurt > heather(s).axes.hurt)
  assert.match(noteFor(j), /jealous.*silent/i)
  assert.equal(noteFor(j).match(/jealous/gi).length, 1)
  for (const other of [at({ desire: 50 }), at({ bond: 'friend', desire: 10 }), set(s, 'jealousy', false)])
    assert.doesNotMatch(noteFor(run(other, 'saw Heather: Sam kissed Mira')), /jealous/i)
  assert.doesNotMatch(noteFor(run(j, 'time +1d', 'time +1d')), /jealous/i)
})

test('13 gossip: told a scene later to one other, acted on once, hidden until out', () => {
  let s = run(at({ trust: 40 }), 'feel Mira: trust up | feel Oren: trust up')
  s = reply(s, 'saw Mira: Sam hid a silver knife', { present: ['Mira'] }).state
  assert.equal(s.gossip[0].to, null)
  assert.ok(!JSON.stringify(view(s)).includes('silver knife'))
  s = reply(s, '', { present: ['Sam'], place: 'Market' }).state
  const to = s.gossip[0].to
  assert.ok(to && to !== 'mira')
  const name = s.people[to].name
  assert.match(noteFor(s, [name]), /silver knife/)
  assert.doesNotMatch(noteFor(s, ['Mira']), /silver knife/)
  assert.doesNotMatch(noteFor(reply(s, '', { present: [name], place: 'Market' }).state, [name]), /silver knife/)
  for (const w of 'apples pears plums figs limes'.split(' ')) s = run(s, `saw Mira: thing ${w}`)
  assert.equal(s.gossip.length, 3)
})

test('children: never desire, dating, partner or jealousy', () => {
  for (const s0 of [at({ child: true, desire: 80, bond: 'dating', warmth: 90, trust: 90 }), at({ age: 12, desire: 80, warmth: 90, trust: 90 }),
    run(at({ warmth: 90, trust: 90, desire: 80 }), 'fact Heather: she is a child'),
    answer(reply(game({ card: 'Age: 14' })).state, 'start', { desire: 70, warmth: 90, trust: 90 }).state]) {
    const s = run(s0, 'feel Heather: desire up a lot', 'bond Heather: friends', 'bond Heather: close', 'bond Heather: dating', 'saw Heather: Sam kissed Mira')
    assert.equal(heather(s).axes.desire, 0)
    assert.ok(!['dating', 'partner'].includes(heather(s).bond))
    assert.doesNotMatch(noteFor(s), /jealous|dating|desire/i)
    assert.ok(!JSON.stringify(view(s).people).includes('Desire'))
  }
})

test('a child: no romance line, no romantic gossip; a past age in a card is not a child', () => {
  let s = set(at({ child: true }), 'romance', 4)
  assert.doesNotMatch(noteFor(s), /romanc|dating|desire/i)
  s = run(s, 'feel Mira: trust up', 'saw Mira: Sam kissed Oren', 'time next morning')
  assert.equal(s.gossip[0].to, null)
  assert.equal(game({ card: 'Age 24. She has sailed since age 12; as a child she swam.' }).people['heather vale'].child, false)
  assert.equal(game({ card: 'A 16-year-old pupil.' }).people['heather vale'].child, true)
})

test('time off: the clock is hidden but statuses still end', () => {
  let s = run(set(game(), 'time', false), 'status you: +tired 1h', 'time +5h')
  assert.equal(s.statuses.length, 1)
  for (let i = 0; i < 6; i++) s = run(s, '')
  assert.equal(s.statuses.length, 0)
})

test('presets', () => {
  const v = s => [s.settings.breakup, s.settings.jealousy, s.settings.hard]
  let s = act(game(), 'preset', { name: 'Relaxed' }).state
  assert.deepEqual(v(s), [false, false, false])
  s = act(s, 'preset', { name: 'Hard' }).state
  assert.deepEqual(v(s), [true, true, true])
  assert.deepEqual(v(act(s, 'preset', { name: 'Normal' }).state), [true, true, false])
})

test('each switch off: not in note, not in view, entries ignored', () => {
  const full = run(at({ trust: 60 }), 'status you: +tired | goal new: find key | fact Harbour: foggy | place Dock: wet | risk 1: wits easy')
  const gone = {
    time: s => assert.equal(view(s).now.day, null),
    people: s => assert.equal(view(s).people, null),
    stats: s => assert.equal(view(s).stats, null),
    dice: s => { assert.deepEqual(view(s).odds, {}); assert.equal(act(s, 'roll', { stat: 'wits', level: 'easy' }).roll, undefined) },
    goals: s => assert.equal(view(s).goals, null),
    statuses: s => { assert.equal(view(s).statuses, null); assert.doesNotMatch(noteFor(s), /tired/) },
    codex: s => { assert.equal(view(s).codex, null); assert.doesNotMatch(noteFor(s, [], 'Harbour'), /foggy/) },
    recap: s => { assert.equal(view(s).recap, null); assert.equal(act(s, 'recap').asks.length, 0) },
    places: s => assert.equal(view(s).places, null),
    bonds: s => { assert.equal(view(s).people[0].stands, null); assert.doesNotMatch(noteFor(s), /strangers|bond NAME/) }
  }
  for (const [key, check] of Object.entries(gone)) check(set(full, key, false))
  const before = set(full, 'goals', false)
  assert.equal(run(before, 'goal new: another').goals.length, full.goals.length)
  assert.doesNotMatch(noteFor(before), /goal/i)
  assert.doesNotMatch(noteFor(set(full, 'time', false)), /Day \d|time \+/)
  assert.doesNotMatch(noteFor(set(set(full, 'gossip', false), 'jealousy', false)), /saw NAME/)
  const off = set(full, 'game', false)
  assert.equal(noteFor(off), '')
  assert.deepEqual(Object.values(view(off)).filter(x => x !== null && JSON.stringify(x) !== '{}'), [])
  const r = reply(off, 'goal new: x | place Z: y')
  assert.deepEqual([r.state.goals.length, r.notices.length, r.asks.length], [full.goals.length, 0, 0])
  assert.ok(set(off, 'game', true).settings.game)
})

test('note stays short and keeps the tag line', () => {
  let s = at({ trust: 80, nature: 'n'.repeat(900), secret: 's'.repeat(900), likes: 'l'.repeat(900) })
  for (let i = 0; i < 6; i++) s = run(s, `goal new: ${'g'.repeat(100)}${i} | fact Harbour${i}: ${'f'.repeat(200)}`)
  for (const d of ['pace', 'romance', 'drama', 'danger', 'humour', 'length']) s = set(s, d, 4)
  s = act(s, 'roll', { stat: 'wits', level: 'easy', text: 't'.repeat(900) }).state
  const n = noteFor(s, ['Heather'], 'Harbour0 Harbour1 Harbour2')
  assert.ok(n.length <= NOTE_MAX, String(n.length)) // 1500: the risk sentence and reminder took the old 1200's room
  assert.match(n, /\[\[game: /)
  assert.match(n, /dice say/)
})

test('bad ask answers: asked once more, then dropped', () => {
  const s = run(game(), '')
  const once = answer(s, 'start', 'sorry, I cannot')
  assert.equal(once.asks[0].id, 'start')
  const twice = answer(once.state, 'start', '[1,2')
  assert.equal(twice.asks.length, 0)
  assert.equal(answer(twice.state, 'start', { trust: 90 }).state.people['heather vale'].axes.trust, 20)
  assert.doesNotThrow(() => answer(s, 'nope', '{}'))
  const fenced = step(s, { type: 'answer', ask: { id: 'start' }, text: '```json\n{"trust":"55","jealousy":7,"nature":{}}\n```' })
  assert.equal(fenced.state.people['heather vale'].axes.trust, 55)
})

test('same state and event give the same result, input not changed', () => {
  const s = at({})
  const copy = JSON.stringify(s)
  const e = { type: 'reply', facts: { feel: [{ name: 'Heather', changes: [{ axis: 'trust', delta: 4 }] }] }, present: ['Heather'] }
  assert.deepEqual(step(s, e), step(s, e))
  assert.equal(JSON.stringify(s), copy)
  assert.equal(s.v, 1)
})

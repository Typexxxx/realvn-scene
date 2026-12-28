import { test } from 'node:test'
import assert from 'node:assert/strict'
import { frames, seats, face, room, bigShowing, afterTitle, resumeAt, textPrefs, autoMs, skipTo, chanceOf, spanOf, opensChapter, openSpeech, toSpeak, voicedCps, turnVoice, skyFor, tagsOf, choiceSpan, standIn, roads, findLines, queueLine } from '../../ui/play-logic.js'

const scene = (place, present, time = 'night') => ({ scene: { place, kind: 'x', time, present } })
const TURNS = [
  { you: '', beats: [scene('Cafe', ['Mira']), { text: 'Rain.' }, { who: 'Mira', say: 'Sit.', mood: 'happy' }, { who: 'Tomas', say: 'No.', mood: 'angry' }, { choice: 'Stay' }] },
  { you: 'Stay', beats: [scene('Dock', ['Tomas']), { who: 'Tomas', say: 'Here.' }, { next: ['bar'] }, { choice: 'Run', stat: 'nerve', level: 'hard' }, { choice: 'Wait' }] }
]

test('one box per line, in order, with the scene and who stands there', () => {
  const f = frames(TURNS)
  assert.deepEqual(f.boxes.map(b => b.text), ['Rain.', 'Sit.', 'No.', 'Here.'])
  assert.deepEqual(f.boxes.map(b => b.turn), [0, 0, 0, 1])
  assert.deepEqual(f.boxes[1].cast, [{ name: 'Mira', mood: 'happy' }])
  assert.deepEqual(f.boxes[2].cast, [{ name: 'Mira', mood: 'happy' }, { name: 'Tomas', mood: 'angry' }], 'a speaker not listed comes in')
  assert.deepEqual(f.boxes[3].cast, [{ name: 'Tomas', mood: 'neutral' }], 'a scene beat takes people out; no mood is neutral')
  assert.equal(f.boxes[3].scene.place, 'Dock')
})

test('choices are those of the last turn only; chapter end is noticed', () => {
  assert.deepEqual(frames(TURNS).choices.map(c => c.choice), ['Run', 'Wait'])
  assert.deepEqual(frames([...TURNS, { you: 'Wait', beats: [] }]).choices, [])
  assert.equal(frames([{ you: '', beats: [{ text: 'a' }, { chapter: 'done' }] }]).done, true)
})

test('no more than four people, and the speaker is always one of them', () => {
  const f = frames([{ you: '', beats: [scene('Hall', ['A', 'B', 'C', 'D', 'E']), { who: 'F', say: 'x' }] }])
  assert.equal(f.boxes[0].cast.length, 4)
  assert.ok(f.boxes[0].cast.some(p => p.name === 'F'))
})

test('seats are centred and keep left to right', () => {
  assert.deepEqual(seats(1), [800])
  for (const n of [2, 3, 4]) {
    const x = seats(n)
    assert.equal(x.length, n)
    assert.equal(x[0] + x.at(-1), 1600)
    assert.deepEqual(x, [...x].sort((a, b) => a - b))
  }
})

test('pictures: mood, else neutral, else none; a room keeps the last one until painted', () => {
  const people = { Mira: { neutral: 'n', happy: 'h' } }
  assert.equal(face(people, 'Mira', 'happy'), 'h')
  assert.equal(face(people, 'Mira', 'sad'), 'n')
  assert.equal(face(people, 'Tomas', 'sad'), null)
  assert.equal(face(people, 'constructor', 'x'), null)
  const art = { rooms: { 'Cafe|night': 'c', 'Cafe|noon': 'd' }, scene: 's' }
  const z = { url: 'z', place: 'Hall' }
  assert.equal(room(art, { place: 'Cafe', time: 'noon' }, z).url, 'd')
  assert.equal(room(art, { place: 'Cafe', time: 'dusk' }, z).url, 'c', 'same place, other time')
  assert.deepEqual(room(art, { place: 'Dock', time: 'noon' }, z), { url: 'z', place: 'Hall', away: true }, 'not painted yet: the last room, only hinted at')
  assert.deepEqual(room(art, { place: 'Dock', time: 'noon' }, null, 'Dock'), { url: 's', place: 'Dock', away: false }, 'nothing yet: the big picture')
})

test('the big picture stays for the first three boxes or until the next scene', () => {
  const long = frames([{ you: '', beats: [scene('Cafe', []), ...'abcde'.split('').map(text => ({ text }))] }]).boxes
  assert.deepEqual([0, 1, 2, 3].map(i => bigShowing(long, i, 0)), [true, true, true, false])
  const moved = frames([{ you: '', beats: [scene('Cafe', []), { text: 'a' }, scene('Dock', []), { text: 'b' }] }]).boxes
  assert.deepEqual([0, 1].map(i => bigShowing(moved, i, 0)), [true, false])
  assert.equal(bigShowing(long, 0, null), false, 'no chapter beginning, no big picture')
})

test('after the title card: wait for the painting only while it can still come', () => {
  assert.equal(afterTitle({ scenePending: true, comfy: 'busy' }, false), 'wait')
  assert.equal(afterTitle({ scenePending: true, comfy: 'closed' }, false), 'show')
  assert.equal(afterTitle({ scenePending: true, comfy: 'ok' }, true), 'show')
  assert.equal(afterTitle({ scenePending: false, comfy: 'ok' }, false), 'show')
})

test('a new story starts at its first line, a reopened one where it stopped', () => {
  assert.equal(resumeAt(TURNS.slice(0, 1), frames(TURNS.slice(0, 1)).boxes), 0)
  assert.equal(resumeAt(TURNS, frames(TURNS).boxes), 3)
  assert.equal(resumeAt([], []), 0)
})

test('text settings, auto wait and skip', () => {
  assert.deepEqual(textPrefs(undefined), { cps: 45, wait: 1.4 })
  assert.deepEqual(textPrefs({ speed: 'instant', auto: 'long' }), { cps: 0, wait: 2.8 })
  assert.deepEqual(textPrefs({ speed: 90, auto: 3 }), { cps: 90, wait: 3 })
  assert.ok(autoMs('a long line '.repeat(8), { wait: 1.4 }) > autoMs('no', { wait: 1.4 }))
  assert.equal(skipTo(1, 4), 2)
  assert.equal(skipTo(3, 4), null, 'stops at the end, where the choices are')
})

test('the chance shown beside a risky choice', () => {
  const odds = { 1: { stat: 'charm', chance: 40 }, 2: { stat: 'nerve', chance: 65 } }
  assert.equal(chanceOf(odds, { stat: 'nerve' }, 0), 65)
  assert.equal(chanceOf(odds, { stat: 'charm' }, 0), 40)
  assert.equal(chanceOf(odds, { stat: 'wits' }, 0), null)
  assert.equal(chanceOf(odds, {}, 0), null)
})

test('a long line is shown in pieces that fit the box, losing nothing', () => {
  const long = 'One two three four five. '.repeat(20).trim()
  const parts = spanOf(long, 160)
  assert.ok(parts.length > 1 && parts.every(p => p.length <= 160))
  assert.equal(parts.join(' '), long)
  assert.deepEqual(spanOf('Short.', 160), ['Short.'])
  assert.equal(frames([{ you: '', beats: [{ text: long }] }]).boxes.length, spanOf(long).length)
})

test('a chapter page opens a later turn only after a chapter ended', () => {
  assert.equal(opensChapter(TURNS.slice(0, 1)), false, 'the first own turn of a new story has no second page')
  assert.equal(opensChapter([...TURNS, { you: '', beats: [{ chapter: 'done' }] }]), true)
  assert.equal(opensChapter([{ you: '', beats: [{ chapter: 'done' }] }, ...TURNS]), false)
  assert.equal(opensChapter([]), false)
})

function rig() {
  const log = [], wait = [], players = []
  const speech = openSpeech({
    say: line => { log.push(`say ${line.text}`); return new Promise(done => wait.push(done)) },
    hush: () => log.push('hush'),
    make: (url, on) => { const p = { url, on, fade: () => log.push(`fade ${url}`) }; players.push(p); log.push(`play ${url}`); return p },
    changed: () => {}
  })
  const answer = async (k, url = `u${k}`) => { wait[k](url && { url }); await new Promise(r => setTimeout(r)) }
  return { log, players, speech, answer }
}
const line = text => ({ who: 'Mira', text, mood: 'neutral' })

test('what is spoken: the box on screen, then the next three spoken ones', () => {
  const boxes = frames(TURNS).boxes
  assert.equal(boxes[1].mood, 'happy')
  assert.deepEqual(toSpeak(boxes, 0, false).ahead.map(b => b.text), ['Sit.', 'No.', 'Here.'])
  assert.equal(toSpeak(boxes, 0, false).now, null, 'the narrator is off')
  assert.equal(toSpeak(boxes, 0, true).now.text, 'Rain.')
  assert.equal(toSpeak(boxes, 1, false).now.text, 'Sit.')
})

test('asked in order, each once; the next box fades the old sound', async () => {
  const r = rig()
  r.speech.show('0', line('a'), [line('b'), line('c')])
  r.speech.show('0', line('a'), [line('b'), line('c')])
  assert.deepEqual(r.log, ['say a', 'say b', 'say c'])
  assert.equal(r.speech.state(), 'waiting')
  await r.answer(0)
  assert.equal(r.speech.state(), 'playing')
  r.speech.show('1', line('b'), [])
  await r.answer(1)
  assert.deepEqual(r.log.slice(3), ['play u0', 'fade u0', 'play u1'])
  r.players[1].on.end(true)
  assert.equal(r.speech.state(), 'ended', 'Auto may go on after a breath')
})

test('a sound that comes too late is not played, and a silent line is not waited for', async () => {
  const r = rig()
  r.speech.show('0', line('a'))
  r.speech.show('1', line('b'))
  await r.answer(0)
  assert.equal(r.players.length, 0)
  await r.answer(1, null)
  assert.equal(r.speech.state(), null)
  r.speech.show('2', null)
  assert.equal(r.speech.state(), null)
})

test('stop keeps the line quiet, hush forgets what is waiting, replay says it again', async () => {
  const r = rig()
  r.speech.show('0', line('a'))
  r.speech.stop()
  await r.answer(0)
  r.speech.show('0', line('a'))
  assert.equal(r.players.length, 0)
  r.speech.replay()
  await r.answer(1)
  assert.equal(r.players.length, 1)
  r.speech.hush()
  assert.deepEqual(r.log.slice(-2), ['fade u1', 'hush'])
  r.speech.show('3', line('c'), [], true)
  assert.equal(r.log.at(-1), 'hush', 'a quiet arrival asks nothing and V can still say it')
  r.speech.replay()
  assert.equal(r.log.at(-1), 'say c')
})

test('letters keep pace with the voice; voices turn round through silent', () => {
  assert.equal(voicedCps(100, 5.2), 20)
  assert.ok(voicedCps(3, 30) >= 8, 'never a crawl')
  const all = [{ id: 'ryan' }, { id: 'eric' }]
  assert.equal(turnVoice(all, 'ryan', 1), 'eric')
  assert.equal(turnVoice(all, 'eric', 1), '')
  assert.equal(turnVoice(all, '', -1), 'eric')
})

test('weather is drawn only outdoors, and only what can be seen', () => {
  assert.equal(skyFor({ kind: 'rain' }, 'harbour'), 'rain')
  assert.equal(skyFor({ kind: 'storm' }, 'Street'), 'storm')
  assert.equal(skyFor({ kind: 'snow' }, 'park'), 'snow')
  for (const kind of ['cafe', 'house', 'room', 'hall', 'apartment', 'tavern', '']) assert.equal(skyFor({ kind: 'rain' }, kind), null, kind)
  assert.equal(skyFor({ kind: 'clear' }, 'park'), null)
  assert.equal(skyFor(undefined, 'park'), null)
})

test('tags: only pages that have one, with their title and a small badge', () => {
  const pages = [{ key: 'money', data: {} }, { key: 'weather', data: {} }, { key: 'phone', data: { title: 'Letters' }, badge: 3 }, { key: 'chess', data: { title: 'Salt in the Sugar, the map of it' }, badge: 0 }, { key: 'make', data: {}, badge: 40 }]
  const names = { phone: 'Phone', chess: 'Chess', make: 'Make' }
  assert.deepEqual(tagsOf(pages, names, []), [{ key: 'phone', title: 'Letters', badge: '3' }, { key: 'chess', title: 'Chess', badge: '' }, { key: 'make', title: 'Make', badge: '9+' }])
  assert.deepEqual(tagsOf(pages, names, ['phone', 'make']).map(t => t.key), ['chess'])
})

test('a thought keeps its thinker and is never spoken; a stage direction rides on the first box of its line', () => {
  const f = frames([{ you: '', beats: [{ who: 'Mira', think: 'If only he knew. '.repeat(20), mood: 'sad' }, { who: 'Mira', say: 'Hello.', does: 'leans on the counter' }] }])
  assert.equal(f.boxes[0].think, true)
  assert.equal(f.boxes[0].who, 'Mira')
  assert.deepEqual(f.boxes[0].cast, [{ name: 'Mira', mood: 'sad' }])
  assert.equal(f.boxes.at(-1).does, 'leans on the counter')
  assert.equal(f.boxes.at(-1).think, false)
  assert.equal(toSpeak(f.boxes, 0, true).now, null, 'not even by the narrator')
  assert.ok(toSpeak(f.boxes, 0, true).ahead.every(b => !b.think))
})

test('while choosing, no face lies under the choices', () => {
  for (const n of [1, 2, 3, 4]) {
    const x = seats(n, true), { left, right } = choiceSpan(n)
    assert.equal(x.length, n)
    for (const at of x) assert.ok(at + 120 <= left || at - 120 >= right, `${n} people: a face at ${at} under ${left}..${right}`)
    assert.ok(left >= 0 && right <= 1600 && x.every(at => at >= 100 && at <= 1500))
  }
  assert.deepEqual(choiceSpan(0), { left: 400, right: 1200 })
})

test('a stand-in never shows the wrong world', () => {
  assert.equal(standIn('cafe', 'modern'), 'art/cafe.webp')
  for (const setting of ['fantasy', 'historical', 'scifi', undefined]) assert.equal(standIn('tavern', setting), '', String(setting))
  assert.equal(standIn('park', 'fantasy'), 'art/garden.webp')
})

test('roads not taken: what was offered and not picked, once a turn has been answered', () => {
  assert.deepEqual(roads(TURNS, 0), [], 'the answer was the only choice')
  const more = [...TURNS, { you: 'something of my own', beats: [] }]
  assert.deepEqual(roads(more, 1), ['Run', 'Wait'])
  assert.deepEqual(roads(TURNS, 1), [], 'not answered yet')
})

test('finding words in the story', () => {
  const lines = ['Cafe, night', 'Mira hid the key behind the clock.', 'The clock strikes.', 'Rain.']
  assert.deepEqual(findLines(lines, 'CLOCK'), [1, 2])
  assert.deepEqual(findLines(lines, 'key clock'), [1])
  assert.deepEqual(findLines(lines, '  '), [])
})

test('the painting line: only while something is painted', () => {
  assert.equal(queueLine({ now: 'room', name: 'the harbour', waiting: 2 }), 'Painting: the harbour, 2 waiting')
  assert.equal(queueLine({ now: 'scene', waiting: 0 }), 'Painting: the big picture')
  assert.equal(queueLine({ now: null, waiting: 0 }), '')
  assert.equal(queueLine(undefined), '')
})

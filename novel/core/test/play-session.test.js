import test from 'node:test'
import assert from 'node:assert/strict'
import { mkdtemp, readdir, readFile, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { openVn } from '../../shell/library.js'
import { openPlay } from '../../shell/play.js'
import { startStory } from '../play.js'
import { openStore } from '../store.js'

// leaving ends the engine's unanswered questions, so the test run can end
const opened = []
test.after(() => Promise.all(opened.map(vn => vn.leave())))
const lines = (...l) => l.map(x => typeof x === 'string' ? x : JSON.stringify(x)).join('\n') + '\n'
const scene = { scene: { place: 'Harbor', kind: 'harbor', time: 'evening', present: ['Mia', 'Noa'] } }
const REPLY = lines(scene, { who: 'Mia', say: 'You came.', mood: 'joy' }, { choice: 'Lie', stat: 'wits', level: 'hard' }, { choice: 'Sit' }, '[[game: time +2h]]')
const sse = text => `data: ${JSON.stringify({ choices: [{ delta: { content: text } }] })}\n\n`
const streamed = (text, { hang, fail, signal } = {}) => {
  let sent = false
  return new Response(new ReadableStream({
    start(c) { signal?.addEventListener('abort', () => c.error(signal.reason)) },
    pull(c) {
      if (!sent) { sent = true; return c.enqueue(new TextEncoder().encode(sse(text))) }
      if (fail) c.error(new TypeError('terminated'))
      else if (!hang) c.close()
      else return new Promise(() => {})
    }
  }))
}
const until = async ok => { for (let i = 0; i < 300 && !ok(); i++) await new Promise(r => setTimeout(r, 5)); assert.ok(ok()) }
const pause = () => new Promise(r => setTimeout(r, 30))

const card = { name: 'Mia', description: 'A 24 year old cafe owner.', personality: '', scenario: '', firstMessage: 'Mia smiles.', greetings: [], examples: '', lore: [], art: null }
const plan = { title: 'T', premise: 'p', genre: 'romance', setting: 'modern', cast: [{ name: 'Mia', age: 24, role: 'owner', look: 'brown hair', main: true }],
  places: [{ name: 'Blue Cup', kind: 'cafe', look: 'warm' }], chapters: [{ title: 'One', goal: 'g' }, { title: 'Two', goal: 'g' }], opening: { place: 'Blue Cup', time: 'evening', situation: 'rain' } }

/** `ai.next`: what the writer says next; `ai.asks`: how the engine's own questions are answered. */
async function setup({ greeting = card.firstMessage, painter, describe } = {}) {
  const data = await mkdtemp(join(tmpdir(), 'vn-'))
  const store = openStore(data)
  const added = await store.addStory({ ...card, firstMessage: greeting }, { kind: 'card', file: 'mia.png' })
  await store.putStory({ ...added, plan })
  const ai = { next: () => ({ text: REPLY }), asks: () => new Promise(() => {}), bodies: [] }
  const fetch = async (url, { body, signal }) => {
    if (JSON.parse(body).messages[0].content.startsWith('You fill in notes')) return streamed(await Promise.race([ai.asks(), new Promise((_, no) => signal.addEventListener('abort', () => no(signal.reason)))]))
    ai.bodies.push(body)
    const n = ai.next()
    return n.status ? new Response('', { status: n.status }) : streamed(n.text, { ...n, signal })
  }
  const events = [], made = []
  const file = async name => { const f = join(data, name); await writeFile(f, 'x'); return f }
  const room = await file('room.png'), sprite = await file('sprite.png')
  const fake = painter || { room: () => room, sprite: () => sprite, ahead: l => made.push(l), state: () => ({ comfy: 'ok' }) }
  const vn = openPlay({
    store, painter: async () => fake, looker: fake, canPaint: true, fetch, describe: describe || (async () => null),
    aiOf: async () => ({ url: 'http://x/v1', key: 'k', model: 'm' }), emit: (...e) => events.push(e),
    address: f => f ? `url:${f.split(/[\\/]/).pop()}` : null, child: () => false, person: s => ({ name: s.card.name, look: '' }),
    roomArgs: (s, place, kind, time) => ({ place, kind, time }), remember: async () => {}, guesses: join(data, 'guesses.json')
  })
  opened.push(vn)
  const save = startStory({ ...added, card: { ...card, firstMessage: greeting }, plan }, { player: 'Ren' })
  await store.putSave(save)
  const beats = () => events.filter(e => e[0] === 'beat').map(e => e[1].beat)
  const disk = id => store.save(added.id, id || save.id)
  return { vn, store, data, ai, events, made, beats, disk, id: added.id, save, open: id => vn.play(added.id, id || save.id) }
}

test('open, take a turn, the autosave has it', async () => {
  const t = await setup()
  const first = await t.open()
  assert.deepEqual([first.saveId, first.player, first.name, first.writing, first.canRewind], [t.save.id, 'Ren', 'Mia', false, false])
  assert.deepEqual(first.chapter, { no: 1, of: 2, title: 'One', justBegan: true })
  assert.equal(t.ai.bodies.length, 0)
  assert.deepEqual([first.premise, first.setting], ['p', 'modern'])
  assert.equal(first.art.rooms['Blue Cup|evening'], 'url:room.png')
  assert.equal(first.art.people.Mia.neutral, 'url:sprite.png')
  assert.deepEqual([first.art.scene, first.art.scenePending], [null, false])
  const p = await t.vn.turn('Walk')
  assert.equal(p.turns.length, 2)
  assert.deepEqual(p.turns[1].beats, t.beats())
  assert.ok(!JSON.stringify(p.turns).includes('time +2h'))
  assert.equal(p.odds['1'].stat, 'wits')
  assert.ok(p.odds['1'].chance > 0 && !p.odds['2'])
  assert.equal(p.canRewind, true)
  assert.equal((await t.disk()).turns.length, 2)
  assert.equal(p.now.place, 'Harbor')
  assert.equal((await t.vn.turn('Lie')).now.roll.stat, 'wits')
})

test('a card without a greeting: opening the save writes the first turn', async () => {
  const t = await setup({ greeting: '' })
  t.ai.next = () => ({ status: 401 })
  assert.match((await t.open()).error, /key/)
  t.ai.next = () => ({ text: REPLY })
  const p = await t.open()
  assert.deepEqual([p.turns.length, p.turns[0].you, p.canRewind], [1, '', false])
})

test('stop: what was readable stays, else the turn never happened', async () => {
  const t = await setup()
  await t.open()
  t.ai.next = () => ({ text: lines(scene), hang: true })
  let turn = t.vn.turn('a')
  await until(() => t.beats().length === 1)
  for (const got of [t.vn.turn('b'), t.vn.saveAs('x'), t.vn.rewind(), t.vn.act('casino', {})]) assert.match((await got).error, /still/)
  assert.equal((await t.vn.stop()).turns.length, 1)
  assert.equal((await turn).turns.length, 1)
  t.ai.next = () => ({ text: lines({ text: 'One.' }), hang: true })
  turn = t.vn.turn('a')
  await until(() => t.beats().length === 2)
  assert.deepEqual((await t.vn.stop()).turns[1].beats, [{ text: 'One.' }])
  assert.equal((await t.disk()).turns.length, 2)
})

test('the AI fails: before anything readable nothing changes, after it the beats stay', async () => {
  const t = await setup()
  await t.open()
  t.ai.next = () => ({ status: 402 })
  assert.match((await t.vn.turn('a')).error, /credit/)
  assert.equal((await t.disk()).turns.length, 1)
  t.ai.next = () => ({ text: lines({ text: 'One.' }), fail: true })
  assert.equal((await t.vn.turn('a')).turns.length, 2)
  assert.equal((await t.disk()).turns.length, 2)
})

test('leaving during a turn stops it and keeps what was read', async () => {
  const t = await setup()
  await t.open()
  t.ai.next = () => ({ text: lines({ text: 'One.' }), hang: true })
  const turn = t.vn.turn('a')
  await until(() => t.beats().length === 1)
  assert.deepEqual(await t.vn.leave(), {})
  await turn
  assert.equal((await t.disk()).turns.length, 2)
  assert.ok((await t.vn.turn('b')).error)
})

test('a named save stays as it was; playing it goes on in the autosave', async () => {
  const t = await setup()
  await t.open()
  const { saveId } = await t.vn.saveAs('Before')
  await t.vn.turn('a')
  await t.vn.turn('b')
  assert.equal((await t.disk(saveId)).turns.length, 1)
  const p = await t.open(saveId)
  assert.deepEqual([p.saveId, p.turns.length], [t.save.id, 1])
  assert.equal((await t.disk()).turns.length, 3, 'only looking changes nothing')
  await t.vn.turn('c')
  assert.deepEqual([(await t.disk()).turns.map(x => x.you), (await t.disk(saveId)).turns.length], [['', 'c'], 1])
  assert.equal((await t.disk(saveId)).name, 'Before')
})

test('rewind takes turns back, ten at most, and survives reopening', async () => {
  const t = await setup()
  await t.open()
  for (let i = 0; i < 11; i++) await t.vn.turn(`t${i}`)
  await t.vn.leave()
  await t.open()
  let p
  for (let i = 0; i < 10; i++) p = await t.vn.rewind()
  assert.deepEqual([p.turns.length, p.canRewind], [2, false])
  assert.ok((await t.vn.rewind()).error)
  assert.equal((await t.disk()).turns.length, 2)
})

const answer = '{"nature":"calm","age":24,"child":false,"warmth":90,"trust":90}'
const held = t => {
  let free
  const got = new Promise(r => { free = r })
  t.ai.asks = () => got
  return free
}

test('engine answers that come during the next turn are not lost', async () => {
  const t = await setup()
  await t.open()
  const free = held(t)
  await t.vn.turn('a')
  t.ai.next = () => ({ text: lines({ text: 'One.' }), hang: true })
  const seen = t.beats().length
  const turn = t.vn.turn('b')
  await until(() => t.beats().length > seen)
  free(answer)
  await pause()
  await t.vn.stop()
  await turn
  await until(() => t.events.some(e => e[0] === 'play'))
  const save = await t.disk()
  assert.equal(save.turns.length, 3)
  assert.equal(save.game.people.mia.axes.warmth, 90)
})

test('engine answers for a turn that was taken back are dropped', async () => {
  const t = await setup()
  await t.open()
  const free = held(t)
  await t.vn.turn('a')
  await t.vn.rewind()
  free(answer)
  await pause()
  const save = await t.disk()
  assert.equal(save.turns.length, 1)
  assert.equal(save.game.people.mia.axes.warmth, 20)
})

test('a chapter ends: the next one begins with its picture, asked through painter.scene', async () => {
  const asked = []
  let done = null
  const painter = { room: () => null, sprite: () => null, ahead() {}, state: () => ({ comfy: 'ok' }), scene: a => (asked.push(a), done) }
  const t = await setup({ painter })
  const first = await t.open()
  assert.deepEqual([first.art.scene, first.art.scenePending], [null, true])
  assert.deepEqual([asked[0].place, asked[0].situation, asked[0].person.name, asked[0].child], ['Blue Cup', 'rain', 'Mia', false])
  t.ai.next = () => ({ text: lines(scene, { text: 'Done.' }, { chapter: 'done' }, '[[game: time +5m]]') })
  const p = await t.vn.turn('a')
  assert.deepEqual(p.chapter, { no: 2, of: 2, title: 'Two', justBegan: true })
  assert.equal(asked.at(-1).place, 'Harbor')
  t.ai.next = () => ({ text: REPLY })
  const after = await t.vn.turn('b')
  assert.equal(after.chapter.justBegan, false)
  assert.notEqual(asked.at(-1).id, asked[0].id)
  done = join(t.data, 'room.png')
  await t.vn.ready()
  const art = t.events.findLast(e => e[0] === 'art')[1]
  assert.deepEqual([art.scene, art.scenePending], ['url:room.png', false])
})

test('a new person gets looks in the background; a failed try is repeated a few turns later', async () => {
  let tries = 0
  const t = await setup({ describe: async (story, save, name) => ++tries === 1 ? null : { name, age: 30, role: 'sailor', look: 'red hair' } })
  await t.open()
  await t.vn.turn('a')
  await t.vn.turn('b')
  assert.equal(tries, 1)
  await t.vn.turn('c')
  await t.vn.turn('d')
  await until(() => t.events.some(e => e[0] === 'art' && e[1].people.Noa))
  assert.equal((await t.disk()).looks.noa.look, 'red hair')
})

test('someone the engine marks as a child gets no picture', async () => {
  const t = await setup()
  await t.open()
  t.ai.asks = async () => '{"age":12,"child":true}'
  await t.vn.turn('a')
  await until(() => t.events.some(e => e[0] === 'play'))
  assert.equal((await t.open()).art.people.Mia, undefined)
})

test('a page nobody has: nothing changes', async () => {
  const t = await setup()
  await t.open()
  const got = await t.vn.act('nothing', {})
  assert.deepEqual([got.notices, got.turn, got.play.turns.length], [[], '', 1])
})

test('through openVn: settings, gallery, removing a story', async () => {
  const data = await mkdtemp(join(tmpdir(), 'vn-'))
  const lock = { encrypt: s => s, decrypt: s => s }
  const vn = openVn({ data, lock, noPaint: true, config: {}, fetch: async () => streamed(REPLY) })
  await vn.setSettings({ off: ['casino', 5], text: { speed: 'fast', auto: 'long' } })
  await vn.setSettings({ text: { speed: 7, auto: 'never' } })
  const s = await vn.settings()
  assert.deepEqual([s.off, s.text], [['casino'], { speed: 'fast', auto: 'long' }])
  const { id } = await vn.importBytes('mia.json', new TextEncoder().encode(JSON.stringify({ name: 'Mia', description: 'A 24 year old.', first_mes: 'Hi.' })))
  const { saveId } = await vn.start(id, {})
  assert.deepEqual(await vn.setStory(id, { off: ['stocks'] }), {})
  const p = await vn.play(id, saveId)
  assert.equal(p.error, undefined)
  assert.ok(!p.pages.some(x => ['casino', 'stocks'].includes(x.key)))
  assert.deepEqual((await vn.library())[0].gallery, [])
  assert.match((await vn.removeStory(id)).error, /open/)
  await vn.leave()
  assert.deepEqual(await vn.removeStory(id), {})
  assert.deepEqual(await vn.library(), [])
  assert.equal((await readdir(join(data, 'trash'))).length, 1)
  assert.ok((await vn.removeStory('..')).error)
})

test('a broken story can be removed too', async () => {
  const data = await mkdtemp(join(tmpdir(), 'vn-'))
  const store = openStore(data)
  const added = await store.addStory(card, { kind: 'card', file: 'x' })
  await writeFile(join(data, 'stories', added.id, 'story.json'), '{broken')
  const vn = openVn({ data, lock: {}, noPaint: true })
  assert.deepEqual(await vn.removeStory(added.id), {})
  assert.deepEqual(await vn.library(), [])
})

test('playing on from a named save keeps every autosave it would overwrite', async () => {
  const t = await setup()
  await t.open()
  const { saveId } = await t.vn.saveAs('Before')
  const kept = async () => (await t.store.saves(t.id)).filter(s => s.name === 'Before loading')
  await t.vn.turn('a')
  await t.open(saveId)
  assert.deepEqual(await kept(), [], 'only looking keeps nothing')
  await t.vn.turn('b')
  await t.vn.turn('c')
  assert.deepEqual((await kept()).map(s => [s.run, s.turns.map(x => x.you)]), [[t.save.id, ['', 'a']]])
  await t.open(saveId)
  await t.vn.turn('d')
  assert.deepEqual((await kept()).map(s => s.turns.map(x => x.you).join()).sort(), [',a', ',b,c'], 'a later one does not cost the first')
})

test('a named save that has everything the autosave has: nothing extra is kept', async () => {
  const t = await setup()
  await t.open()
  await t.vn.turn('a')
  const { saveId } = await t.vn.saveAs('Same')
  await t.open(saveId)
  await t.vn.turn('b')
  assert.equal((await t.store.saves(t.id)).length, 2)
})

test('the guesser learns which places came up, and which were guessed when the story is left', async () => {
  const t = await setup()
  await t.open()
  t.ai.next = () => ({ text: lines(scene, { text: 'Hm.' }, { next: ['bar'] }, '[[game: time +5m]]') })
  await t.vn.turn('a')
  await t.vn.turn('b')
  await until(() => t.made.length === 2)
  const learnt = async () => JSON.parse(await readFile(join(t.data, 'guesses.json'), 'utf8')).modern
  assert.deepEqual((await learnt()).harbor, { used: 1, guessed: 0 })
  await t.vn.leave()
  assert.deepEqual((await learnt()).bar, { used: 0, guessed: 1 })
  assert.deepEqual((await learnt()).harbor, { used: 1, guessed: 0 })
})

const beatsReply = lines(scene, { who: 'Mia', say: 'Hm.', mood: 'joy', does: '*leans on the counter*' }, { who: 'Mia', think: 'If only he knew.' },
  { who: 'you', think: 'I should go.' }, { think: 'Nobody.' }, { choice: 'Sit' }, '[[game: status Ren: +tired 4h]]')

test('a stage direction and a thought are read; the player never gets one', async () => {
  const t = await setup()
  t.ai.next = () => ({ text: beatsReply })
  await t.open()
  const p = await t.vn.turn('Walk')
  assert.deepEqual(p.turns[1].beats.slice(1, -1), [{ who: 'Mia', say: 'Hm.', mood: 'joy', does: 'leans on the counter' }, { who: 'Mia', think: 'If only he knew.' }])
  assert.deepEqual(p.statuses, [{ name: 'tired', note: 'about 4 h', good: false }])
  assert.match(t.ai.bodies[0], /think/)
})

test('peek: what went to the AI and what came back, never the key', async () => {
  const t = await setup()
  await t.open()
  assert.deepEqual(await t.vn.peek(), { sent: '', answer: '' })
  await t.vn.turn('Walk')
  const got = await t.vn.peek()
  assert.match(got.sent, /Walk$/)
  assert.equal(got.answer, REPLY)
  assert.doesNotMatch(JSON.stringify(got), /Bearer|"k"/)
})

test('going back several turns at once keeps the state before', async () => {
  const t = await setup()
  await t.open()
  for (const x of ['a', 'b', 'c']) await t.vn.turn(x)
  assert.deepEqual((await t.vn.act('nothing', {})).play.canRewindTo, [1, 2, 3])
  assert.ok((await t.vn.rewindTo(0)).error)
  const p = await t.vn.rewindTo(2)
  assert.deepEqual([p.turns.length, p.canRewindTo], [2, [1]])
  const kept = (await t.store.saves(t.id)).find(s => s.name === 'Before going back')
  assert.equal(kept.turns.length, 4)
  assert.equal((await t.disk()).turns.length, 2)
})

test('a story last played days ago opens with a recap for the reader', async () => {
  const t = await setup()
  await t.open()
  await t.vn.turn('Walk')
  assert.equal((await t.vn.act('nothing', {})).play.recap, null)
  await t.vn.leave()
  await t.store.putSave({ ...await t.disk(), at: new Date(Date.now() - 3 * 86400000 - 1000).toISOString() })
  const waiting = []
  t.ai.asks = () => new Promise(done => waiting.push(done))
  const p = await t.open()
  assert.equal(p.recap.days, 3)
  assert.ok(p.recap.text)
  await until(() => waiting.length === 2)   // the recap, and the start question still open from before
  waiting.forEach(done => done('{"recap":"You met Mia at the harbor."}'))
  await until(() => t.events.some(e => e[0] === 'play' && e[1].recap?.text === 'You met Mia at the harbor.'))
  const last = t.events.findLast(e => e[0] === 'play')[1]
  assert.deepEqual(last.notices.filter(n => n.kind === 'recap'), [])
  assert.equal((await t.vn.turn('On')).recap, null)
})

test('what is being painted is told with the pictures', async () => {
  const fake = { room: () => null, sprite: () => null, ahead() {}, state: () => ({ comfy: 'failing', painting: 'room', name: 'Harbor', waiting: 2 }) }
  const t = await setup({ painter: fake })
  assert.deepEqual((await t.open()).art.queue, { now: 'room', name: 'Harbor', waiting: 2, comfy: 'ok' })
})

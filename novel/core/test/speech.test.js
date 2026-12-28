import test from 'node:test'
import assert from 'node:assert/strict'
import { EventEmitter } from 'node:events'
import { PassThrough } from 'node:stream'
import { mkdtemp, mkdir, writeFile, readdir, utimes } from 'node:fs/promises'
import { existsSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { openQwen } from '../../shell/qwen.js'
import { openSpeech, prune, words, toldOf } from '../../shell/speech.js'
import { openVn, appFile } from '../../shell/library.js'

const pause = (ms = 20) => new Promise(r => setTimeout(r, ms))
const until = async ok => { for (let i = 0; i < 400 && !ok(); i++) await pause(5); assert.ok(ok()) }

/** A fake qwen_server: `made` are the lines it got, `spawned` the processes. */
function server({ ready = true, answer = true } = {}) {
  const f = { spawned: [], made: [], ready, answer }
  f.spawn = (python, args) => {
    const child = new EventEmitter()
    child.args = [python, ...args]
    child.stdout = new PassThrough()
    child.stdin = new PassThrough()
    child.killed = false
    const out = o => child.stdout.write(JSON.stringify(o) + '\n')
    child.stdin.on('data', d => {
      for (const l of String(d).split('\n').filter(Boolean)) {
        const got = JSON.parse(l)
        f.made.push(got)
        const go = () => { writeFileSync(got.out, 'x'); out({ id: got.id, ok: true, seconds: 1 }) }
        if (f.answer === true) go()
        else f.release = go
      }
    })
    child.kill = () => { if (!child.killed) { child.killed = true; setImmediate(() => child.emit('exit', null)) } }
    child.ready = () => out({ ready: true })
    f.spawned.push(child)
    if (f.ready) setImmediate(child.ready)
    return child
  }
  return f
}

const folder = async () => {
  const d = await mkdtemp(join(tmpdir(), 'qw-'))
  await writeFile(join(d, 'config.json'), '{}')
  return d
}

async function setup({ qwen = server(), kokoro = true, story = {}, settings = {}, installed = true } = {}) {
  const dir = await mkdtemp(join(tmpdir(), 'sp-'))
  const model = await folder()
  const all = { voice: settings }
  const saved = { id: 's1', title: 'T', source: { kind: 'card' }, card: { name: 'Mia Sato', description: 'She runs a cafe. Her hair is short.', personality: '' }, plan: null, settings: {}, ...story }
  const state = { turn: 1, kids: [], save: { run: 'r', game: { player: 'Ren' }, turns: [{ beats: [
    { scene: { place: 'Cafe', present: ['Mia', 'Noa', 'Ren'] } }, { who: 'Mia', say: 'Hi.' }, { who: 'Old Tom', say: 'Evening.' }] }] } }
  const said = []
  const fake = kokoro && {
    ready: () => true,
    say: async line => { said.push(line); const f = join(dir, `${'k'.repeat(1)}${said.length}.wav`); await writeFile(f, 'x'); return f }
  }
  const speech = openSpeech({
    dir, kokoro: fake || null, spawn: qwen.spawn, python: installed ? process.execPath : join(dir, 'no.exe'), script: 'qwen_server.py',
    home: installed ? model : '',
    settings: async () => all,
    current: () => state.closed ? null : { story: saved, save: state.save, turn: `r:${state.turn}`, isChild: n => state.kids.includes(n.toLowerCase().split(' ')[0]) },
    changeStory: async (id, fn) => fn(saved),
    address: f => f && existsSync(f) ? `url:${f.split(/[\\/]/).pop()}` : null
  })
  return { speech, qwen, dir, state, said, story: saved, all }
}
const line = (who, text, mood) => ({ who, text, mood })

test('what is spoken: the words only', () => {
  assert.equal(words('*sighs* Fine (quietly) [beat] then 😊 go.'), 'Fine then go.')
  assert.equal(words('*nods*'), '')
})

test('qwen speaks, one at a time, in the order asked; the same line is made once', async () => {
  const t = await setup()
  await t.speech.open()
  await until(() => t.qwen.spawned.length === 1)
  await pause()
  const got = await Promise.all([t.speech.say(line('Mia', 'One.', 'anger')), t.speech.say(line('Old Tom', 'Two.')), t.speech.say(line('Mia', 'One.', 'anger'))])
  assert.deepEqual(got.map(g => g.by), ['qwen', 'qwen', 'qwen'])
  assert.equal(got[0].url, got[2].url)
  assert.deepEqual(t.qwen.made.map(m => m.text), ['One.', 'Two.'])
  assert.match(t.qwen.made[0].how, /woman.*angry, sharp/i)
  assert.ok(['serena', 'sohee', 'vivian', 'ono_anna'].includes(t.story.voices.mia.qwen))
  assert.equal(t.qwen.spawned[0].args.at(-1), t.qwen.spawned[0].args.at(-1))
  t.speech.close()
  assert.equal(t.qwen.spawned[0].killed, true)
})

test('everyone gets the least used speaker of their gender', async () => {
  const cast = ['A', 'B', 'C', 'D', 'E'].map(name => ({ name, age: 30, gender: 'female', voice: 'low' }))
  const t = await setup({ story: { plan: { cast } } })
  for (const c of cast) await t.speech.say(line(c.name, `I am ${c.name}.`))
  const got = cast.map(c => t.story.voices[c.name.toLowerCase()].qwen)
  assert.deepEqual([new Set(got.slice(0, 4)).size, got.length], [4, 5])
})

test('hush forgets what waits', async () => {
  const t = await setup()
  t.qwen.answer = false
  await t.speech.open()
  await pause()
  const a = t.speech.say(line('Mia', 'One.')), b = t.speech.say(line('Mia', 'Two.'))
  await until(() => t.qwen.release)
  t.speech.hush()
  t.qwen.release()
  assert.equal((await a).by, 'qwen')
  assert.deepEqual(await b, { url: null, by: null })
  assert.equal(t.qwen.made.length, 1)
  t.speech.close()
})

test('one engine per turn: Kokoro while Qwen loads, Qwen from the next turn', async () => {
  const t = await setup({ qwen: server({ ready: false }) })
  await t.speech.open()
  assert.equal((await t.speech.say(line('Mia', 'One.'))).by, 'kokoro')
  t.qwen.spawned[0].ready()
  await pause()
  assert.equal((await t.speech.say(line('Mia', 'Two.'))).by, 'kokoro')
  t.state.turn = 2
  assert.equal((await t.speech.say(line('Mia', 'Three.'))).by, 'qwen')
  t.speech.close()
})

test('the card goes to the painter and comes back', async () => {
  const t = await setup()
  t.qwen.answer = false
  await t.speech.open()
  await pause()
  const a = t.speech.say(line('Mia', 'One.'))
  await until(() => t.qwen.release)
  let taken = false
  const before = t.speech.before().then(() => { taken = true })
  await pause()
  assert.equal(taken, false, 'the line being made is finished first')
  t.qwen.release()
  await before
  assert.deepEqual([(await a).by, t.qwen.spawned[0].killed], ['qwen', true])
  t.state.turn = 2
  assert.equal((await t.speech.say(line('Mia', 'Two.'))).by, 'kokoro')
  assert.equal(t.qwen.spawned.length, 1)
  t.speech.after()
  await until(() => t.qwen.spawned.length === 2)
  await pause()
  t.qwen.answer = true
  t.state.turn = 3
  assert.equal((await t.speech.say(line('Mia', 'Three.'))).by, 'qwen')
  t.speech.close()
})

test('a process that dies is started again twice, then Kokoro', async () => {
  const t = await setup()
  await t.speech.open()
  await pause()
  for (let i = 0; i < 3; i++) {
    t.qwen.spawned.at(-1).emit('exit', 1)
    await pause()
  }
  assert.equal(t.qwen.spawned.length, 3)
  assert.equal((await t.speech.say(line('Mia', 'One.'))).by, 'kokoro')
})

test('a line that takes too long: the process is stopped, Kokoro says it', async () => {
  const d = await mkdtemp(join(tmpdir(), 'sp-')), f = server()
  f.answer = false
  const model = await folder()
  const qwen = openQwen({ python: process.execPath, script: 's.py', folder: () => model, spawn: f.spawn, lineMs: 30 })
  qwen.start()
  assert.equal(await qwen.say({ text: 'a', speaker: 'ryan', how: '', out: join(d, 'a.wav') }), false)
  assert.equal(f.spawned[0].killed, true)
  qwen.stop()
})

test('nothing installed, engine off, a child, a stranger to the narrator: silent', async () => {
  const none = { url: null, by: null }
  const bare = await setup({ kokoro: false, installed: false })
  await bare.speech.open()
  assert.deepEqual(await bare.speech.say(line('Mia', 'One.')), none)
  assert.equal(bare.qwen.spawned.length, 0)
  const off = await setup({ settings: { engine: 'off' } })
  await off.speech.open()
  assert.deepEqual(await off.speech.say(line('Mia', 'One.')), none)
  assert.equal(off.qwen.spawned.length, 0)
  const t = await setup()
  t.state.kids = ['mia']
  assert.deepEqual(await t.speech.say(line('Mia', 'One.')), none)
  assert.deepEqual(await t.speech.say(line('', 'Rain.')), none)
  t.all.voice = { narrator: true }
  assert.ok((await t.speech.say(line('', 'Rain.'))).url)
  t.state.closed = true
  assert.deepEqual(await t.speech.say(line('Mia', 'Two.')), none)
})

test('a save from before: the people met, their voices, and a chosen one', async () => {
  const t = await setup({ kokoro: true })
  const got = await t.speech.voices()
  assert.deepEqual(got.people.map(p => [p.name, p.by]), [['Mia', 'qwen'], ['Noa', 'qwen'], ['Old Tom', 'qwen']])
  assert.equal(got.speakers.length, 9)
  assert.ok(got.speakers.every(s => s.id && s.about))
  await t.speech.setVoice('Mia', 'ryan')
  assert.equal((await t.speech.voices()).people[0].speaker, 'ryan')
  await t.speech.setVoice('Mia', '')
  assert.equal((await t.speech.voices()).people[0].speaker, '')
  assert.deepEqual(await t.speech.say(line('Mia', 'One.')), { url: null, by: null })
  await assert.rejects(t.speech.setVoice('Mia', 'nobody'))
  t.all.voice = { engine: 'kokoro' }
  const k = await t.speech.voices()
  assert.ok(k.speakers.some(s => s.id === 'af_heart') && k.people[1].speaker && k.people[1].by === 'kokoro')
})

test('old sounds go when there are too many', async () => {
  const d = await mkdtemp(join(tmpdir(), 'sp-'))
  for (const [i, name] of ['a', 'b', 'c'].entries()) {
    await writeFile(join(d, `${name}.wav`), 'x'.repeat(10))
    await utimes(join(d, `${name}.wav`), 1000 + i, 1000 + i)
  }
  await mkdir(join(d, 'keep'))
  await prune(d, 20)
  assert.deepEqual((await readdir(d)).sort(), ['b.wav', 'c.wav', 'keep'])
})

test('through openVn: settings with their defaults, and only sounds are served', async () => {
  const data = await mkdtemp(join(tmpdir(), 'vn-'))
  const model = await folder()
  const bare = openVn({ data, lock: {}, noPaint: true })
  assert.deepEqual((await bare.settings()).voice, { engine: 'kokoro', narrator: false, volume: 0.9, qwen: '', ready: false })
  const vn = openVn({ data, lock: {}, noPaint: true, voice: { python: process.execPath, script: 's', home: model, spawn: server().spawn } })
  assert.equal((await vn.settings()).voice.engine, 'qwen')
  await vn.setSettings({ voice: { engine: 'off', narrator: true, volume: 7, qwen: model } })
  await vn.setSettings({ voice: { engine: 'loud', volume: 'x' } })
  assert.deepEqual((await vn.settings()).voice, { engine: 'off', narrator: true, volume: 1, qwen: model, ready: true })
  assert.deepEqual(await vn.say({ who: 'Mia', text: 'Hi.' }), { url: null, by: null })
  assert.deepEqual(await vn.hush(), {})
  assert.ok((await vn.voices()).error)
  assert.ok((await vn.setVoice('Mia', 'ryan')).error)
  assert.equal(appFile(`app://data/voices/${'a'.repeat(40)}.wav`, 'u', data), join(data, 'voices', `${'a'.repeat(40)}.wav`))
  assert.equal(appFile('app://data/voices/x.txt', 'u', data), null)
})

test('a card that never says she: the story tells', () => {
  const story = { card: { name: 'Mira' }, plan: { premise: 'Mira keeps the cafe open. Teo wants it; he is sure of himself.', cast: [{ name: 'Mira' }, { name: 'Teo' }] } }
  const save = { turns: [{ beats: [{ who: 'Mira', say: 'Fine.', mood: 'neutral' }, { text: 'She wipes the counter.' }, { text: 'Teo takes off his hat.' }, { text: 'Mira looks at Teo, and he looks away.' }] }] }
  assert.equal(toldOf(story, save, 'Mira'), 'Mira keeps the cafe open. She wipes the counter.')
  assert.equal(toldOf(story, save, 'Teo'), 'Teo wants it; he is sure of himself. Teo takes off his hat.')
})

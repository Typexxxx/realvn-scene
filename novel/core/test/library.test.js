import test from 'node:test'
import assert from 'node:assert/strict'
import { mkdtemp, readFile, readdir, mkdir, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { book, openVn, appFile } from '../../shell/library.js'

const card = (more = {}) => ({ name: 'Mia Sato', description: 'A 24 year old cafe owner. She hums.', personality: '', scenario: '', firstMessage: 'Mia smiles. "Welcome in, {{user}}."', greetings: [], examples: '', lore: [], art: null, ...more })
const story = (more = {}) => ({ id: 'Mia', title: 'Mia Sato', created: '2026-01-01T00:00:00Z', source: { kind: 'card', file: 'mia.png' }, card: card(), settings: { length: 'short', invent: 'some' }, plan: null, ...more })
const plan = { setting: 'modern', genre: 'romance', cast: [{ name: 'Mia Sato', age: 24, role: 'Cafe owner with a secret', look: 'brown hair', main: true }],
  places: [{ name: 'Blue Cup', kind: 'cafe', look: 'warm' }], chapters: [{ title: 'One', goal: 'g' }, { title: 'Two', goal: 'g' }], opening: { place: 'Blue Cup', time: 'evening', situation: 's' } }
const save = (id, run, at, more = {}) => ({ id, storyId: 'Mia', run, at, name: 'Mia', place: 'Blue Cup', chapter: 0, game: { recap: '' }, turns: [], ...more })

test('a story without a plan', () => {
  const b = book(story(), [])
  assert.deepEqual([b.title, b.name, b.who, b.quote, b.from, b.planned, b.broken, b.last], ['Mia Sato', 'Mia Sato', 'A 24 year old cafe owner.', 'Welcome in.', 'mia.png', false, false, null])
  assert.deepEqual([b.chapters, b.runs, b.art], [[], [], { figure: null, face: null, card: null }])
  assert.match(b.colour, /^#[0-9a-f]{6}$/)
  assert.ok(Number.isInteger(b.lettering) && b.lettering >= 0 && b.lettering <= 9)
  assert.deepEqual(b.setting, { length: 'short', invent: 'some' })
})

test('a card without quotes, long texts are cut', () => {
  const b = book(story({ card: card({ description: 'x'.repeat(300), firstMessage: 'She waves.' }) }), [])
  assert.equal(b.quote, '')
  assert.ok(b.who.length <= 90)
})

test('three playthroughs, newest first, one finished', () => {
  const beats = [{ text: 'Old.' }, { text: 'Rain falls.' }, { who: 'Mia', say: 'Stay a while.' }, { text: 'She waits.' }]
  const b = book(story({ plan }), [
    save('a', 'a', '2026-01-01T00:00:00Z', { chapter: 2 }),
    save('b', 'b', '2026-01-03T00:00:00Z', { turns: [{ you: '', beats }] }),
    save('b2', 'b', '2026-01-02T00:00:00Z'),
    save('c', 'c', '2026-01-02T12:00:00Z'),
    { id: 'bad', broken: true },
  ])
  assert.deepEqual(b.runs.map(r => [r.id, r.state, r.saves.map(s => s.id)]), [['b', 'reading', ['b', 'b2']], ['c', 'reading', ['c']], ['a', 'finished', ['a']]])
  assert.deepEqual(b.runs[0].saves.map(s => [s.auto, s.kind]), [[true, 'cafe'], [false, 'cafe']])
  assert.deepEqual([b.last.runId, b.last.saveId, b.last.recap], ['b', 'b', 'Rain falls. She waits.'])
  assert.deepEqual([b.quote, b.who, b.age, b.planned, b.chapters], ['Stay a while.', 'Cafe owner with a secret', 24, true, [{ title: 'One' }, { title: 'Two' }]])
})

test('a broken story still makes a book', () => {
  const b = book({ id: 'Gone', broken: true }, [])
  assert.deepEqual([b.id, b.title, b.broken, b.runs], ['Gone', 'Gone', true, []])
})

const lock = { encrypt: s => Buffer.from(s).reverse().toString('base64'), decrypt: s => Buffer.from(s, 'base64').reverse().toString() }
const open = async (more = {}) => {
  const data = await mkdtemp(join(tmpdir(), 'vn-'))
  const events = [], sent = []
  const fetch = async (url, o) => { sent.push({ url, auth: o?.headers?.authorization }); return new Response('', { status: 401 }) }
  const vn = openVn({ data, lock, fetch, noPaint: true, config: { openrouter_key: 'BRIDGE-SECRET', model: 'm/flash' }, emit: (...e) => events.push(e), ...more })
  return { vn, data, events, sent }
}
const bytes = v => new TextEncoder().encode(JSON.stringify(v))

test('settings never hold a key; a set key is stored locked and can be removed', async () => {
  const { vn, data } = await open()
  let s = await vn.settings()
  assert.deepEqual(s.plan, { url: 'https://openrouter.ai/api/v1', model: 'm/flash', temperature: 0.9, maxTokens: 1600, think: true, key: true })
  assert.equal(s.write.think, false)
  await vn.setSettings({ player: 'Ren', write: { key: 'MY-SECRET' } })
  s = await vn.settings()
  assert.deepEqual([s.player, s.write.key], ['Ren', true])
  assert.doesNotMatch(JSON.stringify(s), /SECRET/)
  assert.doesNotMatch(await readFile(join(data, 'settings.json'), 'utf8'), /SECRET/)
  await vn.setSettings({ write: { key: '' } })
  assert.doesNotMatch(await readFile(join(data, 'settings.json'), 'utf8'), /"key"/)
})

test('no key goes to another address than the one it was meant for', async () => {
  const { vn, sent } = await open()
  await vn.setSettings({ plan: { key: 'MY-SECRET' } })
  await vn.setSettings({ plan: { url: 'https://elsewhere.example/v1' } })
  assert.equal((await vn.settings()).plan.key, false)
  const { id } = await vn.importBytes('mia.json', bytes(card({ first_mes: 'Hi.' })))
  await vn.start(id, {})   // the card's own opening still plays (missing.test.js)
  assert.deepEqual(sent.map(x => [x.url, x.auth]), [['https://elsewhere.example/v1/chat/completions', undefined]])
})

test('import, change, start, load and remove', async () => {
  const fetch = async () => new Response('', { status: 500 })
  const { vn, events } = await open({ fetch, retryMs: 1 })
  assert.match((await vn.importBytes('x.json', bytes(5))).error, /not a character card/)
  const { id } = await vn.importBytes('mia.json', bytes({ name: 'Mia', description: 'A 24 year old.', first_mes: 'Hi.' }))
  assert.deepEqual(await vn.setStory(id, { length: 'short', invent: 'close' }), {})
  const { saveId, error } = await vn.start(id, { player: 'Ren' })
  assert.equal(error, undefined)
  assert.deepEqual(events.filter(e => e[0] === 'planning').map(e => e[1].state), ['start', 'small'])
  const { save: s } = await vn.load(id, saveId)
  assert.deepEqual([s.run, s.game.player], [saveId, 'Ren'])
  const [b] = await vn.library()
  assert.deepEqual([b.planned, b.runs[0].id, b.setting.length], [true, saveId, 'short'])
  assert.ok((await vn.setStory(id, { length: 'open' })).error)
  assert.deepEqual(await vn.removeSave(id, saveId), {})
  assert.deepEqual((await vn.library())[0].runs, [])
  assert.ok((await vn.load(id, saveId)).error)
  assert.ok((await vn.load('..', 'x')).error)
  assert.doesNotMatch(JSON.stringify(await vn.library()), /SECRET/)
})

test('an imported chat becomes a book with a playthrough', async () => {
  const { vn } = await open()
  const chat = ['{"character_name":"Mia"}', '{"name":"Mia","mes":"Hello there."}', '{"is_user":true,"mes":"Hi"}'].join('\n')
  const { id } = await vn.importBytes('chat.jsonl', new TextEncoder().encode(chat))
  const [b] = await vn.library()
  assert.deepEqual([b.id, b.name, b.runs.length, b.last.recap], [id, 'Mia', 1, 'Hello there.'])
})

test('painting: an adult card is asked for, a child never', async () => {
  const asked = []
  const fetch = async url => { asked.push(url); throw new TypeError('closed') }
  const { vn } = await open({ noPaint: false, fetch })
  for (const description of ['Kid, 12, likes frogs.', 'She is 15 years old.']) await vn.importBytes('k.json', bytes({ name: 'Kid', description }))
  await new Promise(r => setTimeout(r, 30))
  assert.equal(asked.length, 0)
  await vn.importBytes('a.json', bytes({ name: 'Ann', description: 'A 30 year old.' }))
  await new Promise(r => setTimeout(r, 30))
  assert.ok(asked.length > 0)
  vn.close()
})

test('app:// serves only the page and the pictures', async () => {
  const root = await mkdtemp(join(tmpdir(), 'vn-'))
  const ui = join(root, 'ui'), data = join(root, 'data')
  const at = url => appFile(url, ui, data)
  assert.equal(at('app://ui/index.html'), join(ui, 'index.html'))
  assert.equal(at('app://data/pictures/rooms/a/day.png'), join(data, 'pictures', 'rooms', 'a', 'day.png'))
  assert.equal(at('app://data/stories/Mia%20(2)/card.png'), join(data, 'stories', 'Mia (2)', 'card.png'))
  for (const url of ['app://data/settings.json', 'app://data/stories/Mia/story.json', 'app://data/pictures/a.png.json', 'app://data/pictures/..%2Fsettings.json',
    'app://ui/..%2F..%2Fx', 'app://ui/%5C..%5Cx', 'app://other/index.html', 'app://ui/%E0%A4%A']) assert.equal(at(url), null, url)
})

test('a card that is not started: without a name the word and its comma are left out', () => {
  const quote = first => book(story({ card: card({ firstMessage: first }) }), []).quote
  assert.equal(quote('"Did you see it move, {{user}}?"'), 'Did you see it move?')
  assert.equal(quote('"{{user}}, wait."'), 'Wait.')
  assert.equal(quote('"I like {{user}} a lot."'), 'I like you a lot.')
})

test('game settings of a story, look settings, presets', async () => {
  const { vn } = await open()
  const all = await vn.gameSettings()
  assert.deepEqual(all.find(s => s.key === 'dice').kind, 'switch')
  const pace = all.find(s => s.key === 'pace')
  assert.deepEqual([pace.kind, pace.min, pace.max, pace.words.length], ['slider', 0, 4, 2])
  assert.ok(all.every(s => s.label && s.hint))
  const presets = await vn.gamePresets()
  for (const set of Object.values(presets)) assert.deepEqual(Object.keys(set), all.map(s => s.key))
  assert.deepEqual(Object.values(presets).map(p => [p.breakup, p.jealousy, p.hard]), [[false, false, false], [true, true, false], [true, true, true]])

  const { id } = await vn.importBytes('mia.json', bytes({ name: 'Mia', description: 'A 24 year old.', first_mes: 'Hi.' }))
  const { saveId } = await vn.start(id, { player: 'Ren' })
  await vn.play(id, saveId)
  assert.deepEqual(await vn.setStory(id, { game: { hard: true, pace: 9, nonsense: 1 } }), {})
  const [b] = await vn.library()
  assert.deepEqual([b.game.hard, b.game.pace, b.game.dice, 'nonsense' in b.game], [true, 4, true, false])
  await vn.saveAs('now')   // the open session has them
  const saves = await Promise.all((await vn.library())[0].runs[0].saves.map(s => vn.load(id, s.id)))
  assert.ok(saves.some(s => s.save.name === 'now' && s.save.game.settings.hard === true))
  const next = await vn.start(id, { player: 'Ren' })
  assert.equal((await vn.load(id, next.saveId)).save.game.settings.pace, 4)

  assert.deepEqual((await vn.settings()).look, { size: 'normal', contrast: false, calm: false, shapes: false })
  await vn.setSettings({ look: { size: 'huge', calm: true } })
  await vn.setSettings({ look: { contrast: true, size: 'giant' } })
  assert.deepEqual((await vn.settings()).look, { size: 'huge', contrast: true, calm: true, shapes: false })
  await vn.leave()
})

test('a painted picture is copied to the Pictures folder, nothing else is', async () => {
  const root = await mkdtemp(join(tmpdir(), 'vn-'))
  const data = join(root, 'data'), album = join(root, 'Pictures', 'RealVN')
  await mkdir(join(data, 'pictures', 'rooms'), { recursive: true })
  await writeFile(join(data, 'pictures', 'rooms', 'day.png'), 'one')
  await writeFile(join(data, 'settings.json'), '{}')
  const vn = openVn({ data, album, lock: {}, noPaint: true })
  const url = 'app://data/pictures/rooms/day.png'
  const a = await vn.savePicture(url), b = await vn.savePicture(url)
  assert.equal(a.path, join(album, 'day.png'))
  assert.equal(b.path, join(album, 'day (2).png'))
  for (const bad of ['app://data/settings.json', 'app://data/pictures/../settings.json', 'app://data/pictures/%2e%2e%2fsettings.json', 'app://ui/index.html', 'file:///c:/x.png', 'app://data/pictures/none.png', 7])
    assert.ok((await vn.savePicture(bad)).error, String(bad))
  assert.equal((await readdir(album)).length, 2)
  vn.close()
})

test('planning can be stopped', async () => {
  let asked = 0
  const fetch = (url, { signal }) => new Promise((_, no) => { asked++; signal.addEventListener('abort', () => no(signal.reason)) })
  const { vn } = await open({ fetch })
  const { id } = await vn.importBytes('mia.json', bytes({ name: 'Mia', description: 'A 24 year old.', first_mes: 'Hi.' }))
  const running = vn.start(id, { player: 'Ren' })
  for (let i = 0; i < 200 && !asked; i++) await new Promise(r => setTimeout(r, 5))
  assert.deepEqual(await vn.stopPlan(id), {})
  assert.deepEqual(await running, { error: 'Stopped.', stopped: true })
  const [b] = await vn.library()
  assert.deepEqual([b.planned, b.runs], [false, []])
})

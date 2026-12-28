// What happens when the writer, ComfyUI or a key is not there.
import test from 'node:test'
import assert from 'node:assert/strict'
import { mkdtemp, readFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { openVn } from '../../shell/library.js'
import { openPainter } from '../painter.js'
import { standIn, chapterWord } from '../../ui/play-logic.js'
import { look, ROOMS } from '../../ui/parts.js'

const lock = { encrypt: s => Buffer.from(s).reverse().toString('base64'), decrypt: s => Buffer.from(s, 'base64').reverse().toString() }
const bytes = v => new TextEncoder().encode(JSON.stringify(v))
const keeper = (more = {}) => bytes({ name: 'Ada', description: 'A 34 year old lighthouse keeper.', first_mes: 'The lamp turns. "Have you seen my dog?"', ...more })
const open = async fetch => {
  const data = await mkdtemp(join(tmpdir(), 'vn-'))
  return { data, vn: openVn({ data, lock, fetch, noPaint: true }) }
}
const until = async fn => { for (let i = 0; i < 400; i++) { if (await fn()) return; await new Promise(r => setTimeout(r, 10)) } assert.fail('timed out') }
const big = { id: 's/0', person: { name: 'Ada', age: 34, look: '' }, place: 'Lighthouse', situation: 'a lamp turns' }

test('ComfyUI closed: the screen is told once', async () => {
  let told = 0
  const painter = openPainter({ dir: await mkdtemp(join(tmpdir(), 'p-')), retryMs: 5, onTrouble: () => told++, fetch: async () => { throw new TypeError('closed') } })
  painter.scene(big)
  await until(() => told)
  await new Promise(r => setTimeout(r, 30))
  assert.deepEqual([told, painter.state().comfy], [1, 'closed'])
  painter.stop()
})

test('a picture ComfyUI cannot paint is not waited for', async () => {
  let told = 0
  const painter = openPainter({ dir: await mkdtemp(join(tmpdir(), 'p-')), onTrouble: () => told++, fetch: async () => new Response('no such page', { status: 404 }) })
  assert.equal(painter.scene(big), null)
  await until(() => told)
  assert.equal(painter.scene(big), false)
  assert.equal(painter.state().comfy, 'failing')
  painter.stop()
})

test('no writer: the card still opens, says why, and is planned another time', async () => {
  const { data, vn } = await open(async () => new Response('', { status: 401 }))
  const { id } = await vn.importBytes('ada.json', keeper())
  const { saveId, error } = await vn.start(id, { player: 'Ren' })
  assert.equal(error, undefined)
  const { save } = await vn.load(id, saveId)
  assert.ok(save.turns[0].beats.some(b => b.say))
  assert.match(save.notices[0].text, /did not accept your key.*own opening/)
  assert.equal(JSON.parse(await readFile(join(data, 'stories', id, 'story.json'), 'utf8')).plan, null)
  vn.close()
})

test('no writer and nothing to show, or a child: the reason, and no story', async () => {
  const { vn } = await open(async () => new Response('', { status: 401 }))
  for (const more of [{ first_mes: '' }, { name: 'Pip', description: 'Pip, 12, likes dogs.' }]) {
    const { id } = await vn.importBytes('a.json', keeper(more))
    assert.match((await vn.start(id, {})).error, /did not accept your key/)
  }
  vn.close()
})

test('a key typed once serves both, at the same address only', async () => {
  const sent = []
  const { vn } = await open(async (url, o) => { sent.push([url, o.headers.authorization]); return new Response('', { status: 401 }) })
  await vn.setSettings({ write: { key: 'MY-KEY' } })
  const shown = await vn.settings()
  assert.deepEqual([shown.plan.key, shown.plan.shared, shown.write.shared], [true, true, undefined])
  const { id } = await vn.importBytes('ada.json', keeper({ first_mes: '' }))
  await vn.start(id, {})
  await vn.setSettings({ plan: { url: 'https://elsewhere.example/v1' } })
  assert.equal((await vn.settings()).plan.key, false)
  await vn.start(id, {})
  assert.deepEqual(sent.map(x => x[1]), ['Bearer MY-KEY', undefined])
  vn.close()
})

test('the picture that stands in for a room', () => {
  assert.equal(standIn('cafe', 'modern'), 'art/cafe.webp')
  assert.equal(standIn('beach'), 'art/garden.webp')
  assert.equal(standIn('chapel'), 'art/hall.webp')
  assert.equal(standIn('cabin'), 'art/attic.webp')
  assert.equal(standIn(undefined), 'art/attic.webp')
})

test('after the last chapter a save is called the end', () => {
  assert.deepEqual([chapterWord(0, 3), chapterWord(2, 3), chapterWord(3, 3), chapterWord(4, 0)], ['chapter 1', 'chapter 3', 'the end', 'chapter 5'])
})

test('the screen is told when the last chapter is done', async () => {
  const plan = { premise: 'A dog is lost.', chapters: [1, 2, 3].map(n => ({ title: `${n}`, goal: 'g' })), places: ['a', 'b', 'c', 'd'].map(name => ({ name, kind: 'room', look: '' })), cast: [], opening: { place: 'a', situation: 's' } }
  const reply = JSON.stringify(plan)
  const turn = '{"text":"The dog barks."}\n{"chapter":"done"}\n'
  const { vn } = await open(async (url, o) => {
    const text = JSON.parse(o.body).messages[0].content.startsWith('You plan') ? reply : turn
    return new Response(`data: ${JSON.stringify({ choices: [{ delta: { content: text } }] })}\n\ndata: [DONE]\n\n`)
  })
  await vn.setStory((await vn.importBytes('ada.json', keeper())).id, { length: 'short', invent: 'close' })
  const id = (await vn.library())[0].id
  let got = await vn.play(id, (await vn.start(id, {})).saveId)
  assert.equal(got.chapter.done, undefined)
  for (let i = 0; i < 3; i++) got = await vn.turn('look')
  assert.equal(got.chapter.done, true)
  await vn.leave()
  vn.close()
})

test('every book has a painting behind it, whatever its title hashes to', () => {
  for (let i = 0; i < 300; i++) assert.ok(ROOMS.includes(look({ id: `Story ${i}`, title: `Story ${i}`, art: {} }).room), `Story ${i}`)
})

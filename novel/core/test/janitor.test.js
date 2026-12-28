import test from 'node:test'
import assert from 'node:assert/strict'
import { mkdtemp, mkdir, writeFile, readFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { openVn } from '../../shell/library.js'
import { pickOf } from '../../ui/folder.js'

const chat = (...said) => ['{"user_name":"unused","character_name":"unused"}', ...said.map((mes, i) => JSON.stringify({ name: i % 2 ? 'You' : 'Mia', is_user: i % 2 === 1, mes }))].join('\n')
const card = (name = 'Mia', description = 'A 30 year old baker.') => JSON.stringify({ name, description, first_mes: 'Hello.' })
async function put(dir, id, revision, files) {
  await mkdir(join(dir, id), { recursive: true })
  for (const [name, text] of Object.entries(files)) await writeFile(join(dir, id, name), text)
  await writeFile(join(dir, id, 'bundle.json'), JSON.stringify({ id, revision, files: Object.keys(files).map(name => ({ kind: name.endsWith('l') ? 'chat' : 'card', name })) }))
}
async function open(t) {
  const janitor = await mkdtemp(join(tmpdir(), 'jan-')), data = await mkdtemp(join(tmpdir(), 'vn-')), events = []
  let vn
  const start = () => { vn?.close(); vn = openVn({ data, lock: {}, noPaint: true, config: {}, janitor, emit: (...e) => events.push(e) }); return vn }
  t.after(() => vn.close())
  const until = async fn => { for (let i = 0; i < 500; i++) { const got = await fn(); if (got) return got; await new Promise(r => setTimeout(r, 20)) } assert.fail('timed out') }
  return { janitor, data, events, start, until }
}

test('an export comes onto the shelf by itself, with its chat, once', async t => {
  const { janitor, data, events, start, until } = await open(t)
  await put(janitor, 'mia-1', 'r1', { 'card.json': card(), 'chat.jsonl': chat('Hello.', 'Hi.', 'Sit down.') })
  let vn = start()
  const [book] = await until(async () => { const b = await vn.library(); return b[0]?.last && events.some(e => e[1]?.arrived) && b })
  assert.equal(book.name, 'Mia')
  await until(() => readFile(join(data, 'janitor.json'), 'utf8').catch(() => 0))
  vn = start()
  await new Promise(r => setTimeout(r, 150))
  assert.equal((await vn.library()).length, 1)
})
test('exported again: a newer chat is one more save; a book thrown away stays away', async t => {
  const { janitor, data, start, until } = await open(t)
  await put(janitor, 'mia-1', 'r1', { 'card.json': card(), 'chat.jsonl': chat('Hello.', 'Hi.') })
  let vn = start()
  await until(() => readFile(join(data, 'janitor.json'), 'utf8').catch(() => 0))
  const saves = async () => (await vn.library()).flatMap(b => b.runs.flatMap(r => r.saves)).length
  const before = await saves()
  await put(janitor, 'mia-1', 'r2', { 'card.json': card(), 'chat.jsonl': chat('Hello.', 'Hi.', 'More.') })
  vn = start()
  await until(async () => await saves() === before + 1)
  await until(async () => (await readFile(join(data, 'janitor.json'), 'utf8')).includes('r2'))
  await vn.removeStory((await vn.library())[0].id)
  await put(janitor, 'mia-1', 'r3', { 'card.json': card(), 'chat.jsonl': chat('Hello.', 'Hi.', 'Even more.') })
  vn = start()
  await until(async () => (await readFile(join(data, 'janitor.json'), 'utf8')).includes('r3'))
  assert.equal((await vn.library()).length, 0)
})
test('a card imported by hand is not doubled; a bad export does not stop the next', async t => {
  const { janitor, start, until } = await open(t)
  let vn = start()
  await vn.importBytes('card.json', new TextEncoder().encode(card()))
  await put(janitor, 'a-bad', 'r1', { 'card.json': 'nonsense' })
  await put(janitor, 'mia-1', 'r1', { 'card.json': card(), 'chat.jsonl': chat('Hello.', 'Hi.') })
  await put(janitor, 'rosa-1', 'r1', { 'card.json': card('Rosa') })
  vn = start()
  await until(async () => (await vn.library()).some(b => b.name === 'Rosa'))
  const books = await vn.library()
  assert.deepEqual(books.map(b => b.name).sort(), ['Mia', 'Rosa'])
  assert.equal(books.find(b => b.name === 'Mia').runs.length, 1)
})
test('a chat that says she is a child counts for the card', async t => {
  const { janitor, data, start, until } = await open(t)
  await put(janitor, 'mia-1', 'r1', { 'card.json': card('Mia', 'A baker.'), 'chat.jsonl': chat('Mia is 12 years old.', 'Hi.') })
  const vn = start()
  const [b] = await until(async () => { const got = await vn.library(); return got[0] && got })
  assert.match(await readFile(join(data, 'stories', b.id, 'story.json'), 'utf8'), /Mia is a child/)
})
test('which files of a folder are the story', () => {
  assert.deepEqual(pickOf(['bundle.json', 'card.png', 'chat.jsonl', 'raw.json', 'happy.png']), { card: 'card.png', chat: 'chat.jsonl' })
  assert.deepEqual(pickOf(['bundle.json', 'raw.json']), { card: '', chat: '' })
  assert.deepEqual(pickOf(['talk.jsonl']), { card: 'talk.jsonl', chat: '' })
})

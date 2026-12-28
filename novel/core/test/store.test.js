import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtemp, mkdir, readFile, readdir, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { openStore } from '../store.js'
import { readCard, ImportError } from '../import.js'

const card = { name: 'Mira', description: '', personality: '', scenario: '', firstMessage: 'Hi', greetings: [], examples: '', lore: [], art: null }
const source = { kind: 'card', file: 'mira.png' }
const save = (storyId, id = 's1', extra = {}) => ({ id, storyId, name: 'Slot', at: '2026-01-01', turns: [], ...extra })

async function fresh(t) {
  const dir = await mkdtemp(join(tmpdir(), 'novel-'))
  t.after(() => rm(dir, { recursive: true, force: true }))
  return { dir, store: openStore(dir) }
}

test('addStory keeps the story and its art, never overwriting', async (t) => {
  const { dir, store } = await fresh(t)
  assert.deepEqual(await store.stories(), [])
  const a = await store.addStory(card, source, Buffer.from('png'))
  const b = await store.addStory(card, source)
  assert.deepEqual([a.id, b.id, a.title, a.plan], ['Mira', 'Mira (2)', 'Mira', null])
  assert.deepEqual([a.card.art, b.card.art], ['card.png', null])
  assert.deepEqual(a.source, source)
  assert.ok(!Number.isNaN(Date.parse(a.created)))
  assert.equal(await readFile(join(dir, 'stories', 'Mira', 'card.png'), 'utf8'), 'png')
  assert.deepEqual(await store.story('Mira'), a)
  assert.equal(await store.story('Nobody'), null)
  assert.equal((await store.stories()).length, 2)
})

test('unsafe names are cleaned into folder names', async (t) => {
  const { store } = await fresh(t)
  const cases = { 'A/B:C?': 'A_B_C_', '  Two   spaces  ': 'Two spaces', '  ...  ': 'story', CON: 'CON_', 'end.': 'end', '../x': '_x' }
  for (const [name, id] of Object.entries(cases)) {
    assert.equal((await store.addStory({ ...card, name }, source)).id, id, name)
  }
  assert.equal((await store.addStory({ ...card, name: 'x'.repeat(100) }, source)).id, 'x'.repeat(60))
})

test('putStory, settings', async (t) => {
  const { store } = await fresh(t)
  const story = await store.addStory(card, source)
  await store.putStory({ ...story, title: 'New' })
  assert.equal((await store.story(story.id)).title, 'New')
  assert.deepEqual(await store.settings(), {})
  await store.putSettings({ a: 1 })
  assert.deepEqual(await store.settings(), { a: 1 })
})

test('a file that is not a card leaves the store empty', async (t) => {
  const { store } = await fresh(t)
  for (const bytes of [Buffer.alloc(0), Buffer.from('\x89PNG\r\n\x1a\n', 'latin1'), Buffer.from('{}')]) {
    await assert.rejects(async () => store.addStory(readCard(bytes, 'x'), source), ImportError)
  }
  assert.deepEqual(await store.stories(), [])
})

test('saves round-trip, leave no temp file, ignore leftovers, list broken ones', async (t) => {
  const { dir, store } = await fresh(t)
  const { id } = await store.addStory(card, source)
  assert.deepEqual(await store.saves(id), [])
  await store.putSave(save(id))
  await store.putSave(save(id, 's1', { name: 'Again' }))
  const folder = join(dir, 'stories', id, 'saves')
  assert.deepEqual(await readdir(folder), ['s1.json'])
  await writeFile(join(folder, 's1.json.123.tmp'), '{"half')
  await writeFile(join(folder, 's2.json'), '{"half')
  assert.deepEqual(await store.saves(id), [save(id, 's1', { name: 'Again' }), { id: 's2', broken: true }])
  assert.deepEqual(await store.save(id, 's2'), { id: 's2', broken: true })
  assert.equal(await store.save(id, 'none'), null)
})

test('a failed write leaves the old save as it was', async (t) => {
  const { store } = await fresh(t)
  const { id } = await store.addStory(card, source)
  await store.putSave(save(id))
  await assert.rejects(store.putSave(save(id, 's1', { game: 1n })))
  assert.deepEqual(await store.save(id, 's1'), save(id))
})

test('removeSave moves the file to trash, twice without clobbering', async (t) => {
  const { dir, store } = await fresh(t)
  const { id } = await store.addStory(card, source)
  for (let i = 0; i < 2; i++) {
    await store.putSave(save(id))
    await store.removeSave(id, 's1')
  }
  assert.deepEqual(await store.saves(id), [])
  assert.equal((await readdir(join(dir, 'trash'))).length, 2)
})

test('ids cannot leave the folder', async (t) => {
  const { dir, store } = await fresh(t)
  await mkdir(join(dir, 'stories'), { recursive: true })
  for (const bad of ['../x', '..', '.', '', 'a/b', 'a\\b', 'C:x', '.. ', 'x.', undefined]) {
    for (const call of [
      () => store.story(bad), () => store.putStory({ id: bad }), () => store.saves(bad),
      () => store.save('Mira', bad), () => store.putSave({ ...save('Mira'), id: bad }), () => store.putSave({ ...save('Mira'), storyId: bad }),
      () => store.removeSave(bad, 's1'), () => store.removeSave('Mira', bad),
    ]) await assert.rejects(call(), /name/i, String(bad))
  }
  assert.deepEqual(await readdir(dir), ['stories'])
})

test('a hand-damaged story or save is marked broken, and the folder names it', async (t) => {
  const { dir, store } = await fresh(t)
  const a = await store.addStory(card, source)
  const file = join(dir, 'stories', a.id, 'story.json')
  for (const text of ['{}', '[]', '{"id":"Mira","card":null}']) {
    await writeFile(file, text)
    assert.deepEqual(await store.story(a.id), { id: a.id, broken: true }, text)
  }
  await writeFile(file, '\ufeff' + JSON.stringify({ ...a, id: 'Other' })) // saved by Notepad, in a copied folder
  assert.deepEqual(await store.story(a.id), a)
  await store.putSave(save(a.id))
  await writeFile(join(dir, 'stories', a.id, 'saves', 's1.json'), '{}')
  assert.deepEqual(await store.saves(a.id), [{ id: 's1', broken: true }])
})

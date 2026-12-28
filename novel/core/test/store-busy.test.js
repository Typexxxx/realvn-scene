import test from 'node:test'
import assert from 'node:assert/strict'
import { mkdtemp } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { openStore } from '../store.js'

// Windows refuses to rename over a file that is being read; the shelf reads while the story saves.
test('a story is written while the shelf reads it', async () => {
  const store = openStore(await mkdtemp(join(tmpdir(), 'vn-')))
  const story = await store.addStory({ name: 'Ada' }, { kind: 'card', file: 'a.json' })
  let going = true
  const readers = Array.from({ length: 8 }, async () => { while (going) assert.ok(!(await store.story(story.id)).broken) })
  try {
    for (let i = 0; i < 150; i++) await store.putStory({ ...story, title: `Ada ${i}` })
  } finally {
    going = false
    await Promise.all(readers)
  }
  assert.equal((await store.story(story.id)).title, 'Ada 149')
})

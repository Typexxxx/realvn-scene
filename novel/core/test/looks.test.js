import { test } from 'node:test'
import assert from 'node:assert/strict'
import { describe } from '../looks.js'

const story = { plan: { genre: 'modern', setting: 'modern', cast: [{ name: 'Mia Sato', age: 24 }] } }
const save = {
  game: { player: 'Alex', people: { tom: { name: 'Tom', child: true } } },
  turns: [{ you: 'I go in.', beats: [{ text: 'A tall barman nods.' }, { who: 'Ren', say: 'What can I get you?', mood: 'neutral' }], game: 'secret line' }],
}
const ai = { url: 'http://ai.test/v1', key: 'k', model: 'm', temperature: 1, maxTokens: 2000 }

function fake(answer, status = 200) {
  const f = { sent: [] }
  f.fetch = async (url, o) => {
    f.sent.push(JSON.parse(o.body))
    const chunk = `data: ${JSON.stringify({ choices: [{ delta: { content: answer } }] })}\n\ndata: [DONE]\n\n`
    return new Response(chunk, { status })
  }
  return f
}
const run = (f, name = 'Ren') => describe(story, save, name, { ai, fetch: f.fetch })

test('one small request with the last beats gives an adult a look', async () => {
  const f = fake('```json\n{"age":31,"role":"barman","look":"tall, black hair, white shirt"}\n```')
  assert.deepEqual(await run(f), { name: 'Ren', age: 31, role: 'barman', look: 'tall, black hair, white shirt' })
  assert.equal(f.sent.length, 1)
  const said = f.sent[0].messages.map(m => m.content).join('\n')
  assert.match(said, /tall barman nods/)
  assert.match(said, /What can I get you/)
  assert.doesNotMatch(said, /secret line/)
})

test('under 18, no age, junk, or a child in the words: null', async () => {
  for (const answer of ['{"age":16,"look":"short"}', '{"look":"short"}', '{"age":"31","look":"x"}', 'no idea', '',
    '{"age":30,"look":"is a little girl"}', '{"age":30,"look":""}'])
    assert.equal(await run(fake(answer)), null, answer)
})

test('nothing is asked for the cast, the player, or a child of the engine', async () => {
  const f = fake('{"age":30,"look":"tall"}')
  for (const name of ['Mia', 'Mia Sato', 'Alex', 'Tom', '']) assert.equal(await run(f, name), null, name)
  assert.equal(f.sent.length, 0)
})

test('an AI that fails gives null', async () => {
  assert.equal(await run(fake('', 401)), null)
})

test('gender and voice come along; a childish voice is left out', async () => {
  const got = await run(fake('{"age":31,"role":"barman","look":"tall","gender":"Male","voice":"low, slow"}'))
  assert.deepEqual([got.gender, got.voice], ['male', 'low, slow'])
  const odd = await run(fake('{"age":31,"role":"barman","look":"tall","gender":"robot","voice":"like a little girl"}'))
  assert.deepEqual([odd.gender, odd.voice], [undefined, undefined])
})

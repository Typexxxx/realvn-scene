// Faults the first live try showed (2026-12-22); no other test had caught them.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { startStory, playTurn } from '../play.js'
import { messagesFor } from '../writer.js'
import { askAll } from '../ai.js'

const story = { id: 's', title: 'T', settings: {}, plan: null, card: { name: 'Kiara', description: 'Kiara, 27.', firstMessage: 'Hi.' } }
const text = m => m.map(x => x.content).join('\n')

test('the instructions say who the player is and that it is not the leading character', () => {
  const all = text(messagesFor(story, startStory(story, { player: 'Sam' }), 'Hello'))
  assert.match(all, /The player plays Sam, always written as "you"/)
  assert.match(all, /The player is not Kiara/)
  assert.doesNotMatch(all, /The player is the main character/)
})

test("before the first reply the engine's default clock is not told as a fact", () => {
  assert.doesNotMatch(text(messagesFor(story, startStory(story), 'Hello')), /09:00/)
})

test('earlier replies are sent back with their game line, which stays out of the beats', async () => {
  const reply = '{"scene":{"place":"Cafe","kind":"cafe","time":"night","present":["Kiara"]}}\n{"text":"She pours."}\n[[game: time 5 min | fact Kiara: owns a cafe]]'
  const fetch = async () => new Response(`data: ${JSON.stringify({ choices: [{ delta: { content: reply } }] })}\n\n`)
  const save = await playTurn({ story, save: startStory(story), you: 'Hello', ai: { url: 'http://x' }, fetch })
  assert.ok(save.turns.at(-1).beats.every(b => !b.game))
  const past = messagesFor(story, save, 'And?').filter(m => m.role === 'assistant').at(-1).content
  assert.match(past, /\[\[game: time 5 min \| fact Kiara: owns a cafe\]\]$/)
})

test('thinking is off unless asked for: it eats the length limit of the reply', async () => {
  const sent = []
  const fetch = async (u, o) => { sent.push(JSON.parse(o.body)); return new Response('data: [DONE]\n') }
  for (const ai of [{ url: 'https://openrouter.ai/api/v1' }, { url: 'https://openrouter.ai/api/v1', think: true }, { url: 'http://127.0.0.1:11434/v1' }])
    await askAll(ai, [], { fetch })
  assert.deepEqual(sent.map(b => b.reasoning), [{ enabled: false }, { enabled: true }, undefined])  // only OpenRouter knows the field
})

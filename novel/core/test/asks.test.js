import { test } from 'node:test'
import assert from 'node:assert/strict'
import { startStory, playTurn, askEngine, applyAnswers } from '../play.js'

const story = { id: 's', title: 'T', settings: {}, plan: null, card: { name: 'Mia', description: 'Age: 24. A baker.', firstMessage: 'Hi.' } }
const ai = { url: 'http://x/v1', key: 'k', model: 'm' }
const answer = text => async () => new Response(`data: ${JSON.stringify({ choices: [{ delta: { content: text } }] })}\n\ndata: [DONE]\n`)

test("the engine's own questions are asked, and the answers land on the newest state", async () => {
  const line = '{"scene":{"place":"Bakery","kind":"shop","time":"morning","present":["Mia"]}}\n{"text":"She waves."}\n'
  const one = await playTurn({ story, save: startStory(story), you: 'Hello', ai, fetch: answer(line) })
  assert.ok(Object.keys(one.game.pending).length)
  const answers = await askEngine(one.game, { ai, fetch: answer('{"nature":"warm"}') })
  assert.equal(answers.length, Object.keys(one.game.pending).length)
  const two = await playTurn({ story, save: one, you: 'And?', ai, fetch: answer(line) })  // played on meanwhile
  const game = applyAnswers(two.game, answers)
  assert.deepEqual(game.pending, {})
  assert.equal(game.turn, two.game.turn)
})

test('an unreachable AI leaves the questions for later', async () => {
  const one = await playTurn({ story, save: startStory(story), you: 'Hello', ai, fetch: answer('{"text":"She waves."}\n') })
  assert.deepEqual(await askEngine(one.game, { ai, fetch: async () => new Response('', { status: 402 }) }), [])
})

import test from 'node:test'
import assert from 'node:assert/strict'
import { playTurn, startStory } from '../play.js'

const ai = { url: 'http://x/v1', key: 'k', model: 'm' }
const story = (card = {}) => ({
  id: 's1', title: 'Cafe',
  card: { name: 'Mia', description: 'A 24 year old cafe owner.', personality: '', scenario: '', firstMessage: '', greetings: [], examples: '', lore: [], art: null, ...card },
  settings: { length: 'open', invent: 'some', write: null },
  plan: null
})
const reply = (text, fail) => {
  const bits = text.match(/[\s\S]{1,7}/g) || []
  return async () => new Response(new ReadableStream({
    pull(c) {
      if (bits.length) c.enqueue(new TextEncoder().encode(`data: ${JSON.stringify({ choices: [{ delta: { content: bits.shift() } }] })}\n\n`))
      else if (fail) c.error(new TypeError('terminated'))
      else c.close()
    }
  }))
}
const REPLY = [
  '{"scene":{"place":"Harbor","kind":"harbor","time":"evening","present":["Mia","Sam","Noa"]}}',
  '{"text":"Gulls cry."}',
  '{"who":"Sam","say":"I love you."}',
  '{"who":"Mia","say":"You came.","mood":"glad"}',
  '{"choice":"Lie to her","stat":"wits","level":"hard"}',
  '{"choice":"Sit down"}',
  '{"chapter":"done"}',
  '[[game: time +2h | fact Mia: keeps a diary]]'
].join('\n')
const play = (save, you, fetch, onBeat) => playTurn({ story: story(), save, you, ai, fetch, onBeat })

test('a turn: beats arrive, the game line changes the game only', async () => {
  const save = startStory(story(), { player: 'Sam' })
  const before = structuredClone(save)
  const seen = []
  const next = await play(save, 'Walk to the harbor', reply(REPLY), b => seen.push(b))
  assert.deepEqual(save, before)
  assert.equal(next.turns.length, 1)
  assert.equal(next.turns[0].you, 'Walk to the harbor')
  assert.deepEqual(next.turns[0].beats, seen)
  assert.equal(seen.length, 6)
  assert.ok(!JSON.stringify(seen).includes('diary') && !seen.some(b => b.game || b.who === 'Sam'))
  assert.equal(next.place, 'Harbor')
  assert.equal(next.chapter, 1)
  assert.equal(next.game.facts[0].text, 'keeps a diary')
  assert.equal(next.game.place, 'Harbor')
  assert.deepEqual(next.game.present, ['Mia', 'Noa'])
  assert.equal(next.game.turn, 1)
  assert.equal(next.game.missing, false)
  assert.equal(next.id, save.id)
})

test('a risky choice is rolled and the outcome goes to the writer', async () => {
  const save = await play(startStory(story(), { player: 'Sam' }), 'go', reply(REPLY))
  let body
  const ok = reply('{"text":"So."}')
  const next = await play(save, 'Lie to her', (u, init) => { body = init.body; return ok() })
  assert.match(body, /The player tries: Lie to her\. The dice say it (SUCCEEDS|FAILS)/)
  assert.equal(next.game.missing, true)
  assert.equal(next.place, 'Harbor')
})

test('failures throw, and the old save is unchanged', async () => {
  const save = startStory(story(), { player: 'Sam' })
  const before = structuredClone(save)
  const turn = fetch => play(save, 'hi', fetch)
  await assert.rejects(turn(async () => new Response('', { status: 401 })), { kind: 'key' })
  await assert.rejects(turn(async () => new Response('', { status: 402 })), { kind: 'money' })
  await assert.rejects(turn(reply('[[game: time +5m]]')), { kind: 'broken' })
  await assert.rejects(turn(reply('{"scene":{"place":"X","present":[]}}\n', true)), { kind: 'offline' })
  assert.deepEqual(save, before)
})

test('the line drops after the story started: what arrived is kept', async () => {
  const save = startStory(story(), { player: 'Sam' })
  const next = await play(save, 'hi', reply('{"text":"One."}\n{"text":"Tw', true))
  assert.deepEqual(next.turns[0].beats, [{ text: 'One.' }, { text: 'Tw' }])
})

test('startStory: the first message is the first turn, no AI call', () => {
  const s = story({ firstMessage: '*{{char}} looks up.* "Oh, {{user}}."\n\nMia: "Sit."\n' + 'This is a sentence. '.repeat(20) })
  const save = startStory(s, { player: 'Sam' })
  assert.equal(save.turns.length, 1)
  assert.equal(save.turns[0].you, '')
  const [a, said, b, ...rest] = save.turns[0].beats
  assert.deepEqual([a, said, b], [{ text: 'Mia looks up.' }, { who: 'Mia', say: 'Oh, Sam.', mood: 'neutral' }, { who: 'Mia', say: 'Sit.', mood: 'neutral' }])
  assert.ok(rest.length >= 5 && rest.every(x => x.text.length < 60))
  assert.equal(save.storyId, 's1')
  assert.equal(save.chapter, 0)
  assert.equal(save.game.player, 'Sam')
  assert.deepEqual(startStory(story(), {}).turns, [])
})

test('a greeting without a scene gets the opening scene in front', () => {
  const s = { ...story({ firstMessage: 'Mia looks up.' }), plan: { places: [{ name: 'Blue Cup', kind: 'cafe' }], opening: { place: 'Blue Cup', time: 'evening' } } }
  assert.deepEqual(startStory(s, { player: 'Sam' }).turns[0].beats,
    [{ scene: { place: 'Blue Cup', kind: 'cafe', time: 'evening', present: ['Mia'] } }, { text: 'Mia looks up.' }])
})

test('the extra note reaches the writer, and the roll stays on the turn', async () => {
  const save = await play(startStory(story(), { player: 'Sam' }), 'go', reply(REPLY))
  let body
  const ok = reply('{"text":"So."}')
  const next = await playTurn({ story: story(), save, you: 'Lie to her', ai, note: 'The casino is open.', fetch: (u, init) => { body = init.body; return ok() } })
  assert.match(body, /The casino is open\./)
  assert.equal(next.turns.at(-1).roll.stat, 'wits')
})

test('stopped by the player: what was readable stays, else it throws', async () => {
  for (const text of ['{"text":"One."}\n', '{"scene":{"place":"X","present":[]}}\n']) {
    const stop = new AbortController()
    const fetch = async (u, { signal }) => new Response(new ReadableStream({
      start(c) {
        c.enqueue(new TextEncoder().encode(`data: ${JSON.stringify({ choices: [{ delta: { content: text } }] })}\n\n`))
        signal.addEventListener('abort', () => c.error(signal.reason))
      }
    }))
    const turn = playTurn({ story: story(), save: startStory(story(), { player: 'Sam' }), you: 'hi', ai, fetch, signal: stop.signal, onBeat: () => stop.abort() })
    if (text.includes('One')) assert.deepEqual((await turn).turns[0].beats, [{ text: 'One.' }])
    else await assert.rejects(turn)
  }
})

test('a greeting in prose: speech gets its speaker, quoted words stay narration, then the planned choices', () => {
  const s = { ...story({ firstMessage: 'She sighs. "Fine. One coffee." The "good" cups are gone. "Then you go home," she adds.' }),
    plan: { places: [], opening: { place: 'Cafe', time: 'late night', choices: ['Stay.', 'Leave.'] } } }
  const save = startStory(s, {})
  const beats = save.turns[0].beats.filter(b => !b.scene)
  assert.deepEqual(beats.map(b => b.say || b.text || b.choice), ['She sighs.', 'Fine. One coffee.', 'The "good" cups are gone.', 'Then you go home,', 'she adds.', 'Stay.', 'Leave.'])
  assert.equal(beats[1].who, s.card.name)
  assert.equal(save.game.mins, 22 * 60)
})

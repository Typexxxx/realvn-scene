import test from 'node:test'
import assert from 'node:assert/strict'
import { beatReader, messagesFor } from '../writer.js'
import { newGame } from '../../../extension/engine/index.js'

const read = (...parts) => {
  const r = beatReader()
  return [...parts.flatMap(p => r.push(p)), ...r.end()]
}

test('a line split over two pushes', () => {
  const r = beatReader()
  assert.deepEqual(r.push('{"text":"Rain '), [])
  assert.deepEqual(r.push('falls."}\n{"who":"Mia","say":"Hi.","mood":"shy"}\n'),
    [{ text: 'Rain falls.' }, { who: 'Mia', say: 'Hi.', mood: 'shy' }])
})

test('a fenced answer, commas and array brackets', () => {
  assert.deepEqual(read('```json\n[\n{"text":"One."},\n{"text":"Two."}\n]\n```\n'), [{ text: 'One.' }, { text: 'Two.' }])
})

test('plain lines, and Name: "words"', () => {
  assert.deepEqual(read('The door *creaks*.\nMia: "Who is there?"\nMia: “Well?”'), [
    { text: 'The door creaks.' }, { who: 'Mia', say: 'Who is there?', mood: 'neutral' }, { who: 'Mia', say: 'Well?', mood: 'neutral' }])
})

test('cut off mid-line: what arrived still plays, half a choice does not', () => {
  assert.deepEqual(read('{"text":"One."}\n{"who":"Mia","say":"I wanted to te'),
    [{ text: 'One.' }, { who: 'Mia', say: 'I wanted to te', mood: 'neutral' }])
  assert.deepEqual(read('{"choice":"Run aw'), [])
  assert.deepEqual(read('{"scene":{"place":"ca'), [])
})

test('[[kind]] labels are harmless', () => {
  const scene = { scene: { place: 'Cafe', kind: 'cafe', time: 'noon', present: ['Mia'] } }
  const json = '{"place":"Cafe","kind":"[[cafe]]","time":"noon","present":["Mia"]}'
  for (const line of [`{"[[scene]]":${json}}`, `[[scene]] ${json}`, `[[scene]]: ${json}`, `[[scene]]\n{"scene":${json}}`])
    assert.deepEqual(read(line), [scene], line)
  assert.deepEqual(read('{"[[text]]":"Hi."}\n[[choice]]\n'), [{ text: 'Hi.' }])
})

test('a bracketed label before plain words is dropped, a game line written as JSON still counts', () => {
  assert.deepEqual(read('[[narration]] Rain falls.\n[[choice]]: Run\n{"game":"time +5m"}\n'), [{ text: 'Rain falls.' }, { choice: 'Run' }, { game: 'time +5m' }])
})

test('the game line is never text', () => {
  assert.deepEqual(read('{"text":"A."}\n[[game: time +5m | fact Mia: likes tea]]'),
    [{ text: 'A.' }, { game: 'time +5m | fact Mia: likes tea' }])
  assert.deepEqual(read('{"text":"A."} [[game: time +5m]]'), [{ text: 'A.' }, { game: 'time +5m' }])
  assert.deepEqual(read('[[game: time +5m |\nfact Mia: tea]]\n'), [{ game: 'time +5m | fact Mia: tea' }])
  assert.deepEqual(read('[[game: time +5m'), [{ game: 'time +5m' }])
  assert.deepEqual(read('[[game'), [])
})

test('choices, next, chapter; placeholders and junk are dropped', () => {
  assert.deepEqual(read('{"choice":"Lie","stat":"Wits","level":"hard"}\n{"choice":"Leave","stat":"luck"}\n{"next":["park"]}\n{"chapter":"done"}\n'
    + '{"text":"<narration>"}\n{"thinking":"x"}\n{"text":\n}\n'),
  [{ choice: 'Lie', stat: 'wits', level: 'hard' }, { choice: 'Leave' }, { next: ['park'] }, { chapter: 'done' }])
})

const story = {
  id: 's', title: 'T',
  card: { name: 'Mia', description: '{{char}} runs a cafe.', personality: 'dry', scenario: 'Rainy town, {{user}} is new.', firstMessage: '', greetings: [], examples: '', lore: [{ keys: ['lighthouse'], text: 'The lighthouse is haunted.' }, { keys: ['mine'], text: 'UNUSED' }], art: null },
  settings: { length: 'short', invent: 'close', write: null },
  plan: { premise: 'PREMISE', genre: 'romance', cast: [{ name: 'Mia', age: 24, role: 'owner', look: 'tall', main: true }], places: [{ name: 'Cafe', kind: 'cafe', look: 'warm' }], chapters: [{ title: 'ONE', goal: 'GOAL1' }, { title: 'TWO', goal: 'GOAL2' }], opening: { place: 'Cafe', time: 'evening', situation: 'SITUATION' } }
}
const save = turns => ({ chapter: 0, place: 'Cafe', game: newGame({ seed: 1, main: 'Mia', player: 'Sam' }), turns })

test('messages: rules, stable parts first, note, lore, you last', () => {
  const m = messagesFor(story, save([{ you: 'hello', beats: [{ text: 'She mentions the lighthouse.' }] }]), 'Ask about it')
  assert.deepEqual(m.map(x => x.role), ['system', 'user', 'assistant', 'system', 'user'])
  const [rules, , past, now, you] = m.map(x => x.content)
  for (const part of ['"scene"', '[[game:', 'choice', 'adult', 'Never speak', 'Mia runs a cafe.', 'Sam is new', 'PREMISE']) assert.ok(rules.includes(part), part)
  assert.equal(past, '{"text":"She mentions the lighthouse."}')
  for (const part of ['haunted', 'GOAL1', '[[game:']) assert.ok(now.includes(part), part)
  assert.ok(!now.includes('UNUSED') && !now.includes('risk 2'))
  assert.equal(you, 'Ask about it')
  const later = messagesFor(story, { ...save([]), chapter: 1 }, '')
  assert.equal(later[0].content, rules)
  assert.ok(later.at(-2).content.includes('GOAL2'))
  assert.ok(later.at(-1).content)
})

test('an imported chat: a greeting with no player line sends no empty message', () => {
  const m = messagesFor(story, save([{ you: '', beats: [{ text: 'Hello there.' }] }]), 'hi')
  assert.deepEqual(m.map(x => x.role), ['system', 'assistant', 'system', 'user'])
})

test('only the last turns that fit 24,000 characters', () => {
  const turns = Array.from({ length: 30 }, (_, i) => ({ you: `u${i}`, beats: [{ text: 'x'.repeat(2000) }] }))
  const past = messagesFor(story, save(turns), 'go').slice(1, -2)
  assert.ok(past.reduce((n, x) => n + x.content.length, 0) <= 24000)
  assert.equal(past.at(-2).content, 'u29')
  assert.equal(past[0].role, 'user')
})

test('a child in the engine gets the no-romance line', () => {
  const s = { ...save([]), game: newGame({ seed: 1, main: 'Mia', card: 'a 10 year old girl' }) }
  assert.match(messagesFor(story, s, 'hi').at(-2).content, /never anything romantic/)
})
test('a chapter that has run long is brought to its point', () => {
  const turn = (...beats) => ({ you: 'x', beats: [{ text: 'Rain.' }, ...beats] })
  const story = { card: { name: 'Mira' }, settings: { length: 'short' }, plan: { premise: 'p', genre: 'g', cast: [{ name: 'Teo', gender: 'male', age: 28, role: 'baker', look: 'black hair' }], places: [], chapters: [{ title: 'A', goal: 'ga' }, { title: 'B', goal: 'gb' }] } }
  const said = (turns, chapter = 0) => messagesFor(story, { chapter, turns, game: newGame({ seed: 1, main: 'Mira', player: 'Alex' }) }, 'go').map(m => m.content).join('\n')
  assert.doesNotMatch(said([turn(), turn(), turn()]), /has run for/)
  assert.match(said([turn(), turn(), turn(), turn()]), /has run for 4 turns/)
  assert.doesNotMatch(said([turn(), turn(), turn(), turn({ chapter: 'done' }), turn()], 1), /has run for/)
  assert.match(said([]), /Teo, male, 28, baker/)
})
test('where the earlier replies have no stage direction or thought, one is asked for', () => {
  const story = { card: { name: 'Mira' }, settings: {} }, game = newGame({ seed: 1, main: 'Mira', player: 'Alex' })
  const said = beats => messagesFor(story, { chapter: 0, turns: [{ you: '', beats }], game }, 'go').at(-2).content
  assert.match(said([{ text: 'Rain.' }]), /give one spoken line a "does"/)
  assert.doesNotMatch(said([{ who: 'Mira', say: 'Hm.', does: 'leans back' }]), /give one spoken line/)
})

test('lore keys that are numbers do not stop the turn', () => {
  const story = { card: { name: 'Mira', lore: [{ keys: [1999], text: 'The great flood.' }] }, settings: {} }
  const sent = messagesFor(story, { game: newGame({ seed: 1, main: 'Mira' }), turns: [] }, 'What happened in 1999?')
  assert.match(sent.at(-2).content, /The great flood/)
})

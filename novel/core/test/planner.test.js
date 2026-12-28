import test from 'node:test'
import assert from 'node:assert/strict'
import { makePlan } from '../planner.js'

const ai = { url: 'http://x/v1', key: 'k', model: 'm', maxTokens: 900 }
const story = (card = {}, settings = {}) => ({
  id: 's', title: 'T',
  card: { name: 'Mia Hart', description: 'Mia Hart, 27, runs a cafe.\nAppearance: short dark hair, green apron', personality: 'dry', scenario: '{{user}} walks in late.', firstMessage: 'Closed, says {{char}}.', greetings: [], examples: '', lore: [{ keys: ['noa'], text: 'Noa is her old friend.' }], ...card },
  settings: { length: 'short', invent: 'some', ...settings }, plan: null
})
const person = (name, age = 30) => ({ name, age, role: 'r', look: 'l', main: false })
const place = (name, kind = 'cafe') => ({ name, kind, look: 'brick, warm lamps' })
const good = (over = {}) => ({
  premise: 'P', genre: 'G', cast: [{ name: 'Mia', age: 40, role: 'owner', look: 'blonde' }, person('Noa'), person('Ira')],
  places: [place('A'), place('B'), place('C'), place('D')],
  chapters: [1, 2, 3].map(n => ({ title: `T${n}`, goal: `G${n}` })),
  opening: { place: 'B', time: 'night', situation: 'S', choices: ['Stay.', 7, 'Go.'] }, ...over
})
const answer = text => new Response(`data: ${JSON.stringify({ choices: [{ delta: { content: text } }] })}\n\ndata: [DONE]\n\n`)
const fake = (...replies) => {
  const bodies = []
  const fetch = async (u, init) => {
    bodies.push(JSON.parse(init.body))
    const r = replies.length > 1 ? replies.shift() : replies[0]
    if (r instanceof Error) throw r
    if (typeof r === 'number') return new Response('', { status: r })
    return answer(typeof r === 'string' ? r : JSON.stringify(r))
  }
  return { fetch, bodies }
}
const make = async (s, ...replies) => {
  const f = fake(...replies)
  return { ...await makePlan(s, { ai, fetch: f.fetch }), bodies: f.bodies }
}
const names = plan => plan.cast.map(c => c.name)

test('one request with the card in it gives a plan in the shape', async () => {
  const { plan, fallback, bodies } = await make(story(), good())
  assert.equal(fallback, false)
  assert.equal(bodies.length, 1)
  assert.ok(bodies[0].max_tokens >= 4000)
  const asked = bodies[0].messages.map(m => m.content).join('\n')
  for (const part of ['runs a cafe', 'walks in late', 'Noa is her old friend', 'JSON', 'secret', 'school', 'kind']) assert.ok(asked.includes(part), part)
  assert.ok(!asked.includes('{{'))
  assert.deepEqual(Object.keys(plan), ['title', 'premise', 'genre', 'setting', 'cast', 'places', 'chapters', 'opening'])
  assert.deepEqual(plan.opening, { place: 'B', time: 'night', situation: 'S', choices: ['Stay.', 'Go.'] })
})

test('thinking gets more room', async () => {
  const f = fake(good())
  await makePlan(story(), { ai: { ...ai, think: true }, fetch: f.fetch })
  assert.ok(f.bodies[0].max_tokens >= 8000)
})

test('length and invent are asked for', async () => {
  for (const [settings, parts] of [[{ length: 'short', invent: 'close' }, ['exactly 3 chapters', 'at most 1']],
    [{ length: 'season', invent: 'some' }, ['8 to 12 chapters', '3 to 5 people']], [{ length: 'open', invent: 'free' }, ['exactly 5 chapters', '5 to 8 people']]]) {
    const { bodies } = await make(story({}, settings), good())
    for (const part of parts) assert.ok(bodies[0].messages[0].content.includes(part), part)
  }
})

test('the card character comes first, main, with the card\'s own look and age', async () => {
  const { plan } = await make(story(), good({ cast: [person('Noa'), { name: 'Mia', age: 40, role: 'owner', look: 'blonde', main: false }, person('Ira')] }))
  assert.deepEqual(plan.cast[0], { name: 'Mia Hart', age: 27, role: 'owner', look: 'short dark hair, green apron', main: true })
  assert.ok(plan.cast.slice(1).every(c => c.main === false))
  const left = await make(story(), good({ cast: [person('Noa'), person('Ira')] }))
  assert.equal(left.plan.cast[0].name, 'Mia Hart')
})

test('invented people under 18 or without a number as age are left out', async () => {
  const cast = [person('Mia'), person('Kid', 15), person('Blank', null), person('Word', '30'), person('Noa', 18), person('Ira'), person('noa'), { age: 30 }]
  const { plan } = await make(story(), good({ cast }))
  assert.deepEqual(names(plan), ['Mia Hart', 'Noa', 'Ira'])
})

test('close keeps the card\'s people and at most 1 more', async () => {
  const { plan } = await make(story({}, { invent: 'close' }), good())
  assert.deepEqual(names(plan), ['Mia Hart', 'Noa', 'Ira'].slice(0, 3))
  const more = await make(story({}, { invent: 'close' }), good({ cast: [person('Mia'), person('Noa'), person('Ira'), person('Bo')] }))
  assert.deepEqual(names(more.plan), ['Mia Hart', 'Noa', 'Ira'])
})

test('a card character who is a child stays under 18, and no romance is asked for', async () => {
  for (const description of ['Lily is a 9 year old girl.', 'Lily is a little girl in kindergarten.']) {
    const { plan, bodies } = await make(story({ name: 'Lily', description }), good({ cast: [person('Lily', 22), person('Noa'), person('Ira')] }))
    assert.ok(plan.cast[0].age < 18, description)
    assert.match(bodies[0].messages[0].content, /never anything romantic/)
  }
})

test('kind is one lowercase word, no school is a place, the opening is at a real place', async () => {
  const places = [place('A', 'Coffee Shop'), place('Hill High School', 'hall'), place('B', 'classroom at school'), place('C', 'University'), place('D', ''), place('E'), place('F')]
  const { plan } = await make(story(), good({ places, opening: { place: 'Hill High School', time: 'noon', situation: 'S' } }))
  assert.deepEqual(plan.places.map(p => p.name), ['A', 'C', 'D', 'E', 'F'])
  assert.deepEqual(plan.places.map(p => p.kind), ['shop', 'university', 'd', 'cafe', 'cafe'])
  assert.equal(plan.opening.place, 'A')
})

test('a fenced, wrapped answer with trailing commas is read', async () => {
  const text = '```json\n' + JSON.stringify(good()).replace('"premise":"P"', '"[[premise]]":"[[P]]"').replace(/\]}$|}$/, ',}') + '\n```'
  const { plan, bodies } = await make(story(), text)
  assert.equal(plan.premise, 'P')
  assert.equal(bodies.length, 1)
})

test('wrong: one repair try that shows the answer and what is wrong', async () => {
  const bad = good({ chapters: [{ title: 'only', goal: 'one' }] })
  const { plan, fallback, bodies } = await make(story(), bad, good())
  assert.equal(fallback, false)
  assert.equal(plan.chapters.length, 3)
  assert.equal(bodies.length, 2)
  const [, , said, told] = bodies[1].messages
  assert.deepEqual([said.role, JSON.parse(said.content).chapters[0].title], ['assistant', 'only'])
  assert.match(told.content, /chapters/)
})

test('still not quite right but usable: it is used, trimmed to size', async () => {
  const long = good({ chapters: [1, 2, 3, 4, 5].map(n => ({ title: `T${n}`, goal: 'g' })), places: [place('A')] })
  const { plan, fallback, bodies } = await make(story(), long)
  assert.equal(bodies.length, 2)
  assert.equal(fallback, false)
  assert.equal(plan.chapters.length, 3)
  assert.equal(plan.places.length, 1)
  const worse = await make(story(), long, 'no idea')
  assert.equal(worse.fallback, false)
})

test('unreadable twice: a small plan from the card, and the reason', async () => {
  const { plan, fallback, bodies } = await make(story(), '{"premise":"cut of', 'sorry')
  assert.equal(bodies.length, 2)
  assert.match(fallback, /card/)
  assert.deepEqual(plan.cast, [{ name: 'Mia Hart', age: 27, role: '', look: 'short dark hair, green apron', main: true }])
  assert.ok(plan.premise.includes('walks in late') && plan.chapters.length === 3 && plan.places.length >= 1)
  assert.equal(plan.opening.place, plan.places[0].name)
})

test('a bare card still gives an adult with a number as age', async () => {
  const { plan } = await make(story({ description: '', scenario: '', lore: [] }), 'no')
  assert.ok(plan.cast[0].age >= 18 && plan.premise)
})

test('a busy or refusing AI gives the small plan, key, money and offline are thrown', async () => {
  for (const status of [429, 403]) assert.equal(typeof (await make(story(), status)).fallback, 'string')
  await assert.rejects(make(story(), 401), { kind: 'key' })
  await assert.rejects(make(story(), 402), { kind: 'money' })
  await assert.rejects(make(story(), new TypeError('no network')), { kind: 'offline' })
})

test('the player stopping it throws', async () => {
  const stop = new AbortController()
  stop.abort()
  await assert.rejects(makePlan(story(), { ai, signal: stop.signal, fetch: async (u, o) => { throw o.signal.reason } }), { name: 'AbortError' })
})

test('cast members bring gender and voice; a childish voice is left out', async () => {
  const cast = [{ name: 'Mia', age: 40, role: 'owner', look: 'l', gender: 'female', voice: 'low and dry' }, { ...person('Noa'), gender: 'Male', voice: 'childlike' }, person('Ira')]
  const { plan, bodies } = await make(story(), good({ cast }))
  assert.match(bodies[0].messages[0].content, /"gender".*"voice"/s)
  assert.deepEqual(plan.cast.map(c => [c.gender, c.voice]), [['female', 'low and dry'], ['male', undefined], [undefined, undefined]])
})

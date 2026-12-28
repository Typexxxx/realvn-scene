import test from 'node:test'
import assert from 'node:assert/strict'
import { newGame } from '../../../extension/engine/index.js'
import { person } from '../../../extension/engine/state.js'
import { act, hear, pages, tell } from '../features/index.js'

const P = (name, kind = 'room') => ({ name, kind, look: '' })
const PLACES = [P('The Last Order', 'cafe'), P('Harbour steps', 'harbour'), P("Mira's flat", 'apartment'), P('Night market', 'market'), P('Saint Brannoc', 'church'), P('The Blue Room', 'bar')]
const story = (places = PLACES, id = 's') => ({ id, title: 'Last Orders', card: { name: 'Mira' }, settings: { off: ['weather'] }, plan: { setting: 'modern', places, opening: { place: places[0]?.name } } })
const scene = (place, time = 'evening', present = [], kind = 'room') => ({ scene: { place, kind, time, present } })
const save = (turns = [], place = 'The Last Order') => ({ id: 's', place, game: { ...newGame({ seed: 1, main: 'Mira' }), mins: 19 * 60 }, turns: turns.map(beats => ({ you: '', beats })) })
const map = (st, s) => pages(st, s).find(p => p.key === 'map')?.data
const known = d => d.places.filter(p => !p.fog)
const find = (d, name) => d.places.find(p => p.name === name)

test('unheard places are fogged and nameless, but there is always somewhere to go', () => {
  const d = map(story(), save())
  assert.equal(d.places.length, 6)
  assert.equal(known(d).length, 3)
  assert.equal(find(d, 'The Last Order').here, true)
  for (const p of d.places.filter(p => p.fog)) assert.deepEqual(Object.keys(p).sort(), ['fog', 'x', 'y'])
  const hidden = PLACES.filter(p => !find(d, p.name))[0].name
  const heard = map(story(), save([[{ text: `They say the ${hidden.replace(/^The /, '')} is open.` }]]))
  assert.equal(known(heard).length, 4)
  assert.equal(find(heard, hidden).been, false)
  for (const p of known(d)) assert.ok(find(heard, p.name), 'nothing goes back into the fog')
})

test('the same story gives the same map, another story another', () => {
  const at = s => map(s, save()).places.map(p => [p.x, p.y])
  assert.deepEqual(at(story()), at(story()))
  assert.notDeepEqual(at(story()), at(story(PLACES, 't')))
})

test('25 places each have their own ground, so names cannot touch, and roads join them all', () => {
  const many = Array.from({ length: 25 }, (_, i) => P(`Place number ${i} with a long name`))
  const d = map(story(many), save([], many[0].name))
  assert.equal(d.places.length, 25)
  for (const [i, a] of d.places.entries()) {
    assert.ok(a.x >= 75 && a.x <= d.w - 75 && a.y >= 30 && a.y <= d.h - 80, `${a.x},${a.y}`)
    for (const b of d.places.slice(i + 1)) assert.ok(Math.abs(a.x - b.x) >= 142 || Math.abs(a.y - b.y) >= 100, 'too close')
  }
  const reached = new Set([0])
  for (let n = 0; n < 25; n++) for (const [a, b] of d.roads) if (reached.has(a) || reached.has(b)) reached.add(a).add(b)
  assert.equal(reached.size, 25)
})

test('similar names are one place; new places land near the player and stay', () => {
  const turns = [[scene('the last order')], [scene('Old Pier', 'night', [], 'pier')]]
  const after = hear(story(), save(turns, 'Old Pier'), '', 0).save
  const d = map(story(), after)
  assert.equal(d.places.length, 7)
  const pier = find(d, 'Old Pier'), cafe = find(d, 'The Last Order')
  assert.deepEqual([pier.here, pier.been, cafe.been, pier.kind], [true, true, true, 'pier'])
  assert.ok(Math.hypot(pier.x - cafe.x, pier.y - cafe.y) < 270)
  const later = { ...after, place: 'Cellar', turns: [...after.turns, { you: '', beats: [scene('Cellar')] }] }
  later.game.places = [{ name: 'old pier', text: '' }, { name: 'A lighthouse', text: '' }]
  const e = map(story(), later)
  assert.equal(e.places.length, 9)
  assert.deepEqual([find(e, 'Old Pier').x, find(e, 'Old Pier').y], [pier.x, pier.y])
  assert.equal(find(e, 'A lighthouse').fog, false)
})

test('people show where you would expect them at this hour', () => {
  const turns = [
    [scene('Night market', 'late evening', ['Tomas'])], [scene('Night market', 'dusk', ['Tomas'])],
    [scene('Harbour steps', 'morning', ['Tomas', 'Mira'])], [scene('The Last Order', 'evening', [])]]
  const s = save(turns)
  s.game.people.tomas = person('Tomas')
  const d = map(story(), s)
  assert.deepEqual(find(d, 'Night market').people, [{ name: 'Tomas', how: 'often here' }])
  assert.deepEqual(find(d, 'Harbour steps').people, [{ name: 'Mira', how: 'last seen here' }])
})

test('going takes time; not to where you are, not into the fog', async () => {
  const s = save(), d = map(story(), s)
  const to = known(d).find(p => !p.here)
  assert.ok(to.mins >= 5)
  const got = await act(story(), s, 'map', { go: to.name.toUpperCase() })
  assert.equal(got.turn, `I go to ${to.name}.`)
  assert.match(tell(story(), got.save), new RegExp(`${to.mins} minutes`))
  const fogged = PLACES.find(p => !find(d, p.name)).name
  for (const go of ['the last order', fogged, 'Nowhere', undefined]) {
    const no = await act(story(), s, 'map', { go })
    assert.ok(no.error, String(go))
    assert.equal(no.save, s)
  }
})

test('no plan and nowhere: no page', () => {
  assert.equal(map({ id: 's', title: 't', card: { name: 'Mira' }, plan: null, settings: {} }, save([], '')), undefined)
})

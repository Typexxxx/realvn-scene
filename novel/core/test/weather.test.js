import test from 'node:test'
import assert from 'node:assert/strict'
import { newGame } from '../../../extension/engine/index.js'
import { act, hear, pages, tell } from '../features/index.js'

const P = (name, kind) => ({ name, kind, look: '' })
const story = (over = {}, premise = 'An autumn story.') => ({ id: 's', title: 'Last Orders', card: { name: 'Mira' }, settings: over,
  plan: { setting: 'modern', premise, opening: { place: 'Home' }, places: [P('Home', 'apartment'), P('Old street', 'street'), ...['Bar', 'Church', 'Office', 'Museum', 'Station', 'Library'].map(n => P(n, 'room'))] } })
const ALL = 'Old street Bar Church Office Museum Station Library'
const save = (mins = 12 * 60, place = 'Home') => ({ id: 's', place, game: { ...newGame({ seed: 1, main: 'Mira' }), mins }, turns: [{ you: ALL, beats: [] }] })
const data = (st, s, key = 'weather') => pages(st, s).find(p => p.key === key)?.data
const later = (st, s, mins, hidden = '') => hear(st, { ...s, game: { ...s.game, mins: s.game.mins + mins } }, hidden, mins)
const rng = () => 0

test('now and two days ahead, always the same for the same story', () => {
  const d = data(story(), save())
  assert.deepEqual(Object.keys(d.now).sort(), ['closed', 'cold', 'kind', 'price', 'season', 'wind', 'words'])
  assert.equal(d.now.season, 'autumn')
  assert.equal(d.now.price, 1)
  assert.equal(d.forecast.length, 2)
  assert.deepEqual(data(story(), save()), d)
})

test('the season runs on every 28 days from where the plan starts it, and no jump from snow to heat', () => {
  const at = day => data(story({}, 'A hot summer by the sea.'), save(day * 1440 + 720)).now.season
  assert.deepEqual([at(0), at(27), at(28), at(56), at(84)], ['summer', 'summer', 'autumn', 'winter', 'spring'])
  assert.equal(data(story({}, 'Snowed in this winter.'), save()).now.price > 1, true)
  const seen = new Set()
  let before = ''
  for (let h = 0; h < 120 * 24; h += 4) {
    const { kind } = data(story(), save(h * 60)).now
    assert.ok(!(before === 'snow' && kind === 'heat') && !(before === 'heat' && kind === 'snow'), `${before} to ${kind}`)
    seen.add(before = kind)
  }
  assert.equal(seen.size, 7)
})

test('the AI may set the day, is told once, and junk changes nothing', () => {
  const s = later(story(), save(), 10, 'weather: storm').save
  assert.equal(s.world.weather.now.kind, 'storm')
  assert.equal(data(story(), { ...s, game: { ...s.game, mins: s.game.mins + 240 } }).now.kind, 'storm')
  assert.match(tell(story(), s), /storm/i)
  assert.equal(later(story(), s, 10, 'weather: purple frogs').save.world.weather.now.kind, 'storm')
  const fine = later(story(), save(), 10, 'weather: clear').save
  const same = later(story(), fine, 10).save
  assert.equal(tell(story(), same).includes('Weather'), false)
})

test('a storm closes far places and makes ways longer, unless switched off', async () => {
  const s = later(story(), save(), 10, 'weather: clear').save
  const calm = data(story(), s, 'map').places
  const stormy = later(story(), s, 10, 'weather: storm').save
  assert.equal(stormy.world.weather.now.closed, true)
  const d = data(story(), stormy, 'map')
  const shut = d.places.filter(p => p.closed)
  assert.ok(shut.length >= 1 && d.places.some(p => !p.fog && !p.here && !p.closed))
  const open = d.places.findIndex(p => !p.fog && !p.here && !p.closed)
  assert.ok(d.places[open].mins > calm[open].mins)
  assert.match((await act(story(), stormy, 'map', { go: shut[0].name })).error, /storm/i)
  const off = await act(story(), stormy, 'map', { harsh: { roads: false, nonsense: false } })
  assert.equal(off.save.world.weather.now.closed, false)
  assert.equal(data(story(), off.save, 'map').harsh.roads, false)
  assert.equal(data(story(), off.save, 'map').places.some(p => p.closed), false)
  assert.equal(data(story({ harsh: { roads: false } }), stormy, 'map').harsh.roads, false)
  assert.equal(data(story({ off: ['weather'] }), stormy, 'map').places.some(p => p.closed), false)
})

test('winter food is dearer unless switched off', async () => {
  const w = story({}, 'A winter tale.')
  const s = save()
  assert.equal(data(w, s).now.price, 1.25)
  assert.equal((await act(w, s, 'map', { harsh: { prices: false } })).save.world.weather.now.price, 1)
})

test('hours out in a storm without a coat may bring a cold for two days', async () => {
  const run = async (st, place, bag = []) => {
    let s = (await act(st, save(12 * 60, place), 'map', { harsh: {} })).save
    s.world.shop.bag = bag
    const got = hear(st, { ...s, game: { ...s.game, mins: s.game.mins + 240 } }, 'weather: storm', 240)
    return got
  }
  const random = Math.random
  Math.random = rng
  try {
    const got = await run(story(), 'Old street')
    assert.ok(got.notices.some(n => /cold/.test(n)))
    assert.match(tell(story(), got.save), /has a cold/)
    assert.doesNotMatch(tell(story(), later(story(), got.save, 3000).save), /has a cold/)
    assert.equal((await run(story(), 'Home')).notices.some(n => /cold/.test(n)), false)
    for (const roofed of ['Woodside Tavern', 'Hillcrest Apartment', 'Airport lounge']) assert.equal((await run(story(), roofed)).notices.some(n => /cold/.test(n)), false, roofed)
    assert.equal((await run(story(), 'Old street', [{ name: 'Rain coat', type: 'clothing' }])).notices.some(n => /cold/.test(n)), false)
    assert.equal((await run(story({ harsh: { health: false } }), 'Old street')).notices.some(n => /cold/.test(n)), false)
  } finally { Math.random = random }
})

test('an old save without weather gets it', () => {
  const s = { ...save(), world: { money: { have: 1, log: [] } } }
  assert.ok(data(story(), s).now.kind)
  assert.ok(later(story(), s, 60).save.world.weather.now.kind)
})

import test from 'node:test'
import assert from 'node:assert/strict'
import { newGame } from '../../../extension/engine/index.js'
import { act, hear, pages, tell } from '../features/index.js'
import { have } from '../features/money.js'

const story = { card: { name: 'Mira' }, settings: {}, plan: { setting: 'modern', cast: [{ name: 'Mira' }],
  places: [{ name: 'The Last Order', kind: 'cafe' }, { name: 'Harbour steps', kind: 'harbour' }] } }
const save = () => ({ id: 's', place: 'The Last Order', game: { ...newGame({ seed: 1, main: 'Mira' }), present: ['Mira'] },
  turns: [{ you: '', beats: [{ scene: { place: 'Old Forge', kind: 'blacksmith', time: 'noon', present: [] } }] }] })
const view = s => pages(story, s).find(p => p.key === 'shop').data
const run = (s, action, opts) => act(story, s, 'shop', action, opts)
const says = goods => ({ askAi: async () => JSON.stringify(goods) })
const goods = [{ name: 'Silver ring', type: 'jewel', price: 100, note: 'Plain.' }, { name: 'Yacht', type: 'boat', price: 1e9 }, { name: 'Crumb', price: 0 }]
const stocked = async () => (await run(save(), { type: 'visit', shop: 'The Last Order' }, says(goods))).save

test('shops are the places that sell, planned or visited; never an empty counter', () => {
  const v = view(save())
  assert.deepEqual(v.shops.map(s => s.name), ['The Last Order', 'Old Forge'])
  assert.ok(v.goods.length >= 3)
  assert.equal(v.asked, false)
  assert.deepEqual(v.bag, [])
})
test('stock is asked once per shop, prices kept in bounds; junk leaves the code stock', async () => {
  let asked = 0
  const askAi = async () => { asked++; return JSON.stringify(goods) }
  const a = await run(save(), { type: 'visit', shop: 'The Last Order' }, { askAi })
  await run(a.save, { type: 'visit', shop: 'The Last Order' }, { askAi })
  assert.equal(asked, 1)
  const g = view(a.save).goods
  assert.deepEqual(g.slice(0, 3).map(x => x.price), [100, 2400, 2])
  assert.equal(g[1].type, 'thing')
  const junk = await run(save(), { type: 'visit', shop: 'Old Forge' }, { askAi: async () => '{"nope":1}' })
  assert.ok(view(junk.save).goods.length >= 3)
  assert.equal(view(junk.save).asked, true)
  assert.ok((await run(save(), { type: 'visit', shop: 'Harbour steps' })).error)
})
test('buy, sell for less, refused when too dear', async () => {
  const s = await stocked()
  const [ring, yacht] = view(s).goods
  const no = await run(s, { type: 'buy', id: yacht.id })
  assert.ok(no.error)
  assert.equal(no.save, s)
  const got = await run(s, { type: 'buy', id: ring.id })
  assert.equal(have(got.save), 380)
  const [item] = view(got.save).bag
  assert.equal(item.name, 'Silver ring')
  assert.equal(item.from, 'The Last Order')
  assert.equal(item.day, 1)
  const sold = await run(got.save, { type: 'sell', id: item.id })
  assert.equal(have(sold.save), 420)
  assert.equal(view(sold.save).bag.length, 0)
  assert.ok((await run(sold.save, { type: 'sell', id: item.id })).error)
})
test('haggle once per shop and day', async () => {
  const s = await stocked()
  const won = await run(s, { type: 'haggle' }, { rng: () => 0 })
  assert.equal(view(won.save).goods[0].price, 85)
  assert.ok((await run(won.save, { type: 'haggle' }, { rng: () => 0 })).error)
  const lost = await run(s, { type: 'haggle' }, { rng: () => 0.999 })
  assert.equal(view(lost.save).goods[0].price, 100)
  assert.ok((await run(lost.save, { type: 'haggle' }, { rng: () => 0 })).error)
  const next = { ...won.save, game: { ...won.save.game, mins: won.save.game.mins + 1440 } }
  assert.equal(view(next).goods[0].price, 100)
})
test('the hidden line moves things; tell names at most 5; use and give are turns', async () => {
  const a = hear(story, save(), 'item: +silver ring from Mira | item: +rope | item: -anchor', 0)
  assert.deepEqual(a.notices, ['In your bag: silver ring (from Mira)', 'In your bag: rope'])
  const b = hear(story, a.save, 'item: -a rope', 0)
  assert.deepEqual(view(b.save).bag.map(i => i.name), ['silver ring'])
  let many = a.save
  for (const n of ['a', 'b', 'c', 'd', 'e', 'f']) many = hear(story, many, `item: +thing ${n}`, 0).save
  const said = tell(story, many)
  assert.match(said, /silver ring \(from Mira\)/)
  assert.equal(said.match(/thing [a-f]\b/g).length, 4)
  assert.match(said, /item: \+silver ring from Mira/)
  const id = view(b.save).bag[0].id
  assert.equal((await run(b.save, { type: 'use', id })).turn, 'I use the silver ring.')
  assert.equal((await run(b.save, { type: 'give', id, to: 'Mira' })).turn, 'I give the silver ring to Mira.')
  assert.ok((await run(b.save, { type: 'give', id, to: 'Nobody' })).error)
})
test('food and drink cost more when the weather says so', async () => {
  const s = (await run(save(), { type: 'visit', shop: 'The Last Order' }, says([{ name: 'Coffee', type: 'drink', price: 100 }, goods[0]]))).save
  s.world.weather = { ...s.world.weather, now: { price: 1.5 } }
  assert.deepEqual(view(s).goods.map(g => g.price), [150, 100])
  assert.equal(have((await run(s, { type: 'buy', id: view(s).goods[0].id })).save), 330)
  assert.equal(pages({ ...story, settings: { off: ['weather'] } }, s).find(p => p.key === 'shop').data.goods[0].price, 100)
})
test('the drawing goes by the name first, by the type second', async () => {
  const { shapeOf } = await import('../../ui/pages/shop.js')
  const of = (name, type) => shapeOf({ name, type })
  assert.deepEqual([of('Synth coffee', 'drink'), of('Pot of tea', 'drink'), of('Noodle cup', 'food'), of('Ration bar', 'food')], ['cup', 'cup', 'bowl', 'packet'])
  assert.deepEqual([of('Bottle of wine', 'drink'), of('Meat pie', 'food'), of('Steak', 'food'), of('Odd thing', 'jewel')], ['drink', 'food', 'food', 'jewel'])
})

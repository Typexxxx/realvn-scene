import test from 'node:test'
import assert from 'node:assert/strict'
import { newGame } from '../../../extension/engine/index.js'
import { act, hear, pages, tell } from '../features/index.js'
import { have } from '../features/money.js'

const story = (setting = 'modern') => ({ id: 'st', card: { name: 'Mira' }, settings: {}, plan: { setting, opening: { place: 'The Last Order' }, places: [{ name: 'The Last Order', kind: 'cafe' }] } })
const save = (mins = 540) => ({ id: 's', game: { ...newGame({ seed: 1, main: 'Mira' }), mins }, turns: [] })
const at = (s, mins) => ({ ...s, game: { ...s.game, mins } })
const view = (s, st = story()) => pages(st, s).find(p => p.key === 'stocks').data
const pass = (s, mins, st = story()) => hear(st, at(s, mins), '', mins - s.game.mins)
const buy = (s, id, shares, st = story()) => act(st, s, 'stocks', { type: 'buy', id, shares })
const sell = (s, id, shares, st = story()) => act(st, s, 'stocks', { type: 'sell', id, shares })

test('every setting has 6 to 8 companies with a chart already', () => {
  for (const setting of ['modern', 'fantasy', 'historical', 'scifi', '']) {
    const v = view(save(), story(setting))
    assert.ok(v.companies.length >= 6 && v.companies.length <= 8, setting)
    for (const c of v.companies) assert.ok(c.history.length >= 20 && c.price >= 2 && Number.isInteger(c.price))
  }
  assert.ok(view(save()).companies.some(c => c.name.includes('The Last Order')))
})
test('prices move with story time, the same however the time is cut up', () => {
  const one = pass(save(), 540 + 4320).save
  let many = save()
  for (let m = 600; m <= 540 + 4320; m += 60) many = pass(many, m).save
  assert.deepEqual(view(one).companies, view(many).companies)
  assert.deepEqual(view(one).companies, view(at(save(), 540 + 4320)).companies)
  assert.notDeepEqual(view(one).companies.map(c => c.price), view(save()).companies.map(c => c.price))
})
test('headlines explain jumps, and only those of an owned share are told', async () => {
  const s = at(save(), 540 + 30 * 1440)
  const news = view(s).news
  assert.ok(news.length > 0)
  assert.equal(tell(story(), s).includes(news[0].text), false)
  // walk on until a company the player owns is in the paper
  let own = (await buy(save(), view(save()).companies[0].id, 1)).save, told = []
  const id = view(save()).companies[0].id
  for (let d = 1; d < 120 && !told.length; d++) {
    const got = pass(own, 600 + d * 1440)
    own = got.save
    told = got.notices
  }
  const item = view(own).news.find(n => n.id === id)
  assert.ok(told.some(n => n.includes(item.text)))
  assert.match(tell(story(), own), /shares/)
})
test('buying and selling: fee, worth, gain, and no money from nothing', async () => {
  const s = save(), c = view(s).companies[0]
  const got = await buy(s, c.id, 3)
  assert.equal(got.error, undefined)
  const fee = Math.max(1, Math.ceil(c.price * 3 / 100))
  assert.equal(have(got.save), 480 - c.price * 3 - fee)
  const mine = view(got.save).companies[0]
  assert.deepEqual([mine.shares, mine.worth, mine.gain], [3, c.price * 3, -fee])
  const back = await sell(got.save, c.id, 3)
  assert.equal(have(back.save), 480 - 2 * fee)
  assert.equal(view(back.save).companies[0].shares, 0)
  assert.equal(back.save.world.happened.length, 0)
})
test('a refused order changes nothing', async () => {
  const s = (await buy(save(), view(save()).companies[0].id, 1)).save, id = view(s).companies[0].id
  for (const [type, cid, shares] of [['sell', id, 2], ['buy', id, 100000], ['buy', id, 0], ['buy', id, -3], ['buy', id, 1.5], ['buy', id, '2'], ['buy', 'nope', 1], ['gift', id, 1]]) {
    const got = await act(story(), s, 'stocks', { type, id: cid, shares })
    assert.ok(got.error, `${type} ${cid} ${shares}`)
    assert.equal(got.save, s)
  }
})
test('closed at night in modern and historical, open in fantasy and scifi', async () => {
  const night = at(save(), 1440 + 23 * 60)
  for (const setting of ['modern', 'historical', 'fantasy', 'scifi']) {
    const st = story(setting), v = view(night, st), shut = setting === 'modern' || setting === 'historical'
    assert.equal(v.open, !shut)
    const got = await buy(night, v.companies[0].id, 1, st)
    if (shut) assert.match(got.error, /9:00/)
    else assert.equal(got.error, undefined)
  }
})
test('a big gain or loss on a sale reaches the story', async () => {
  let s = save()
  s.world = { money: { have: 100000, log: [] } }
  const id = view(s).companies[0].id
  s = (await buy(s, id, 500)).save
  let m = 600
  while (Math.abs(view(at(s, m)).companies[0].gain) <= 360) m += 1440
  const got = await sell(at(s, m), id, 500)
  assert.match(got.save.world.happened.join(' '), /shares/)
})

import test from 'node:test'
import assert from 'node:assert/strict'
import { newGame } from '../../../extension/engine/index.js'
import { act, hear, pages } from '../features/index.js'
import { have } from '../features/money.js'
import { handValue, pokerRank, slotWin, rouletteWins, REEL } from '../features/casino.js'

const story = { card: { name: 'Mira' }, plan: { setting: 'modern' }, settings: {} }
const fresh = () => ({ id: 's', game: newGame({ seed: 1, main: 'Mira' }), turns: [] })
const seq = (...v) => { let i = 0; return () => v[i++ % v.length] }
const play = (save, action, rng = seq(.5)) => act(story, save, 'casino', action, { rng })
const view = (save, s = story) => pages(s, save).find(p => p.key === 'casino').data
const card = s => ({ r: s.slice(0, -1), s: s.slice(-1) })
const cards = s => s.split(' ').map(card)
/** A dealt hand with chosen cards; `deck` is drawn from its end. */
async function dealt(player, dealer, deck = '') {
  const { save } = await play(fresh(), { do: 'deal', bet: 20 }, seq(.99))
  Object.assign(save.world.casino.hands.blackjack, { player: cards(player), dealer: cards(dealer), deck: deck ? cards(deck) : [], over: null })
  save.world.money.have = 460
  return save
}

test('hands, pays and pockets are those of the ported rules', () => {
  assert.equal(handValue(cards('As Ks')), 21)
  assert.equal(handValue(cards('As Ad 9c')), 21)
  assert.equal(pokerRank(cards('10s Js Qs Ks As')), 'royalFlush')
  assert.equal(pokerRank(cards('As 2d 3s 4s 5c')), 'straight')
  assert.equal(pokerRank(cards('Js Jd 3s 4s 7c')), 'jacks')
  assert.equal(pokerRank(cards('10s 10d 3s 4s 7c')), 'none')
  assert.deepEqual(slotWin(['seven', 'seven', 'seven']).times, 250)
  assert.equal(slotWin(['cherry', 'bar', 'cherry']).times, 3)
  assert.equal(rouletteWins({ kind: 'red' }, 0), false)
  assert.equal(rouletteWins({ kind: 'column', value: 3 }, 36), true)
  // the odds lines claim these
  let back = 0
  for (const a of REEL) for (const b of REEL) for (const c of REEL) back += slotWin([a, b, c]).times
  assert.ok(Math.abs(back / REEL.length ** 3 - .905) < .005, String(back / REEL.length ** 3))
})

test('a spin is paid for when made and pays by the code, roulette and dice too', async () => {
  const s = await play(fresh(), { do: 'slots', bet: 20 }, seq(.99))
  assert.equal(have(s.save), 480 - 20 + 250 * 20)
  const r = await play(fresh(), { do: 'roulette', bets: [{ kind: 'straight', value: 18, stake: 20 }, { kind: 'black', stake: 20 }] }, seq(.5))
  assert.equal(have(r.save), 480 - 40 + 36 * 20)
  const d = await play(fresh(), { do: 'dice', bet: 20, pick: 'high' }, seq(.99, .99, .5))
  assert.equal(have(d.save), 500)
  const triple = await play(fresh(), { do: 'dice', bet: 20, pick: 'high' }, seq(.99))
  assert.equal(have(triple.save), 460)
})

test('the hidden cards stay hidden and a hand survives in the save', async () => {
  const save = await dealt('10s 6d', '9c 7h', '2c 5s')
  const kept = JSON.parse(JSON.stringify(save))
  const v = view(kept).blackjack
  assert.equal(v.dealer.length, 1)
  assert.equal(JSON.stringify(view(kept)).includes('"deck"'), false)
  assert.doesNotMatch(JSON.stringify(v), /"7"/)
  const { save: after } = await play(kept, { do: 'hit' })
  assert.equal(view(after).blackjack.total, 21)
  const done = await play(after, { do: 'stand' }) // the house has 16 and must draw
  assert.equal(view(done.save).blackjack.dealerTotal, 18)
})

test('blackjack: win, natural, push, bust, double', async () => {
  let got = await play(await dealt('10s 9d', '10c 7h'), { do: 'stand' })
  assert.equal(have(got.save), 500)
  got = await play(await dealt('10s 8d', '10c 8h'), { do: 'stand' })
  assert.equal(have(got.save), 480)
  got = await play(await dealt('10s 6d', '10c 7h', '9s'), { do: 'hit' })
  assert.equal(view(got.save).blackjack.over, 'lose')
  assert.equal(have(got.save), 460)
  got = await play(await dealt('6s 5d', '10c 7h', '9s'), { do: 'double' })
  assert.equal(have(got.save), 460 - 20 + 80)
  const rigged = await play(fresh(), { do: 'deal', bet: 20 }, seq(.99)) // unshuffled: A K Q J of spades from the end
  assert.equal(view((await play(rigged.save, { do: 'stand' })).save).blackjack.over, 'push')
})

test('video poker: hold, draw, paid once', async () => {
  const { save } = await play(fresh(), { do: 'poker', bet: 20 }, seq(.3, .8, .1, .6))
  const h = save.world.casino.hands.poker
  Object.assign(h, { cards: cards('Js Jd 3s 4s 7c'), deck: cards('2d 8h 9c') })
  assert.equal(JSON.stringify(view(save)).includes('"9"'), false)
  const got = await play(save, { do: 'draw', holds: [true, true, false, false, false] })
  assert.equal(have(got.save), 480)
  assert.ok((await play(got.save, { do: 'draw', holds: [true, true, true, true, true] })).error)
})

test('a refused act changes nothing and no money comes from nothing', async () => {
  const open = await dealt('10s 6d', '9c 7h')
  const poor = fresh(); poor.world = { money: { have: 10, log: [] } }
  const bad = [[fresh(), { do: 'slots', bet: -20 }], [fresh(), { do: 'slots', bet: 21 }], [fresh(), { do: 'dice', bet: 20, pick: 'seven' }],
    [fresh(), { do: 'roulette', bets: [{ kind: 'red', stake: -5 }, { kind: 'black', stake: 25 }] }], [fresh(), { do: 'roulette', bets: [] }],
    [fresh(), { do: 'roulette', bets: [{ kind: 'straight', value: 37, stake: 20 }] }], [fresh(), { do: 'roulette', bets: [{ kind: 'red', stake: 9999 }] }],
    [fresh(), { do: 'stand' }], [fresh(), { do: 'nonsense' }], [open, { do: 'deal', bet: 20 }], [poor, { do: 'deal', bet: 20 }]]
  for (const [save, action] of bad) {
    const got = await play(save, action)
    assert.ok(got.error, JSON.stringify(action))
    assert.equal(got.save, save)
  }
})

test('bets follow the world, and a day has a limit', async () => {
  assert.deepEqual(view(fresh()).chips, [20, 40, 60, 120])
  assert.deepEqual(view(fresh(), { ...story, plan: { setting: 'fantasy' } }).chips, [2, 4, 6, 12])
  let save = (await play(fresh(), { do: 'slots', bet: 20 })).save
  save.world.money.have = 99999
  for (let i = 0; i < 19; i++) save = (await play(save, { do: 'slots', bet: 120 }, seq(0, .3, .99))).save
  assert.equal(view(save).left, 2400 - 20 - 19 * 120)
  assert.match((await play(save, { do: 'slots', bet: 120 })).error, /tonight|today/)
  save.game.mins += 1440
  assert.equal(view(save).left, 2400)
})

test('only a big win or loss is told, once a visit; an old save gets the tables', async () => {
  const small = await play(fresh(), { do: 'slots', bet: 20 }, seq(0, .3, .99))
  assert.equal(small.save.world.happened.length, 0)
  const big = await play(fresh(), { do: 'slots', bet: 20 }, seq(.99))
  assert.match(big.save.world.happened[0], /won 4980 dollars/)
  const again = await play(big.save, { do: 'slots', bet: 20 }, seq(.99))
  assert.equal(again.save.world.happened.length, 1)
  let save = fresh(); save.world = { money: { have: 1000, log: [] } }
  for (let i = 0; i < 3; i++) save = (await play(save, { do: 'slots', bet: 120 }, seq(0, .3, .99))).save
  assert.match(save.world.happened[0], /lost 360 dollars/)
  assert.equal(hear(story, save, '', 30).save.world.casino.visit.net, 0)
})

// The casino: story money only. Rules, odds and payouts ported from Heartmorrow (RealVN\app, gambling-service.ts and
// packages/shared/src/gambling.ts; Unlicense, public domain). Dice (three dice, low or high) is added here.
import { coin, have, pay, earn } from './money.js'

export const SUITS = ['c', 'd', 'h', 's']
const RANKS = ['A', '2', '3', '4', '5', '6', '7', '8', '9', '10', 'J', 'Q', 'K']
const shuffled = rng => {
  const d = SUITS.flatMap(s => RANKS.map(r => ({ r, s })))
  for (let i = d.length - 1; i > 0; i--) { const j = Math.floor(rng() * (i + 1)); [d[i], d[j]] = [d[j], d[i]] }
  return d
}

export function handValue(cards) {
  let total = 0, aces = 0
  for (const c of cards) { total += c.r === 'A' ? 11 : Number(c.r) || 10; aces += c.r === 'A' }
  for (; total > 21 && aces; aces--) total -= 10
  return total
}
const natural = cards => cards.length === 2 && handValue(cards) === 21
/** [outcome, how many times the stake comes back] */
function settle(player, dealer) {
  const p = handValue(player), d = handValue(dealer)
  if (p > 21) return ['lose', 0]
  if (natural(player)) return natural(dealer) ? ['push', 1] : ['blackjack', 2.5]
  if (natural(dealer)) return ['lose', 0]
  return d > 21 || p > d ? ['win', 2] : p < d ? ['lose', 0] : ['push', 1]
}

// 8/5 Jacks or Better, "for one": 1 gives the stake back.
export const PAYS = { royalFlush: 250, straightFlush: 50, fourKind: 25, fullHouse: 8, flush: 5, straight: 4, threeKind: 3, twoPair: 2, jacks: 1, none: 0 }
export function pokerRank(cards) {
  const v = cards.map(c => c.r === 'A' ? 14 : RANKS.indexOf(c.r) + 1).sort((a, b) => a - b)
  const counts = new Map(v.map(x => [x, v.filter(y => y === x).length]))
  const [a, b] = [...counts.values()].sort((x, y) => y - x)
  const flush = cards.every(c => c.s === cards[0].s)
  const straight = counts.size === 5 && (v[4] - v[0] === 4 || String(v) === '2,3,4,5,14')
  if (straight && flush) return v[0] === 10 ? 'royalFlush' : 'straightFlush'
  if (a === 4) return 'fourKind'
  if (a === 3 && b === 2) return 'fullHouse'
  if (flush) return 'flush'
  if (straight) return 'straight'
  if (a === 3) return 'threeKind'
  if (a === 2 && b === 2) return 'twoPair'
  return a === 2 && [...counts].some(([x, n]) => n === 2 && x >= 11) ? 'jacks' : 'none'
}

export const SLOT_PAYS = { seven: 250, bar: 90, bell: 30, cherry: 24, plum: 13, lemon: 9, twoCherries: 3 }
export const REEL = Object.entries({ cherry: 5, lemon: 11, plum: 10, bell: 7, bar: 4, seven: 2 }).flatMap(([s, n]) => Array(n).fill(s))
export function slotWin(reels) {
  const line = reels.every(s => s === reels[0]) ? reels[0] : reels.filter(s => s === 'cherry').length === 2 ? 'twoCherries' : null
  return { line, times: SLOT_PAYS[line] || 0 }
}

const RED = [1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36]
const BETS = {
  straight: [35, (n, v) => n === v, 0, 36], red: [1, n => RED.includes(n)], black: [1, n => n > 0 && !RED.includes(n)],
  even: [1, n => n > 0 && n % 2 === 0], odd: [1, n => n % 2 === 1], low: [1, n => n >= 1 && n <= 18], high: [1, n => n >= 19],
  dozen: [2, (n, v) => n > 0 && Math.ceil(n / 12) === v, 1, 3], column: [2, (n, v) => n > 0 && (n - 1) % 3 + 1 === v, 1, 3]
}
export const rouletteWins = (bet, n) => BETS[bet.kind][1](n, bet.value)
const goodBet = b => {
  if (!b || !Object.hasOwn(BETS, b.kind) || !Number.isInteger(b.stake) || b.stake <= 0) return false
  const [, , min, max] = BETS[b.kind]
  return max === undefined || Number.isInteger(b.value) && b.value >= min && b.value <= max
}

// Even numbers, so that 3 to 2 never loses a half.
const chips = story => { const d = coin(story).day; return [d / 6, d / 3, d / 2, d] }
const limit = story => coin(story).day * 20
const left = ({ story, save, day }) => { const c = save.world.casino; return limit(story) - (c.day === day ? c.wagered : 0) }

/** Why this stake cannot be laid, or '' once it is paid. */
function stake(ctx, amount, game) {
  const { save, story, day } = ctx, c = save.world.casino, { name } = coin(story)
  if (amount > left(ctx)) return `The house takes no more from you today: ${left(ctx)} ${name} left of the day's limit.`
  if (!pay(save, amount, `${game} at the tables`)) return `You do not have ${amount} ${name}.`
  if (c.day !== day) Object.assign(c, { day, wagered: 0 })
  c.wagered += amount
  c.visit.net -= amount
  return ''
}

/** Pays what a finished game gives back, and says so to the story when the visit got big. */
function finish(ctx, game, paid) {
  const { save, story } = ctx, c = save.world.casino, { name, day } = coin(story)
  if (paid > 0) { earn(save, paid, `won at ${game}`); c.visit.net += paid }
  c.at = game
  const net = c.visit.net, way = net > 0 ? 'won' : 'lost'
  if (Math.abs(net) <= day * 2 || c.visit.told === way) return {}
  c.visit.told = way
  return { happened: `The player ${way} ${Math.abs(net)} ${name} at the gambling tables, more than two days' pay.` }
}

function endHand(ctx) {
  const h = ctx.save.world.casino.hands.blackjack
  const [over, times] = settle(h.player, h.dealer)
  Object.assign(h, { over, paid: h.bet * times, deck: [] })
  return finish(ctx, 'blackjack', h.paid)
}
function houseDraws(ctx) {
  const h = ctx.save.world.casino.hands.blackjack
  while (handValue(h.dealer) < 17) h.dealer.push(h.deck.pop())
  return endHand(ctx)
}

const open = h => h && !h.over
const NO_HAND = { error: 'There is no hand on the table.' }

function play(ctx, a) {
  const { story, rng } = ctx, c = ctx.save.world.casino, hands = c.hands
  const bet = chips(story).includes(a.bet) ? a.bet : 0
  const lay = game => bet ? stake(ctx, bet, game) : 'Lay one of the house chips.'
  const draw = n => Math.floor(rng() * n)
  let error
  switch (a.do) {
    case 'slots': {
      if ((error = lay('slots'))) return { error }
      const reels = [0, 1, 2].map(() => REEL[draw(REEL.length)]), win = slotWin(reels)
      hands.slots = { n: ++c.count, bet, reels, line: win.line, paid: bet * win.times }
      return finish(ctx, 'slots', hands.slots.paid)
    }
    case 'dice': {
      if (!['low', 'high'].includes(a.pick)) return { error: 'Call low or high.' }
      if ((error = lay('dice'))) return { error }
      const dice = [0, 1, 2].map(() => draw(6) + 1), sum = dice[0] + dice[1] + dice[2]
      const triple = dice.every(d => d === dice[0])
      const won = !triple && (a.pick === 'high') === (sum > 10)
      hands.dice = { n: ++c.count, bet, pick: a.pick, dice, sum, triple, paid: won ? bet * 2 : 0 }
      return finish(ctx, 'dice', hands.dice.paid)
    }
    case 'roulette': {
      const bets = Array.isArray(a.bets) ? a.bets : []
      if (!bets.length || bets.length > 50 || !bets.every(goodBet)) return { error: 'Place your chips on the table first.' }
      const total = bets.reduce((t, b) => t + b.stake, 0), most = coin(story).day * 4
      if (total > most) return { error: `The table takes at most ${most} ${coin(story).name} a spin.` }
      if ((error = stake(ctx, total, 'roulette'))) return { error }
      const number = draw(37)
      const paid = bets.reduce((t, b) => t + (rouletteWins(b, number) ? b.stake * (BETS[b.kind][0] + 1) : 0), 0)
      hands.roulette = { n: ++c.count, number, bets: bets.map(({ kind, value, stake }) => ({ kind, value, stake })), bet: total, paid }
      return finish(ctx, 'roulette', paid)
    }
    case 'deal': {
      if (open(hands.blackjack)) return { error: 'Finish the hand on the table first.' }
      if ((error = lay('blackjack'))) return { error }
      const deck = shuffled(rng)
      const player = [deck.pop(), deck.pop()], dealer = [deck.pop(), deck.pop()]
      hands.blackjack = { n: ++c.count, bet, deck, player, dealer, over: null, paid: 0 }
      c.at = 'blackjack'
      return natural(player) || natural(dealer) ? endHand(ctx) : {}
    }
    case 'hit': case 'stand': case 'double': {
      const h = hands.blackjack
      if (!open(h)) return NO_HAND
      if (a.do === 'stand') return houseDraws(ctx)
      if (a.do === 'double') {
        if (h.player.length !== 2) return { error: 'You can only double on your first two cards.' }
        if ((error = stake(ctx, h.bet, 'blackjack'))) return { error }
        h.bet *= 2
      }
      h.player.push(h.deck.pop())
      c.at = 'blackjack'
      if (handValue(h.player) > 21) return endHand(ctx)
      return a.do === 'double' ? houseDraws(ctx) : {}
    }
    case 'poker': {
      if (open(hands.poker)) return { error: 'Finish the hand on the table first.' }
      if ((error = lay('poker'))) return { error }
      const deck = shuffled(rng)
      hands.poker = { n: ++c.count, bet, cards: deck.splice(-5), deck, held: [], over: null, paid: 0 }
      c.at = 'poker'
      return {}
    }
    case 'draw': {
      const h = hands.poker
      if (!open(h)) return NO_HAND
      if (!Array.isArray(a.holds) || a.holds.length !== 5) return { error: 'Say which of the five cards you keep.' }
      h.held = a.holds.map(Boolean)
      h.cards = h.cards.map((card, i) => h.held[i] ? card : h.deck.pop())
      h.over = pokerRank(h.cards)
      Object.assign(h, { paid: h.bet * PAYS[h.over], deck: [] })
      return finish(ctx, 'poker', h.paid)
    }
    default: return { error: 'That is not played here.' }
  }
}

// What the player may see: never the deck, and only the house's first card until the hand is over.
function shown(hands) {
  const out = {}
  for (const [game, hand] of Object.entries(hands)) {
    const { deck, ...h } = hand
    if (game === 'blackjack') {
      h.total = handValue(h.player)
      if (open(h)) h.dealer = h.dealer.slice(0, 1)
      else h.dealerTotal = handValue(h.dealer)
    }
    out[game] = h
  }
  return out
}

export default {
  key: 'casino',
  start: () => ({ hands: {}, at: null, count: 0, day: 0, wagered: 0, visit: { net: 0 } }),
  view: ctx => ({
    setting: ctx.story.plan?.setting || 'modern', ...coin(ctx.story), have: have(ctx.save), chips: chips(ctx.story),
    left: left(ctx), most: coin(ctx.story).day * 4, at: ctx.save.world.casino.at, pays: { slots: SLOT_PAYS, poker: PAYS },
    ...shown(ctx.save.world.casino.hands)
  }),
  act: play,
  tell: () => '',
  // Story time passed: the visit is over.
  tick({ save }) { save.world.casino.visit = { net: 0 }; return [] }
}

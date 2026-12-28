// The exchange: made-up companies, story money only.
// The price step (random walk plus a capped shock, never below a floor) and "news explains the movers" are ported from
// Heartmorrow (app/packages/shared/src/wealth.ts stockDailyStep, app/apps/server/src/services/market-service.ts),
// public domain (app/LICENSE.md, Unlicense). Here headlines are written from templates, not by the AI.
import { coin, have, pay, earn } from './money.js'

const SLOT = 180                 // story minutes between two quotes
const FIRST = -48                // the first quote, days before the story, so a chart is there from the start
const KEEP = 48
const SHOCK_MAX = .12, FLOOR = 2
const HOURS = { modern: [9, 17], historical: [9, 17] }   // the others never close

// [id, name, what it does, usual price, how restless]
const LISTS = {
  modern: [['harbour', 'Harbour Freight', 'containers and cranes', 46, .035], ['tram', 'City Tramways', 'trams and late buses', 62, .015],
    ['lumen', 'Lumen Power', 'the grid and the street lamps', 88, .02], ['kettle', 'Copper Kettle Foods', 'bakeries and coffee', 34, .025],
    ['north', 'Northlight Pictures', 'films nobody agrees on', 27, .06], ['cedar', 'Cedar & Vale Bank', 'loans and patience', 105, .018],
    ['pixel', 'Pixel Orchard', 'phone games', 19, .075]],
  scifi: [['harbour', 'Harbour Freight Orbital', 'cargo to the ring docks', 52, .04], ['helio', 'Helio Array', 'sunlight, metered', 90, .02],
    ['vat', 'Verdant Vats', 'protein and greens', 31, .025], ['synth', 'Kestrel Synthetics', 'limbs and helper frames', 74, .05],
    ['relay', 'Longwave Relay', 'messages between worlds', 58, .025], ['belt', 'Deep Belt Mining', 'ore, when the drills come back', 23, .075],
    ['mutual', 'Meridian Mutual', 'insurance on hulls', 110, .018]],
  fantasy: [['salt', 'Salt Road Caravan', 'twelve wagons over the pass', 24, .05], ['gull', 'The Gilded Gull', 'a trading ship, mostly afloat', 41, .065],
    ['masons', 'Guild of Masons', 'walls, wells and bridges', 55, .015], ['brew', 'Brewers\' Guild', 'ale for every feast', 30, .02],
    ['lamp', 'Lamplighters\' Fellowship', 'oil, wicks and night work', 18, .025], ['wyrm', 'Wyrmscale Venture', 'hunters of old hoards', 14, .09],
    ['harbour', 'Harbour Freight Company', 'barges and warehouses', 36, .03]],
  historical: [['harbour', 'Harbour Freight Company', 'barges and warehouses', 36, .03], ['indies', 'Spice Fleet Venture', 'three ships to the east', 48, .065],
    ['road', 'Great Road Caravan', 'wool out, silk home', 24, .05], ['mint', 'Merchants\' Bank', 'letters of credit', 60, .015],
    ['loom', 'Weavers\' Guild', 'cloth and dye', 28, .022], ['mine', 'Silver Hill Mine', 'a seam that may run out', 15, .085],
    ['press', 'The Gazette Press', 'news, printed weekly', 20, .03]]
}
const TRADE = /cafe|bar|pub|inn|tavern|shop|store|market|restaurant|club|bakery|workshop|theat|hotel/i
const NEWS = {
  up: ['{n} lands a large new contract', 'Buyers crowd in after good figures from {n}', 'A rich backer takes an interest in {n}', '{n} comes out of a bad season stronger'],
  down: ['{n} loses its biggest customer', 'Fire damage reported at {n}', 'Quarrel among the owners of {n}', '{n} admits the books were too hopeful']
}

const setting = story => LISTS[story.plan?.setting] ? story.plan.setting : 'modern'

function listed(story) {
  const list = [...LISTS[setting(story)]]
  // the place the story opens in is no secret; if it trades, it has shares too
  const name = story.plan?.opening?.place
  const place = story.plan?.places?.find(p => p.name === name)
  if (place && TRADE.test(place.kind)) list.splice(-1, 1, ['home', `${String(name).slice(0, 30)} & Co.`, 'a name you know', 22, .03])
  return list
}

const hash = s => {
  let h = 2166136261
  for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619)
  h = Math.imul(h ^ h >>> 16, 2246822507)
  h = Math.imul(h ^ h >>> 13, 3266489909)
  return ((h ^ h >>> 16) >>> 0) / 4294967296
}
const hourOf = mins => Math.floor((mins % 1440 + 1440) % 1440 / 60)
const dayNo = mins => Math.floor(mins / 1440)
const openAt = (story, mins) => {
  const h = HOURS[setting(story)]
  return !h || hourOf(mins) >= h[0] && hourOf(mins) < h[1]
}

/** Quotes up to now. Each one depends only on the seed, its number and the one before, so a reload changes nothing. */
function catchUp({ story, save, mins }) {
  const s = save.world.stocks
  for (const now = Math.floor(mins / SLOT); s.k < now;) {
    const at = ++s.k * SLOT
    if (!openAt(story, at)) continue
    for (const [id, name, , base, vol] of listed(story)) {
      const c = s.cos[id] ||= { p: base, hist: [], shares: 0, cost: 0 }
      const roll = what => hash(`${s.seed}|${id}|${s.k}|${what}`)
      let shock = 0
      if (roll('news') < .025) {
        const up = roll('way') < .5
        shock = (up ? 1 : -1) * (.06 + roll('size') * (SHOCK_MAX - .06))
        const lines = NEWS[up ? 'up' : 'down']
        s.news = [{ k: s.k, id, up, text: `${lines[Math.floor(roll('line') * lines.length)].replace('{n}', name).replace(/\.$/, '')}.` }, ...s.news].slice(0, 8)
      }
      const walk = (roll('walk') * 2 - 1) * vol
      c.p = Math.max(FLOOR, c.p * (1 + walk + shock + .02 * (base - c.p) / base))
      c.hist = [...c.hist, [at, Math.round(c.p)]].slice(-KEEP)
    }
  }
  return s
}

const price = c => Math.round(c.p)
const fee = total => Math.max(1, Math.ceil(total / 100))

export default {
  key: 'stocks',
  start: ({ story, save }) => ({ seed: `${story.id}|${save.id}`, k: FIRST * 1440 / SLOT, told: null, cos: {}, news: [] }),

  view(ctx) {
    const s = catchUp(ctx), hours = HOURS[setting(ctx.story)]
    const companies = listed(ctx.story).map(([id, name, about]) => {
      const c = s.cos[id], last = dayNo(c.hist.at(-1)[0])
      const before = c.hist.findLast(([m]) => dayNo(m) < last)?.[1] ?? c.hist[0][1]
      const worth = price(c) * c.shares
      return { id, name, about, price: price(c), change: price(c) - before, history: c.hist.map(([mins, p]) => ({ mins, price: p })),
        shares: c.shares, worth, paid: c.cost, gain: c.shares ? worth - c.cost : 0 }
    })
    return { setting: setting(ctx.story), money: coin(ctx.story).name, sign: coin(ctx.story).sign, have: have(ctx.save), mins: ctx.mins,
      open: openAt(ctx.story, ctx.mins), opens: hours ? `${hours[0]}:00` : null, companies,
      news: s.news.map(n => ({ id: n.id, up: n.up, text: n.text, mins: n.k * SLOT })) }
  },

  act(ctx, action) {
    const s = catchUp(ctx), { type, id, shares } = action || {}
    const row = listed(ctx.story).find(r => r[0] === id)
    if (!row || (type !== 'buy' && type !== 'sell')) return { error: 'The broker does not understand that order.' }
    if (!Number.isInteger(shares) || shares < 1) return { error: 'Order a whole number of shares, at least 1.' }
    if (!openAt(ctx.story, ctx.mins)) return { error: `The exchange is closed. It opens at ${HOURS[setting(ctx.story)][0]}:00.` }
    s.told ??= s.k
    const c = s.cos[id], name = row[1], money = coin(ctx.story).name, total = price(c) * shares, cut = fee(total)
    if (type === 'buy') {
      if (!pay(ctx.save, total + cut, `${shares} shares of ${name}`)) return { error: `That costs ${total + cut} ${money}; you do not have it.` }
      c.shares += shares
      c.cost += total + cut
      return { notices: [`Bought ${shares} × ${name} for ${total + cut} ${money} (fee ${cut}).`] }
    }
    if (shares > c.shares) return { error: `You hold ${c.shares} of those, not ${shares}.` }
    const paid = Math.round(c.cost * shares / c.shares), gain = total - cut - paid
    earn(ctx.save, total - cut, `sold ${shares} shares of ${name}`)
    c.shares -= shares
    c.cost -= paid
    return {
      notices: [`Sold ${shares} × ${name} for ${total - cut} ${money} (fee ${cut}).`],
      happened: Math.abs(gain) > coin(ctx.story).day * 3 ? `The player ${gain > 0 ? 'made' : 'lost'} ${Math.abs(gain)} ${money} selling shares in ${name}.` : ''
    }
  },

  tell(ctx) {
    const s = catchUp(ctx)
    const n = s.news.find(n => s.cos[n.id]?.shares && dayNo(n.k * SLOT) === ctx.day)
    return n ? `The player owns shares, and today's market news is: ${n.text}` : ''
  },

  tick(ctx) {
    const s = catchUp(ctx)
    const fresh = s.news.filter(n => s.cos[n.id]?.shares && n.k > (s.told ?? Infinity))
    s.told = s.k
    return fresh.map(n => `Market news: ${n.text}`)
  }
}

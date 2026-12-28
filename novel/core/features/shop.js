// Shops and the bag. Stock is asked for once per shop and kept; money and things move only here.
import { coin, have, pay, earn } from './money.js'
import { chance } from '../../../extension/engine/dice.js'
import { list, obj, str, clip, clamp } from '../../../extension/engine/text.js'

export const TYPES = ['food', 'drink', 'flower', 'book', 'tool', 'weapon', 'clothing', 'jewel', 'potion', 'thing']
const BAG_MAX = 60, CUT = 0.15, SELL = 0.4
const SELLS = /shop|store|market|smith|mart\b|bakery|forge|stall|bazaar|boutique|pharmacy|apothecary|florist|kiosk|trader|merchant|restaurant|diner|tavern|\b(bar|inn|pub|cafe|café|club|mall)\b/i
const LOOKS = [['food', /bread|cake|pie|fruit|apple|cheese|meat|sweet|chocolate|noodle|soup|sandwich|ration/i], ['drink', /coffee|tea\b|wine|ale|beer|drink|juice|whisky/i],
  ['flower', /flower|rose|lily|bouquet/i], ['book', /book|letter|map|journal|note/i], ['weapon', /sword|knife|dagger|bow\b|gun|pistol|blade/i],
  ['clothing', /coat|dress|scarf|hat\b|glove|boots|shirt|cloak|jacket/i], ['jewel', /ring|necklace|pendant|earring|bracelet|gem|brooch/i],
  ['potion', /potion|tonic|medicine|vial|salve|pill/i], ['tool', /rope|key|lamp|lantern|torch|hammer|tool|phone|matches|compass/i]]
export const typeOf = name => LOOKS.find(([, re]) => re.test(name))?.[0] || 'thing'

// what a shop of this kind sells, by setting: name and price in days' pay
const WARES = {
  food: { modern: ['Coffee:0.04', 'Slice of cake:0.05', 'Sandwich:0.07', 'Bottle of wine:0.15'], fantasy: ['Mug of ale:0.1', 'Meat pie:0.2', 'Loaf of bread:0.1', 'Bottle of red wine:0.6'],
    historical: ['Pot of tea:0.1', 'Meat pie:0.2', 'Loaf of bread:0.1', 'Bottle of wine:0.6'], scifi: ['Synth coffee:0.04', 'Noodle cup:0.06', 'Ration bar:0.03', 'Real fruit:0.4'] },
  other: { modern: ['Flower bouquet:0.2', 'Paperback book:0.1', 'Warm scarf:0.3', 'Pocket torch:0.1', 'Silver ring:1.5'], fantasy: ['Coil of rope:0.3', 'Lantern:0.5', 'Healing tonic:1', 'Iron dagger:2', 'Silver pendant:4'],
    historical: ['Posy of flowers:0.1', 'Lantern:0.5', 'Wool cloak:1.5', 'Pocket knife:0.6', 'Silver brooch:4'], scifi: ['Hand lamp:0.2', 'Med salve:0.5', 'Thermal jacket:1.5', 'Multi-tool:0.8', 'Holo pendant:3'] }
}

const setting = story => WARES.other[story.plan?.setting] ? story.plan.setting : 'modern'
const priced = (story, n) => clamp(Math.round(n), Math.max(1, Math.ceil(coin(story).day * 0.01)), coin(story).day * 20)
const worth = item => Math.floor(item.value * SELL)

function places(story, save) {
  const all = [...list(story.plan?.places), ...list(save.turns).flatMap(t => list(t.beats)).map(b => b.scene && { name: b.scene.place, kind: b.scene.kind }).filter(Boolean)]
  const seen = new Map()
  for (const p of all) {
    const name = clip(p.name, 60)
    if (name && !seen.has(name.toLowerCase()) && SELLS.test(`${name} ${str(p.kind)}`)) seen.set(name.toLowerCase(), { name, kind: clip(p.kind, 30) })
  }
  return [...seen.values()]
}
function current(ctx) {
  const all = places(ctx.story, ctx.save), find = n => all.find(p => p.name === n)
  return find(ctx.save.world.shop.open) || find(ctx.save.game.place) || all[0]
}
function written(ctx, shop) {
  const set = WARES[/cafe|café|bar\b|inn\b|pub|tavern|diner|restaurant|bakery|food|noodle/i.test(`${shop.name} ${shop.kind}`) ? 'food' : 'other'][setting(ctx.story)]
  return set.map((w, i) => {
    const [name, days] = w.split(':')
    return { id: `w${i}.${shop.name}`, name, type: typeOf(name), note: '', price: priced(ctx.story, days * coin(ctx.story).day) }
  })
}
const stockOf = (ctx, shop) => ctx.save.world.shop.stocks[shop.name] || { asked: false, list: written(ctx, shop) }
function haggled(ctx, shop) {
  const h = ctx.save.world.shop.haggled[shop.name]
  return h?.day === ctx.day ? h : null
}
// hard weather makes food and drink dearer
const dearer = (ctx, good) => ['food', 'drink'].includes(good.type) && ctx.has('weather') ? clamp(Number(ctx.save.world.weather?.now?.price) || 1, 1, 3) : 1
const costs = (ctx, shop, good) => Math.max(1, Math.round(good.price * dearer(ctx, good) * (1 - (haggled(ctx, shop)?.cut || 0))))
const people = ctx => [...new Set([...list(ctx.save.game.present), ...list(ctx.story.plan?.cast).map(c => c.name)])].filter(n => n && n !== ctx.save.game.player)

export function put(ctx, item) {
  const s = ctx.save.world.shop
  s.bag = [...s.bag, { id: `b${++s.n}`, ...item, mins: ctx.save.game.mins }].slice(-BAG_MAX)
}
const plain = name => name.toLowerCase().replace(/^(a|an|the|some)\s+/, '')

export default {
  key: 'shop',
  start: () => ({ stocks: {}, bag: [], haggled: {}, open: '', n: 0 }),

  view(ctx) {
    const s = ctx.save.world.shop, shop = current(ctx), stock = shop && stockOf(ctx, shop)
    return { setting: setting(ctx.story), coin: coin(ctx.story).name, sign: coin(ctx.story).sign, money: have(ctx.save),
      shops: places(ctx.story, ctx.save), shop: shop?.name || null, asked: !!stock?.asked,
      goods: (stock?.list || []).map(g => ({ ...g, price: costs(ctx, shop, g), was: g.price })),
      haggled: shop ? haggled(ctx, shop) && { cut: haggled(ctx, shop).cut } : null,
      bag: s.bag.map(i => ({ id: i.id, name: i.name, type: i.type, from: i.from, day: Math.floor(i.mins / 1440) + 1, sells: worth(i) })),
      people: people(ctx) }
  },

  act(ctx, a) {
    const s = ctx.save.world.shop
    if (a.type === 'use' || a.type === 'give' || a.type === 'sell') {
      const item = s.bag.find(i => i.id === a.id)
      if (!item) return { error: 'That is not in your bag.' }
      if (a.type === 'use') return { turn: `I use the ${item.name}.` }
      if (a.type === 'give') return people(ctx).includes(a.to) ? { turn: `I give the ${item.name} to ${a.to}.` } : { error: 'There is nobody by that name to give it to.' }
      const shop = current(ctx)
      if (!shop) return { error: 'There is nowhere to sell it.' }
      if (!worth(item)) return { error: 'Nobody will pay for that.' }
      s.bag = s.bag.filter(i => i !== item)
      earn(ctx.save, worth(item), `sold ${item.name}`)
      return { notices: [`Sold: ${item.name}, +${worth(item)} ${coin(ctx.story).name}`], happened: `The player sold the ${item.name} at ${shop.name}.` }
    }
    if (a.type === 'visit') {
      const shop = places(ctx.story, ctx.save).find(p => p.name === a.shop)
      if (!shop) return { error: 'Nothing is sold there.' }
      s.open = shop.name
      if (stockOf(ctx, shop).asked) return {}
      const money = coin(ctx.story)
      return { ask: {
        system: 'You stock a shop in a story game. Reply with a JSON array only, 5 to 8 entries: {"name": short, "type": one of ' + TYPES.join('/') +
          ', "price": number, "note": a few words}. Everything is for adult customers.',
        prompt: `Setting: ${setting(ctx.story)}. ${clip(ctx.story.plan?.premise, 300)}\nShop: ${shop.name} (${shop.kind}). ` +
          `An ordinary day's pay is ${money.day} ${money.name}; price everything against that.`,
        max: 600
      } }
    }
    const shop = current(ctx)
    if (!shop) return { error: 'No shop here.' }
    if (a.type === 'buy') {
      const good = stockOf(ctx, shop).list.find(g => g.id === a.id)
      if (!good) return { error: 'That is not on the shelf.' }
      const cost = costs(ctx, shop, good)
      if (s.bag.length >= BAG_MAX) return { error: 'Your bag is full.' }
      if (!pay(ctx.save, cost, good.name)) return { error: `You need ${cost} ${coin(ctx.story).name}.` }
      put(ctx, { name: good.name, type: good.type, from: shop.name, value: good.price })
      return { notices: [`Bought: ${good.name}, −${cost} ${coin(ctx.story).name}`], happened: `The player bought ${good.name} at ${shop.name}.` }
    }
    if (a.type === 'haggle') {
      if (haggled(ctx, shop)) return { error: 'You already haggled here today.' }
      const won = 1 + Math.floor(ctx.rng() * 100) <= chance(ctx.save.game, 'charm', 'normal')
      s.haggled[shop.name] = { day: ctx.day, cut: won ? CUT : 0 }
      return { notices: [won ? `${shop.name} knocks ${CUT * 100}% off for today.` : `${shop.name} will not budge today.`] }
    }
    return {}
  },

  answer(ctx, a, text) {
    const s = ctx.save.world.shop, shop = places(ctx.story, ctx.save).find(p => p.name === a.shop)
    let got = []
    try { got = list(JSON.parse(String(text).match(/\[[\s\S]*\]/)?.[0] ?? '[]')) } catch {}
    got = got.map(obj).flatMap(g => {
      const name = clip(g.name, 40), price = Number(g.price)
      if (!name || !Number.isFinite(price)) return []
      return [{ id: `g${++s.n}`, name, type: TYPES.includes(g.type) ? g.type : typeOf(name), note: clip(g.note, 60), price: priced(ctx.story, price) }]
    }).slice(0, 8)
    s.stocks[shop.name] = { asked: true, list: got.length ? got : written(ctx, shop) }
    return {}
  },

  tell({ save }) {
    const here = save.game.present || []
    // What somebody here gave comes first, then the newest things.
    const bag = [...save.world.shop.bag].reverse().sort((a, b) => here.includes(b.from) - here.includes(a.from)).slice(0, 5)
    return [bag.length && `In the player's bag: ${bag.map(i => i.from ? `${i.name} (from ${i.from})` : i.name).join(', ')}.`,
      'When a thing is handed to or taken from the player, add to the game line: item: +silver ring from Mira, or item: -rope'].filter(Boolean).join('\n')
  },

  hear(ctx, entries) {
    const s = ctx.save.world.shop
    return entries.filter(e => e.key === 'item').flatMap(({ text }) => {
      const m = text.match(/^([+-])\s*(.+?)(?:\s+from\s+(.+))?$/i)
      if (!m) return []
      const name = clip(m[2], 40), from = clip(m[3], 40)
      if (m[1] === '+') {
        // Something handed over in the story has no price tag: it sells for little.
        put(ctx, { name, type: typeOf(name), from, value: priced(ctx.story, coin(ctx.story).day * 0.1) })
        return [`In your bag: ${name}${from ? ` (from ${from})` : ''}`]
      }
      const item = s.bag.find(i => plain(i.name) === plain(name)) || s.bag.find(i => plain(i.name).includes(plain(name)))
      if (!item) return []
      s.bag = s.bag.filter(i => i !== item)
      return [`Gone from your bag: ${item.name}`]
    })
  }
}

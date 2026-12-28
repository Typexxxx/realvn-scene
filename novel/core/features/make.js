// Making things out of the bag: the AI says what comes of it, the code bounds it and rolls how well it went.
import { coin } from './money.js'
import { put, typeOf, TYPES } from './shop.js'
import { chance } from '../../../extension/engine/dice.js'
import { STATS, LEVELS } from '../../../extension/engine/tag.js'
import { list, obj, clip, clamp } from '../../../extension/engine/text.js'

const KINDS = { cook: 'senses', sew: 'agility', brew: 'wits', build: 'strength' }
const WEAPON = /\b(\w*bombs?|explosives?|dynamite|grenades?|missiles?|warheads?|nukes?|nuclear|radioactive|(nerve|poison|mustard) gas|bio-?weapons?|chemical weapons?|anthrax|plague|landmines?)\b/i

const bagOf = ctx => ctx.save.world.shop?.bag || []
function chosen(ctx, a) {
  const ids = [...new Set(list(a.parts))]
  const parts = ids.map(id => bagOf(ctx).find(i => i.id === id))
  return ids.length >= 2 && ids.length <= 5 && parts.every(Boolean) ? parts : null
}

export default {
  key: 'make',
  start: () => ({ last: null }),

  view(ctx) {
    if (!ctx.has('shop')) return null
    return { setting: ['fantasy', 'scifi', 'historical'].includes(ctx.story.plan?.setting) ? ctx.story.plan.setting : 'modern',
      bag: bagOf(ctx).map(i => ({ id: i.id, name: i.name, type: i.type })), last: ctx.save.world.make.last }
  },

  act(ctx, a) {
    if (a.type !== 'make' || !ctx.has('shop')) return {}
    const parts = chosen(ctx, a), wish = clip(a.wish, 80)
    if (!parts) return { error: 'Lay out two to five things from your bag.' }
    if (!wish) return { error: 'Write down what you want to make.' }
    if (WEAPON.test(wish)) return { error: 'You will not make that.' }
    return { ask: {
      system: 'You judge what a player of a story game can make from things. Reply with one JSON object only: {"name": short, "type": one of ' + TYPES.join('/') +
        ', "note": a few words, "used": the numbers of every part that goes into it, such as [1, 2, 3]; leave out only a tool that is still there afterwards, "value": price, "stat": one of ' + STATS.join('/') +
        ', "level": one of ' + Object.keys(LEVELS).join('/') + ', "minutes": how long it takes}. One modest thing that fits this world, never a weapon that can hurt many. ' +
        'If these parts cannot make anything like it, reply {"no": one short sentence}.',
      prompt: `Setting: ${ctx.story.plan?.setting || 'modern'}. ${clip(ctx.story.plan?.premise, 300)}\nThe player wants to ${KINDS[a.kind] ? a.kind : 'make'}: ${wish}\n` +
        `Parts: ${parts.map((p, i) => `${i + 1}. ${p.name} (worth ${p.value})`).join(', ')}. An ordinary day's pay is ${coin(ctx.story).day} ${coin(ctx.story).name}.`,
      max: 250
    } }
  },

  answer(ctx, a, text) {
    const parts = chosen(ctx, a)
    let got = {}
    try { got = obj(JSON.parse(String(text).match(/\{[\s\S]*\}/)?.[0] ?? '{}')) } catch {}
    const name = clip(got.name, 40)
    if (clip(got.no, 140)) return { error: clip(got.no, 140) }
    if (!parts || !name || WEAPON.test(`${name} ${got.note}`)) return { error: 'Nothing comes of it. Your things are as they were.' }

    const picked = parts.filter((p, i) => list(got.used).includes(i + 1))
    const used = picked.length ? picked : parts
    const day = coin(ctx.story).day
    const most = Math.min(day * 20, Math.floor(1.5 * used.reduce((sum, p) => sum + p.value, 0) + day / 2))
    const value = clamp(Math.round(Number(got.value)) || 0, 0, most)
    const need = chance(ctx.save.game, STATS.includes(got.stat) ? got.stat : KINDS[a.kind] || 'wits', Object.hasOwn(LEVELS, got.level) ? got.level : 'normal')
    const roll = 1 + Math.floor(ctx.rng() * 100)
    const quality = roll > need ? 'spoiled' : roll <= need * 0.4 ? 'good' : 'plain'
    const made = quality === 'spoiled' ? `spoiled ${name}` : name

    ctx.save.world.shop.bag = bagOf(ctx).filter(i => !used.includes(i))
    put(ctx, { name: made, type: TYPES.includes(got.type) ? got.type : typeOf(name), from: '',
      value: { good: value, plain: Math.round(value * 0.7), spoiled: 0 }[quality] })
    const how = { good: 'it came out well', plain: 'it came out all right', spoiled: 'it was spoiled' }[quality]
    ctx.save.world.make.last = { name: made, quality, note: quality === 'spoiled' ? '' : clip(got.note, 60), used: used.map(p => p.name) }
    return { minutes: clamp(Math.round(Number(got.minutes)) || 60, 30, 720), notices: [`Made: ${made}`],
      happened: `The player made ${name} from ${used.map(p => p.name).join(' and ')}; ${how}.` }
  }
}

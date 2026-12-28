// The weather, made by code from the story: the same day of the same story is always the same sky. No page of its
// own: the play screen, the map and the shop read world.weather.now.
import { INDOORS } from '../../ui/play-logic.js'

const STEP = 240, SEASON_DAYS = 28
const SEASONS = ['spring', 'summer', 'autumn', 'winter']
const WEIGHTS = {
  spring: { clear: 4, cloudy: 4, rain: 3, storm: 1, fog: 1 }, summer: { clear: 5, cloudy: 2, rain: 2, storm: 1, heat: 3 },
  autumn: { clear: 3, cloudy: 4, rain: 4, storm: 1.5, fog: 2 }, winter: { clear: 3, cloudy: 4, rain: 1, storm: 1, fog: 2, snow: 4 }
}
// what may follow what, so that snow never turns into heat
const NEXT = {
  clear: ['clear', 'cloudy', 'fog', 'heat'], cloudy: ['cloudy', 'clear', 'rain', 'fog', 'snow'], rain: ['rain', 'cloudy', 'storm'],
  storm: ['storm', 'rain', 'cloudy'], fog: ['fog', 'cloudy', 'clear'], snow: ['snow', 'cloudy'], heat: ['heat', 'clear']
}
const SAID = [['storm', /storm|thunder|blizzard|gale/i], ['snow', /snow|sleet/i], ['rain', /rain|drizzl|shower|pour/i], ['fog', /fog|mist/i],
  ['heat', /heat|hot\b|swelter/i], ['cloudy', /cloud|overcast|grey|gray/i], ['clear', /clear|sun|fair|fine/i]]
const WORDS = { clear: 'clear skies', cloudy: 'clouds', rain: 'rain', storm: 'a storm', fog: 'fog', snow: 'snow', heat: 'heat' }
const OUTDOORS = /\b(?:street|road|path|square|plaza|alley|park|garden|forest|wood|field|meadow|farm|mountain|hill|river|lake|bridge|harbou?r|port|dock|pier|quay|beach|shore|coast|cliff|roof|outside|ruin|camp|yard|market|graveyard|cemetery|courtyard|shipyard|breakwater|waterfront|harbou?rside|riverside|lakeside|seaside)s?\b/i
const WARM = /coat|cloak|jacket|parka|umbrella|fur\b|sweater|jumper|hood|cape|mantle|thermal|boots|shawl/i
const OUT_FOR = 180, SICK_FOR = 2 * 1440

const hash = s => [...String(s)].reduce((h, c) => Math.imul(h ^ c.codePointAt(0), 16777619) >>> 0, 2166136261)
const fixed = (...words) => (Math.imul(hash(words.join('|')), 2654435761) >>> 0) / 4294967296

function startSeason(story) {
  const p = story.plan || {}
  const words = [p.title, story.title, p.premise, p.genre, p.opening?.time, p.opening?.situation].join(' ')
  const found = words.match(/\b(summer|autumn|winter|christmas|snow(?:ed|y)?|springtime|(?<!hot )spring)\b/i)?.[1].toLowerCase()
  if (!found) return 2
  return /christmas|snow|winter/.test(found) ? 3 : SEASONS.indexOf(found.replace('time', ''))
}
const seasonOn = (story, day) => SEASONS[(startSeason(story) + Math.floor(day / SEASON_DAYS)) % 4]

/** The kind in every four-hour step from the first day up to `last`; what the story said wins for the rest of its day. */
function chain(story, said, last) {
  const seed = `${story.id}|${story.title}`
  let kind = fixed(seed, 'first') < .5 ? 'clear' : 'cloudy'
  const out = []
  for (let i = 0; i <= last; i++) {
    const day = Math.floor(i / 6), weight = WEIGHTS[seasonOn(story, day)]
    const can = NEXT[kind].map(k => [k, (weight[k] || 0) * (k === kind ? 2 : 1)]).filter(c => c[1])
    let roll = fixed(seed, i) * can.reduce((n, c) => n + c[1], 0)
    if (i) kind = (can.find(c => (roll -= c[1]) < 0) || can[0] || ['cloudy'])[0]
    if (said[day] && i % 6 >= said[day].step) kind = said[day].kind
    out.push(kind)
  }
  return out
}

export const harshOf = (story, state) => ({ roads: true, prices: true, health: true, ...story.settings?.harsh, ...state?.harsh })

function sky(story, state, mins) {
  const step = Math.floor(mins / STEP), day = Math.floor(mins / 1440), all = chain(story, state.said, step)
  const kind = all[step], season = seasonOn(story, day), hour = Math.floor(mins / 60) % 24, harsh = harshOf(story, state)
  const cold = kind === 'snow' || kind !== 'heat' && (season === 'winter' || season === 'autumn' && (hour < 6 || hour >= 20))
  const wind = kind === 'storm' || !['fog', 'heat'].includes(kind) && fixed(story.id, 'wind', step) < .25
  const deep = kind === 'snow' && all[step - 1] === 'snow'
  return {
    kind, words: WORDS[kind] + (cold && kind !== 'snow' ? ', cold' : '') + (wind && kind !== 'storm' ? ', windy' : ''), wind, cold, season,
    closed: harsh.roads && (kind === 'storm' || deep), price: harsh.prices && season === 'winter' ? 1.25 : 1
  }
}

function refresh(ctx) {
  const state = ctx.save.world.weather, now = sky(ctx.story, state, ctx.mins)
  if (now.kind !== state.now?.kind) state.changed = true
  state.now = now
}

/** Is the player under the sky? A known kind of room decides; the name only counts where the kind says nothing. */
function outdoors(ctx) {
  const name = String(ctx.save.place || '').toLowerCase(), same = p => String(p?.name || p?.place || '').toLowerCase() === name
  const scene = (ctx.save.turns || []).flatMap(t => t.beats).findLast(b => b.scene && same(b.scene))?.scene
  const kind = String(scene?.kind || ctx.story.plan?.places?.find(same)?.kind || '').toLowerCase()
  return INDOORS.has(kind) ? false : OUTDOORS.test(kind) || OUTDOORS.test(name)
}

export default {
  key: 'weather',
  start({ story, mins }) {
    const state = { said: {}, harsh: {}, changed: true, out: 0, sickUntil: 0 }
    state.now = sky(story, state, mins)
    return state
  },
  view(ctx) {
    const state = ctx.save.world.weather
    const forecast = [1, 2].map(n => {
      const { kind, words } = sky(ctx.story, state, (ctx.day + n) * 1440 + 720)
      return { day: ctx.day + n + 1, kind, words }   // days counted from 1, like the engine's
    })
    return { now: state.now, forecast }
  },
  // the switches sit on the map's side sheet, which hands them on to here
  act(ctx, action) {
    const state = ctx.save.world.weather
    for (const key of ['roads', 'prices', 'health']) if (typeof action?.harsh?.[key] === 'boolean') state.harsh[key] = action.harsh[key]
    refresh(ctx)
    return {}
  },
  tell(ctx) {
    const state = ctx.save.world.weather, now = state.now, sick = state.sickUntil > ctx.mins
    const matters = state.changed || now.closed || ['storm', 'snow', 'heat', 'fog'].includes(now.kind)
    return [
      matters && `Weather: ${now.words} (${now.season})${now.closed ? ', the far ways are closed' : ''}. If the story changes it, add to the game line: weather: rain`,
      sick && harshOf(ctx.story, state).health && 'The player has a cold from being out in bad weather; let it show.'
    ].filter(Boolean).join('\n')
  },
  hear(ctx, entries) {
    const state = ctx.save.world.weather
    state.changed = false
    const word = entries.findLast(e => e.key === 'weather')?.text
    const kind = word && SAID.find(([, re]) => re.test(word))?.[0]
    if (kind) state.said = Object.fromEntries([...Object.entries(state.said), [ctx.day, { kind, step: Math.floor(ctx.mins % 1440 / STEP) }]].slice(-30))
    refresh(ctx)
    return []
  },
  tick(ctx, minutes) {
    const state = ctx.save.world.weather
    refresh(ctx)
    const bag = ctx.has('shop') ? ctx.save.world.shop?.bag || [] : []
    const bad = (state.now.kind === 'storm' || state.now.cold) && outdoors(ctx) && !bag.some(i => WARM.test(i.name))
    // a night's jump is not a night spent outside
    state.out = bad ? state.out + Math.min(minutes, 240) : 0
    if (!harshOf(ctx.story, state).health || state.out < OUT_FOR || state.sickUntil > ctx.mins || ctx.rng() >= .5) return []
    state.sickUntil = ctx.mins + SICK_FOR
    state.out = 0
    return ['You have caught a cold.']
  }
}

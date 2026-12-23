import { defaults } from './settings.js'
import { STATS } from './tag.js'
import { obj, list, str, clip, bare, keyOf, soundsUnderage } from './text.js'

export const DAY = 1440
export const RUNGS = ['stranger', 'acquaintance', 'friend', 'close friend', 'dating', 'partner']

export const person = (name, main = false) => ({
  name, main, child: false,
  axes: { warmth: 20, trust: 20, desire: 0, respect: 20, hurt: 0 }, gained: {},
  bond: 'stranger', track: '', exBond: '',
  nature: '', jealousy: 'quiet', likes: '', secret: '', revealed: false, hides: [],
  why: '', warnedAt: null, sorryUntil: 0, jealous: null, held: false
})

export function newGame(opts) {
  const { seed, main, player, card, persona } = obj(opts)
  const name = bare(main) || 'Them'
  const s = {
    v: 1, seed: Number(seed) >>> 0 || 1, main: name, player: bare(player),
    card: clip(card, 3000), persona: clip(persona, 800), playerChild: soundsUnderage(persona),
    settings: defaults(), mins: 9 * 60, place: '', present: [], turn: 0, scene: 1, scenes: [],
    timeWord: '', people: {}, seen: {}, statuses: [], stats: Object.fromEntries(STATS.map(k => [k, 3])), statSet: [],
    goals: [], facts: [], places: [], gossip: [], odds: {}, roll: null, recap: '', pending: {}, started: false, nid: 0
  }
  const p = s.people[keyOf(name) || 'them'] = person(name, true)
  p.child = soundsUnderage(card)
  return s
}

/** A private copy with every field there, whatever came in. */
export function copy(state) {
  const got = obj(state)
  const base = newGame({ seed: got.seed, main: got.main, player: got.player })
  const s = { ...base, ...structuredClone(got) }
  for (const k of Object.keys(base))
    if (base[k] !== null && (typeof s[k] !== typeof base[k] || Array.isArray(s[k]) !== Array.isArray(base[k]) || s[k] === null)) s[k] = base[k]
  s.settings = { ...base.settings, ...obj(s.settings) }
  return s
}

export const nextId = (s, prefix) => `${prefix}${++s.nid}`
export const notice = (s, out, kind, text) => out.notices.push({ id: nextId(s, 'n'), kind, text })
export const presentNames = v => list(v).map(n => clip(str(n), 60)).filter(Boolean).slice(0, 12)

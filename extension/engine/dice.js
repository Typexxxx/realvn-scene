import { LEVELS, STATS } from './tag.js'
import { findKey, clamp, clip } from './text.js'

/** The next number 0..1 from state.seed (mulberry32). */
export function random(s) {
  s.seed = (s.seed + 0x6D2B79F5) >>> 0
  let t = s.seed
  t = Math.imul(t ^ (t >>> 15), t | 1)
  t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
  return ((t ^ (t >>> 14)) >>> 0) / 4294967296
}

const HURTS = {
  tired: ['strength', 'agility', 'wits', 'senses'],
  drunk: ['agility', 'wits', 'senses'],
  hurt: ['strength', 'agility'],
  ill: ['strength', 'agility', 'wits', 'nerve']
}

export function chance(s, stat, level) {
  let c = 50 + 10 * ((s.settings.stats ? s.stats[stat] : 3) - 3) + LEVELS[level]
  if (s.settings.statuses && s.statuses.some(x => x.who === 'You' && x.until > s.mins && HURTS[x.text]?.includes(stat))) c -= 10
  if (stat === 'charm' && s.settings.people) {
    const key = findKey(s.people, s.present[0] || s.main)
    if (key && s.people[key].axes.warmth > 60) c += 5
  }
  if (s.settings.hard) c -= 10
  return clamp(c, 5, 95)
}

export function roll(s, stat, level, text) {
  if (s.roll) return s.roll
  const k = String(stat).toLowerCase()
  if (!STATS.includes(k)) return null
  const l = Object.hasOwn(LEVELS, String(level).toLowerCase()) ? String(level).toLowerCase() : 'normal'
  const need = chance(s, k, l)
  const rolled = 1 + Math.floor(random(s) * 100)
  const said = clip(text, 200).replace(/[.!?]+$/, '') || `something that takes ${k}`
  return s.roll = { stat: k, chance: need, rolled, ok: rolled <= need, text: said }
}

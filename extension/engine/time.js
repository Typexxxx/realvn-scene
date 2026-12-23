import { DAY } from './state.js'
import { duration } from './tag.js'
import { str } from './text.js'

const WEEK = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
export const dayOf = m => Math.floor(m / DAY) + 1
export const clock = m => [Math.floor(m % DAY / 60), Math.floor(m % 60)].map(n => String(n).padStart(2, '0')).join(':')
export const weekday = m => WEEK[(dayOf(m) - 1) % 7]
export const part = m => {
  const h = Math.floor(m % DAY / 60)
  return h >= 5 && h < 12 ? 'morning' : h >= 12 && h < 17 ? 'afternoon' : h >= 17 && h < 21 ? 'evening' : 'night'
}
/** 08:00 of the coming morning. */
export const nextMorning = m => (Math.floor(m / DAY) + (m % DAY < 5 * 60 ? 0 : 1)) * DAY + 8 * 60

// Words for a time of day; the first that matches counts.
const WORDS = [['midnight', 0], ['dawn|sunrise', 6], ['noon|midday', 12], ['afternoon', 14], ['dusk|sunset|evening', 18],
  ['morning', 9], ['night', 22]].map(([w, hour]) => [new RegExp(`\\b(?:${w})\\b`, 'i'), hour])

/** The time the story names: {word, hour} (hour may have a fraction), exact when it gives a clock time. */
export function timeWord(text) {
  const c = str(text).match(/\b(\d{1,2})(?:[:.](\d{2}))?\s*([ap])\.?m\b|\b(\d{1,2}):(\d{2})\b/i)
  if (c) {
    const h = c[3] ? Number(c[1]) % 12 + (c[3].toLowerCase() === 'p' ? 12 : 0) : Number(c[4]), m = Number(c[2] || c[5] || 0)
    if (h < 24 && m < 60 && (!c[3] || Number(c[1]) <= 12)) return { word: c[0].toLowerCase(), hour: h + m / 60, exact: true }
  }
  for (const [re, hour] of WORDS) {
    const m = str(text).match(re)
    if (m) return { word: m[0].toLowerCase(), hour }
  }
  return null
}

const RANK = ['morning', 'afternoon', 'evening', 'night']
/** The clock after the story named this time of day: later today, or the next morning; else unchanged. */
export function follow(mins, { hour, exact }) {
  const today = Math.floor(mins / DAY) * DAY, now = mins % DAY
  const small = now < 5 * 60 // after midnight: the day's morning is still ahead
  const then = part(hour * 60), is = part(now)
  const at = today + Math.round(hour * 60)
  if (hour < 5) return small ? Math.max(mins, exact ? at : mins) : exact && (is === 'morning' || is === 'afternoon') ? mins : at + DAY
  if (then === 'morning') {
    if (small) return Math.max(mins, at)
    if (is === 'evening' || is === 'night') return at + DAY
    return exact ? Math.max(mins, at) : mins
  }
  const later = small || exact || RANK.indexOf(then) > RANK.indexOf(is)
  return later ? Math.max(mins, at) : mins
}

export function skipped(mins, skip) {
  if (/next/i.test(str(skip))) return nextMorning(mins)
  return mins + Math.min(30 * DAY, duration(skip))
}
export function corrected(mins, day, at) {
  const d = Number.isFinite(Number(day)) && Number(day) >= 1 ? Math.min(100000, Math.floor(Number(day))) : dayOf(mins)
  const m = str(at).match(/^(\d{1,2}):(\d{2})$/)
  const t = m && m[1] < 24 && m[2] < 60 ? m[1] * 60 + Number(m[2]) : mins % DAY
  return (d - 1) * DAY + t
}
export function leftText(mins) {
  return mins >= 2 * DAY ? `about ${Math.round(mins / DAY)} days` : mins >= 60 ? `about ${Math.round(mins / 60)} h` : 'under an hour'
}

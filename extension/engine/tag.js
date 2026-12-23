// Reads the inside of [[game: ... ]]. The writer is sloppy: take what can be read, skip the rest.
import { str, clip } from './text.js'

export const AXES = ['warmth', 'trust', 'desire', 'respect', 'hurt']
export const STATS = ['strength', 'agility', 'wits', 'charm', 'nerve', 'senses']
export const LEVELS = { easy: 25, normal: 0, hard: -20, extreme: -35 }
const KEY = 'time|feel|bond|status|goals?|fact|place|saw|risk|promise'

export function duration(text) {
  let mins = 0
  for (const m of str(text).matchAll(/(\d+(?:\.\d+)?)\s*(minutes?|mins?|m|hours?|hrs?|h|days?|d)(?![a-z])/gi))
    mins += Number(m[1]) * ({ m: 1, h: 60, d: 1440 })[m[2][0].toLowerCase()]
  return Math.round(mins)
}

/** "Name: rest". Without a colon the leading capitalised words are the name. */
function pair(t) {
  const m = t.match(/^([^:]{1,60}?)\s*(?::| - )\s*(.+)$/) || t.match(/^(\p{Lu}[\p{L}'.]*(?:\s+\p{Lu}[\p{L}'.]*){0,2})\s+(.+)$/u)
  return m ? [clip(m[1], 60), clip(m[2], 300)] : null
}

function feel(t) {
  const [head, ...why] = t.split(/\bbecause\b/i)
  const at = head.search(new RegExp(`[+-]?\\s*\\b(${AXES.join('|')})\\b`, 'i'))
  if (at < 0) return null
  const changes = []
  for (const part of head.slice(at).split(/[,;&]|\band\b/i)) {
    const axis = AXES.find(a => new RegExp(`\\b${a}\\b`, 'i').test(part))
    const down = /(^|[^a-z])(down|decreas\w*|drop\w*|fall\w*|lower\w*|less)\b|-/i.test(part)
    const up = /(^|[^a-z])(up|increas\w*|rise\w*|rose|raise\w*|more)\b|\+/i.test(part)
    if (!axis || down === up) continue
    const size = /\b(a lot|lots|much|greatly|strongly)\b/i.test(part) ? 8 : /\b(a little|a bit|slightly)\b/i.test(part) ? 2 : 4
    changes.push({ axis, delta: down ? -size : size })
  }
  const name = clip(head.slice(0, at).replace(/[:\s-]+$/, ''), 60)
  return name && changes.length ? { name, changes, why: clip(why.join('because').replace(/^[\s:,]+|[\s.,]+$/g, ''), 120) } : null
}

const READERS = {
  time(t, f) {
    if (/next\s+(morning|day)/i.test(t)) f.time = 'next morning'
    else if (duration(t)) f.time = Math.min(1440, duration(t))
  },
  feel(t, f) { const x = feel(t); if (x) f.feel.push(x) },
  bond(t, f) {
    const m = t.match(/^(.*?)[\s:,-]+(close(?:\s+friends?)?|friends?|dating|partners?|rivals?|enem(?:y|ies)|broke[ -]?up|made[ -]?up)\W*$/i)
    if (!m) return
    const w = m[2].toLowerCase()
    const to = w.startsWith('close') ? 'close' : w.startsWith('fr') ? 'friends' : w.startsWith('partner') ? 'partner' : w.startsWith('rival') ? 'rivals'
      : w.startsWith('enem') ? 'enemies' : w.startsWith('broke') ? 'broke up' : w.startsWith('made') ? 'made up' : w
    f.bond.push({ name: clip(m[1], 60), to })
  },
  status(t, f) {
    const m = t.match(/^(.*?)\s*(?::\s*([+-])?|\s([+-]))\s*(.+)$/)
    if (!m) return
    const word = clip(m[4].replace(/(\bfor\s+)?\d+(\.\d+)?\s*[a-z]+\b/gi, '').replace(/[.,]+$/, ''), 30).toLowerCase()
    if (m[1] && word) f.status.push({ name: clip(m[1], 60), add: (m[2] || m[3]) !== '-', word, mins: duration(m[4]) || 360 })
  },
  goal(t, f) {
    const m = t.match(/^(new|done|failed)?\b\s*:?\s*(.+)$/i)
    if (m) f.goals.push({ op: (m[1] || 'new').toLowerCase(), text: clip(m[2], 160) })
  },
  fact(t, f) { const p = pair(t); if (p) f.facts.push({ subject: p[0], text: clip(p[1], 200) }) },
  place(t, f) { const p = pair(t); f.places.push({ name: p ? p[0] : clip(t, 60), text: p ? clip(p[1], 200) : '' }) },
  saw(t, f) { const p = pair(t); if (p) f.saw.push({ name: p[0], what: clip(p[1], 160) }) },
  risk(t, f) {
    const m = t.match(new RegExp(`^#?\\s*([1-9])\\b.*?\\b(${STATS.join('|')})\\b\\W*(easy|normal|hard|extreme)?`, 'i'))
    if (m) f.risks.push({ n: Number(m[1]), stat: m[2].toLowerCase(), level: (m[3] || 'normal').toLowerCase() })
  },
  promise(t, f) { const p = pair(t); if (p) f.promises.push({ who: p[0], text: clip(p[1], 160) }) }
}

export function readTag(body) {
  const f = { time: null, feel: [], bond: [], status: [], goals: [], facts: [], places: [], saw: [], risks: [], promises: [] }
  const text = str(body).slice(0, 4000)
    .replace(/[\u2010-\u2015\u2212]/g, '-').replace(/[\u2018\u2019]/g, "'").replace(/[\u201c\u201d]/g, '"')
    .replace(/^\s*\[*\s*game\s*:/i, '').replace(/\]+\s*$/, '')
  // A new line or a semicolon starts a new entry only when a known word follows.
  const entries = text.split(new RegExp(`\\||[;\\n](?=[\\s"'*-]*(?:${KEY})\\b)`, 'i'))
    .map(e => e.replace(/\s+/g, ' ').replace(/^[\s"'*`•-]+|[\s"'`*]+$/g, '')).filter(Boolean).slice(0, 12)
  for (const entry of entries) {
    const m = entry.match(new RegExp(`^(${KEY})\\b\\s*:?\\s*(.*)$`, 'i'))
    if (!m || !m[2]) continue
    // A risk is often copied with the placeholder words left in: "1: STAT wits LEVEL hard".
    if (m[1].toLowerCase() === 'risk') m[2] = m[2].replace(/\b(STAT|LEVEL)\b:?\s*/g, '')
    if (/\b(NAME|NUMBER|SUBJECT|TEXT|REASON|LOOK|WHAT)\b/.test(m[2])) continue
    const k = m[1].toLowerCase()
    READERS[k === 'goals' ? 'goal' : k](m[2], f)
  }
  return f
}

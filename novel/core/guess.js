// Which places a story is likely to need next, and what past stories of a genre taught about it.
import { readFileSync, writeFileSync, renameSync, mkdirSync } from 'node:fs'
import { dirname } from 'node:path'

const USUAL = {
  modern: ['cafe', 'university', 'office', 'apartment', 'bar', 'park'],
  fantasy: ['castle', 'tavern', 'forest', 'market', 'inn'],
}
// Safeguard (user rule): the app may predict a university, never a school.
const SCHOOL = /school|kindergarten|academy|gakuen|nursery|day[\s-]?care|home[\s-]?room|student council/i
export const isSchool = text => SCHOOL.test(text) || (/class[\s-]?room/i.test(text) && !/universit|college/i.test(text))
const word = v => String(v ?? '').trim().toLowerCase()

export function openGuesser(file) {
  let data = {}  // { genre: { kind: { used, guessed } } }
  try { data = JSON.parse(readFileSync(file, 'utf8')) || {} } catch {}

  const entry = (genre, kind) => {
    const g = data[word(genre)] ??= Object.create(null)
    return g[word(kind)] ??= { used: 0, guessed: 0 }
  }
  const save = () => {
    mkdirSync(dirname(file), { recursive: true })
    writeFileSync(file + '.tmp', JSON.stringify(data))
    renameSync(file + '.tmp', file)
  }

  return {
    likely({ genre, plan, next = [], seen = [] } = {}) {
      const stats = data[word(genre)] || {}
      const found = new Map()
      const add = (kind, start, look = '', name = '') => {
        const k = word(kind)
        if (!k || isSchool(`${k} ${look} ${name}`)) return
        const at = found.get(k) || { kind: k, look: '', place: '', start: 0 }
        at.start = Math.max(at.start, start)
        if (!at.look) Object.assign(at, { look, place: name })
        found.set(k, at)
      }
      for (const k of next) add(k, 0.9)
      for (const p of plan?.places || []) add(p.kind, 0.7, p.look, p.name)
      for (const k of USUAL[word(genre)] || []) add(k, 0.4)
      for (const [k, s] of Object.entries(stats)) if (s.used) add(k, 0.4)  // learnt
      const skip = new Set(seen.map(word))
      return [...found.values()]
        .filter(x => !skip.has(x.kind))
        .map(x => {
          const s = stats[x.kind] || { used: 0, guessed: 0 }
          return { kind: x.kind, look: x.look, place: x.place, chance: (s.used + 2 * x.start) / (s.guessed + 2) }
        })
        .filter(x => x.chance >= 0.35)
        .sort((a, b) => b.chance - a.chance)
        .slice(0, 3)
    },
    used({ genre, kind }) {
      entry(genre, kind).used++
      save()
    },
    // used() already counted what came up; here `used` only makes sure an unguessed kind is learnt.
    closeStory({ genre, guessed = [], used = [] }) {
      for (const k of new Set(guessed.map(word))) entry(genre, k).guessed++
      for (const k of used) entry(genre, k).used ||= 1
      save()
    },
  }
}

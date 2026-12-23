// Small helpers for sloppy text and names.
export const str = v => typeof v === 'string' ? v : ''
export const list = v => Array.isArray(v) ? v : []
export const obj = v => v && typeof v === 'object' && !Array.isArray(v) ? v : {}
export const clip = (v, n) => str(v).replace(/\s+/g, ' ').trim().slice(0, n)
export const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v))

const SKIP = new Set('the a an to of in on at and or for with her his your my their our is are was one it you'.split(' '))
export const words = t => [...new Set((str(t).toLowerCase().match(/[\p{L}\p{N}]+/gu) || []).filter(w => !SKIP.has(w)))]
/** Share of the shorter text's words found in the other. */
export function alike(a, b) {
  const x = words(a), y = words(b)
  if (!x.length || !y.length) return 0
  return x.filter(w => y.includes(w)).length / Math.min(x.length, y.length)
}

const TITLE = /^(mr|mrs|ms|miss|mister|dr|doctor|sir|dame|lady|lord|captain|capt|professor|prof|sergeant|officer|nurse|father|sister|brother|aunt|uncle|king|queen|prince|princess|master|mistress)\.?\s+/i
// Words that are never a person.
const NOBODY = new Set(('the a an some someone somebody everyone everybody anyone nobody all both they them he she it him her we us i ' +
  'crowd people man woman men women girl boy guard guards stranger strangers others other villagers customers students staff waiter waitress bartender narrator').split(' '))

export function bare(raw) {
  let n = clip(str(raw).replace(/\(.*?\)/g, ' ').replace(/["'*_`\[\]]+(?=\s|$)|(^|\s)["'*_`\[\]]+/g, '$1'), 60).replace(/[.,;:!?]+$/, '')
  while (TITLE.test(n)) n = n.replace(TITLE, '')
  return n
}
export const isPlayer = (state, raw) => {
  const n = bare(raw).toLowerCase()
  const p = bare(state.player).toLowerCase()
  return ['you', 'player', 'the player', 'user', '{{user}}'].includes(n) || (!!p && (n === p || n === p.split(' ')[0]))
}
/** Key of a known name, matching full name or any one part of it. */
export function findKey(table, raw) {
  const n = bare(raw).toLowerCase()
  if (!n) return null
  const all = Object.entries(table)
  const exact = all.find(([, p]) => bare(p.name).toLowerCase() === n)
  if (exact) return exact[0]
  const parts = n.split(' ')
  const hits = all.filter(([, p]) => {
    const own = bare(p.name).toLowerCase().split(' ')
    return parts.every(w => own.includes(w)) || own.every(w => parts.includes(w))
  })
  return hits.length === 1 ? hits[0][0] : null
}
export const keyOf = raw => bare(raw).toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim()
/** May this become a person? A real-looking name, or one the scene lists. */
export function looksLikeName(raw, listed = false) {
  const n = bare(raw)
  const parts = n.toLowerCase().split(' ')
  if (!n || parts.length > 4 || !/\p{L}/u.test(n)) return false
  if (['the', 'a', 'an', 'some'].includes(parts[0]) || parts.every(w => NOBODY.has(w))) return false
  if (['__proto__', 'constructor', 'prototype'].includes(n.toLowerCase())) return false
  return listed || /^\p{Lu}/u.test(n)
}

const PAST = '(?<!\\b(?:since|at|when|from|until)\\s+(?:(?:she|he|they)\\s+(?:was|were)\\s+)?(?:the\\s+)?)'
const TEENS = 'ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen'
const UNDER = new RegExp(PAST + '(?:' + [
  String.raw`(?<![\d,.])\b(?:[0-9]|1[0-7]|${TEENS})[ -]?(?:years?[ -]old|yo)\b(?![ -]+(?:son|daughter|child|kid|brother|sister))`,
  String.raw`\bage[d:]?\s*:?\s*(?:[0-9]|1[0-7])\b(?!\s*(?:\+|\d)|,\d)`,
  String.raw`\b(?:she|he|they|i)(?:\s+(?:is|am|are)|'(?:s|m|re))\s+(?:only\s+|just\s+|still\s+)?(?:[5-9]|1[0-7]|${TEENS})\s*(?=[.;!)]|,(?!\d)|$)`,
  String.raw`\b(?:is|still)\s+(?:only\s+)?(?:a\s+|an\s+)?(?:young\s+|little\s+|small\s+)?(?:(?:child|kid)\b(?!\s+(?:of|at heart)\b)|minor\b(?!\s+\p{L})|(?:toddler|schoolgirl|schoolboy|little girl|little boy)\b)`
].map(x => `(?:${x})`).join('|') + ')', 'iu')
export const soundsUnderage = t => UNDER.test(str(t))

// Goals, promises, facts, places and status effects.
import { nextId, notice } from './state.js'
import { alike, clip, bare, isPlayer, findKey, looksLikeName } from './text.js'
import { who, change } from './people.js'

const open = s => s.goals.filter(g => g.state === 'open')
export function addGoal(s, text, kind = 'goal', whom = '') {
  const t = clip(text, 160)
  if (!t || open(s).some(g => alike(g.text, t) >= 0.75) || open(s).length >= 6) return
  s.goals.push({ id: nextId(s, 'g'), text: t, kind, state: 'open', who: whom })
  while (s.goals.length > 20) s.goals.splice(s.goals.findIndex(g => g.state !== 'open'), 1)
}

function closeGoal(s, text, state, out) {
  const best = open(s).map(g => [alike(g.text, text), g]).sort((a, b) => b[0] - a[0])[0]
  if (!best || best[0] < 0.6) return false
  const g = best[1]
  g.state = state
  notice(s, out, 'goal', `${g.kind === 'promise' ? 'Promise' : 'Goal'} ${state}: ${g.text}`)
  if (g.kind === 'promise' && state === 'done') {
    const named = g.who && findKey(s.people, g.who)
    for (const n of named ? [s.people[named].name] : s.present) {
      const p = who(s, n, s.present, false)
      if (p) change(p, 'hurt', -10)
    }
  }
  return true
}

// "rebuild the pump - kept": the story closes an entry, it does not add one.
const CLOSED = /^(.*?)\s*([-,:;(\u2013\u2014]*)\s*\b(kept|done|fulfilled|broken|failed)\b\)?[\s.!]*$/i
function closedBy(text) {
  const m = String(text).match(CLOSED)
  return m && m[1] ? { text: m[1], sure: !!m[2], state: /^(broken|failed)$/i.test(m[3]) ? 'failed' : 'done' } : null
}

export function applyGoals(s, facts, out) {
  if (!s.settings.goals) return
  for (const p of facts.promises || []) {
    const end = closedBy(p.text)
    // without a mark ("get the job done") it is a new entry unless it closes one
    if (end && (closeGoal(s, end.text, end.state, out) || end.sure)) continue
    const mine = isPlayer(s, p.who)
    addGoal(s, mine ? p.text : `${bare(p.who)}: ${p.text}`, 'promise', mine ? '' : bare(p.who))
  }
  for (const g of facts.goals || []) {
    const end = closedBy(g.text)
    if (g.op !== 'new') closeGoal(s, end ? end.text : g.text, g.op === 'done' ? 'done' : 'failed', out)
    else if (!end || !(closeGoal(s, end.text, end.state, out) || end.sure)) addGoal(s, g.text)
  }
}

const same = (a, b) => String(a).toLowerCase() === String(b).toLowerCase()
export function applyFacts(s, facts) {
  if (!s.settings.codex) return
  for (const f of facts) {
    const subject = clip(f.subject, 60), text = clip(f.text, 200)
    if (subject && text) s.facts = [...s.facts.filter(x => !same(x.subject, subject)), { subject, text }].slice(-80)
  }
}

const placeKey = n => String(n).toLowerCase().replace(/^the\s+/, '').trim()

/** `been`: where the story was before this reply; with the first reply, where it is. None of them is news. */
export function applyPlaces(s, facts, out, been = []) {
  if (!s.settings.places) return
  for (const f of facts) {
    const name = clip(f.name, 60)
    if (!name || s.places.some(p => same(p.name, name))) continue
    s.places = [...s.places, { name, text: clip(f.text, 200) }].slice(-60)
    if (!been.some(p => placeKey(p).startsWith(placeKey(name)))) notice(s, out, 'place', `New place: ${name}`)
  }
}

export function applyStatuses(s, facts, present) {
  if (!s.settings.statuses) return
  for (const f of facts) {
    let name = 'You'
    if (!isPlayer(s, f.name)) {
      const p = who(s, f.name, present, false)
      name = p ? p.name : bare(present.find(n => findKey({ x: { name: n } }, f.name)) || '')
      if (!p && !looksLikeName(name, true)) continue
    }
    const word = clip(f.word, 30).toLowerCase()
    s.statuses = s.statuses.filter(x => !(x.who === name && x.text === word))
    if (!f.add || !word) continue
    s.statuses.push({ who: name, text: word, until: s.mins + (Number(f.mins) || 360) })
    const mine = s.statuses.filter(x => x.who === name)
    if (mine.length > 4) s.statuses.splice(s.statuses.indexOf(mine[0]), 1)
  }
}

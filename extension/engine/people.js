// Feelings, where you stand, breakups, jealousy and the small gossip.
import { DAY, RUNGS, person, notice } from './state.js'
import { AXES } from './tag.js'
import { findKey, keyOf, bare, looksLikeName, isPlayer, alike, clamp, clip, soundsUnderage } from './text.js'
import { random } from './dice.js'

const MAX_PEOPLE = 40
export const together = p => p.bond === 'dating' || p.bond === 'partner'
export const stands = p => p.track === 'broken' ? 'broken up' : p.track || p.bond

export function markChild(p) {
  p.child = true
  p.axes.desire = 0
  p.jealous = null
  if (together(p)) p.bond = 'friend'
}
/** After any change: a child, or a child player, never has desire or dating. */
export function keepSafe(s) {
  for (const p of Object.values(s.people)) if (p.child || s.playerChild) {
    const child = p.child
    markChild(p)
    p.child = child
  }
}

/** The known person for a written name, made new only if `make` and it is a real name. */
export function who(s, raw, present, make) {
  if (isPlayer(s, raw)) return null
  const key = findKey(s.people, raw)
  if (key) return s.people[key]
  if (!make) return null
  const here = present.find(n => findKey({ x: { name: n } }, raw))
  const name = bare(here || raw)
  if (!looksLikeName(here ? name : raw, !!here) || isPlayer(s, name) || Object.keys(s.people).length >= MAX_PEOPLE) return null
  return s.people[keyOf(name)] = person(name)
}

export function applyFeel(s, facts, present) {
  const sums = new Map()
  for (const f of facts) {
    const p = who(s, f.name, present, true)
    if (!p) continue
    const sum = sums.get(p) || {}
    sums.set(p, sum)
    for (const c of f.changes || []) if (AXES.includes(c.axis)) sum[c.axis] = (sum[c.axis] || 0) + (Number(c.delta) || 0)
    if (f.why) p.why = clip(f.why, 120)
    if (/\b(sorry|apologi[sz]\w*)\b/i.test(f.why || '')) p.sorryUntil = s.mins + 3 * DAY
  }
  for (const [p, sum] of sums) {
    for (const [axis, d] of Object.entries(sum)) change(p, axis, clamp(d, -10, 10))
    if (p.bond === 'stranger') p.bond = 'acquaintance'
  }
}
export function change(p, axis, d) {
  if (axis === 'desire' && p.child) return
  const before = p.axes[axis]
  p.axes[axis] = clamp(before + d, 0, 100)
  p.gained[axis] = (p.gained[axis] || 0) + p.axes[axis] - before
}

export function heal(s, mins) {
  for (const p of Object.values(s.people)) {
    const rate = (s.mins < p.sorryUntil ? 9 : 3) / (s.settings.hard ? 2 : 1)
    p.axes.hurt = clamp(p.axes.hurt - rate * mins / DAY, 0, 100)
  }
}

// [warmth, trust, desire] needed; 5 points short still counts.
const NEEDS = { friend: [35, 35, 0], 'close friend': [55, 55, 0], dating: [55, 45, 40], partner: [70, 70, 50] }
const meets = (p, rung) => {
  const [w, t, d] = NEEDS[rung]
  return p.axes.warmth >= w - 5 && p.axes.trust >= t - 5 && p.axes.desire >= (d ? d - 5 : 0)
}

function moveBond(s, p, to) {
  const a = p.axes
  const up = { friends: 'friend', close: 'close friend', dating: 'dating', partner: 'partner' }[to]
  if (up) {
    if ((p.child || s.playerChild) && (up === 'dating' || up === 'partner')) return false
    if (p.track === 'broken' || p.track === 'enemy') return RUNGS.indexOf(p.bond) >= RUNGS.indexOf(up)
    const step = RUNGS.indexOf(up) - RUNGS.indexOf(p.bond)
    if (step > 1 || !meets(p, up)) return step <= 0 && !p.track
    p.track = ''
    if (step === 1) p.bond = up
    return true
  }
  if (to === 'rivals' || to === 'enemies') {
    const enemy = to === 'enemies'
    if (together(p) || (enemy && p.track !== 'rival' && p.track !== 'enemy')) return false
    if (!(a.warmth <= (enemy ? 25 : 40) || a.hurt >= (enemy ? 45 : 25))) return false
    p.track = enemy ? 'enemy' : 'rival'
    return true
  }
  if (to === 'made up') {
    if (!p.track) return true
    if (a.hurt >= 30) return false
    if (p.track === 'broken') p.bond = RUNGS[Math.max(1, RUNGS.indexOf(p.exBond) - 1)]
    p.track = p.track === 'enemy' ? 'rival' : ''
    return true
  }
  // broke up: only after a warning, one story day later
  if (!s.settings.breakup || !together(p)) return true
  if (p.warnedAt === null || s.mins < p.warnedAt + DAY) return false
  p.exBond = p.bond
  p.bond = 'close friend'
  p.track = 'broken'
  p.warnedAt = null
  return true
}

export function applyBonds(s, facts, present, out) {
  for (const p of Object.values(s.people)) p.held = false
  for (const b of facts) {
    const p = who(s, b.name, present, false)
    if (!p) continue
    const before = stands(p)
    // A breakup with no warning yet waits; the warning is given below.
    if (!moveBond(s, p, b.to)) p.held = b.to !== 'broke up'
    if (stands(p) !== before) notice(s, out, 'bond', `${p.name}: ${stands(p)}.`)
  }
}

export function warnings(s, out) {
  for (const p of Object.values(s.people)) {
    const bad = s.settings.breakup && together(p) && (p.axes.hurt >= 70 || p.axes.trust < 15)
    if (!bad) p.warnedAt = null
    else if (p.warnedAt === null) {
      p.warnedAt = s.mins
      notice(s, out, 'warning', `${p.name} has been distant.`)
    }
  }
}

const ROMANCE = /\b(kiss\w*|flirt\w*|hold\w* hands|held hands|date|dating|slept|sleep\w* with|in bed|embrac\w*|hugg\w*|cuddl\w*|romantic|making out|confess\w*)\b/i
export function makeJealous(s, p, what) {
  if (!s.settings.jealousy || p.child || s.playerChild || p.track === 'broken') return
  if (!ROMANCE.test(what) || alike(p.name.split(' ')[0], what)) return
  if (RUNGS.indexOf(p.bond) < 2 || p.axes.desire < 40) return
  change(p, 'hurt', 8)
  p.jealous = { what: clip(what, 100), until: s.mins + DAY }
}

export function applySaw(s, facts, present) {
  for (const f of facts) {
    const p = who(s, f.name, present, false)
    const name = p ? p.name : bare(f.name)
    if (p) makeJealous(s, p, f.what)
    if (!s.settings.gossip || !looksLikeName(name, present.includes(name)) || isPlayer(s, name)) continue
    if (s.gossip.some(g => alike(g.what, f.what) >= 0.8)) continue
    s.gossip = [...s.gossip, { by: name, what: f.what, scene: s.scene, to: null }].slice(-3)
  }
}

/** One scene later the witness tells one other known person. */
export function spread(s) {
  if (!s.settings.gossip) return
  for (const g of s.gossip) {
    if (g.to || s.scene <= g.scene) continue
    const others = Object.keys(s.people).filter(k => k !== findKey(s.people, g.by) && !(s.people[k].child && ROMANCE.test(g.what)))
    if (!others.length) continue
    g.to = others[Math.floor(random(s) * others.length)]
    makeJealous(s, s.people[g.to], g.what)
  }
}

/** Facts from the story: a child stays a child, a told secret is out. */
export function readFacts(s, facts) {
  for (const f of facts) {
    const key = findKey(s.people, f.subject)
    const p = key && s.people[key]
    if (!p) continue
    if (soundsUnderage(`${p.name} is ${f.text}`) || soundsUnderage(f.text)) markChild(p)
    if (p.secret && alike(p.secret, f.text) >= 0.6) p.revealed = true
  }
}

// The album: only people who were met, and only what the menu may show of them.
import { view as seen } from '../../../extension/engine/view.js'
import { findKey, looksLikeName, isPlayer, bare } from '../../../extension/engine/text.js'
import { RUNGS } from '../../../extension/engine/state.js'

export const same = (a, b) => !!findKey({ x: { name: a } }, b)
export const scenes = turn => turn.beats.filter(b => b.scene).map(b => b.scene)
export const namesIn = turn => [...new Set([...scenes(turn).flatMap(s => s.present || []), ...turn.beats.filter(b => b.who).map(b => b.who)])]

function last(save, name) {
  for (let i = save.turns.length - 1; i >= 0; i--) {
    if (!namesIn(save.turns[i]).some(n => same(name, n))) continue
    const scene = scenes(save.turns[i]).at(-1) || save.turns.slice(0, i).flatMap(scenes).at(-1) || {}
    return { place: scene.place || '', time: scene.time || '', ago: save.turns.length - 1 - i }
  }
  return null
}

function note({ story, save }) {
  const turn = save.turns.at(-1)
  if (turn) for (const p of album(story, save))
    if (namesIn(turn).some(n => same(p.name, n))) save.world.people.seen[p.name] = save.game.mins
  return []
}

/** Everyone the player has met: those the game knows, then those seen in one scene only (no numbers for them). */
export function album(story, save) {
  // the card's person is in the game from the start, and is met once something has been played
  const known = (seen(save.game).people || []).filter(p => !p.main || save.turns.length)
  const once = save.turns.flatMap(namesIn).filter(n => looksLikeName(n, true) && !isPlayer(save.game, n))
  for (const name of once)
    if (![...known, ...Object.values(save.game.people)].some(p => same(p.name, name)))
      known.push({ name: bare(name), main: false, stands: null, impression: '', axes: null, likes: '', note: '' })
  return known
}

const NEXT = {
  acquaintance: 'Say something to them, and they will know you.',
  friend: 'Friends next: they have to come to like and trust you.',
  'close friend': 'Close friends next: much more warmth and trust.',
  dating: 'Dating next: warmth and trust, and they have to want you too.',
  partner: 'Partners next: all of it has to run very deep.'
}
/** Where you stand as steps. A child, or a child player, has none past close friend. */
function ladder(p, young) {
  const top = young ? RUNGS.indexOf('close friend') : RUNGS.length - 1, broken = p.track === 'broken'
  const at = Math.min(RUNGS.indexOf(p.bond), top), was = broken && !young ? RUNGS.indexOf(p.exBond) : at
  const steps = RUNGS.slice(0, top + 1).map((name, i) => ({ name, state: i === at ? 'here' : i < at ? 'reached' : i <= was ? 'lost' : 'ahead' }))
  const next = broken ? 'You have broken up. Make up, once the hurt has eased, before anything can grow again.'
    : p.track ? `You are ${p.track === 'enemy' ? 'enemies' : 'rivals'}. Make up before anything can grow again.`
      : at >= top ? 'This is as close as it goes.' : NEXT[RUNGS[at + 1]]
  return { steps, next }
}

// the story tells it and moves its own clock, so no time is counted here
const SPEND = { shift: n => `I work a shift alongside ${n}, about four hours.`, hour: n => `I spend a free hour with ${n}.` }
const known = (save, name) => save.game.people[findKey(save.game.people, name)]
/** What can be done together now. With a child: plain company, never a shift. */
function together(save, name) {
  const p = known(save, name)
  if (!p || p.bond === 'stranger' || !(save.game.present || []).some(n => same(name, n))) return []
  return p.child ? ['hour'] : ['shift', 'hour']
}

export default {
  key: 'people',
  start: () => ({ seen: {} }),
  view({ story, save }) {
    if (!seen(save.game).people) return null
    const cast = story.plan?.cast || []
    const met = album(story, save)
    const people = met.map(p => {
      const c = cast.find(c => same(c.name, p.name))
      const when = last(save, p.name), mins = save.world.people.seen[p.name]
      const eng = known(save, p.name)
      return { ...p, ladder: p.stands && eng ? ladder(eng, eng.child || save.game.playerChild) : null, can: together(save, p.name), age: c?.age ?? null, role: c?.role || '', last: when && { ...when, day: mins >= 0 ? Math.floor(mins / 1440) + 1 : null } }
    })
    return { setting: story.plan?.setting || '', people, others: cast.some(c => !met.some(p => same(c.name, p.name))) }
  },
  act({ save }, a) {
    if (a.type !== 'together') return {}
    if (!together(save, a.name).includes(a.how)) return { error: 'Not with them, not now.' }
    return { turn: SPEND[a.how](known(save, a.name).name) }
  },
  hear: note
}

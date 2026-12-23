// What the menu may show: no secrets, no exact hidden numbers.
import { copy } from './state.js'
import { AXES, STATS } from './tag.js'
import { findKey } from './text.js'
import { stands } from './people.js'
import { chance } from './dice.js'
import { dayOf, weekday, clock, part, leftText } from './time.js'

const cap = w => w[0].toUpperCase() + w.slice(1)
const word = n => ['very low', 'low', 'some', 'high', 'very high'][Math.min(4, Math.floor(n / 20))]

function card(s, p) {
  const { trust, warmth, hurt } = p.axes
  const impression = hurt >= 40 ? 'seems hurt' : trust < 25 ? (warmth >= 55 ? 'seems friendly but careful' : 'seems wary')
    : warmth >= 75 ? 'seems very fond of you' : warmth >= 45 ? 'seems warm' : warmth < 25 ? 'seems cold' : 'seems at ease'
  const axes = trust < 25 ? null : AXES.filter(a => !(p.child && a === 'desire')).map(a => ({
    label: cap(a), value: p.hides.includes(a) ? '?' : trust < 55 ? word(p.axes[a]) : Math.round(p.axes[a] / 10) * 10
  }))
  return {
    name: p.name, main: p.main, stands: s.settings.bonds ? stands(p) : null, impression, axes,
    likes: trust < 25 ? '' : p.likes, note: p.revealed ? `Secret: ${p.secret}` : ''
  }
}

export function view(state) {
  const s = copy(state)
  const set = s.settings
  const on = key => set.game && set[key]
  const t = on('time')
  return {
    now: set.game ? {
      day: t ? dayOf(s.mins) : null, weekday: t ? weekday(s.mins) : null, clock: t ? clock(s.mins) : null, part: t ? part(s.mins) : null,
      place: s.place, roll: on('dice') && s.roll ? { stat: s.roll.stat, text: s.roll.text, chance: s.roll.chance, rolled: s.roll.rolled, ok: s.roll.ok } : null
    } : null,
    statuses: on('statuses') ? s.statuses.filter(x => x.until > s.mins).map(x => ({ who: x.who, text: x.text, left: leftText(x.until - s.mins) })) : null,
    stats: on('stats') ? STATS.map(k => ({ key: k, label: cap(k), value: s.stats[k] })) : null,
    people: on('people') ? Object.values(s.people).sort((a, b) => b.main - a.main).map(p => card(s, p)) : null,
    goals: on('goals') ? s.goals.map(({ id, text, kind, state }) => ({ id, text, kind, state })) : null,
    codex: on('codex') ? s.facts.map(f => ({ ...f })) : null,
    places: on('places') ? s.places.map(p => ({ ...p })) : null,
    recap: on('recap') ? s.recap : null,
    odds: on('dice') ? Object.fromEntries(Object.entries(s.odds).map(([n, r]) => [n, { stat: r.stat, chance: chance(s, r.stat, r.level) }])) : (set.game ? {} : null)
  }
}

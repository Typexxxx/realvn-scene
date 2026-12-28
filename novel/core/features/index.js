// Everything around the story (map, casino, stocks ...) plugs in here. A feature is a plain object without a window
// and without Node imports; its page is ui/pages/<key>.js. The build plan, "A feature", says what each part does.
import money from './money.js'
import map from './map.js'
import people from './people.js'
import journal from './journal.js'
import calendar from './calendar.js'
import jobs from './jobs.js'
import shop from './shop.js'
import casino from './casino.js'
import stocks from './stocks.js'
import phone from './phone.js'
import weather from './weather.js'
import make from './make.js'
import chess from './chess.js'

// weather before those that go by it
export const FEATURES = [money, weather, map, people, phone, journal, calendar, jobs, shop, make, casino, stocks, chess]

const on = story => FEATURES.filter(f => !story.settings?.off?.includes(f.key))
const context = (story, save, rng = Math.random) => ({ story, save, rng, mins: save.game.mins, day: Math.floor(save.game.mins / 1440), has: key => on(story).some(f => f.key === key) })

/** A private copy in which every feature has its state. */
function open(story, save, rng) {
  const own = { ...save, world: structuredClone(save.world || {}), game: structuredClone(save.game) }
  own.world.happened ||= []
  for (const f of FEATURES) if (f.start && !own.world[f.key]) own.world[f.key] = f.start(context(story, own, rng))
  return own
}

// One broken feature must not cost the player the turn.
function guarded(f, part, fallback, ...args) {
  try { return f[part]?.(...args) ?? fallback } catch (error) {
    console.error(`feature ${f.key}.${part}:`, error.message)
    return fallback
  }
}

export function pages(story, save) {
  const ctx = context(story, open(story, save))
  return on(story).map(f => ({ key: f.key, data: guarded(f, 'view', null, ctx) })).filter(p => p.data)
    .map(p => p.data.badge ? { ...p, badge: p.data.badge } : p)
}

/** What the player does on a page. `askAi({ system, prompt, max }) -> text`. Throws what askAi throws. */
export async function act(story, save, key, action, { askAi, rng } = {}) {
  const f = on(story).find(f => f.key === key)
  if (!f?.act) return { save, notices: [], turn: '' }
  const own = open(story, save, rng)
  const ctx = context(story, own, rng)
  let got = f.act(ctx, action) || {}
  if (got.ask) got = f.answer(ctx, action, await askAi(got.ask)) || {}
  if (got.happened) own.world.happened = [...own.world.happened, got.happened].slice(-5)
  const notices = [...got.notices || []]
  if (got.minutes > 0 && !got.error) {   // it took story time: the clock and everything that hangs on it moves
    own.game.mins += Math.round(got.minutes)
    const later = context(story, own, rng)
    notices.push(...on(story).flatMap(f => guarded(f, 'tick', [], later, got.minutes)))
  }
  return { save: got.error ? save : own, error: got.error, notices, turn: got.turn || '' }
}

/** For the writing AI, before a turn. */
export function tell(story, save) {
  const own = open(story, save)
  const ctx = context(story, own)
  return [
    ...on(story).map(f => guarded(f, 'tell', '', ctx)),
    own.world.happened.length && `Since the last scene: ${own.world.happened.join(' ')} Let it matter if it fits.`
  ].filter(Boolean).join('\n')
}

/** After a turn: what the hidden line said, and the story time that passed. */
export function hear(story, save, hidden, minutes) {
  const own = open(story, save)
  own.world.happened = []
  const ctx = context(story, own)
  const entries = String(hidden || '').split(/[|\n]/).map(e => e.match(/^\s*(\w+)\s*:\s*(.+?)\s*$/)).filter(Boolean)
    .map(m => ({ key: m[1].toLowerCase(), text: m[2] }))
  const notices = on(story).flatMap(f => [
    ...guarded(f, 'hear', [], ctx, entries), ...minutes > 0 ? guarded(f, 'tick', [], ctx, minutes) : []
  ])
  return { save: own, notices }
}

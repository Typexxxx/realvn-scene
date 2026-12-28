// The calendar: what happened on each story day, and the player's own reminders.
import { view as seen } from '../../../extension/engine/view.js'
import { namesIn, scenes } from './people.js'

const DAYS = 200, REMINDERS = 100, AHEAD = 366

const cut = (text, max = 120) => text.length <= max ? text : `${text.slice(0, max + 1).replace(/\s+\S*$/, '').replace(/[\s,.;:]+$/, '')}…`
const closed = game => (seen(game).goals || []).filter(g => g.state !== 'open')

function record({ save, day }) {
  const c = save.world.calendar, turn = save.turns.at(-1)
  if (!turn) return []
  let d = c.days.find(d => d.day === day + 1)
  if (!d) {
    c.days.push(d = { day: day + 1, places: [], met: [], line: '' })
    c.days = c.days.sort((a, b) => a.day - b.day).slice(-DAYS)
  }
  const places = scenes(turn).map(s => s.place).filter(Boolean)
  d.places = [...new Set([...d.places, ...places.length ? places : [save.place].filter(Boolean)])].slice(-8)
  d.met = [...new Set([...d.met, ...namesIn(turn)])].slice(-12)
  // a goal or promise that closed is bigger news than the first narration
  const news = closed(save.game).find(g => !c.closed.includes(g.id))
  c.closed = closed(save.game).map(g => g.id)
  if (news) d.line = cut(`${news.kind === 'promise' ? 'Promise' : 'Goal'} ${news.state}: ${news.text}`)
  else d.line ||= cut(turn.beats.find(b => b.text)?.text || turn.beats.find(b => b.say)?.say || '')
  return []
}

export default {
  key: 'calendar',
  start: ({ save }) => ({ days: [], reminders: [], closed: closed(save.game).map(g => g.id), n: 0 }),
  view({ story, save, day }) {
    const { days, reminders } = save.world.calendar
    const promises = (seen(save.game).goals || []).filter(g => g.kind === 'promise' && g.state === 'open').map(g => g.text)
    return { setting: story.plan?.setting || '', today: day + 1, days, reminders, promises }
  },
  act({ save, day }, action) {
    const c = save.world.calendar, today = day + 1
    if (action?.remind) {
      const { day: on, text } = action.remind
      if (!Number.isInteger(on) || on < today || on > today + AHEAD) return { error: 'Pick today or a day within a year.' }
      if (typeof text !== 'string' || !text.trim()) return { error: 'Write what to remember.' }
      if (c.reminders.length >= REMINDERS) c.reminders = c.reminders.filter(r => r.day >= today)
      if (c.reminders.length >= REMINDERS) return { error: 'The calendar is full.' }
      c.reminders.push({ id: ++c.n, day: on, text: text.trim().slice(0, 120) })
    } else if (c.reminders.some(r => r.id === action?.remove)) c.reminders = c.reminders.filter(r => r.id !== action.remove)
    else return { error: 'There is nothing to change.' }
    return {}
  },
  tell({ save, day }) {
    const due = save.world.calendar.reminders.filter(r => r.day === day + 1).map(r => r.text)
    return due.length ? cut(`Today the player has marked in their calendar: ${due.join('; ')}. Let it matter if it fits.`, 300) : ''
  },
  hear: record,
  tick: record
}

// The phone, or letters where there is none: who can be reached, what was written, and the dates made that way.
import { view as seen } from '../../../extension/engine/view.js'
import { RUNGS } from '../../../extension/engine/state.js'
import { str, obj, clip, clamp, findKey, soundsUnderage } from '../../../extension/engine/text.js'
import { album, same } from './people.js'

const DAY = 1440, KEEP = 40, EVERY = 4
const ROMANCE = /\b(kiss\w*|flirt\w*|date|dating|sleep\w* with|in bed|embrac\w*|cuddl\w*|romantic|love you|naked|nude\w*|sexy?)\b/i

const letters = story => ['fantasy', 'historical'].includes(story.plan?.setting)
const castOf = (story, name) => (story.plan?.cast || []).find(c => same(c.name, name))
const known = (save, name) => save.game.people[findKey(save.game.people, name)]
const isChild = (story, save, name) => {
  const c = castOf(story, name)
  return !!known(save, name)?.child || (c?.age > 0 && c.age < 18) || soundsUnderage(`${c?.role || ''}. ${c?.look || ''}`)
}
const here = (save, name) => (save.game.present || []).some(n => same(name, n))
const hhmm = mins => `${String(Math.floor(mins % DAY / 60)).padStart(2, '0')}:${String(Math.floor(mins % 60)).padStart(2, '0')}`

/** Everyone met, and whoever has written. */
function contacts({ story, save }) {
  const t = save.world.phone.threads, names = album(story, save).map(p => p.name)
  for (const x of Object.values(t)) if (!names.some(n => same(x.name, n))) names.push(x.name)
  return names.map(name => ({ name, thread: Object.values(t).find(x => same(x.name, name)) }))
}
const find = (ctx, name) => contacts(ctx).find(c => c.name === name)
function threadOf({ save }, name) {
  const t = save.world.phone.threads
  return Object.values(t).find(x => same(x.name, name)) || (t[name.toLowerCase()] = { name, number: false, msgs: [], dates: [], pending: null })
}
function put(ctx, thread, from, text) {
  thread.msgs = [...thread.msgs, { from, text, mins: ctx.save.game.mins, turn: ctx.save.world.phone.turn, read: from === 'you' }].slice(-KEEP)
}
const arrived = (ctx, name) => `A ${letters(ctx.story) ? 'letter' : 'message'} from ${name}.`

/** The answer on its way arrives, and with it the date it agreed to, unless that hour has gone by. */
function deliver(ctx, thread) {
  const { text, meet } = thread.pending
  thread.pending = null
  put(ctx, thread, 'them', text)
  if (meet?.at > ctx.save.game.mins) thread.dates = [...thread.dates.filter(d => d.at !== meet.at), { ...meet, state: 'set' }].slice(-6)
}

/** Answers that are due, and dates that were kept or missed. */
function check(ctx) {
  const notices = [], now = ctx.save.game.mins
  for (const thread of Object.values(ctx.save.world.phone.threads)) {
    if (thread.pending && thread.pending.due <= now) {
      deliver(ctx, thread)
      notices.push(arrived(ctx, thread.name))
    }
    for (const d of thread.dates) {
      if (d.state !== 'set') continue
      const there = same(d.place, ctx.save.place || '') || str(ctx.save.place).toLowerCase() === d.place.toLowerCase()
      if (now >= d.at - 60 && now <= d.at + 120 && there && here(ctx.save, thread.name)) d.state = 'kept'
      else if (now > d.at + 120) d.state = 'missed'
    }
  }
  return notices
}

function prompt(ctx, name, text) {
  const { story, save } = ctx, p = known(save, name), c = castOf(story, name)
  const card = (seen(save.game).people || []).find(x => same(x.name, name))
  const thread = threadOf(ctx, name)
  const scene = save.turns.at(-1)?.beats.map(b => b.text || (b.say && `${b.who}: ${b.say}`)).filter(Boolean).join(' ')
  const what = letters(story) ? 'letter' : 'phone message'
  return {
    system: `You are ${name}, an adult (18+) in a story, answering a ${what} from ${save.game.player || 'the player'}. Stay in character and write only what ${name} would write. ` +
      'Reply with one JSON object only: {"reply": the answer, or "" to leave it unanswered, "wait": story minutes until it is sent (0 if at once, more when busy), ' +
      '"meet": only when you both agree to meet, {"place": where, "day": days from today, "time": "HH:MM"}, else null}',
    prompt: [
      same(name, story.card.name) && clip(story.card.description, 1200),
      c && `${name}: ${c.age ? `${c.age}, ` : ''}${clip(c.role, 120)}`,
      card && `Toward the player: ${card.stands || p?.bond}, ${card.impression}.`,
      `It is ${hhmm(save.game.mins)}.`,
      scene && `The last scene: ${clip(scene, 600)}`,
      ...thread.msgs.slice(-8).map(m => `${m.from === 'you' ? 'Player' : name}: ${m.text}`),
      `Player: ${text}`
    ].filter(Boolean).join('\n'),
    max: 300
  }
}

export default {
  key: 'phone',
  start: () => ({ threads: {}, turn: 0 }),

  view(ctx) {
    const { story, save } = ctx, post = letters(story)
    const list = contacts(ctx).map(({ name, thread }) => {
      const p = known(save, name), child = isChild(story, save, name), number = post || !!thread?.number
      return {
        name, number, child, here: here(save, name), canAsk: !number && !child && !!p && RUNGS.indexOf(p.bond) >= 1,
        unread: thread?.msgs.filter(m => !m.read).length || 0,
        msgs: thread?.msgs.map(m => ({ from: m.from, text: m.text, day: Math.floor(m.mins / DAY) + 1, time: hhmm(m.mins) })) || [],
        dates: thread?.dates.map(d => ({ place: d.place, at: d.at, day: Math.floor(d.at / DAY) + 1, time: hhmm(d.at), state: d.state })) || []
      }
    })
    return {
      setting: story.plan?.setting || '', title: post ? 'Letters' : 'Phone', jp: post ? '手紙' : '電話',
      time: hhmm(save.game.mins), contacts: list, badge: list.reduce((n, c) => n + c.unread, 0)
    }
  },

  act(ctx, action) {
    const a = obj(action), { story, save } = ctx
    const contact = find(ctx, a.send ?? a.read ?? a.ask)
    if (!contact) return { error: 'There is nobody by that name to reach.' }
    const { name, thread } = contact
    if (a.read) {
      if (!thread?.msgs.some(m => !m.read)) return { error: 'Nothing new there.' }
      for (const m of thread.msgs) m.read = true
      return {}
    }
    if (isChild(story, save, name) || save.game.playerChild) return { error: 'Only what the story brings reaches this thread.' }
    if (a.ask) {
      if (thread?.number || letters(story)) return { error: 'You can already write to them.' }
      if (!(RUNGS.indexOf(known(save, name)?.bond) >= 1)) return { error: 'You do not know each other well enough to ask.' }
      return { turn: `I ask ${name} for their number.` }
    }
    const text = clip(a.text, 300)
    if (!text) return { error: 'Write something first.' }
    if (!letters(story) && !thread?.number) return { error: 'You do not have their number.' }
    if (soundsUnderage(text)) return { error: 'That cannot be sent.' }
    if (here(save, name)) {
      put(ctx, threadOf(ctx, name), 'you', text)
      return { notices: ['They are right beside you.'], turn: `I write to ${name}, who is right here: "${text}"` }
    }
    return { ask: prompt(ctx, name, text) }
  },

  answer(ctx, action, raw) {
    let got = null
    try { got = JSON.parse(String(raw).match(/^[^[{]*(\{[\s\S]*\})[^\]}]*$/)?.[1] ?? '') } catch {}
    if (typeof got?.reply !== 'string') return { error: 'It could not get through. Try again.' }
    const { save } = ctx, name = action.send, thread = threadOf(ctx, name)
    put(ctx, thread, 'you', clip(action.text, 300))
    const reply = clip(got.reply, 300)
    if (!reply || soundsUnderage(reply)) return { minutes: 0 }
    const now = save.game.mins, clock = now % DAY, meet = obj(got.meet)
    let date = null
    const time = str(meet.time).match(/^([01]?\d|2[0-3]):([0-5]\d)$/), ahead = Number(meet.day) || 0, place = clip(meet.place, 60)
    if (time && place && Number.isInteger(ahead) && ahead >= 0 && ahead <= 14) {
      const at = now - clock + ahead * DAY + time[1] * 60 + Number(time[2])
      if (at > now) date = { place, at }
    }
    // asleep until morning, cross for hours, otherwise as busy as the AI says
    const wait = clock < 7 * 60 ? 8 * 60 - clock + ctx.rng() * 60
      : known(save, name)?.axes.hurt >= 40 ? 60 + ctx.rng() * 240 : clamp(Number(got.wait) || 0, 0, 600)
    const early = thread.pending ? [arrived(ctx, thread.name)] : []
    if (thread.pending) deliver(ctx, thread)   // you wrote again before they had answered: that answer comes first
    let due = now + Math.round(wait)
    if (date && due >= date.at) due = now   // they would not agree to an hour and then answer after it
    thread.pending = { text: reply, due, meet: date }
    return { notices: [...new Set([...early, ...check(ctx)])] }
  },

  tell(ctx) {
    const { story, save } = ctx, state = save.world.phone, now = save.game.mins, post = letters(story)
    const due = Object.values(state.threads).flatMap(t => t.dates.flatMap(d =>
      d.state === 'set' && now >= d.at - 60 ? [`The date to meet ${t.name} at ${d.place} (${hhmm(d.at)}) is due.`]
        : d.state === 'missed' ? [`The player missed meeting ${t.name} at ${d.place}.`] : []))
    const how = state.turn % EVERY === 1 && contacts(ctx).length
      ? `Someone who is elsewhere may ${post ? 'send a letter' : 'text'}: add to the game line "text: NAME: words"${post ? '' : ', or "number: NAME" when they give their number'}.` : ''
    const recent = Object.values(state.threads).flatMap(t => t.msgs.map(m => ({ ...m, name: t.name })))
      .filter(m => m.turn >= state.turn - 2).sort((a, b) => a.mins - b.mins).slice(-3)
      .map(m => `${m.from === 'you' ? `player to ${m.name}` : `${m.name} to player`}: "${clip(m.text, 80)}"`)
    return [[...due.slice(0, 2), how].filter(Boolean).join(' '), recent.length && `${post ? 'Letters' : 'Messages'} lately: ${recent.join('; ')}`].filter(Boolean).join('\n')
  },

  hear(ctx, entries) {
    const { story, save } = ctx, state = save.world.phone
    state.turn++
    for (const t of Object.values(state.threads)) for (const d of t.dates) if (d.state === 'missed') d.state = 'over'
    const notices = []
    const names = () => [...album(story, save).map(p => p.name), ...(save.game.present || []), ...(story.plan?.cast || []).map(c => c.name)]
    for (const { key, text } of entries) {
      if (key === 'number') {
        const name = names().find(n => same(n, text))
        if (name && !isChild(story, save, name)) threadOf(ctx, name).number = true
      }
      const m = key === 'text' && text.match(/^([^:]{1,60}):\s*(.+)$/)
      const name = m && names().find(n => same(n, m[1]))
      if (!name) continue
      const words = clip(m[2], 300), child = isChild(story, save, name) || save.game.playerChild
      if (soundsUnderage(words) || (child && ROMANCE.test(words))) continue
      const thread = threadOf(ctx, name)
      thread.number ||= !child
      put(ctx, thread, 'them', words)
      notices.push(arrived(ctx, name))
    }
    return [...notices, ...check(ctx)]
  },
  tick: check
}

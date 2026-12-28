// One event in, the next state out.
import { copy, notice, presentNames, DAY } from './state.js'
import { readTag } from './tag.js'
import { obj, list, str, clip, clamp, findKey, keyOf, isPlayer, looksLikeName, bare, alike } from './text.js'
import { preset, setSetting } from './settings.js'
import { skipped, corrected, nextMorning, timeWord, follow } from './time.js'
import * as people from './people.js'
import * as journal from './journal.js'
import * as asks from './asks.js'
import { roll } from './dice.js'

function facts(v) {
  const f = typeof v === 'string' ? readTag(v) : obj(v)
  const out = { time: f.time }
  for (const k of ['feel', 'bond', 'status', 'goals', 'facts', 'places', 'saw', 'risks', 'promises'])
    out[k] = list(f[k]).filter(x => x && typeof x === 'object').slice(0, 12)
  return out
}

function passTime(s, mins) {
  if (mins <= 0) return
  people.heal(s, mins)
  s.mins += mins
  s.statuses = s.statuses.filter(x => x.until > s.mins)
  for (const p of Object.values(s.people)) if (p.jealous && p.jealous.until <= s.mins) p.jealous = null
}

/** Remember who was seen in which scene; twice makes a person. */
function meet(s, present) {
  for (const raw of present) {
    if (isPlayer(s, raw) || findKey(s.people, raw) || !looksLikeName(raw, true)) continue
    const key = keyOf(raw)
    const scenes = s.seen[key] || []
    if (!scenes.includes(s.scene)) s.seen[key] = [...scenes, s.scene].slice(-2)
    if (s.seen[key].length >= 2) people.who(s, raw, present, true)
  }
}

/** The player's name, learnt late: whoever was made from it was the player all along. */
function namePlayer(s, name) {
  if (s.player || !bare(name)) return
  s.player = bare(name)
  for (const [key, p] of Object.entries(s.people)) if (!p.main && isPlayer(s, p.name)) delete s.people[key]
  for (const key of Object.keys(s.seen)) if (isPlayer(s, key)) delete s.seen[key]
  for (const x of s.statuses) if (isPlayer(s, x.who)) x.who = 'You'
  s.present = s.present.filter(n => !isPlayer(s, n))
}

function reply(s, event, out) {
  const f = facts(event.facts)
  const set = s.settings
  const before = new Set(Object.keys(s.people))
  const present = presentNames(event.present)
  const place = clip(event.place, 60)
  const word = timeWord(event.time)
  const been = [s.place, ...s.scenes, ...s.turn ? [] : [place]].filter(Boolean)
  // The waiting roll and the gossip in the last note are now used.
  s.roll = null
  s.gossip = s.gossip.filter(g => !(g.to && present.some(n => findKey(s.people, n) === g.to)))
  if (!s.turn && word) s.mins = Math.round(word.hour * 60)
  s.turn++
  let jump = !set.time ? 10 : f.time === 'next morning' ? nextMorning(s.mins) - s.mins
    : Number.isFinite(f.time) && f.time > 0 ? Math.min(DAY, f.time) : 10
  // The story names a later time of day: the clock goes there, once per new word.
  if (word) {
    if (set.time && s.turn > 1 && word.word !== s.timeWord) jump = follow(s.mins + jump, word) - s.mins
    s.timeWord = word.word
  }
  if (s.turn > 1 && (jump >= 120 || (place && s.place && place.toLowerCase() !== s.place.toLowerCase()))) s.scene++
  if (/\b(sorry|apologi[sz]\w*)\b/i.test(str(event.user)))
    for (const n of present.length ? present : s.present) {
      const p = people.who(s, n, present, false)
      if (p) p.sorryUntil = s.mins + jump + 3 * DAY
    }
  passTime(s, jump)
  if (place) s.place = place
  if (place && !s.scenes.at(-1)?.startsWith(place)) s.scenes = [...s.scenes, place].slice(-15)
  if (present.length) s.present = present
  if (set.people) {
    meet(s, present)
    people.applyFeel(s, f.feel, present)
    people.readFacts(s, f.facts)
    if (set.bonds) people.applyBonds(s, f.bond, present, out)
    people.applySaw(s, f.saw, present)
    people.spread(s)
  }
  journal.applyStatuses(s, f.status, present)
  journal.applyGoals(s, f, out)
  journal.applyFacts(s, f.facts)
  journal.applyPlaces(s, f.places, out, been)
  // Gossip that the story or her feelings now name has come out.
  for (const g of s.gossip) if (g.to && f.feel.some(x => alike(g.what, x.why) >= 0.6))
    journal.applyFacts(s, [{ subject: `${s.people[g.to]?.name} heard`, text: g.what }])
  people.keepSafe(s)
  if (set.people && set.bonds) people.warnings(s, out)

  s.odds = {}
  // an easy idea is not worth a roll
  if (set.dice) for (const r of f.risks) if (r.level !== 'easy') s.odds[r.n] = { stat: r.stat, level: r.level }

  if (!s.started) {
    s.started = true
    out.asks.push(asks.startAsk(s, event))
    s.card = ''
  }
  if (set.people) for (const key of Object.keys(s.people))
    if (!before.has(key) && !s.people[key].main) out.asks.push(asks.personAsk(s, key, event))
  if (set.recap && s.turn > 1 && Number(event.idle_h) >= 8) out.asks.push(asks.recapAsk(s, event))
}

function act(s, e, out) {
  const set = s.settings
  if (e.act === 'setting') setSetting(set, e.key, e.value)
  else if (e.act === 'preset') preset(set, e.name)
  if (!set.game) return
  if (e.act === 'time' && set.time) {
    if (e.skip) passTime(s, skipped(s.mins, e.skip) - s.mins)
    else s.mins = corrected(s.mins, e.day, e.clock)
  } else if (e.act === 'stat' && set.stats) {
    const key = str(e.key).toLowerCase(), n = Math.round(Number(e.value))
    if (!Object.hasOwn(s.stats, key) || !Number.isFinite(n)) return
    s.stats[key] = clamp(n, 1, 5)
    if (!s.statSet.includes(key)) s.statSet.push(key)
  } else if (e.act === 'goal' && set.goals) {
    if (!e.id) return journal.addGoal(s, e.text)
    const g = s.goals.find(x => x.id === e.id)
    if (e.remove) s.goals = s.goals.filter(x => x !== g)
    else if (g && ['open', 'done', 'failed'].includes(e.state)) g.state = e.state
  } else if ((e.act === 'roll' || e.act === 'pick') && set.dice) {
    const risk = e.act === 'pick' ? s.odds[e.n] : e
    const r = risk && roll(s, risk.stat, risk.level, e.text)
    if (!r) return
    out.roll = { ...r }
    if (e.act === 'roll' && clip(e.text, 200)) out.line = clip(e.text, 200)
  } else if (e.act === 'fact' && set.codex && e.remove) {
    s.facts = s.facts.filter(f => f.subject.toLowerCase() !== bare(e.subject).toLowerCase() && f.subject !== e.subject)
  } else if (e.act === 'recap' && set.recap) out.asks.push(asks.recapAsk(s, e))
}

export function step(state, event) {
  const s = copy(state)
  const e = obj(event)
  const out = { state: s, notices: [], asks: [] }
  if (e.type === 'player') namePlayer(s, str(e.name))
  else if (e.type === 'reply' && s.settings.game) reply(s, e, out)
  else if (e.type === 'act') act(s, e, out)
  else if (e.type === 'answer' && s.settings.game) {
    asks.answer(s, e, out)
    people.keepSafe(s)
  }
  return out
}

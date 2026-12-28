// The small separate requests to the AI, and reading their answers.
import { STATS, AXES } from './tag.js'
import { RUNGS, nextId, notice } from './state.js'
import { obj, str, clip, clamp, findKey, soundsUnderage } from './text.js'
import { markChild } from './people.js'

const SYSTEM = 'You fill in notes for a story game. Answer with one JSON object and nothing else.'
const PROFILE = '"nature":"one short line","jealousy":"quiet, confronts or schemes","likes":"short","secret":"one secret they keep","age":number or null,"child":true or false'

function ask(s, id, kind, name, prompt, max) {
  const a = { id, kind, system: SYSTEM, prompt, max }
  s.pending[id] = { name, tries: 0, ask: a }
  for (const old of Object.keys(s.pending).slice(0, -12)) delete s.pending[old]
  return a
}

export function startAsk(s, event) {
  const card = clip(event.card, 3000) || s.card
  const persona = clip(event.persona, 800) || s.persona
  if (soundsUnderage(persona)) s.playerChild = true
  return ask(s, 'start', 'start', s.main, [
    `Story character: ${s.main}. Player: ${s.player || 'the player'}.`,
    card && `Character card: ${card}`, persona && `Player persona: ${persona}`,
    `Latest messages: ${clip(event.user, 600)} / ${clip(event.reply, 1200)}`,
    `JSON keys: {${PROFILE},"bond":"one of ${RUNGS.join(', ')}","warmth":0-100,"trust":0-100,"desire":0-100 (0 for anyone under 18),"respect":0-100,"hurt":0-100,"hides":[axis names ${s.main} hides],"stats":{the player's ${STATS.join(', ')}: 1-5}}`,
    `The numbers say how ${s.main} feels about the player at the start. Strangers: warmth 20, trust 20, desire 0, respect 20, hurt 0.`
  ].filter(Boolean).join('\n'), 400)
}

export const personAsk = (s, key, event) => ask(s, `person:${key}`, 'person', s.people[key].name,
  [`Story character: ${s.people[key].name} (the main character is ${s.main}).`, `Latest messages: ${clip(event.user, 400)} / ${clip(event.reply, 1200)}`,
    `JSON keys: {${PROFILE},"hides":[which of ${AXES.join(', ')} they hide]}`].join('\n'), 250)

export function recapAsk(s, event = {}) {
  for (const [id, p] of Object.entries(s.pending)) if (p.ask?.kind === 'recap') delete s.pending[id]
  return ask(s, nextId(s, 'recap:'), 'recap', '', [
    // shown to the reader as it is, so not notes for the game master
    `Write a short "previously" for the reader, ${s.player || 'the player'}: what happened so far, in at most 50 words, in the past tense, calling them "you". Only what happened: no advice, no suggestions, nothing about what to do next or how to write.`,
    `Scenes so far: ${s.scenes.join('; ') || 'one'}`,
    `Goals: ${s.goals.map(g => `${g.text} (${g.state})`).join('; ') || 'none'}`,
    `Facts: ${s.facts.slice(-20).map(f => `${f.subject}: ${f.text}`).join('; ') || 'none'}`,
    clip(event.reply, 1200) && `The last scene: ${clip(event.reply, 1200)}`,
    'JSON keys: {"recap":"..."}'
  ].filter(Boolean).join('\n'), 250)
}

export function parse(text) {
  const t = str(text)
  try {
    const v = JSON.parse(t.slice(t.indexOf('{'), t.lastIndexOf('}') + 1))
    return v && typeof v === 'object' && !Array.isArray(v) ? v : null
  } catch { return null }
}

function profile(p, a) {
  for (const k of ['nature', 'likes', 'secret']) {
    const v = clip(Array.isArray(a[k]) ? a[k].filter(x => str(x)).join(', ') : a[k], 140)
    if (v) p[k] = v
  }
  const j = str(a.jealousy).toLowerCase()
  p.jealousy = ['quiet', 'confronts', 'schemes'].find(x => j.includes(x)) || p.jealousy
  if (Array.isArray(a.hides)) p.hides = a.hides.map(x => str(x).toLowerCase()).filter(x => AXES.includes(x))
  const age = Number.parseInt(a.age, 10)
  if (a.child === true || str(a.child).toLowerCase() === 'true' || (age >= 0 && age < 18) || soundsUnderage(p.nature)) markChild(p)
}

function start(s, p, a) {
  profile(p, a)
  for (const axis of AXES) {
    const n = Number.parseFloat(a[axis])
    if (Number.isFinite(n)) p.axes[axis] = clamp(n + (p.gained[axis] || 0), 0, 100)
  }
  const bond = str(a.bond).toLowerCase()
  if (RUNGS.includes(bond) && RUNGS.indexOf(p.bond) < 2) p.bond = bond
  for (const [k, v] of Object.entries(obj(a.stats))) {
    const key = k.toLowerCase(), n = Math.round(Number(v))
    if (STATS.includes(key) && !s.statSet.includes(key) && Number.isFinite(n)) s.stats[key] = clamp(n, 1, 5)
  }
  if (p.child) markChild(p)
}

export function answer(s, event, out) {
  const id = str(event.ask) || str(obj(event.ask).id)
  const pending = Object.hasOwn(s.pending, id) && s.pending[id]
  if (!pending) return
  const a = parse(event.text)
  if (!a || (pending.ask.kind === 'recap' && !str(a.recap).trim())) {
    if (pending.tries++) delete s.pending[id]
    else out.asks.push(pending.ask)
    return
  }
  delete s.pending[id]
  if (pending.ask.kind === 'recap') {
    s.recap = str(a.recap).trim().split(/\s+/).slice(0, 90).join(' ').slice(0, 700)
    notice(s, out, 'recap', s.recap)
    return
  }
  const key = findKey(s.people, pending.name)
  if (!key) return
  if (pending.ask.kind === 'start') start(s, s.people[key], a)
  else profile(s.people[key], a)
}

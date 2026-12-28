// One request that turns a card into a story plan; the answer is checked here, so the rest of the app can trust its shape.
import { soundsUnderage } from '../../extension/engine/text.js'
import { askAll, AiError } from './ai.js'
import { fill } from './writer.js'
import { isSchool } from './guess.js'

const CHAPTERS = { short: [3, 3], season: [8, 12], open: [5, 5] }
const CAST = { some: [3, 5], free: [5, 8] } // "close" depends on who the card names
const PLACES = [4, 8]
const SETTINGS = ['modern', 'fantasy', 'historical', 'scifi'] // what the painter and the guesser sort places by

const span = ([min, max]) => min === max ? `exactly ${min}` : `${min} to ${max}`
const str = v => typeof v === 'string' ? v.trim() : ''
const list = v => Array.isArray(v) ? v.filter(x => x && typeof x === 'object') : []
const first = name => name.toLowerCase().split(/\s+/)[0]

/** How a person sounds, only as far as the answer says it usably. */
export function sound(got) {
  const gender = str(got?.gender).toLowerCase(), voice = str(got?.voice).slice(0, 120)
  // Safeguard (user rule): adults only, so a childish voice is not kept.
  const childish = /child|\bkid|little (girl|boy)|\bloli|teen|school/i.test(voice) || soundsUnderage(voice)
  return { ...['female', 'male', 'other'].includes(gender) && { gender }, ...voice && !childish && { voice } }
}

function cardText(card) {
  const lore = list(card.lore).map(l => l.text).join('\n')
  return fill([`Name: ${card.name}`, card.description, card.personality && `Personality: ${card.personality}`,
    card.scenario && `Scenario: ${card.scenario}`, card.firstMessage && `How it opens: ${card.firstMessage}`,
    lore && `World notes: ${lore}`].filter(Boolean).join('\n'), card, 'the player').slice(0, 16000)
}

/** What the card itself says about its character: these beat whatever the AI makes up. */
function known(card) {
  const text = [card.description, card.personality, card.scenario].join('\n')
  const name = first(card.name).replace(/[^\p{L}\p{N}]/gu, '')
  const age = text.match(/\bage\s*[:=]\s*(\d{1,4})\b/i)
    || (name && text.match(new RegExp(`\\b${name}[^,.\\n]{0,30},\\s*(\\d{1,4}),`, 'i')))
    || text.match(/(?<!\b(?:since|when|at|from|until)\s+(?:(?:she|he|they)\s+(?:was|were)\s+)?)\b(\d{1,4})[\s-]*(?:years?[\s-]*old|y\/?o\b)/i)
  const years = age ? Number(age[1]) : null
  return {
    age: years,
    look: str(card.description?.match(/^\W*(?:appearance|looks?)\s*[:=]\s*(.+)$/im)?.[1]),
    child: (years !== null && years < 18) || soundsUnderage(text)
  }
}

/** The card's character. A child stays under 18 (no picture, no romance); anyone else needs a number to be drawn. */
function lead(card, own, got = {}) {
  const said = Number.isInteger(got.age) ? got.age : null
  const age = own.child ? Math.min(own.age ?? said ?? 17, 17) : own.age ?? said ?? 25
  return { name: card.name, age, role: str(got.role), look: own.look || str(got.look), main: true, ...sound(got) }
}

function instructions(story, own) {
  const { length, invent } = story.settings
  const cast = invent === 'close' ? `only the people the card names, plus at most 1 more`
    : `${span(CAST[invent] || CAST.some)} people in total, the card's character among them`
  return `You plan the story of an interactive anime visual novel. The player is the hero; the card's character leads beside them. Answer with one JSON object and nothing else. Words in <> are placeholders: replace them, never copy them.
{"title":"<title of the story>","premise":"<two or three sentences>","genre":"<genre>","setting":"<one of ${SETTINGS.join(', ')}>",
"cast":[{"name":"<name>","age":<age in years as a number>,"role":"<who they are and what they want>","look":"<hair, eyes, build, clothes>","gender":"<female, male or other>","voice":"<a few words: pitch, pace, character of an adult voice>"}],
"places":[{"name":"<name of the place>","kind":"<ONE lowercase word for this type of place>","look":"<materials, light, colours>"}],
"chapters":[{"title":"<title>","goal":"<what has to change in this chapter>"}],
"opening":{"place":"<name of one of the places>","time":"<time of day>","situation":"<what is happening as the story starts>","choices":["<what the player does or says>"]}}

- Opening choices: 3 short things the player could do or say right after the card's first message, each leading somewhere really different.
- The title: 1 to 4 words, as on the cover of a manga; concrete and a little odd, not the name of a character.
- Cast: ${cast}. The card's character comes first, with the look and age the card gives. Never list the player. Everyone you invent is an adult (18 or older).
- People want things, and those wants clash. At least one of them hides a secret that comes out in a later chapter.
- ${span(CHAPTERS[length] || CHAPTERS.season)} chapters. Each goal changes the situation. Decide no ending for the player: the last chapter forces a choice and leaves it open.
- ${span(PLACES)} places. A look must be paintable and has no people in it. Never use a school as a place.${own.child ? `
- ${story.card.name} is a child: never anything romantic or sexual.` : ''}`
}

const titleOf = v => { const t = str(v).replace(/^["“'<]+|["”'>]+$/g, '').trim(); return t.length <= 40 ? t : '' }

/** `plan` is null when the answer cannot be used at all; `problems` is what a repair try should put right. */
function check(answer, story, own) {
  let raw
  try {
    const text = answer.replace(/\[\[\s*([^[\]",:]*?)\s*\]\]/g, '$1')
    raw = JSON.parse(text.slice(text.indexOf('{'), text.lastIndexOf('}') + 1).replace(/,(\s*[}\]])/g, '$1'))
  } catch {
    return { plan: null, problems: ['it is cut off or is not one JSON object'] }
  }
  const { card, settings } = story

  const people = [], seen = new Set([first(card.name)])
  let main
  for (const c of list(raw?.cast)) {
    const name = str(c.name)
    if (!name) continue
    if (first(name) === first(card.name)) main ||= c
    else if (!seen.has(first(name)) && Number.isInteger(c.age) && c.age >= 18) {
      seen.add(first(name))
      people.push({ name, age: c.age, role: str(c.role), look: str(c.look), main: false, ...sound(c) })
    }
  }
  let [fewest, most] = CAST[settings.invent] || CAST.some
  let others = people
  if (settings.invent === 'close') {
    const words = new Set(cardText(card).toLowerCase().match(/\p{L}+/gu))
    let invented = 0
    others = people.filter(p => words.has(first(p.name)) || invented++ < 1)
    fewest = 1
    most = others.length + 1
  }
  const cast = [lead(card, own, main), ...others].slice(0, most)

  const places = list(raw?.places).flatMap(p => {
    const name = str(p.name), kind = str(p.kind), look = str(p.look)
    if (!name || isSchool(`${name} ${kind} ${look}`)) return []
    const word = (kind || name).toLowerCase().match(/\p{L}+/gu)?.at(-1) || 'place'
    return [{ name, kind: word, look }]
  })
  const chapters = list(raw?.chapters).flatMap(c => str(c.title) && str(c.goal) ? [{ title: str(c.title), goal: str(c.goal) }] : [])
  const opening = { place: str(raw?.opening?.place), time: str(raw?.opening?.time), situation: str(raw?.opening?.situation),
    choices: [raw?.opening?.choices].flat().map(str).filter(c => c && c.length <= 140).slice(0, 3) }
  if (!places.some(p => p.name === opening.place)) opening.place = places[0]?.name || ''

  const lengths = CHAPTERS[settings.length] || CHAPTERS.season
  const count = (what, got, range) => (got < range[0] || got > range[1]) && `${got} usable ${what}, but ${span(range)} are needed`
  const problems = [
    !str(raw?.premise) && 'the premise is missing',
    count('chapters', chapters.length, lengths),
    count('places (no schools)', places.length, PLACES),
    settings.invent !== 'close' && cast.length < fewest && `only ${cast.length} usable people (each needs a name and a number of 18 or more as age), but ${span([fewest, most])} are needed`,
    !opening.situation && 'the opening situation is missing'
  ].filter(Boolean)

  const usable = str(raw?.premise) && chapters.length && places.length
  return {
    plan: usable ? { title: titleOf(raw.title), premise: str(raw.premise), genre: str(raw.genre), setting: SETTINGS.find(s => s === str(raw.setting).toLowerCase()) || '', cast, places: places.slice(0, PLACES[1]), chapters: chapters.slice(0, lengths[1]), opening } : null,
    problems
  }
}

/** So that a story always starts, even without a planner. */
function small(story, own) {
  const { card } = story
  const about = fill(card.scenario || card.description, card, '').trim().slice(0, 400)
  const place = { name: `${card.name}'s place`, kind: 'room', look: 'wooden floor, soft lamp light, warm colours' }
  return {
    title: '', premise: about || `A story with ${card.name}.`, genre: 'slice of life', setting: '', cast: [lead(card, own)], places: [place],
    chapters: [
      { title: 'First meeting', goal: `The player and ${card.name} get a reason to stay in each other's lives.` },
      { title: 'Trouble', goal: `Something ${card.name} has kept to themselves comes out and changes things.` },
      { title: 'The choice', goal: 'The player has to decide what happens next.' }
    ],
    opening: { place: place.name, time: 'evening', situation: about }
  }
}

export async function makePlan(story, { ai, fetch, signal }) {
  const own = known(story.card)
  const messages = [{ role: 'system', content: instructions(story, own) }, { role: 'user', content: cardText(story.card) }]
  // A whole plan is far longer than a turn, and thinking counts against the same limit.
  const roomy = { ...ai, maxTokens: Math.max(ai.maxTokens || 0, ai.think ? 8000 : 4000) }
  let best = null, reason = 'The AI could not put a plan together.'
  try {
    let answer = await askAll(roomy, messages, { fetch, signal })
    let got = check(answer, story, own)
    best = got.plan
    if (got.problems.length) {
      messages.push({ role: 'assistant', content: answer || '(nothing)' },
        { role: 'user', content: `This is wrong: ${got.problems.join('; ')}. Send the whole plan again as one JSON object and nothing else.` })
      answer = await askAll(roomy, messages, { fetch, signal })
      got = check(answer, story, own)
      // the repair wins unless it came out worse than what was already usable
      if (got.plan && (!best || !got.problems.length)) best = got.plan
    }
  } catch (error) {
    if (!(error instanceof AiError) || (!best && ['key', 'money', 'offline'].includes(error.kind))) throw error
    reason = error.message
  }
  return best ? { plan: best, fallback: false } : { plan: small(story, own), fallback: `${reason} The story starts from the card alone.` }
}

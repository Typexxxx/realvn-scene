// The look of a person the plan doesn't know, so that they can be painted.
import { askAll, AiError } from './ai.js'
import { sound } from './planner.js'
import { findKey, isPlayer, soundsUnderage } from '../../extension/engine/text.js'

const SYSTEM = `You give a person in a story a look for an illustrator. Answer with one JSON object and nothing else:
{"age":<age in years as a number>,"role":"<who they are>","look":"<hair, eyes, build, clothes>","gender":"<female, male or other>","voice":"<a few words: pitch, pace, character of an adult voice>"}
Keep what the story already says about them. Everyone you invent is an adult (18 or older). If the story says they are younger, give that age.`

const str = v => typeof v === 'string' ? v.trim() : ''

export async function describe(story, save, name, { ai, fetch }) {
  const { game } = save
  if (!str(name) || isPlayer(game, name) || findKey(Object.fromEntries((story.plan?.cast || []).map(c => [c.name, c])), name)) return null
  const key = findKey(game.people || {}, name)
  const lines = save.turns.slice(-3).flatMap(t => [t.you && `Player: ${t.you}`,
    ...t.beats.map(b => b.text || (b.say && `${b.who}: "${b.say}"`))]).filter(Boolean)
  // Safeguard (user rule): no picture of a child, so nothing is asked and nothing returned for one.
  if (game.people?.[key]?.child || lines.some(l => l.includes(name) && soundsUnderage(l))) return null
  let got
  try {
    const answer = await askAll({ ...ai, maxTokens: 600 }, [
      { role: 'system', content: SYSTEM },
      { role: 'user', content: `Setting: ${story.plan?.genre || 'not said'}\n${lines.join('\n').slice(-4000)}\n\nThe person: ${name}` },
    ], { fetch })
    got = JSON.parse(answer.slice(answer.indexOf('{'), answer.lastIndexOf('}') + 1))
  } catch (error) {
    if (!(error instanceof AiError || error instanceof SyntaxError)) throw error
    return null
  }
  const age = got?.age, role = str(got?.role), look = str(got?.look)
  if (!Number.isInteger(age) || age < 18 || !look || soundsUnderage(`${role}. ${look}`) || soundsUnderage(look)) return null
  return { name, age, role, look, ...sound(got) }
}

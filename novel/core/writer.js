// What the writing AI is told, and how its answer is read back into beats.
import { note } from '../../extension/engine/index.js'
import { STATS, LEVELS } from '../../extension/engine/tag.js'

const HISTORY_MAX = 24000

const LENGTH = {
  short: 'This is a short story: move briskly toward each goal and the ending.',
  season: 'This is a season-long story: let each chapter take its time.',
  open: 'This story is open-ended: there is no hurry to end it.'
}
const INVENT = {
  close: 'Stay close to the card: add little that it does not imply.',
  some: 'Build on the card: add people, places and events that fit it.',
  free: 'Treat the card as a starting point and invent freely.'
}

const RULES = `You write an interactive anime visual novel. You play every character and the world, except the one person the player plays.

Writing:
- Every beat fits in a text box: one or two short sentences.
- Mix narration with speech. Show what people do, their faces and voices.
- Characters want things. They act, decide, interrupt and start things by themselves; the story moves even when the player only waits.
- Never speak, think or decide for the player. Narrate only what happens to "you" and around "you", then leave the next move to the player.
- Everyone you invent is an adult (18 or older).
- Never mention rules, notes, dice, numbers or anything about how the game works.

Format: one JSON object per line and nothing else, no code fence, no heading. Words in <> are placeholders: replace them, never copy them.
The first line of EVERY reply is the scene:
{"scene":{"place":"<name of the place>","kind":"<ONE plain word for this type of place>","time":"<time of day>","present":["<name of each person there, not the player>"]}}
Then beats:
{"text":"<narration>"}
{"who":"<name>","say":"<their words>","mood":"<one plain word>"}
A spoken line may carry what the speaker does while saying it, only now and then: "does":"<a few words, such as leans on the counter>"
Rarely, what a character (never the player) thinks and does not say, at most one or two in a reply:
{"who":"<name>","think":"<their thought>"}
Then 2 to 4 choices for what the player does next, each leading somewhere really different (not three ways to say the same thing):
{"choice":"<what the player does or says>"}
At most two of them may be risky, only where failing is a real possibility (danger, a lie, a hard task, a bold move). Those carry their risk:
{"choice":"<what the player tries>","stat":"<one of ${STATS.join(', ')}>","level":"<one of ${Object.keys(LEVELS).join(', ')}>"}
When the story may soon move elsewhere, one line:
{"next":["<ONE plain word for that type of place>"]}
Only when the current chapter's goal has just been reached:
{"chapter":"done"}
The very last line is the hidden game line, never left out:
[[game: <what changed, as the note before the player's message describes>]]`

const REMIND = 'Your reply: the scene line first, then the beats, then 2 to 4 choice lines, and the [[game: ...]] line last.'

const list = v => Array.isArray(v) ? v : []
// without a name, a player who is only being addressed is left out, comma and all
const unnamed = text => text.replace(/,\s*\{\{user\}\}(?=\s*(?:[.!?…,;:"”*]|$))/gi, '')
  .replace(/(^|[.!?…"“*]\s*)\{\{user\}\}\s*,\s*(\p{L})/gimu, (all, before, next) => before + next.toUpperCase())
export const fill = (text, card, player) => (player ? String(text || '') : unnamed(String(text || '')))
  .replace(/\{\{user\}\}/gi, () => player || 'you').replace(/\{\{char\}\}/gi, () => card.name)

function rules(story, player) {
  const { card, plan, settings } = story
  return [RULES, LENGTH[settings?.length], INVENT[settings?.invent],
    `The player plays ${player || 'a person without a name yet'}, always written as "you". Never put ${player || 'the player'} in "who" or "present", and never give them words or feelings.`,
    `The leading character, played by you: ${card.name}. The player is not ${card.name}.`,
    card.description, card.personality && `Personality: ${card.personality}`, card.scenario && `Scenario: ${card.scenario}`,
    card.examples && `How they talk (for voice only, not the format):\n${card.examples.slice(0, 2000)}`,
    plan && [
      `Story: ${plan.premise} (${plan.genre})`,
      `Cast: ${list(plan.cast).map(c => [c.name, c.gender, c.age, c.role, c.look].filter(Boolean).join(', ')).join('; ')}`,
      `Places: ${list(plan.places).map(p => `${p.name} (${p.kind}): ${p.look}`).join('; ')}`,
      plan.opening && `Opening: ${plan.opening.place}, ${plan.opening.time}. ${plan.opening.situation}`
    ].filter(Boolean).join('\n')
  ].filter(Boolean).join('\n\n')
}

// turns after which a chapter should come to its point
const TURNS = { short: 4, season: 8, open: 12 }
function pace(story, save) {
  const ran = save.turns.length - 1 - save.turns.findLastIndex(t => t.beats.some(b => b.chapter))
  return ran < (TURNS[story.settings?.length] || TURNS.season) ? ''
    : ` This chapter has run for ${ran} turns. If its goal is reached or as good as reached, put {"chapter":"done"} after the beats of this reply; if not, bring it to its turning point now.`
}

const spoken = turn => [turn.you, ...turn.beats.map(b => b.text || b.say)].filter(Boolean).join(' ')

export function messagesFor(story, save, you, extra) {
  const { card, plan } = story
  const player = save.game.player
  const past = []
  let size = 0
  for (const turn of [...save.turns].reverse()) {
    const answer = [...turn.beats.map(b => JSON.stringify(b)), ...turn.game ? [`[[game: ${turn.game}]]`] : []].join('\n')  // the AI copies the form of its earlier replies
    size += answer.length + (turn.you?.length || 0)
    if (size > HISTORY_MAX) break
    past.unshift(...turn.you ? [{ role: 'user', content: turn.you }] : [], { role: 'assistant', content: answer })
  }
  const last = [you, ...save.turns.slice(-2).map(spoken)]
  const said = last.join(' ').toLowerCase()
  const lore = list(card.lore).filter(l => list(l.keys).some(k => k && said.includes(String(k).toLowerCase()))).map(l => l.text)
  const chapter = plan && (plan.chapters?.[save.chapter]
    ? `Current chapter: ${plan.chapters[save.chapter].title}. Goal to steer toward, without announcing it: ${plan.chapters[save.chapter].goal}${pace(story, save)}`
    : plan.chapters?.length && 'Every planned chapter is done: bring the story to a fitting close, or follow where the player leads.')
  // Before the first reply the engine's clock is only a default: the story sets it.
  const game = save.game.turn ? save.game : { ...save.game, settings: { ...save.game.settings, time: false } }
  // the AI copies its earlier replies: where those have neither, it is told once more
  const plain = save.turns.length && !save.turns.slice(-4).some(t => t.beats.some(b => b.does || b.think))
  const now = [chapter, ...lore, note(game, { present: save.game.present, last, missing: save.game.missing, ideas: false }), extra, plain ? `${REMIND} In this reply give one spoken line a "does"; if somebody hides something, one "think" line too.` : REMIND]
  return [
    { role: 'system', content: fill(rules(story, player), card, player) },
    ...past,
    { role: 'system', content: fill(now.filter(Boolean).join('\n\n'), card, player) },
    { role: 'user', content: you || (save.turns.length ? 'Continue the story.' : 'Begin the story.') }
  ]
}

const clean = v => typeof v === 'string' && !/^\s*<.*>\s*$/.test(v) ? v.replace(/\*/g, '').trim() : ''

function beat(o, label) {
  if (typeof o.game === 'string') return { game: o.game }
  if (label === 'scene' && o.place) o = { scene: o }
  // "*sighs* Fine.": what is done is not said
  const say = clean(typeof o.say === 'string' && o.say.replace(/\*[^*]+\*/g, ' ').replace(/\s+/g, ' ').trim() || o.say), who = clean(o.who), text = clean(o.text), choice = clean(o.choice)
  if (o.scene?.place !== undefined) {
    const { place, kind, time, present } = o.scene
    return clean(place) ? { scene: { place: clean(place), kind: clean(kind), time: clean(time), present: list(present).map(clean).filter(Boolean) } } : null
  }
  const does = clean(o.does).replace(/[.\s]+$/, ''), think = clean(o.think)
  if (say && who) return { who, say, mood: clean(o.mood).split(/\s+/)[0].toLowerCase() || 'neutral', ...does && { does } }
  // a thought is somebody's: without a name it could be the player's
  if (think && !say && !text) return who ? { who, think } : null
  if (say || text) return { text: say || text }
  if (choice) {
    const stat = clean(o.stat).toLowerCase(), level = clean(o.level).toLowerCase()
    return STATS.includes(stat) ? { choice, stat, level: Object.hasOwn(LEVELS, level) ? level : 'normal' } : { choice }
  }
  const next = list(o.next).map(clean).filter(Boolean)
  if (next.length) return { next }
  return o.chapter === 'done' ? { chapter: 'done' } : null
}

/** One line that is not the game line. `cut`: the answer ended in the middle of it. */
function read(raw, cut) {
  // "[[choice]]: Run": the label is not part of the words
  const tagged = raw.match(/^\s*\[\[\s*(text|narration|say|choice)\s*\]\]\s*:?\s*([^{\s].*)$/i)
  if (tagged) return tagged[1].toLowerCase() === 'choice' ? beat({ choice: tagged[2] }) : read(tagged[2], cut)
  const line = raw.replace(/\[\[\s*([^[\]",:]*?)\s*\]\]/g, '$1').trim().replace(/,$/, '')
  if (/^[[\]{}(),\s]*$/.test(line) || line.startsWith('```') || /^(scene|text|narration|say|choice|next|chapter)\s*:?$/i.test(line)) return null
  const at = line.indexOf('{')
  if (at >= 0 && /^[\w\s:*-]{0,20}$/.test(line.slice(0, at))) {
    const label = line.slice(0, at).match(/\w+/)?.[0].toLowerCase()
    for (const end of cut ? ['', '"}', '}'] : ['']) {
      let o
      try { o = JSON.parse(line.slice(at) + end) } catch { continue }
      const b = o && beat(o, label)
      // half a choice or half a scene would mislead; half a sentence still reads
      return b && (!end || b.text || b.say) ? b : null
    }
    return null
  }
  // pieces of JSON spread over several lines, or a cut tag
  if (/^("\w+"\s*:|\[\[)/.test(line)) return null
  const m = line.match(/^([^:"“]{1,40}):\s*["“](.+?)["”]?$/)
  if (m) return beat({ who: m[1], say: m[2] })
  return beat({ text: line })
}

export function beatReader() {
  let buffer = ''
  let game = null // the body of a game line that is not closed yet
  const closeGame = out => {
    const body = game.replace(/\]+\s*$/, '').trim()
    if (body) out.push({ game: body })
    game = null
  }
  const line = (raw, out, cut) => {
    if (game !== null) {
      if (!raw.trim()) return closeGame(out)
      const end = raw.indexOf(']]')
      game += ` ${(end < 0 ? raw : raw.slice(0, end)).trim()}`
      if (end >= 0) closeGame(out)
      return
    }
    const tag = raw.match(/\[\[?\s*game\b\s*(\]\])?\s*:?/i)
    const b = read(tag ? raw.slice(0, tag.index) : raw, cut && !tag)
    if (b) out.push(b)
    if (!tag) return
    const rest = raw.slice(tag.index + tag[0].length)
    const end = rest.indexOf(']]')
    game = (end < 0 ? rest : rest.slice(0, end)).trim()
    if (end >= 0) closeGame(out)
  }
  return {
    push(text) {
      const lines = (buffer + text).split('\n')
      buffer = lines.pop()
      const out = []
      for (const l of lines) line(l, out)
      return out
    },
    end() {
      const out = []
      if (buffer) line(buffer, out, true)
      buffer = ''
      if (game !== null) closeGame(out)
      return out
    }
  }
}

// One turn of the story: the AI writes, the beats play as they arrive, the game rules take the hidden line.
import { randomUUID, randomInt } from 'node:crypto'
import { newGame, step, readTag } from '../../extension/engine/index.js'
import { isPlayer } from '../../extension/engine/text.js'
import { timeWord } from '../../extension/engine/time.js'
import { ask, askAll, AiError } from './ai.js'
import { messagesFor, beatReader, fill } from './writer.js'

/** A card's opening is prose. What is said aloud becomes the leading character's own line, the rest stays narration. */
function spoken(b, name) {
  if (!b.text) return [b]
  const out = []
  let from = 0
  const tell = text => { if (/[\p{L}\p{N}]/u.test(text)) out.push({ text: text.trim() }) }
  for (const m of b.text.matchAll(/["“]([^"“”]+)["”]/g)) {
    // a quoted word inside a sentence is not speech
    if (!/[.!?,…—–~-]\s*$/.test(m[1]) && (/[\p{L}\p{N}]\s*$/u.test(b.text.slice(0, m.index)) || !/\s/.test(m[1]))) continue
    tell(b.text.slice(from, m.index))
    out.push({ who: name, say: m[1].trim(), mood: 'neutral' })
    from = m.index + m[0].length
  }
  tell(b.text.slice(from))
  return out
}

/** Long paragraphs are cut to two sentences per text box. */
function boxes(b) {
  if (!b.text || b.text.length <= 200) return [b]
  const sentences = b.text.match(/[^.!?…]*[.!?…]+["”]?\s*|[^.!?…]+$/g)
  return sentences.flatMap((s, i) => i % 2 ? [] : [{ text: (s + (sentences[i + 1] || '')).trim() }])
}

/** Prose as boxes: what stands in quotes is said by `who`. */
export const asBeats = (text, who) => spoken({ text }, who).flatMap(boxes)

export function startStory(story, { player } = {}) {
  const { card } = story
  const game = newGame({ seed: randomInt(1, 2 ** 31), main: card.name, player, card: [card.description, card.personality, card.scenario].join('\n') })
  const reader = beatReader()
  const beats = [...reader.push(fill(card.firstMessage, card, game.player)), ...reader.end()].filter(b => !b.game)
    .flatMap(b => spoken(b, card.name)).flatMap(boxes)
  const opening = story.plan?.opening
  if (beats.length && opening?.place && !beats.some(b => b.scene)) {
    const kind = story.plan.places?.find(p => p.name === opening.place)?.kind || ''
    beats.unshift({ scene: { place: opening.place, kind, time: opening.time || '', present: [card.name] } })
  }
  if (beats.length && !beats.some(b => b.choice)) beats.push(...(opening?.choices || []).map(choice => ({ choice })))
  const hour = timeWord(opening?.time)?.hour
  if (hour !== undefined) game.mins = Math.round(hour * 60)   // the shops and the market go by the story's clock
  const id = randomUUID()
  return {
    id, run: id, storyId: story.id, name: story.title, at: new Date().toISOString(),
    place: story.plan?.opening?.place || '', chapter: 0, game, turns: beats.length ? [{ you: '', beats }] : []
  }
}

/** `onSent(messages)` and `onRaw(piece)` show what went to the AI and what came back. */
export async function playTurn({ story, save, you, ai, fetch, signal, note, onBeat, onNotice, onSent, onRaw }) {
  let game = save.game, roll
  const run = (state, event) => {
    const got = step(state, event)
    got.notices.forEach(n => onNotice?.(n))
    return got
  }
  const risky = save.turns.at(-1)?.beats.find(b => b.stat && b.choice === you)
  if (risky) {
    const got = run(game, { type: 'act', act: 'roll', stat: risky.stat, level: risky.level, text: you })
    game = got.state
    roll = got.roll
  }
  const messages = messagesFor(story, { ...save, game }, you, note)

  onSent?.(messages)
  const reader = beatReader()
  const beats = []
  let hidden = ''
  const take = got => {
    for (let b of got) {
      if (b.game) hidden += `${b.game} | `
      // the AI may not speak for the player, and the player is not one of the people in the scene
      else if (!(b.who && (/^you$/i.test(b.who) || isPlayer(game, b.who)))) {
        if (b.scene) b = { scene: { ...b.scene, present: b.scene.present.filter(n => !/^you$/i.test(n) && !isPlayer(game, n)) } }
        beats.push(b)
        onBeat?.(b)
      }
    }
  }
  const readable = () => beats.some(b => b.text || b.say)
  try {
    for await (const piece of ask(ai, messages, { signal, fetch })) {
      onRaw?.(piece)
      take(reader.push(piece))
    }
  } catch (error) {
    // the line dropped partway, or the player stopped it: keep what was already read
    if (!((error instanceof AiError || signal?.aborted) && readable())) throw error
  }
  take(reader.end())
  if (!readable() && !beats.some(b => b.choice)) throw new AiError('broken')

  const scene = beats.findLast(b => b.scene)?.scene
  const place = scene?.place || save.place
  // the engine has not seen the card's opening: the story is already there
  const state = run({ ...game, place: game.place || save.place }, {
    type: 'reply', facts: readTag(hidden), present: scene ? scene.present : game.present, place, time: scene?.time || '',
    user: you, reply: beats.map(b => b.text || (b.say && `${b.who}: "${b.say}"`)).filter(Boolean).join('\n'),
    card: story.card.description, idle_h: (Date.now() - new Date(save.at)) / 3600000 || 0
  }).state
  state.missing = !hidden
  const done = beats.some(b => b.chapter)
  return {
    ...save, at: new Date().toISOString(), place, game: state,
    chapter: done ? Math.min(save.chapter + 1, story.plan?.chapters?.length ?? save.chapter + 1) : save.chapter,
    turns: [...save.turns, { you, beats, game: hidden.replace(/ \| $/, ''), ...roll && { roll } }]
  }
}

/** The engine's own questions (who somebody is, a recap). Asked beside the play, so nobody waits for them. */
export async function askEngine(game, { ai, fetch, signal }) {
  const got = await Promise.all(Object.entries(game.pending).map(async ([id, { ask: q }]) => {
    try {
      const messages = [{ role: 'system', content: q.system }, { role: 'user', content: q.prompt }]
      return { type: 'answer', ask: id, text: await askAll({ ...ai, maxTokens: q.max }, messages, { fetch, signal }) }
    } catch (error) {
      if (!(error instanceof AiError)) throw error  // stays in game.pending and is asked again after the next turn
    }
  }))
  return got.filter(Boolean)
}

/** Put the answers into the newest state: the player may have played on meanwhile. */
export const applyAnswers = (game, answers, onNotice) => answers.reduce((g, a) => {
  const got = step(g, a)
  got.notices.forEach(n => onNotice?.(n))
  return got.state
}, game)

// Who sounds how, and which engine says a line: Qwen (shell/qwen.js) on the card, Kokoro (shell/voice.js) on the processor.
// The build plan, "The voice contract".
import { createHash } from 'node:crypto'
import { existsSync } from 'node:fs'
import { mkdir, readdir, rm, stat, utimes } from 'node:fs/promises'
import { join } from 'node:path'
import { soundsUnderage, isPlayer } from '../../extension/engine/text.js'
import { openQwen } from './qwen.js'
import { cast as kokoroCast, VOICES } from './voice.js'
import { Told } from './play.js'

const KEPT = 500e6, QUIET = 90_000
const ENGINES = ['qwen', 'kokoro', 'off']
const SILENCE = { url: null, by: null }
const SPEAKERS = {
  female: { serena: 'warm, gentle young woman', sohee: 'soft, full of feeling', vivian: 'bright, a little sharp', ono_anna: 'light and playful' },
  male: { ryan: 'lively, strong', aiden: 'clear, sunny', eric: 'spirited, slightly husky', dylan: 'young, easy, natural', uncle_fu: 'older, low and mellow' }
}
const QWEN = Object.values(SPEAKERS).flatMap(g => Object.entries(g).map(([id, about]) => ({ id, about })))
const KOKORO = Object.entries(VOICES).flatMap(([gender, ids]) => ids.map(id =>
  ({ id, about: `${gender}, ${id[0] === 'b' ? 'British' : 'American'}: ${id.slice(3)}` })))
const MOODS = {
  admiration: 'full of admiration', amusement: 'amused, a smile in the voice', anger: 'angry, sharp', annoyance: 'annoyed, curt',
  caring: 'gentle and caring', confusion: 'confused, unsure', curiosity: 'curious', desire: 'low and longing', disappointment: 'disappointed, flat',
  embarrassment: 'embarrassed, halting', excitement: 'excited, quick', fear: 'afraid, tense', gratitude: 'grateful, warm', grief: 'grieving, breaking',
  joy: 'happy, bright', love: 'tender', nervousness: 'nervous, hesitant', relief: 'relieved', remorse: 'sorry, quiet', sadness: 'sad, quiet',
  surprise: 'surprised'
}
// Safeguard (user rule): adults only, so a description that asks for a childish voice is not used.
export const childish = text => /child|\bkid|little (girl|boy)|\bloli|teen|school/i.test(text) || soundsUnderage(text)

const first = name => String(name || '').toLowerCase().split(/\s+/)[0]

/** The words only: no *actions*, brackets or emoji. '' when nothing is left to say. */
export function words(text) {
  const got = String(text || '').replace(/\*[^*]*\*|\([^)]*\)|\[[^\]]*\]|\{[^}]*\}|<[^>]*>/g, ' ')
    .replace(/[\p{Extended_Pictographic}\u{FE0F}\u{200D}*_~#]/gu, '').replace(/\s+/g, ' ').trim().slice(0, 600)
  return /[\p{L}\p{N}]/u.test(got) ? got : ''
}

/** The oldest sounds go when the folder holds more than `max` bytes. */
export async function prune(dir, max = KEPT) {
  const files = []
  for (const name of await readdir(dir).catch(() => [])) {
    if (!/\.wav(\.tmp)?$/.test(name)) continue
    const info = await stat(join(dir, name)).catch(() => null)
    if (info) files.push({ file: join(dir, name), size: info.size, at: info.mtimeMs })
  }
  let size = 0
  for (const f of files.sort((a, b) => b.at - a.at)) {
    size += f.size
    if (size > max) await rm(f.file, { force: true })
  }
}

function genderOf(text) {
  const count = re => (String(text).match(re) || []).length
  const she = count(/\b(she|her|hers|woman|female)\b/gi), he = count(/\b(he|him|his|man|male)\b/gi)
  return she > he ? 'female' : he > she ? 'male' : ''
}

/** What the story itself calls them: narration that names only this person, or follows their words, and the premise. */
export function toldOf(story, save, name) {
  const me = first(name)
  const others = (story.plan?.cast || []).map(c => first(c.name)).filter(n => n !== me)
  const names = (text, n) => new RegExp(`(?<![\\p{L}])${n.replace(/[^\p{L}\p{N}]/gu, '.')}(?![\\p{L}])`, 'iu').test(text)
  const alone = text => names(text, me) && !others.some(n => names(text, n))
  const beats = save.turns.flatMap(t => t.beats)
  const said = beats.filter((b, i) => b.text && (alone(b.text) || (first(beats[i - 1]?.who) === me && !others.some(n => names(b.text, n))))).map(b => b.text)
  const planned = String(story.plan?.premise || '').split(/(?<=[.!?])\s+/).filter(alone)
  return [...planned, ...said].join(' ')
}

/** Name, gender, age and a few words about the voice: from the plan, the looks, or the card. */
function profile(story, save, name) {
  if (!name) return { name: '', gender: 'female', how: 'A calm storyteller.' }
  const planned = story.plan?.cast?.find(c => first(c.name) === first(name))
  const main = planned ? planned.main : first(name) === first(story.card.name)
  const known = planned || save.looks?.[first(name)] || {}
  const gender = known.gender || genderOf(main ? `${story.card.description}\n${story.card.personality}` : `${known.role}. ${known.look}`) || genderOf(toldOf(story, save, name))
  const age = known.age
  const who = `${age >= 50 ? 'An older' : age >= 30 || !age ? 'A grown' : 'A young adult'} ${{ female: 'woman', male: 'man' }[gender] || 'person'}`
  const own = known.voice && !childish(known.voice) ? known.voice : ''
  const role = known.role && !childish(known.role) ? `, ${known.role}` : ''
  return { name, gender, age, how: own ? `${who}: ${own}.` : `${who}${role}.` }
}

/** The Qwen speaker of their gender that the story has used least. */
function freeSpeaker(voices, { name, gender }) {
  const pool = Object.keys(SPEAKERS[gender] || { ...SPEAKERS.female, ...SPEAKERS.male })
  const used = id => Object.values(voices).filter(v => v.qwen === id).length
  const start = createHash('sha1').update(first(name)).digest()[0]
  const turned = pool.map((_, i) => pool[(start + i) % pool.length])
  return turned.sort((a, b) => used(a) - used(b))[0]
}

/**
 * `current()` -> the open story { story, save, turn, isChild(name) } or null. `changeStory(id, fn)` writes story.json.
 * `python`, `script`, `home` (Qwen's usual folder) and `kokoro` are left out where there is nothing to run.
 */
export function openSpeech({ dir, kokoro, python, script, home, spawn, settings, current, changeStory, address }) {
  let cfg = { qwen: home && existsSync(home) ? home : '' }
  const qwen = openQwen({ python, script, spawn, folder: () => cfg.qwen })
  let away = false           // the painter has the card
  let making = Promise.resolve()
  let line = Promise.resolve()  // one line after the other, in the order asked
  let generation = 0, made = 0, spoke = 0, main = ''
  const engines = new Map()  // turn -> engine: nobody changes voice in the middle of a turn

  const kokoroReady = () => !!kokoro?.ready()

  async function voice() {
    const kept = (await settings()).voice || {}
    cfg = { qwen: kept.qwen || (home && existsSync(home) ? home : '') }
    main = kept.engine || (qwen.available() ? 'qwen' : 'kokoro')
    return { engine: main, narrator: !!kept.narrator, volume: kept.volume ?? 0.9, qwen: cfg.qwen, ready: qwen.available() || kokoroReady() }
  }

  /** Starts or stops Qwen to match the settings, the card and whether a story is open. */
  async function refresh() {
    const { engine } = await voice()
    if (engine !== 'qwen') await qwen.stop()
    else if (!away && current()) qwen.start()
  }

  function choose(turn, engine) {
    const before = engines.get(turn)
    const can = engine === 'qwen' && !away && qwen.available()
    let got
    if (before !== 'kokoro' && can && qwen.ready()) got = 'qwen'
    else if (kokoroReady()) got = 'kokoro'
    else got = can ? 'qwen' : null  // no stand-in: wait for the model
    if (got) engines.set(turn, got)
    if (engines.size > 50) engines.delete(engines.keys().next().value)
    return got
  }

  /** The voices of these people, chosen for those who have none yet and kept in the story. */
  async function voicesFor(story, save, names) {
    let got = story.voices || {}
    if (names.every(n => got[first(n)]?.qwen)) return got
    await changeStory(story.id, fresh => {
      got = { ...fresh.voices }
      for (const name of names) {
        const key = first(name)
        if (!got[key]?.qwen) got[key] = { ...got[key], qwen: freeSpeaker(got, profile(story, save, name)) }
      }
      fresh.voices = got
    })
    return got
  }
  const kokoroVoice = (who, entry) => entry.kokoro ? { main: entry.kokoro, mix: entry.kokoro, share: 0, pitch: 1 }
    : kokoroCast(who.name || 'narrator', who)

  // Safeguard (user rule): whoever is a child, by the engine's mark or by age, has no voice.
  const child = (s, who) => !!who.name && (s.isChild(who.name) || Number(who.age) < 18)

  async function make(s, who, entry, text, mood, engine) {
    if (engine === 'qwen') {
      const how = [who.how, MOODS[mood] && `${MOODS[mood]}.`].filter(Boolean).join(' ')
      const file = join(dir, `${createHash('sha1').update(JSON.stringify(['qwen', text, entry.qwen, how])).digest('hex')}.wav`)
      if (existsSync(file)) return utimes(file, new Date(), new Date()).then(() => file, () => file)
      if (!away) {
        await mkdir(dir, { recursive: true })
        const speaking = qwen.say({ text, speaker: entry.qwen, how, out: file })
        making = speaking.catch(() => {})
        if (await speaking) return file
      }
      return null
    }
    return kokoro.say({ text, voice: kokoroVoice(who, entry), mood })
  }

  async function speak({ who: name = '', text, mood = 'neutral' }, gen) {
    const set = await voice()
    const s = current()
    const said = words(text)
    if (gen !== generation || set.engine === 'off' || !s || !said || (!name && !set.narrator) || isPlayer(s.save.game, name)) return SILENCE
    const who = profile(s.story, s.save, String(name))
    if (child(s, who)) return SILENCE
    const entry = (await voicesFor(s.story, s.save, [who.name]))[first(who.name)]
    if (entry.silent) return SILENCE
    let by = choose(s.turn, set.engine)
    if (!by) return SILENCE
    let file = await make(s, who, entry, said, mood, by)
    if (!file && by === 'qwen' && kokoroReady()) {
      engines.set(s.turn, by = 'kokoro')
      file = await make(s, who, entry, said, mood, by)
    }
    if (file && ++made % 20 === 1) prune(dir).catch(() => {})
    const url = address(file)
    return url ? { url, by } : SILENCE
  }

  // The place in the line is taken at once, so that lines are made in the order asked.
  function say(args) {
    spoke = Date.now()
    const gen = generation
    const done = line.then(() => speak(args || {}, gen))
    line = done.catch(() => {})
    return done
  }

  /** Everyone the player has met in the open story. */
  async function voices() {
    const s = current()
    if (!s) throw new Told('No story is open.')
    const set = await voice()
    const by = set.engine === 'qwen' && qwen.available() ? 'qwen' : set.engine !== 'off' && kokoroReady() ? 'kokoro' : null
    const met = new Map()
    for (const b of s.save.turns.flatMap(t => t.beats))
      for (const name of b.scene?.present || (b.who ? [b.who] : []))
        if (!met.has(first(name)) && !isPlayer(s.save.game, name) && !child(s, profile(s.story, s.save, name))) met.set(first(name), name)
    const kept = await voicesFor(s.story, s.save, [...met.values()])
    return {
      people: [...met].map(([key, name]) => {
        const entry = kept[key]
        const speaker = entry.silent ? '' : by === 'kokoro' ? kokoroVoice(profile(s.story, s.save, name), entry).main : entry.qwen
        return { name, speaker, by }
      }),
      speakers: by === 'kokoro' ? KOKORO : QWEN
    }
  }

  async function setVoice(name, speaker) {
    const s = current()
    if (!s) throw new Told('No story is open.')
    const kind = speaker === '' ? 'silent' : QWEN.some(v => v.id === speaker) ? 'qwen' : KOKORO.some(v => v.id === speaker) ? 'kokoro' : null
    if (!kind || !first(name)) throw new Told('There is no such voice.')
    await changeStory(s.story.id, fresh => {
      const entry = fresh.voices?.[first(name)]
      fresh.voices = { ...fresh.voices, [first(name)]: { ...entry, silent: kind === 'silent', ...kind !== 'silent' && { [kind]: speaker } } }
      s.story.voices = fresh.voices
    })
    return {}
  }

  const hush = () => { generation++ }

  return {
    say, voices, setVoice, hush, voice, refresh,
    /** Nobody has spoken for a while: the player is away or reads slowly. Where Qwen does not speak it is always calm. */
    calm: () => main !== 'qwen' || !qwen.available() || Date.now() - spoke > QUIET,
    /** A story opens: Qwen gets the time to load before anything is painted ahead. */
    open() {
      spoke = Date.now()
      return refresh()
    },
    /** Back on the shelf: the card is given back. */
    leave() {
      hush()
      engines.clear()
      return qwen.stop()
    },
    /** The painter wants the card: the line being made is finished first. */
    async before() {
      away = true
      await making
      await qwen.stop()
    },
    after() {
      away = false
      refresh().catch(error => console.error('voice:', error.code || error.name))
    },
    close: () => { hush(); qwen.stop() }
  }
}

/** What setSettings keeps of `part.voice`. */
export function keptVoice(old, part = {}) {
  const kept = { ...old }
  if (ENGINES.includes(part.engine)) kept.engine = part.engine
  if (typeof part.narrator === 'boolean') kept.narrator = part.narrator
  if (Number.isFinite(part.volume)) kept.volume = Math.min(1, Math.max(0, part.volume))
  if (typeof part.qwen === 'string') kept.qwen = part.qwen.trim()
  return kept
}

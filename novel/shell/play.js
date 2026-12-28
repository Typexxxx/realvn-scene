// The open story behind the play screen: one story at a time, one thing at a time in it. Plain Node.
// The build plan, "The play contract", says what each call returns.
import { randomUUID } from 'node:crypto'
import { view, step } from '../../extension/engine/index.js'
import { chance } from '../../extension/engine/dice.js'
import { soundsUnderage } from '../../extension/engine/text.js'
import { playTurn, askEngine, applyAnswers } from '../core/play.js'
import { askAll, AiError } from '../core/ai.js'
import { openGuesser } from '../core/guess.js'
import { pages, act, tell, hear } from '../core/features/index.js'

/** An error whose message is meant for the player. */
export class Told extends Error {}

const BACK_MAX = 10
const LOOK_AGAIN = 3  // turns before a look that could not be had is asked for again
const AWAY_H = 6      // hours after which a story opens with a recap
// what is on the player: the engine has only the word, so these say whether it is welcome
const GOOD = /^(happy|rested|calm|confident|inspired|energi[sz]ed|refreshed|lucky|proud|relaxed|warm|fed|healthy|cheerful|focused|content|excited|hopeful|well.?rested)\b/i
const BAD = /^(tired|exhausted|hurt|injured|wounded|sick|ill|drunk|hungover|hungry|thirsty|sad|angry|afraid|scared|nervous|anxious|cold|wet|dizzy|sore|bleeding|poisoned|cursed|stressed|embarrassed|sleepy|weak|bruised|lonely)\b/i
/** The story's own game settings over those of a save. */
export const tuned = (game, story) => story.game ? { ...game, settings: { ...game.settings, ...story.game } } : game
const first = name => String(name || '').toLowerCase().split(/\s+/)[0]
const beatsOf = turns => turns.flatMap(t => t.beats)
const spoken = beats => beats.map(b => b.text || b.say).filter(Boolean).slice(-3).join(' ')
const loadLooks = async (...args) => (await import('../core/looks.js')).describe(...args)

// What a rewind puts back.
const snapshot = ({ turns, game, world, place, chapter, began, scene, notices }) =>
  ({ n: turns.length, game, world, place, chapter, began, scene, notices })

export function openPlay({ store, painter, looker, canPaint, aiOf, fetch, emit, address, child, person, roomArgs, cardOf = () => null,
  remember, guesses, describe = loadLooks, onOpen, onLeave }) {
  const guesser = openGuesser(guesses)
  let open = null  // the open story
  let line = Promise.resolve()  // opening and leaving, one after the other
  let writes = Promise.resolve()

  const inLine = fn => {
    const done = line.then(fn)
    line = done.catch(() => {})
    return done
  }
  const asNotice = (kind, text) => ({ id: randomUUID(), kind, text })

  const here = () => {
    if (!open) throw new Told('No story is open.')
    return open
  }
  const free = () => {
    const s = here()
    if (s.job) throw new Told('The story is still being written.')
    return s
  }

  async function refresh(s) {
    const story = await store.story(s.storyId)
    if (!story || story.broken) throw new Told('That story cannot be opened.')
    const all = await store.settings()
    s.story = { ...story, settings: { ...story.settings, off: [...new Set([...all.off || [], ...story.settings?.off || []])] } }
    if (s.save.game) s.save = { ...s.save, game: tuned(s.save.game, story) }
  }

  /** A named save is being played on: an autosave with turns it lacks is kept before it is written over. */
  async function beforeLoading(s) {
    if (!s.loaded) return
    const run = s.loaded.run
    const auto = await store.save(s.storyId, run)
    if (auto && !auto.broken && auto.turns.some((t, i) => JSON.stringify(t) !== JSON.stringify(s.loaded.turns[i])))
      await store.putSave({ ...auto, id: `before-${run}-${Date.now()}`, run, name: 'Before loading' })
    s.loaded = null
  }

  /** The autosave. Never before the player has done something: only looking at a named save changes nothing. */
  function keep(s) {
    if (!s.touched) return writes
    const save = s.save
    writes = writes.then(async () => {
      await beforeLoading(s)
      await store.putSave(save)
    }).then(() => { s.unsaved = false }, error => {
      console.error('save:', error.code || error.name)
      if (!s.unsaved) s.save.notices = [...s.save.notices || [], asNotice('save', 'The game could not be saved. Check your disk.')]
      s.unsaved = true
    })
    return writes
  }

  const isChild = (s, name) => (first(name) === first(s.story.card.name) && child(s.story)) ||
    Object.values(s.save.game.people || {}).some(p => p.child && first(p.name) === first(name))
  const chapters = s => s.story.plan?.chapters || []
  const justBegan = s => {
    const { chapter, began, turns } = s.save
    return chapter ? chapter < chapters(s).length && turns.length === began : turns.length <= 1
  }

  /** The big picture of a chapter's beginning, as painter.scene takes it. */
  function sceneArgs(s, at, chapter, situation) {
    const { story, save } = s
    const main = story.plan?.cast?.find(c => c.main) || person(story)
    const place = story.plan?.places?.find(p => p.name === at.place)
    return {
      id: chapter ? `${story.id}/${save.run}/${chapter}` : `${story.id}/0`,
      person: main, place: at.place, look: place?.look, genre: story.plan?.genre, time: at.time, situation,
      child: [main.name, ...at.present || []].some(n => isChild(s, n))
    }
  }
  // Safeguard: what painter.scene would refuse is not asked for, so the screen does not wait for it.
  const paintable = (s, a) => !a.child && !isChild(s, a.person.name) && !(Number(a.person.age) < 18) &&
    ![a.person.look, a.person.role, a.place, a.look, a.situation].some(soundsUnderage)

  function openingScene(s) {
    const { save, story } = s
    if (save.scene || save.chapter || save.turns.length > 1) return
    const at = beatsOf(save.turns).find(b => b.scene)?.scene || story.plan?.opening
    if (at?.place) s.save = { ...save, scene: { chapter: 0, args: sceneArgs(s, at, 0, story.plan?.opening?.situation || spoken(beatsOf(save.turns))) } }
  }

  /** What has to be painted for a beat. */
  function want(s, b) {
    const { rooms, people } = s.wanted
    const add = (name, mood) => {
      const moods = people.get(name) || new Set()
      if (mood && mood !== 'neutral') moods.add(mood)
      people.set(name, moods)
    }
    if (b.scene) {
      const { place, kind, time, present } = b.scene
      const key = `${place}|${time}`
      rooms.delete(key)  // the newest is asked last, so that the painter takes it first
      rooms.set(key, { place, kind, time })
      present.forEach(n => add(n))
    } else if (b.who) add(b.who, b.mood)
  }
  function wantLast(s) {
    s.wanted = { rooms: new Map(), people: new Map() }
    const last = s.save.turns.at(-1)?.beats || []
    const before = beatsOf(s.save.turns).findLast(x => x.scene)
    if (before && !last.includes(before)) want(s, before)
    last.forEach(b => want(s, b))
  }

  /** The person to paint under this name, or null while nobody knows what they look like. */
  function who(s, name) {
    const { story, save } = s
    const cast = story.plan?.cast?.find(c => first(c.name) === first(name))
    if (cast) return cast
    if (first(name) === first(story.card.name)) return story.source?.kind === 'chat' ? null : person(story)
    const known = save.looks?.[first(name)]
    if (!known) lookUp(s, name)
    return known || null
  }

  function lookUp(s, name) {
    const key = first(name), turns = s.save.turns.length
    if (turns < s.looked.get(key) + LOOK_AGAIN) return
    s.looked.set(key, turns)
    const { epoch } = s
    ;(async () => {
      const got = await describe(s.story, s.save, name, { ai: await aiOf(), fetch })
      if (got) later(s, epoch, () => { s.save = { ...s.save, looks: { ...s.save.looks, [key]: got } } })
    })().catch(error => console.error('looks:', error.code || error.name))
  }

  async function art(s) {
    const painting = await painter()
    const { story, save } = s
    const shown = [], barred = []
    const rooms = {}, people = {}
    for (const [key, at] of s.wanted.rooms) {
      const args = roomArgs(story, at.place, at.kind, at.time)
      const url = address(painting.room(args))
      if (url) rooms[key] = url
      shown.push({ kind: 'room', name: at.place, args })
    }
    for (const [name, moods] of s.wanted.people) {
      // Safeguard: whoever the engine marks as a child gets no picture, not even one painted before.
      if (isChild(s, name)) { barred.push(first(name)); continue }
      const known = who(s, name)
      if (!known) continue
      const sprite = mood => painting.sprite({ person: known, mood, child: false })
      const base = sprite()
      shown.push({ kind: 'person', name, args: { person: known, child: false } })
      const neutral = address(base)
      if (!neutral) continue
      people[name] = { neutral }
      for (const mood of moods) {
        const file = sprite(mood)
        if (file && file !== base && address(file)) people[name][mood] = address(file)
      }
    }
    let scene = null, scenePending = false
    const big = save.scene?.chapter === save.chapter ? save.scene.args : s.live
    const comfy = painting.state?.().comfy || 'ok'
    if (big && paintable(s, big)) {
      const ask = canPaint && justBegan(s)
      const from = ask ? painting : looker
      const file = await from.scene?.(big)
      scene = address(file)
      scenePending = !scene && file !== false && ask && !!from.scene && comfy !== 'closed'
      shown.push({ kind: 'scene', name: big.place, args: big })
    }
    remember(story.id, shown, barred).catch(error => console.error('gallery:', error.code || error.name))
    const state = painting.state?.() || {}
    const queue = { now: state.painting || null, name: state.name || '', waiting: state.waiting || 0, comfy: ['busy', 'closed'].includes(state.comfy) ? state.comfy : 'ok' }  // a refused key is said by art.comfy
    return { scene, scenePending, rooms, people, comfy, queue, card: cardOf(story) }
  }

  // Pictures asked while a beat plays or a painting finishes: one after the other.
  let showing = Promise.resolve()
  function show(s) {
    showing = showing.then(async () => {
      if (s !== open) return
      const got = await art(s)
      const text = JSON.stringify(got)
      if (s === open && text !== s.shown) {
        s.shown = text
        emit('art', got)
      }
    }).catch(error => console.error('art:', error.code || error.name))
    return showing
  }

  async function play(s) {
    const got = await art(s)
    const { story, save } = s
    const of = chapters(s).length
    const at = Math.min(save.chapter, Math.max(0, of - 1))
    const seen = view(save.game)
    const last = save.turns.at(-1)
    // keyed by the choice's place among the choices, starting at 1
    const odds = {}
    if (seen.odds) (last?.beats || []).filter(b => b.choice).forEach((b, i) => {
      if (b.stat) odds[i + 1] = { stat: b.stat, chance: chance(save.game, b.stat, b.level) }
    })
    return {
      storyId: story.id, saveId: save.id, title: story.title, premise: story.plan?.premise || '', setting: story.plan?.setting || '', player: save.game.player, name: story.card.name,
      chapter: { no: of ? at + 1 : save.chapter + 1, of, title: chapters(s)[at]?.title || '', justBegan: justBegan(s), ...of && save.chapter >= of && { done: true } },
      turns: save.turns.map(({ you, beats }) => ({ you, beats })),
      writing: !!s.job, art: got,
      now: seen.now && { ...seen.now, roll: last?.roll || seen.now.roll },
      odds, notices: save.notices || [], pages: pages(story, save), canRewind: !s.job && !!save.back?.length,
      canRewindTo: s.job ? [] : (save.back || []).map(b => b.n),
      statuses: (seen.statuses || []).filter(x => x.who === 'You')
        .map(x => ({ name: x.text, note: x.left, good: GOOD.test(x.text) ? true : BAD.test(x.text) ? false : null })),
      recap: recapOf(s), dice: save.game.settings?.game !== false
    }
  }

  function recapOf({ away, save }) {
    if (!away) return null
    const written = save.game.recap !== away.was && save.game.recap
    const text = written || beatsOf(save.turns).filter(b => b.text).slice(-2).map(b => b.text).join(' ') || save.game.recap
    return text ? { text, days: away.days } : null
  }

  /** Last played long ago: a recap is owed, and the engine is asked to write one for the reader. */
  async function welcome(s) {
    const hours = (Date.now() - new Date(s.save.at)) / 3600000
    // an opening alone needs no recap; view() has none where the story keeps none
    if (!(hours > AWAY_H) || s.save.turns.length < 2 || view(s.save.game).recap === null) return
    s.away = { days: Math.floor(hours / 24), was: s.save.game.recap }
    const reply = beatsOf(s.save.turns.slice(-3)).map(b => b.text || (b.say && `${b.who}: "${b.say}"`)).filter(Boolean).join('\n')
    s.save = { ...s.save, game: step(s.save.game, { type: 'act', act: 'recap', reply }).state }
    s.asked = true
  }

  /** Something that arrived in the background. It waits while a turn is written, and is dropped after a rewind. */
  function later(s, epoch, apply) {
    if (s !== open || epoch !== s.epoch) return
    if (s.job) return void s.waiting.push(() => later(s, epoch, apply))
    apply()
    keep(s).then(async () => {
      if (s !== open) return
      emit('play', await play(s))
      show(s)
    }).catch(error => console.error('play:', error.code || error.name))
  }

  function questions(s, ai) {
    const { epoch, asking } = s
    const pending = Object.entries(s.save.game.pending || {}).filter(([id]) => !asking.has(id))
    if (!pending.length) return
    pending.forEach(([id]) => asking.add(id))
    askEngine({ pending: Object.fromEntries(pending) }, { ai, fetch, signal: s.gone.signal })
      .finally(() => pending.forEach(([id]) => asking.delete(id)))
      .then(answers => answers.length && later(s, epoch, () => {
        const notices = []
        // the recap is shown as one, not as a corner note
        const game = applyAnswers(s.save.game, answers, n => n.kind === 'recap' || notices.push(n))
        s.save = { ...s.save, game, notices: [...s.save.notices || [], ...notices] }
      }))
      .catch(error => { if (!s.gone.signal.aborted) console.error('engine:', error.code || error.name) })
  }

  /** One thing at a time: `work(signal)` runs as the story's job. */
  function job(s, work) {
    const stop = new AbortController()
    const mine = s.job = { stop }
    const done = (async () => {
      try {
        return await work(stop.signal)
      } finally {
        s.job = null
        s.live = null
        s.waiting.splice(0).forEach(go => go())
      }
    })()
    mine.done = done.catch(() => {})
    return done
  }

  async function write(s, you, signal) {
    await refresh(s)
    const ai = await aiOf()
    const { story } = s
    const before = s.save
    const notices = []
    let next
    try {
      next = await playTurn({
        // the recap for this break was already asked: the engine need not ask again
        story, save: s.asked ? { ...before, at: new Date().toISOString() } : before, you, ai, fetch, signal, note: tell(story, before),
        onSent: messages => { s.peek = { sent: messages.slice(-2).map(m => m.content).join('\n\n'), answer: '' } },
        onRaw: piece => { s.peek.answer += piece },
        onNotice: n => notices.push(n),
        onBeat: beat => {
          emit('beat', { beat })
          if (beat.scene && !before.turns.length && !s.live) s.live = sceneArgs(s, beat.scene, 0, story.plan?.opening?.situation || '')
          if (beat.scene || beat.who) {
            want(s, beat)
            show(s)
          }
        }
      })
    } catch (error) {
      if (signal.aborted) return false  // stopped before anything could be read: the turn never happened
      throw error
    }
    const turn = next.turns.at(-1)
    try {
      const heard = hear(story, next, turn.game, next.game.mins - before.game.mins)
      next = heard.save
      notices.push(...heard.notices.map(n => typeof n === 'string' ? asNotice('story', n) : n))
    } catch (error) {
      console.error('features:', error.message)
    }
    next = { ...next, notices, back: before.turns.length ? [...before.back || [], snapshot(before)].slice(-BACK_MAX) : [] }
    s.save = next
    s.away = null
    s.asked = false
    s.touched = true
    learn(s, turn.beats)
    if (next.chapter > before.chapter) {
      next.began = next.turns.length
      const at = beatsOf(next.turns).findLast(b => b.scene)?.scene
      if (at && next.chapter < chapters(s).length) next.scene = { chapter: next.chapter, args: sceneArgs(s, at, next.chapter, spoken(turn.beats)) }
    } else openingScene(s)
    await keep(s)
    return true
  }

  // What the guesser keeps books by.
  const genreOf = s => s.story.plan?.setting || s.story.plan?.genre
  function learn(s, beats) {
    for (const kind of beats.map(b => b.scene?.kind?.toLowerCase())) {
      if (!kind || s.used.has(kind)) continue
      s.used.add(kind)
      try { guesser.used({ genre: genreOf(s), kind }) } catch (error) { console.error('guess:', error.code || error.name) }
    }
  }

  async function guess(s) {
    const next = s.save.turns.at(-1).beats.flatMap(b => b.next || [])
    if (!next.length) return
    const { plan } = s.story
    const scenes = beatsOf(s.save.turns).flatMap(b => b.scene ? [b.scene] : [])
    const likely = guesser.likely({ genre: genreOf(s), plan, next, seen: scenes.map(x => x.kind) })
    likely.forEach(g => s.guessed.add(g.kind))
    const time = scenes.at(-1)?.time || ''
    ;(await painter()).ahead?.(likely.map(g => ({ kind: g.kind, look: g.look, place: g.place || g.kind, genre: plan?.genre, time })))
  }

  async function turn(s, text) {
    const you = typeof text === 'string' ? text.trim() : ''
    const wrote = await job(s, signal => write(s, you, signal))
    if (wrote && s === open) {
      guess(s).catch(error => console.error('guess:', error.code || error.name))
      questions(s, await aiOf())
    }
    const got = await play(s)
    if (s === open) show(s)
    return got
  }

  async function close() {
    const s = open
    if (!s) return
    s.job?.stop.abort()
    await s.job?.done
    if (s.unsaved) keep(s)
    await writes
    s.gone.abort()
    open = null
    try {
      if (s.guessed.size) guesser.closeStory({ genre: genreOf(s), guessed: [...s.guessed], used: [...s.used] })
    } catch (error) {
      console.error('guess:', error.code || error.name)
    }
  }

  async function goBack(s, at) {
    const { n, ...was } = s.save.back[at]
    s.save = { ...s.save, ...was, at: new Date().toISOString(), turns: s.save.turns.slice(0, n), back: s.save.back.slice(0, at) }
    s.save.game = tuned(s.save.game, s.story)
    s.epoch++
    s.waiting = []
    s.asking = new Set()
    s.looked = new Map()
    s.away = null
    s.touched = true
    wantLast(s)
    await keep(s)
    return play(s)
  }

  const calls = {
    async play(storyId, saveId) {
      open?.job?.stop.abort()
      const s = await inLine(async () => {
        await close()
        const save = await store.save(storyId, saveId)
        if (!save || save.broken) throw new Told('That save cannot be opened.')
        const run = save.run || save.id
        const s = {
          storyId, save: { ...save, run, id: run }, epoch: 0, touched: false, job: null, waiting: [],
          asking: new Set(), looked: new Map(), used: new Set(), guessed: new Set(), gone: new AbortController(),
          loaded: save.id === run ? null : { run, turns: save.turns },
          peek: { sent: '', answer: '' }, away: null, asked: false
        }
        await refresh(s)
        await welcome(s)
        openingScene(s)
        wantLast(s)
        open = s
        onOpen?.()
        return s
      })
      if (s !== open) throw new Told('Another story was opened meanwhile.')
      // a card without a greeting: the writer opens the story
      if (!s.save.turns.length) return turn(s, '')
      const got = await play(s)
      if (s.asked) questions(s, await aiOf())
      return got
    },
    async turn(text) {
      return turn(free(), text)
    },
    async stop() {
      const s = here()
      s.job?.stop.abort()
      await s.job?.done
      return play(s)
    },
    async act(key, action) {
      const s = free()
      const got = await job(s, async signal => {
        await refresh(s)
        const ai = await aiOf()
        const askAi = ({ system, prompt, max }) =>
          askAll({ ...ai, maxTokens: max }, [{ role: 'system', content: system }, { role: 'user', content: prompt }], { fetch, signal })
        const got = await act(s.story, s.save, key, action, { askAi })
        if (!got.error && got.save !== s.save) {
          s.save = { ...got.save, notices: got.notices.map(n => asNotice(key, n)) }
          s.touched = true
          await keep(s)
        }
        return got
      })
      if (got.error) throw new Told(got.error)
      return { play: await play(s), notices: got.notices, turn: got.turn }
    },
    async saveAs(name) {
      const s = free()
      const saveId = randomUUID()
      const label = String(name || '').trim().slice(0, 60) || s.save.name
      await store.putSave({ ...s.save, id: saveId, name: label, at: new Date().toISOString() })
      return { saveId }
    },
    async rewind() {
      const s = free()
      await refresh(s)
      if (!s.save.back?.length) throw new Told('There is nothing to take back.')
      return goBack(s, s.save.back.length - 1)
    },
    async rewindTo(turnNo) {
      const s = free()
      await refresh(s)
      const at = (s.save.back || []).findIndex(b => b.n === turnNo)
      if (at < 0) throw new Told('The story cannot go back that far.')
      await writes
      await store.putSave({ ...s.save, id: `back-${s.save.run}-${Date.now()}`, name: 'Before going back' })
      return goBack(s, at)
    },
    async peek() {
      return { ...here().peek }
    },
    async leave() {
      open?.job?.stop.abort()
      await inLine(close)
      await onLeave?.()
      return {}
    }
  }

  // Nothing is thrown at the page: it gets a sentence.
  const safe = fn => async (...args) => {
    try {
      return await fn(...args)
    } catch (error) {
      if (error instanceof Told || error instanceof AiError) return { error: error.message }
      console.error('vn:', error.code || error.name)
      return { error: 'Something went wrong. Try again.' }
    }
  }
  return {
    ...Object.fromEntries(Object.entries(calls).map(([name, fn]) => [name, safe(fn)])),
    has: storyId => open?.storyId === storyId,
    /** The open story, for the voices. `turn` names the one on screen or being written. */
    current: () => {
      const s = open
      return s && {
        story: s.story, save: s.save, turn: `${s.save.id}:${s.save.turns.length + (s.job ? 1 : 0)}`,
        isChild: name => isChild(s, name)
      }
    },
    /** The story's game settings were changed. */
    async retune(storyId) {
      const s = open
      if (s?.storyId !== storyId) return
      await refresh(s)
      emit('play', await play(s))
    },
    /** A picture is ready. */
    ready: () => open ? show(open) : Promise.resolve()
  }
}

// What the window offers the page (window.vn), in plain Node so that it can be tested.
import { createHash, randomUUID } from 'node:crypto'
import { existsSync } from 'node:fs'
import { mkdir, rename, copyFile, constants } from 'node:fs/promises'
import { join, resolve, relative, sep, parse } from 'node:path'
import { soundsUnderage } from '../../extension/engine/text.js'
import { SETTINGS } from '../../extension/engine/index.js'
import { defaults, preset, setSetting } from '../../extension/engine/settings.js'
import { readCard, readChat, ImportError } from '../core/import.js'
import { openStore } from '../core/store.js'
import { AiError } from '../core/ai.js'
import { fill } from '../core/writer.js'
import { startStory, asBeats } from '../core/play.js'
import { makePlan } from '../core/planner.js'
import { openPainter } from '../core/painter.js'
import { SERVICES } from '../core/images.js'
import { openPlay, Told, tuned } from './play.js'
import { openSpeech, keptVoice } from './speech.js'
import { openJanitor } from './janitor.js'

const URL_ROUTER = 'https://openrouter.ai/api/v1'
const COMFY = 'http://127.0.0.1:8188'

const LOOK = { size: 'normal', contrast: false, calm: false, shapes: false }
const first = name => String(name || '').toLowerCase().split(/\s+/)[0]
const cut = (s, max = 90) => s.length > max ? `${s.slice(0, max - 1).trimEnd()}…` : s
const beatsOf = save => (save?.turns || []).flatMap(t => t.beats)

// Made from the title, so a book never changes its look.
const COLOURS = ('#1d6b55 #8a2146 #3a3f8f #9a5a1c #1d7280 #4b49b3 #2f6fb5 #4a2a6b #a3261f #d3482f #33475b #0f5f8c #b5341e ' +
  '#c43c80 #5b4a34 #3d6b2e #8a2f5d #b85c12 #2b7d8f #262b45 #96283c #b87a0a #4d5a4a #b04a35 #6e1f6b #54606b ' +
  '#2f6b4d #2a2a38 #c84f30 #1b4f66 #c2255c #7a5b3a #287271 #b03a7a #3f5e9e #c0282d #59518f #8c6a14 #12706b ' +
  '#5f6386').split(' ')
function lookOf(title) {
  const hash = createHash('sha1').update(String(title)).digest()
  return { colour: COLOURS[hash[0] % COLOURS.length], lettering: hash[2] % 10 }
}

// Safeguard (user rule): a child gets no picture, so the card is read before there is a plan.
function isChild(card) {
  const text = [card.description, card.personality, card.scenario, card.firstMessage].join('\n')
  const name = first(card.name).replace(/[^\p{L}\p{N}]/gu, '')
  const age = name && text.match(new RegExp(`\\b${name}[^,.\\n]{0,30},\\s*(\\d{1,4}),`, 'i'))
  return soundsUnderage(text) || (!!age && Number(age[1]) < 18)
}

const mainOf = story => story.plan?.cast?.find(c => c.main)

/** `art` = { figure, face, card, room(save) }: addresses, or null. */
export function book(story, saves, art = {}) {
  const { card, plan, id } = story
  const broken = !!story.broken || !card
  const title = story.title || id
  const name = card?.name || title
  const main = broken ? null : mainOf(story)
  const kindOf = save => beatsOf(save).findLast(b => b.scene)?.scene.kind || plan?.places?.find(p => p.name === save.place)?.kind || ''

  const byRun = new Map()
  for (const s of saves.filter(s => !s.broken).sort((a, b) => String(b.at).localeCompare(String(a.at)))) {
    const run = s.run || s.id
    byRun.set(run, [...byRun.get(run) || [], s])
  }
  const chapters = (plan?.chapters || []).map(c => ({ title: c.title }))
  const runs = [...byRun].map(([run, list]) => ({
    id: run,
    chapter: list[0].chapter,
    state: chapters.length && list[0].chapter >= chapters.length ? 'finished' : 'reading',
    saves: list.map(s => ({ id: s.id, ...s.id !== run && s.name !== title && { name: s.name }, chapter: s.chapter, place: s.place, kind: kindOf(s), at: s.at, auto: s.id === run, room: art.room?.(s) ?? null }))
  }))

  const newest = [...byRun.values()][0]?.[0]
  const said = beatsOf(newest).findLast(b => b.who && first(b.who) === first(name))?.say
  const greeting = fill(card?.firstMessage, { name }, '')
  const description = fill(card?.description, { name }, '').trim()
  const narration = beatsOf(newest).filter(b => b.text).slice(-2).map(b => b.text).join(' ')

  return {
    id, title, name,
    age: main?.age ?? null,
    who: cut(main?.role || description.match(/^.*?[.!?](?=\s|$)/s)?.[0] || description),
    quote: cut(said || greeting.match(/["“]([^"“”]+)["”]/)?.[1] || ''),
    from: story.source?.file || '',
    created: story.created || '',
    broken,
    setting: { length: story.settings?.length || 'season', invent: story.settings?.invent || 'some' },
    planned: !!plan, world: plan?.setting || '',
    chapters,
    ...story.look || lookOf(title),
    game: { ...defaults(), ...story.game },
    art: { figure: art.figure ?? null, face: art.face ?? null, card: art.card ?? null },
    runs,
    last: newest ? {
      runId: newest.run || newest.id, saveId: newest.id, chapter: newest.chapter, place: newest.place, at: newest.at,
      recap: cut(newest.game?.recap || narration, 400), room: art.room?.(newest) ?? null
    } : null
  }
}

/** The file behind an app:// address, or null: only the page and the pictures are served. */
export function appFile(address, uiDir, dataDir) {
  let url, path
  try {
    url = new URL(address)
    path = decodeURIComponent(url.pathname).slice(1)
  } catch { return null }
  const root = url.host === 'ui' ? uiDir : url.host === 'data' ? dataDir : null
  if (!root || path.includes('\0')) return null
  const file = resolve(root, path)
  if (!file.startsWith(resolve(root) + sep)) return null
  const inside = relative(root, file).split(sep).join('/')
  return url.host === 'ui' || /^pictures\/.+\.(png|jpe?g|webp)$/i.test(inside) || /^voices\/[0-9a-f]{40}\.wav$/.test(inside) || /^stories\/[^/]+\/card\.png$/i.test(inside) ? file : null
}

const hostOf = address => {
  try {
    const url = new URL(address)
    return url.protocol === 'https:' ? url.hostname : ''
  } catch { return '' }
}

// Safeguard: the bridge's key goes to OpenRouter and nowhere else.
const isRouter = address => {
  try {
    const url = new URL(address)
    return url.protocol === 'https:' && url.hostname === 'openrouter.ai'
  } catch { return false }
}

export function openVn({ data, lock, config = {}, fetch = globalThis.fetch, noPaint = false, emit = () => {}, voice: tools = {}, janitor, janitorFixed, album }) {
  let session = null, speech = null
  const store = openStore(data)
  const pictures = join(data, 'pictures')
  const planning = new Map()
  const fallbacks = new Map()   // why a plan was made from the card alone, until the story starts
  // A stopped painter queues nothing, but still says where a finished picture is.
  const looker = openPainter({ dir: pictures })
  looker.stop()
  let painter = null, comfyAt = null
  const paint = async () => {
    if (noPaint) return looker
    const settings = await store.settings()
    const comfy = settings.comfy || COMFY, online = picturing(settings)
    const now = JSON.stringify([comfy, online])
    if (now !== comfyAt) {
      painter?.stop()
      painter = openPainter({ dir: pictures, fetch, comfy, online, onReady: () => { emit('library'); session.ready() }, onTrouble: () => session.ready(), onStart: () => session.ready(),
        // only ComfyUI shares the graphics card with the voice
        ...!online && { before: () => speech.before(), after: () => speech.after(), calm: () => speech.calm() } })
      comfyAt = now
    }
    return painter
  }

  const aiOf = (all, kind) => ({
    url: URL_ROUTER, model: config.model || 'deepseek/deepseek-v4.1-flash', temperature: 0.9, maxTokens: 1600, think: kind === 'plan', ...all[kind]
  })
  const keyOf = ai => ai.key ? lock.decrypt(ai.key) : (isRouter(ai.url) && config.openrouter_key) || ''
  // A key typed for one of the two serves the other too, but only at the very same address.
  const keyed = (all, kind) => {
    const ai = aiOf(all, kind), other = aiOf(all, kind === 'plan' ? 'write' : 'plan')
    return !ai.key && other.key && other.url === ai.url ? { ...ai, key: other.key } : ai
  }

  // Pictures are paid with the player's own key: one typed for them, or one typed for the writing at the same place.
  // Never the bridge's.
  const pictureKey = (all, name) => {
    const own = all.pictures?.[name]
    if (own?.key) return { key: lock.decrypt(own.key) }
    const same = ai => name === 'openai' ? ai.url === own?.url : hostOf(ai.url) === (name === 'runpod' ? 'api.runpod.ai' : hostOf(SERVICES[name].url))
    const ai = ['write', 'plan'].map(kind => aiOf(all, kind)).find(ai => ai.key && same(ai))
    return ai ? { key: lock.decrypt(ai.key), shared: true } : { key: '' }
  }
  /** The online picture service in use, or null for ComfyUI. */
  const picturing = all => {
    const name = all.pictures?.service
    if (!SERVICES[name]) return null
    const { url = '', model = '' } = all.pictures[name] || {}
    return { service: name, url, model, key: pictureKey(all, name).key, adult: !!all.pictures.adult }
  }
  const shownPictures = all => ({
    service: SERVICES[all.pictures?.service] ? all.pictures.service : 'comfy', adult: !!all.pictures?.adult,
    services: Object.fromEntries(Object.entries(SERVICES).map(([name, known]) => {
      const { url = '', model = known.model } = all.pictures?.[name] || {}
      const { key, shared } = pictureKey(all, name)
      return [name, { url, model, key: !!key, ...shared && { shared } }]
    }))
  })

  const address = file => file && existsSync(file) ? `app://data/${relative(data, file).split(sep).map(encodeURIComponent).join('/')}` : null

  const person = story => {
    const { name, description } = story.card
    const look = String(description || '').match(/^\W*(?:appearance|looks?)\s*[:=]\s*(.+)$/im)?.[1].trim() || ''
    return { name, look }
  }
  const sprite = (who, story) => {
    const child = isChild(story.card)
    const main = mainOf(story)
    return main ? who.sprite({ person: main, child }) : story.source?.kind === 'chat' ? null : who.sprite({ person: person(story), child })
  }
  const roomArgs = (story, placeName, kind, time) => {
    const place = story.plan?.places?.find(p => p.name === placeName)
    return { place: placeName, kind: kind || place?.kind, look: place?.look, genre: story.plan?.genre, time: time || story.plan?.opening?.time || '' }
  }

  const cardOf = story => story.card.art ? address(join(data, 'stories', story.id, 'card.png')) : null

  function artOf(story) {
    if (story.broken || !story.card) return {}
    const figure = address(sprite(looker, story) || (story.source?.kind !== 'chat' && looker.sprite({ person: person(story), child: isChild(story.card) })))
    const card = cardOf(story)
    return {
      figure, card, face: card || figure,
      room: save => {
        if (!story.plan || !save.place) return null
        const scene = beatsOf(save).findLast(b => b.scene)?.scene
        return address(looker.room(roomArgs(story, save.place, scene?.kind, scene?.time)))
      }
    }
  }

  // Pictures that exist on disk, of everything this story has asked for.
  function gallery(story, figure) {
    const barred = new Set(story.barred || [])
    const all = (story.pictures || []).map(p => {
      if (p.kind !== 'room' && barred.has(first(p.args.person?.name || p.name))) return null
      const url = address(looker[p.kind === 'person' ? 'sprite' : p.kind]?.(p.args))
      return url && { url, kind: p.kind, name: p.name }
    })
    if (figure && !barred.has(first(story.card.name))) all.unshift({ url: figure, kind: 'person', name: story.card.name })
    return [...new Map(all.filter(Boolean).map(p => [p.url, p])).values()]
  }

  // story.json is read and written from several places: one at a time.
  let line = Promise.resolve()
  const change = fn => {
    const done = line.then(fn)
    line = done.catch(() => {})
    return done
  }
  const remember = (storyId, pictures, barred) => change(async () => {
    const story = await store.story(storyId)
    if (!story || story.broken) return
    const known = new Map((story.pictures || []).map(p => [JSON.stringify([p.kind, p.args]), p]))
    const names = new Set(story.barred || [])
    const before = known.size + names.size
    for (const p of pictures) known.set(JSON.stringify([p.kind, p.args]), p)
    for (const n of barred) names.add(n)
    if (known.size + names.size > before) await store.putStory({ ...story, pictures: [...known.values()], barred: [...names] })
  })

  session = openPlay({
    store, painter: paint, looker, canPaint: !noPaint, fetch, emit, address, person, roomArgs, cardOf, remember,
    guesses: join(data, 'guesses.json'),
    child: story => isChild(story.card),
    onOpen: () => speech.open().catch(error => console.error('voice:', error.code || error.name)),
    onLeave: () => { painter?.drop(); return speech.leave() },
    aiOf: async () => {
      const ai = keyed(await store.settings(), 'write')
      return { ...ai, key: keyOf(ai) }
    }
  })

  // Without `voice` (tests) there is nothing to run, and everything stays silent.
  speech = openSpeech({
    dir: join(data, 'voices'), ...tools, address,
    settings: () => store.settings(),
    current: () => session.current(),
    changeStory: (storyId, fn) => change(async () => {
      const story = await find(storyId)
      fn(story)
      await store.putStory(story)
    })
  })

  async function find(storyId) {
    const story = await store.story(storyId)
    if (!story || story.broken) throw new Told('That story cannot be opened.')
    return story
  }

  async function plan(story, signal) {
    const storyId = story.id
    const settings = await store.settings()
    const ai = keyed(settings, 'plan')
    emit('planning', { storyId, state: 'start', note: '' })
    const got = await makePlan(story, { ai: { ...ai, key: keyOf(ai) }, fetch, signal })
    signal.throwIfAborted()
    const kept = await find(storyId)
    // the card's name was only a stand-in for a title
    const planned = { ...kept, plan: got.plan, title: kept.title === kept.card.name && got.plan.title || kept.title }
    await store.putStory(planned)
    emit('planning', { storyId, state: got.fallback ? 'small' : 'done', note: got.fallback || '' })
    if (got.fallback) fallbacks.set(storyId, got.fallback)
    const painting = await paint()
    sprite(painting, planned)
    const { place, time } = planned.plan.opening
    if (place) painting.room(roomArgs(planned, place, '', time))
    emit('library')
    return planned
  }

  const saidIn = chat => chat.turns.flatMap(t => [t.you, ...t.beats.map(b => b.text)]).filter(Boolean).join('\n')

  /** A chat told so far, as a save to play on from. */
  async function keepChat(story, chat) {
    const save = startStory(story, { player: (await store.settings()).player })
    await store.putSave({ ...save, game: tuned(save.game, story), turns: chat.turns.map(t => ({ ...t, beats: t.beats.flatMap(b => asBeats(b.text, story.card.name)), game: '' })) })
  }

  /** `along`: the text of the chat that came with a card. */
  async function add(name, bytes, along = '') {
    const source = { kind: /\.jsonl$/i.test(name) ? 'chat' : 'card', file: String(name) }
    let card, chat, art = null
    if (source.kind === 'chat') {
      const raw = new TextDecoder().decode(bytes)
      chat = readChat(raw)
      const said = `${saidIn(chat)}\n${raw}`   // the notes that are left out count too
      let scenario = said.slice(0, 1500)
      // the rest of the chat may say what its start does not
      if (soundsUnderage(said) && !soundsUnderage(scenario)) scenario += `\n${chat.name} is a child.`
      card = { name: chat.name, description: '', personality: '', scenario, firstMessage: '', greetings: [], examples: '', lore: [] }
    } else {
      card = readCard(bytes, String(name))
      if (Buffer.from(bytes).subarray(1, 4).toString() === 'PNG') art = bytes
      try { chat = along && readChat(along) } catch {}   // the card alone is a story too
      // Safeguard: what the chat says about their age counts as if the card said it.
      if (chat && soundsUnderage(`${saidIn(chat)}\n${along}`) && !isChild(card)) card.scenario += `\n${card.name} is a child.`
    }
    const story = await store.addStory(card, source, art)
    story.look = lookOf(story.title)
    await store.putStory(story)
    if (chat) await keepChat(story, chat)
    sprite(await paint(), story)
    emit('library')
    return { id: story.id }
  }

  async function more(id, text) {
    const story = (await store.stories()).find(s => s.id === id && !s.broken)
    if (!story) return
    await keepChat(story, readChat(text))
    emit('library')
  }

  // Janitor exports come onto the shelf by themselves.
  // The folder named in Settings replaces the usual one; a fixed one (VN_JANITOR) beats both.
  const exports = (janitorFixed ?? janitor) && openJanitor({
    dir: async () => janitorFixed ?? ((await store.settings()).characters || janitor), ledger: join(data, 'janitor.json'),
    async add(name, bytes, text) {
      // already imported by hand: the chat joins that book
      const { name: who, description } = readCard(bytes, name)
      const had = (await store.stories()).find(s => !s.broken && s.source?.kind === 'card' && s.card.name === who && s.card.description === description)
      if (had) {
        if (text) await more(had.id, text)
        return { id: had.id }
      }
      const got = await add(name, bytes, text)
      emit('library', { arrived: got.id })
      return got
    },
    more
  })

  const vn = {
    async library() {
      const stories = await change(() => store.stories())  // Windows: no rename over a file being read
      return Promise.all(stories.map(async s => {
        const art = artOf(s)
        return { ...book(s, s.broken ? [] : await store.saves(s.id), art), gallery: s.broken || !s.card ? [] : gallery(s, art.figure) }
      }))
    },
    importBytes: (name, bytes, along) => add(name, bytes, typeof along === 'string' ? along : ''),
    async start(storyId, { player } = {}) {
      let story = await find(storyId), trouble = ''
      if (!story.plan) {
        // two clicks, one plan
        if (!planning.has(storyId)) {
          const stop = new AbortController()
          planning.set(storyId, { stop, done: plan(story, stop.signal).finally(() => planning.delete(storyId)) })
        }
        const { stop, done } = planning.get(storyId)
        try {
          story = await done
        } catch (error) {
          if (stop.signal.aborted) return { error: 'Stopped.', stopped: true }
          // The writer cannot be reached: the card's own opening still plays. Nothing is planned, so a later start plans.
          // Not for a child's card: without a plan the writer is not told their age.
          if (!(error instanceof AiError) || isChild(story.card) || !startStory(story).turns.length) throw error
          trouble = `${error.message} This is the card's own opening. For the whole story, put that right and choose New story.`
        }
      }
      trouble ||= fallbacks.get(storyId) || ''
      fallbacks.delete(storyId)
      const save = startStory(story, { player: player || (await store.settings()).player })
      await store.putSave({ ...save, game: tuned(save.game, story), run: save.id, ...trouble && { notices: [{ id: randomUUID(), kind: 'writer', text: trouble }] } })
      return { saveId: save.id }
    },
    async stopPlan(storyId) {
      planning.get(storyId)?.stop.abort()
      return {}
    },
    async setStory(storyId, { length, invent, off, game } = {}) {
      await change(async () => {
        const story = await find(storyId)
        if (length !== undefined || invent !== undefined) {
          if (story.plan || planning.has(storyId)) throw new Told('This story is already planned, so it keeps how it was built.')
          if (['short', 'season', 'open'].includes(length)) story.settings.length = length
          if (['close', 'some', 'free'].includes(invent)) story.settings.invent = invent
        }
        if (Array.isArray(off)) story.settings.off = off.filter(k => typeof k === 'string')
        for (const [key, value] of Object.entries(game || {})) setSetting(story.game ||= {}, key, value)
        await store.putStory(story)
      })
      if (game) await session.retune(storyId)
      return {}
    },
    async gameSettings() {
      return SETTINGS.map(({ key, label, hint, kind, words }) =>
        kind === 'level' ? { key, label, hint, kind: 'slider', min: 0, max: 4, words } : { key, label, hint, kind })
    },
    async gamePresets() {
      return Object.fromEntries(['Relaxed', 'Normal', 'Hard'].map(name => {
        const set = defaults()   // every key, so that a mix of the player's own is told apart
        preset(set, name)
        return [name, set]
      }))
    },
    rewindTo: session.rewindTo,
    peek: session.peek,
    async savePicture(url) {
      const file = typeof url === 'string' && url.startsWith('app://data/') ? appFile(url, data, data) : null
      // Safeguard: only pictures from the app's own pictures and stories folders leave it.
      if (!file || !/^(pictures|stories)\/.+\.(png|jpe?g|webp)$/i.test(relative(data, file).split(sep).join('/')) || !existsSync(file))
        throw new Told('That picture cannot be saved.')
      if (!album) throw new Told('There is no Pictures folder to save it in.')
      await mkdir(album, { recursive: true })
      const { name, ext } = parse(file)
      for (let n = 1; ; n++) {
        const path = join(album, n > 1 ? `${name} (${n})${ext}` : name + ext)
        try {
          await copyFile(file, path, constants.COPYFILE_EXCL)   // never over a file that is there
          return { path }
        } catch (error) {
          if (error.code !== 'EEXIST') throw error
        }
      }
    },
    say: line => speech.say(line),
    async hush() {
      speech.hush()
      return {}
    },
    voices: () => speech.voices(),
    setVoice: (name, speaker) => speech.setVoice(name, speaker),
    play: session.play,
    turn: session.turn,
    stop: session.stop,
    act: session.act,
    saveAs: session.saveAs,
    rewind: session.rewind,
    leave: session.leave,
    async removeStory(storyId) {
      const story = await store.story(storyId)  // throws on a name that could leave the folder
      if (session.has(storyId)) throw new Told('This story is open. Go back to the shelf first.')
      if (!story || planning.has(storyId)) throw new Told('That story cannot be removed now.')
      await change(async () => {
        await mkdir(join(data, 'trash'), { recursive: true })
        await rename(join(data, 'stories', storyId), join(data, 'trash', `${storyId}-${randomUUID()}`))
      })
      emit('library')
      return {}
    },
    async load(storyId, saveId) {
      const save = await store.save(storyId, saveId)
      if (!save || save.broken) throw new Told('That save cannot be opened.')
      return { save }
    },
    async removeSave(storyId, saveId) {
      await store.removeSave(storyId, saveId)
      return {}
    },
    async settings() {
      const all = await store.settings()
      const shown = kind => {
        const ai = keyed(all, kind)
        return { ...ai, key: !!(ai.key || keyOf(ai)), ...ai.key && !aiOf(all, kind).key && { shared: true } }
      }
      return { player: all.player || '', plan: shown('plan'), write: shown('write'), comfy: all.comfy || COMFY, characters: all.characters || '', pictures: shownPictures(all), off: all.off || [], text: all.text || {}, look: { ...LOOK, ...all.look }, voice: await speech.voice() }
    },
    async setSettings(part = {}) {
      const all = await store.settings()
      for (const name of ['player', 'comfy', 'characters']) if (typeof part[name] === 'string') all[name] = part[name].trim().replace(/^"(.*)"$/, '$1')  // Windows' "Copy as path" quotes it
      if (Array.isArray(part.off)) all.off = part.off.filter(k => typeof k === 'string')
      for (const [name, words] of [['speed', ['slow', 'normal', 'fast', 'instant']], ['auto', ['short', 'normal', 'long']]])
        if (words.includes(part.text?.[name])) all.text = { ...all.text, [name]: part.text[name] }
      if (part.look) {
        const look = { ...LOOK, ...all.look }
        if (['normal', 'large', 'huge'].includes(part.look.size)) look.size = part.look.size
        for (const name of ['contrast', 'calm', 'shapes']) if (typeof part.look[name] === 'boolean') look[name] = part.look[name]
        all.look = look
      }
      for (const kind of ['plan', 'write']) {
        const got = part[kind]
        if (!got) continue
        const old = aiOf(all, kind)
        const next = { ...all[kind] }
        for (const [name, type] of [['url', 'string'], ['model', 'string'], ['temperature', 'number'], ['maxTokens', 'number'], ['think', 'boolean']])
          if (typeof got[name] === type) next[name] = got[name]
        // Safeguard: a stored key does not follow the settings to another address.
        if (next.url && next.url !== old.url) delete next.key
        if (got.key === '') delete next.key
        else if (typeof got.key === 'string') next.key = lock.encrypt(got.key.trim())
        all[kind] = next
      }
      if (part.pictures) {
        const got = part.pictures, pictures = { ...all.pictures }
        if (pictures[got.forget]) delete pictures[got.forget].key
        if (got.service === 'comfy' || SERVICES[got.service]) pictures.service = got.service
        if (typeof got.adult === 'boolean') pictures.adult = got.adult
        const name = pictures.service
        if (SERVICES[name] && !got.forget) {
          const old = pictures[name] || {}, next = { ...old }
          for (const field of ['url', 'model']) if (typeof got[field] === 'string') next[field] = got[field].trim()
          // Safeguard: a stored key does not follow the settings to another address.
          if (name === 'openai' && next.url !== old.url) delete next.key
          if (typeof got.key === 'string') {
            if (got.key.trim()) next.key = lock.encrypt(got.key.trim())
            else delete next.key
          }
          pictures[name] = next
        }
        all.pictures = pictures
      }
      if (part.voice) all.voice = keptVoice(all.voice, part.voice)
      await store.putSettings(all)
      if (typeof part.characters === 'string' && exports) exports.check()
      if (part.voice) await speech.refresh()
      return {}
    }
  }

  // Nothing is thrown at the page: it gets a sentence.
  const safe = fn => async (...args) => {
    try {
      return await fn(...args)
    } catch (error) {
      if (error instanceof Told || error instanceof AiError || error instanceof ImportError) return { error: error.message }
      console.error('vn:', error.code || error.name)
      return { error: 'Something went wrong. Try again.' }
    }
  }
  return {
    ...Object.fromEntries(Object.entries(vn).map(([name, fn]) => [name, safe(fn)])),
    close: () => {
      exports?.stop()
      painter?.stop(true)
      speech.close()
    }
  }
}

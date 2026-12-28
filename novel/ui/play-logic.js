// What the play screen decides without a window.
const ROOMY = 190   // letters that fit the text box in three lines

/** A long line is shown over several boxes, cut at sentences, else at words. */
export function spanOf(text, max = ROOMY) {
  const out = []
  let now = ''
  const add = piece => {
    if (now && now.length + 1 + piece.length > max) { out.push(now); now = '' }
    now = now ? `${now} ${piece}` : piece
  }
  for (const sentence of String(text ?? '').match(/[^.!?…]*[.!?…]+["”']?|[^.!?…]+$/g) || []) {
    const s = sentence.trim()
    if (s.length <= max) { if (s) add(s) } else s.split(/\s+/).forEach(add)
  }
  if (now) out.push(now)
  return out
}

/** Every text box of the story so far, with the place and the people of its moment. */
export function frames(turns) {
  const boxes = []
  let scene = null, sceneNo = 0, cast = [], choices = [], done = false
  turns.forEach((turn, t) => {
    choices = []
    done = false
    for (const b of turn.beats) {
      if (b.scene) {
        scene = b.scene
        sceneNo++
        const before = new Map(cast.map(p => [p.name, p]))
        // who stays keeps their place; newcomers stand to the right
        const present = [...new Set(scene.present || [])]
        cast = [...cast.filter(p => present.includes(p.name)), ...present.filter(n => !before.has(n)).map(name => ({ name, mood: 'neutral' }))].slice(0, 4)
      } else if (b.choice) choices.push(b)
      else if (b.chapter) done = true
      else if (b.text || b.say || b.think) {
        const think = !b.say && !!b.think
        const who = b.say || think ? b.who || '' : ''
        const mood = String(b.mood || 'neutral').toLowerCase()
        if (who) {
          if (cast.some(p => p.name === who)) cast = cast.map(p => p.name === who ? { name: who, mood } : p)
          else cast = [...cast.slice(-3), { name: who, mood }]
        }
        spanOf(b.say || b.think || b.text).forEach((text, k) => boxes.push({ text, who, mood, think, does: k ? '' : b.does || '', turn: t, scene, sceneNo, cast }))
      }
    }
  })
  return { boxes, choices, done }
}

// While choosing, people and choices stand side by side: nothing lies on a face.
const SEATS = { 1: [800], 2: [510, 1090], 3: [360, 800, 1240], 4: [250, 615, 985, 1350] }
const ASIDE = { 1: [360], 2: [230, 1370], 3: [830, 1130, 1430], 4: [790, 1020, 1250, 1480] }
const SPANS = { 1: [570, 1370], 2: [420, 1180], 3: [60, 660], 4: [60, 650] }

/** Middle of each person, on the 1600 wide stage. */
export const seats = (n, asking) => (asking ? ASIDE : SEATS)[n] || []
export function choiceSpan(n) {
  const [left, right] = SPANS[n] || [400, 1200]
  return { left, right }
}

const own = (o, k) => o && Object.hasOwn(o, k) ? o[k] : null
export function face(people, name, mood) {
  const set = own(people, name)
  return own(set, mood) || own(set, 'neutral') || null
}

/** `last` = { url, place }, the room shown before. `away`: that is another place, so it may only be hinted at. */
export function room(art, scene, last, first) {
  const rooms = art?.rooms || {}
  const same = scene && (own(rooms, `${scene.place}|${scene.time}`) || rooms[Object.keys(rooms).find(k => k.startsWith(`${scene.place}|`))])
  if (same) return { url: same, place: scene.place, away: false }
  const stand = last || (art?.scene ? { url: art.scene, place: first } : null)
  return stand && { url: stand.url, place: stand.place, away: !!scene?.place && scene.place !== stand.place }
}

/** The big picture, alone: until the next scene, three boxes at most. `start` is the chapter's first box. */
export const bigShowing = (boxes, i, start) => start !== null && i >= start && i - start < 3 && boxes[i]?.sceneNo === boxes[start]?.sceneNo

export const afterTitle = (art, skipped) => art?.scenePending && art.comfy !== 'closed' && !skipped ? 'wait' : 'show'

export const resumeAt = (turns, boxes) => turns.length > 1 ? Math.max(0, boxes.length - 1) : 0

const SPEED = { slow: 25, normal: 45, fast: 90, instant: 0 }
const WAIT = { short: 0.7, normal: 1.4, long: 2.8 }
export function textPrefs(t) {
  const pick = (v, table) => typeof v === 'number' && v >= 0 ? v : table[v] ?? table.normal
  return { cps: pick(t?.speed, SPEED), wait: pick(t?.auto, WAIT) }
}

export const autoMs = (text, { wait }) => Math.min(12000, wait * 1000 + 30 * text.length)

/** The next box while skipping, or null at the end of what there is: skipping never picks. */
export const skipTo = (i, count) => i + 1 < count ? i + 1 : null

/** `odds` is keyed by the engine's number of the risk; `n` is which choice this is. */
export function chanceOf(odds, choice, n) {
  if (!choice.stat) return null
  const at = own(odds, n + 1)
  const found = at?.stat === choice.stat ? at : Object.values(odds || {}).find(o => o.stat === choice.stat)
  return found?.chance ?? null
}

/** The next turn begins a new chapter: the one just read ended the last. (`chapter.justBegan` is also true all through a new story's first turn.) */
export const opensChapter = turns => !!turns.at(-1)?.beats.some(b => b.chapter)

/** What a save is called by: past the last chapter it is the end, not one chapter more. */
export const chapterWord = (chapter, of) => of && chapter >= of ? 'the end' : `chapter ${(chapter || 0) + 1}`

/** The box on screen if it is to be spoken, and the next three that are. */
export function toSpeak(boxes, i, narrator) {
  const spoken = b => !!b && !b.think && !!(b.who || narrator)
  return { now: spoken(boxes[i]) ? boxes[i] : null, ahead: boxes.slice(i + 1).filter(spoken).slice(0, 3) }
}

/** The sound of the line on screen. `say` answers { url } or null; `make(url, { length, end })` starts a player with fade(). */
export function openSpeech({ say, hush, make, changed }) {
  const asked = new Map()
  let now = null, player = null
  const key = l => `${l.who}|${l.mood}|${l.text}`
  const ask = l => {
    if (!asked.has(key(l))) asked.set(key(l), Promise.resolve(say({ who: l.who, text: l.text, mood: l.mood })).then(r => r?.url || null, () => null))
    return asked.get(key(l))
  }
  const quiet = () => { player?.fade(); player = null }
  const over = (mine, state) => { mine.state = state; player = null; changed() }
  const start = mine => ask(mine.line).then(url => {
    if (now !== mine || mine.state !== 'waiting') return   // too late
    if (!url) return over(mine, null)
    mine.state = 'playing'
    player = make(url, { length: s => now === mine && changed(s), end: ok => now === mine && over(mine, ok ? 'ended' : null) })
    changed()
  })
  const stop = () => { quiet(); if (now) now.state = null }
  return {
    state: () => now?.state ?? null,
    /** `id` names the box: the same box is never started twice. `silent`: arrive without speaking. */
    show(id, line, ahead = [], silent = false) {
      if (now?.id !== id) {
        quiet()
        now = { id, line, state: line && !silent ? 'waiting' : null }
        if (now.state) start(now)
      }
      ahead.forEach(ask)
    },
    replay(line = now?.line) {
      if (!line) return
      quiet()
      asked.delete(key(line))
      now = { id: now?.id, line, state: 'waiting' }
      start(now)
      changed()
    },
    stop,
    forget: () => asked.clear(),
    hush() { stop(); now = null; asked.clear(); hush?.() }
  }
}

/** Letters a second so that `left` letters end with a voice that has `seconds` to go. */
export const voicedCps = (left, seconds) => Math.max(8, left / Math.max(.3, seconds - .2))

/** The next speaker for an arrow press; '' is silence. */
export function turnVoice(speakers, now, step) {
  const ids = [...speakers.map(s => s.id).filter(Boolean), '']
  return ids[(Math.max(0, ids.indexOf(now)) + step + ids.length) % ids.length]
}

// place kinds with a roof; any other kind stands under the sky (the weather rules read this list too)
export const INDOORS = new Set(('room house home flat apartment bedroom bathroom kitchen cafe bar pub tavern inn hotel restaurant diner club lounge casino hall ballroom mansion manor palace castle ' +
  'office shop store bakery library archive museum gallery theatre theater cinema church chapel temple cathedral school university classroom dormitory dorm lab laboratory clinic hospital ' +
  'gym bathhouse onsen studio workshop warehouse factory cellar basement attic cave tunnel cabin car carriage train ship vault prison cell corridor throne shrine-room spaceship bunker').split(' '))
/** One of the app's four paintings, for a place nothing has painted; '' (plain night) rather than a modern cafe in another world. */
export function standIn(placeKind, setting) {
  const kind = String(placeKind || '').toLowerCase()
  if (['cafe', 'bar', 'pub', 'tavern', 'inn', 'restaurant', 'diner', 'kitchen', 'bakery', 'shop'].includes(kind)) return setting === 'modern' ? 'art/cafe.webp' : ''
  if (['hall', 'ballroom', 'mansion', 'manor', 'palace', 'castle', 'church', 'chapel', 'temple', 'cathedral', 'throne', 'library', 'museum', 'theatre', 'theater'].includes(kind)) return 'art/hall.webp'
  return !kind || INDOORS.has(kind) ? 'art/attic.webp' : 'art/garden.webp'
}

/** What falls or drifts over the picture, or null. */
export function skyFor(now, placeKind) {
  const kind = String(placeKind || '').toLowerCase()
  return kind && !INDOORS.has(kind) && ['rain', 'snow', 'fog', 'storm'].includes(now?.kind) ? now.kind : null
}

/** The tags along the top: `names` holds the pages that have one. Only the phone names itself (the map's title is the town). */
export const tagsOf = (pages, names, off) => (pages || []).filter(p => own(names, p.key) && !off.includes(p.key))
  .map(p => ({ key: p.key, title: p.key === 'phone' && p.data?.title ? String(p.data.title).slice(0, 14) : names[p.key], badge: p.badge > 9 ? '9+' : p.badge > 0 ? String(p.badge) : '' }))

/** The choices of turn t that were not picked; none until it has been answered. */
export function roads(turns, t) {
  const next = turns[t + 1]
  return next ? turns[t].beats.filter(b => b.choice && b.choice !== next.you).map(b => b.choice) : []
}

/** Numbers of the lines that hold every word asked for. */
export function findLines(lines, query) {
  const words = String(query).toLowerCase().split(/\s+/).filter(Boolean)
  return words.length ? lines.flatMap((line, k) => words.every(w => line.toLowerCase().includes(w)) ? [k] : []) : []
}

const PAINTS = { room: 'a room', sprite: 'a person', scene: 'the big picture' }
export function queueLine(queue) {
  if (!queue?.now) return ''
  return `Painting: ${queue.name || PAINTS[queue.now] || 'a picture'}${queue.waiting > 0 ? `, ${queue.waiting} waiting` : ''}`
}

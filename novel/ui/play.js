// The play screen: the painting fills the window, the story is written on it. #play/<storyId>/<saveId>
import './mock-play.js'
import { h, drawLog, drawRecap, drawHelp, drawPeek } from './play-extras.js'
import { frames, seats, face, room, bigShowing, afterTitle, resumeAt, textPrefs, autoMs, skipTo, chanceOf, opensChapter, openSpeech, toSpeak, voicedCps, turnVoice, skyFor, tagsOf, standIn, chapterWord, choiceSpan, queueLine } from './play-logic.js'

const PAGES = {
  phone: ['Phone', '<path d="M10 3h12c2 0 3 1 3 3v20c0 2-1 3-3 3H10c-2 0-3-1-3-3V6c0-2 1-3 3-3zM13 7h6M15 25h2"/>'],
  chess: ['Chess', '<path d="M12 12a5 5 0 1 1 8 0M10 13h12M13 13c0 7-2 9-4 11h14c-2-2-4-4-4-11M7 28h18v-4H7z"/>'],
  make: ['Make', '<path d="M5 9l6-5 9 6-4 5zM14 13l13 13-3 3-13-13"/>'],
  map: ['Map', '<path d="M3 9l9-4 8 4 9-4v18l-9 4-8-4-9 4zM12 5v18M20 9v18"/>'],
  people: ['People', '<circle cx="12" cy="11" r="5"/><path d="M3 28c0-12 18-12 18 0M21 6c7 0 7 10 0 10M24 19c4 1 6 4 6 9"/>'],
  journal: ['Journal', '<path d="M7 4h19v24H7c-4 0-4-5 0-5h19M5 25V6c0-1 1-2 2-2M12 10h9M12 15h9"/>'],
  calendar: ['Calendar', '<path d="M4 8h24v20H4zM4 14h24M10 4v7M22 4v7M10 20h3M19 20h3"/>'],
  jobs: ['Work', '<path d="M4 11h24v16H4zM11 11V6h10v5M4 18h24"/>'],
  shop: ['Shop', '<path d="M6 11h20l2 17H4zM11 14V9c0-7 10-7 10 0v5"/>'],
  casino: ['Casino', '<path d="M5 9l15-4 6 21-15 4zM15 13l3 4-2 5-4-4z"/>'],
  stocks: ['Stocks', '<path d="M4 4v24h24M8 22l6-8 5 4 8-11M21 7h6v6"/>']
}
const SPEAKER = '<path d="M5 12h6l8-7v22l-8-7H5z"/><path class="pl-wave" d="M23 11c3 3 3 7 0 10"/><path class="pl-wave" d="M26 7c6 5 6 13 0 18"/><path class="pl-cross" d="M23 12l7 8M30 12l-7 8"/>'
const LETTER = '<path d="M4 8h24v17H4zM4 9l12 10L28 9"/>'
const SKY = {
  clear: '<circle cx="16" cy="16" r="6"/><path d="M16 3v4M16 25v4M3 16h4M25 16h4M7 7l3 3M22 22l3 3M25 7l-3 3M10 22l-3 3"/>',
  cloudy: '<path d="M9 24a6 6 0 0 1 1-12 8 8 0 0 1 15 3 5 5 0 0 1-2 9z"/>',
  rain: '<path d="M9 19a6 6 0 0 1 1-11 8 8 0 0 1 15 2 5 5 0 0 1-2 9zM11 23l-2 5M18 23l-2 5M25 23l-2 5"/>',
  storm: '<path d="M9 18a6 6 0 0 1 1-11 8 8 0 0 1 15 2 5 5 0 0 1-2 9M17 16l-6 8h5l-2 7 8-10h-5l3-5"/>',
  fog: '<path d="M5 10h18M9 16h19M4 22h17M13 28h13"/>',
  snow: '<path d="M16 3v26M5 9.5l22 13M27 9.5l-22 13M12 5l4 3 4-3M12 27l4-3 4 3"/>',
  heat: '<circle cx="16" cy="11" r="6"/><path d="M5 23c4-3 7 3 11 0s7 3 11 0M8 29c3-2 5 2 8 0s5 2 8 0"/>'
}
const NUM = ['', '一', '二', '三', '四', '五', '六', '七', '八', '九', '十']
const kanji = n => n <= 10 ? NUM[n] : n < 20 ? `十${NUM[n - 10]}` : String(n)

function icon(path, box = '0 0 32 32') {
  const svg = new DOMParser().parseFromString(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="${box}" aria-hidden="true">${path}</svg>`, 'image/svg+xml').documentElement
  return document.importNode(svg, true)
}

let G = null   // the open story; null on the shelf
const vn = () => window.vn
let muted = false
let queueHidden = false   // the painting line, hidden until the app is closed
const BREATH = 600   // Auto, after a voice

// ---------- entering and leaving

function route() {
  const m = location.hash.match(/^#play\/([^/]+)\/([^/]+)/)
  const want = m && `${m[1]}/${m[2]}`
  if (G && G.key === want) return
  if (G) leave()
  if (m) enter(want, decodeURIComponent(m[1]), decodeURIComponent(m[2]))
}

async function enter(key, storyId, saveId) {
  const $ = {
    bg: h('div.pl-bg'), sky: h('div.pl-sky'), shade: h('div.pl-shade'), people: h('div.pl-people'),
    where: h('div.pl-where'), charms: h('nav.pl-charms', { 'aria-label': 'Pages' }),
    plate: h('div.pl-plate'), sound: h('button.pl-sound', { onclick: () => hear() }, icon(SPEAKER)), text: h('p.pl-text', { 'aria-live': 'polite' }), mark: h('div.pl-mark'),
    bar: h('div.pl-bar'), does: h('span.pl-does'), status: h('ul.pl-status', { 'aria-label': 'On you now' }), queue: h('p.pl-queue'), choices: h('div.pl-choices'), notes: h('div.pl-notes', { role: 'status' }), over: h('div.pl-over'), slip: h('div.pl-slip-at')
  }
  const box = h('div.pl-box', null, h('div.pl-wash'),
    icon('<path class="pl-stroke" d="M2 9C90 3 190 11 330 7S620 3 760 8s250 1 318-3c9-1 14 2 4 4-30 3-40 2-70 4"/>', '0 0 1090 16'),
    h('div.pl-tab', null, $.plate, $.sound, $.does), $.text, $.mark, $.bar)
  const stage = h('div.pl-stage', null, $.people, $.where, $.status, $.charms, box, $.queue, $.choices, $.notes, $.over, $.slip)
  $.root = h('div', { id: 'play' }, $.bg, $.sky, $.shade, stage)
  $.root.addEventListener('click', clicked)
  $.root.addEventListener('wheel', wheeled, { passive: true })
  document.body.append($.root)
  for (const id of ['fit', 'back']) document.getElementById(id)?.setAttribute('inert', '')
  document.activeElement?.blur()

  const g = G = { key, storyId, saveId, $, play: null, art: null, pending: null, i: 0, intro: null, over: null, prefs: textPrefs(), off: [], said: new Set(), told: new Set(), draft: '', sprites: new Map() }
  g.stop = ['beat', 'art', 'play'].map(name => vn().on?.(name, value => G === g && heard[name](value)))
  if (!vn().play) return fail('This copy of the app cannot play stories yet.')
  drawCard('Opening the book…')
  const [play, settings] = await Promise.all([vn().play(storyId, saveId), vn().settings?.()])
  if (G !== g) return
  g.prefs = textPrefs(settings?.text)
  g.text = settings?.text || {}
  g.off = settings?.off || []
  g.voice = { engine: 'qwen', narrator: false, volume: .9, ...settings?.voice }
  const say = line => vn().say(line).then(got => {
    if (got?.error && G === g && !g.told.has('voice')) { g.told.add('voice'); note('The voice could not be made, so lines are shown as text.') }
    return got
  })
  if (vn().say) g.speech = openSpeech({ say, hush: () => vn().hush?.(), make: player, changed: seconds => G === g && voiceChanged(seconds) })
  if (play.error) return fail(play.error, () => { leave(); route() })
  take(play)
  if (play.writing) g.pending = []
  const turns = allTurns()
  g.i = resumeAt(turns, frames(turns).boxes)
  if (g.voice.ready === false && g.voice.engine !== 'off') note('No voice is available on this computer, so lines are shown as text.')
  if (play.recap?.text) open('recap')
  else if (play.turns.length <= 1) startChapter(0, null)
  else render()
}

/** The one click or key that leaves the recap. */
function goOn() {
  close()
  if (G.play.turns.length <= 1) startChapter(0, null)
}

function leave() {
  const g = G
  G = null
  g.stop.forEach(off => off?.())
  g.speech?.hush()
  for (const t of ['typer', 'autoT', 'skipT', 'cardT']) clearInterval(g[t])
  g.$.root.remove()
  for (const id of ['fit', 'back']) document.getElementById(id)?.removeAttribute('inert')
  vn().leave?.()
}

// ---------- what comes from the story

function take(play) {
  G.play = play
  G.saveId = play.saveId
  G.art = play.art || G.art
  if (!play.writing) G.pending = null
  for (const n of play.notices || []) if (!G.said.has(n.id)) { G.said.add(n.id); if (G.fresh || (n.kind === 'writer' && play.turns.length <= 1)) note(n.text) }
}

const heard = {
  beat: ({ beat }) => { if (G.pending) { G.pending.push(beat); render() } },
  art: art => { G.art = art; render() },
  // the recap may still have been written when the card opened
  play: play => { const was = G.play?.recap?.text; take(play); render(); if (G.over === 'recap' && G.play.recap?.text !== was) open('recap') }
}

const writing = () => !!G.pending
const allTurns = () => [...G.play?.turns || [], ...G.pending ? [{ you: G.you || '', beats: G.pending }] : []]

async function send(you) {
  if (writing()) return
  const g = G, before = { i: g.i, intro: g.intro }
  const chapter = opensChapter(g.play.turns) && g.play.chapter?.justBegan   // not after the last chapter
  g.you = you
  g.draft = you
  g.i = frames(g.play.turns).boxes.length
  g.pending = []
  g.fresh = true
  g.error = null
  if (chapter) startChapter(g.i, null); else render()
  const told = g.play.turns.length
  const play = await vn().turn(you)
  if (G !== g) return
  if (play.error) {
    g.pending = null
    g.i = before.i
    g.intro = before.intro
    clearInterval(g.cardT)
    render()
    return fail(play.error, () => send(you))
  }
  if (play.turns.length > told) g.draft = ''   // stopped before a word came: the player's line is still theirs
  const ended = play.chapter?.done && !g.play.chapter?.done
  take(play)
  if (ended) note('That was the last chapter. Read on if you like, or go back to the shelf.', '完')
  g.i = Math.min(g.i, Math.max(0, frames(allTurns()).boxes.length - 1))
  const roll = play.now?.roll
  if (roll) note(`${roll.stat[0].toUpperCase()}${roll.stat.slice(1)}, ${roll.chance} in 100. Rolled ${roll.rolled}: ${roll.ok ? 'it works.' : 'it fails.'}`, roll.ok ? '成功' : '失敗')
  render()
}

// ---------- the chapter page

function startChapter(start, old) {
  G.intro = { phase: 'card', start, old, since: Date.now(), skipped: false }
  clearInterval(G.cardT)
  G.cardT = setInterval(() => begin(false), 250)
  render()
}

/** The chapter page gives way once the picture is there, after a moment or at a click. */
function begin(asked) {
  const it = G.intro
  if (it?.phase !== 'card') return
  const noLines = writing() && !frames(allTurns()).boxes[it.start]
  if (noLines || afterTitle(G.art, it.skipped) === 'wait') return
  if (!asked && Date.now() - it.since < 3200) return
  clearInterval(G.cardT)
  it.phase = 'show'
  G.shown = null
  render()
}

function drawCard(waiting) {
  const p = G.play, c = p?.chapter || {}
  const paint = !waiting && G.art?.scenePending && G.art.comfy !== 'closed' && !G.intro.skipped
  const key = `card|${waiting || ''}|${paint}|${c.no}`
  if (G.overKey === key) return
  G.overKey = key
  G.$.over.replaceChildren(h('div.pl-card', null, waiting ? h('p.pl-wait', null, waiting) : [
    h('span.pl-kanji', { lang: 'ja' }, `第${kanji(c.no || 1)}章`),
    h('h1', null, c.title || p.title),
    h('p.pl-no', null, c.of ? `Chapter ${c.no} of ${c.of}, ${p.title}` : `Chapter ${c.no || 1}`),
    icon('<path class="pl-stroke" d="M4 12C120 2 250 16 380 8s180-4 214-1"/>', '0 0 600 18'),
    p.premise && h('p.pl-premise', null, p.premise),
    paint && h('p.pl-wait', null, 'The first picture is being painted', h('i'), h('i'), h('i')),
    paint && h('button.pl-link', { onclick: () => { G.intro.skipped = true; begin(true) } }, 'Start without it')
  ]))
}

// ---------- drawing the moment

function render() {
  if (!G?.play) return
  const g = G, $ = g.$
  const { boxes, choices } = frames(allTurns())
  const box = boxes[Math.min(g.i, boxes.length - 1)]
  const it = g.intro
  const carded = it?.phase === 'card'
  $.root.classList.toggle('pl-carded', carded)
  if (carded) drawCard()
  else if (!g.over) clearOver()

  queue()
  const scenePic = it && g.art?.scene !== it.old ? g.art?.scene : null
  const big = !!(it && scenePic && (carded || bigShowing(boxes, g.i, it.start)))
  g.room = room(g.art, box?.scene || g.play.now, g.room, boxes[0]?.scene?.place)
  const backdrop = !big && (g.room ? g.room.away : !!g.art?.card)
  g.painted = big ? scenePic : g.room && !g.room.away ? g.room.url : null   // what "Save this picture" keeps
  paint(big ? scenePic : g.room?.url || g.art?.card || standIn(box?.scene?.kind || g.play.now?.kind, g.play.setting), big, backdrop)
  missing()

  const scene = box?.scene || g.play.now
  const weather = g.play.pages?.find(p => p.key === 'weather')?.data?.now
  const sign = scene?.place && Object.hasOwn(SKY, weather?.kind) ? h('span.pl-weather', null, icon(SKY[weather.kind]), weather.kind) : null
  $.where.replaceChildren(...scene?.place ? [h('b', null, scene.place), h('span', null, scene.time || scene.part || ''), ...sign ? [sign] : []] : [])
  const falls = skyFor(weather, box?.scene?.kind)
  $.sky.className = `pl-sky${falls ? ` pl-sky-${falls}` : ''}`
  $.where.hidden = !scene?.place
  statuses()
  charms()
  bar()

  // while the answer is on its way, the box holds what the player said
  const own = writing() && !boxes[g.i]
  const line = own ? { text: g.you || '…', who: g.you ? g.play.player : '', mine: true } : box
  $.plate.textContent = line?.who || ''
  $.plate.hidden = !line?.who
  $.plate.classList.toggle('pl-mine', line?.who === g.play.player)
  $.plate.classList.toggle('pl-thinks', !!line?.think)
  $.does.textContent = !carded && line?.does || ''
  $.text.classList.toggle('pl-thought', !!line?.think)
  type(carded ? null : line, `${g.i}|${own}|${line?.text}`)
  voice(boxes, carded, own)

  const last = g.i >= boxes.length - 1
  const ask = !carded && !writing() && last && !g.typing && !g.over && !g.error
  const count = people(big || carded ? null : box, ask && choices.length > 0)
  drawChoices(ask ? choices : null, count)
  $.mark.className = `pl-mark${g.typing || ask || (last && !writing()) ? ' pl-none' : writing() && (own || last) ? ' pl-writing' : ''}`
  $.mark.title = writing() && last ? 'Still being written' : ''
  autoOn(ask || (writing() && last) || carded)
}

/** Said once each, when pictures will not come. */
const MISSING = {
  closed: 'ComfyUI or your picture service cannot be reached, so no new pictures are painted. The story goes on without them.',
  failing: 'A picture could not be painted. The story goes on without it.',
  key: 'Your picture service did not accept the key. Check it in the settings.'
}
function missing() {
  const why = G.art?.comfy
  if (MISSING[why] && !G.told.has(why)) { G.told.add(why); note(MISSING[why]) }
}

function statuses() {
  const list = (G.play.statuses || []).filter(s => s?.name)
  const key = JSON.stringify(list)
  const where = G.$.where
  if (!where.hidden) G.$.status.style.left = `${where.offsetLeft + where.offsetWidth + 16}px`
  if (G.statusKey === key) return
  G.statusKey = key
  G.$.status.replaceChildren(...list.map(s => h(`li.${s.good === true ? 'pl-good' : s.good === false ? 'pl-bad' : 'pl-even'}`, { title: s.note || s.name, tabIndex: 0 }, s.name)))
}

function queue() {
  const text = queueHidden ? '' : queueLine(G.art?.queue)
  if (G.queueText === text) return
  G.queueText = text
  G.$.queue.replaceChildren(...text ? [h('span', null, text), h('button', { onclick: () => { queueHidden = true; queue() } }, 'Hide')] : [])
}

function paint(url, big, blurred) {
  const bg = G.$.bg, now = bg.lastElementChild
  G.$.root.classList.toggle('pl-big', big)
  G.$.root.classList.toggle('pl-backdrop', blurred)
  const key = `${blurred ? 'blur ' : ''}${url || ''}`
  if (now?.dataset.url === key) return
  const layer = h('div.pl-layer', { 'data-url': key })
  if (url) layer.style.backgroundImage = `url("${String(url).replace(/["\\\n\r\f]/g, c => encodeURIComponent(c))}")`
  if (big) layer.classList.add('pl-drift')
  if (blurred) layer.classList.add('pl-blur')
  bg.append(layer)
  setTimeout(() => { while (layer.parentNode && layer.previousSibling) layer.previousSibling.remove() }, 900)
}

function people(box, asking) {
  // without a sprite the leading character is shown by the card's own picture
  const here = (box?.cast || []).map(p => {
    const url = face(G.art?.people, p.name, p.mood)
    // an online picture is not cut out: it is shown soft-edged, like the card's own
    return { ...p, url: url || (p.name === G.play.name ? G.art?.card : null), card: !url || url.includes('/portraits/') }
  }).filter(p => p.url)
  const at = seats(here.length, asking)
  G.$.people.dataset.n = here.length
  for (const [name, el] of G.sprites) if (!here.some(p => p.name === name && p.card === el.classList.contains('pl-portrait'))) {
    G.sprites.delete(name)
    el.classList.add('pl-gone')
    setTimeout(() => el.remove(), 500)
  }
  here.forEach((p, k) => {
    let el = G.sprites.get(p.name)
    if (!el) {
      el = h(p.card ? 'div.pl-person.pl-portrait' : 'div.pl-person', null, h('img', { alt: p.name }))
      G.sprites.set(p.name, el)
      G.$.people.append(el)
    }
    const img = el.firstChild
    if (img.getAttribute('src') !== p.url) img.src = p.url
    el.style.left = `${at[k]}px`
    el.classList.toggle('pl-back', !!box.who && box.who !== p.name && here.some(o => o.name === box.who))
    el.classList.toggle('pl-speaks', box.who === p.name)
  })
  return here.length
}

function type(line, key) {
  const g = G
  if (!line) { g.shown = null; g.typing = false; clearInterval(g.typer); g.$.text.replaceChildren(); return }
  if (g.shown === key) return
  g.shown = key
  clearInterval(g.typer)
  const seen = h('span'), rest = h('span.pl-unseen', null, line.text)
  g.$.text.replaceChildren(seen, rest)
  g.$.text.classList.toggle('pl-narration', !line.who && !line.think)
  const done = () => { clearInterval(g.typer); seen.textContent = line.text; rest.textContent = ''; g.typing = false }
  g.finish = () => { done(); render() }
  g.retime = null
  if (!g.prefs.cps || line.mine || g.skipping) return done()
  g.typing = true
  let from = Date.now(), base = 0, cps = g.prefs.cps
  // the voice has arrived: the rest of the letters take as long as it does
  g.retime = seconds => { base = seen.textContent.length; from = Date.now(); cps = voicedCps(line.text.length - base, seconds) }
  g.typer = setInterval(() => {
    const n = base + Math.floor((Date.now() - from) * cps / 1000)
    if (n >= line.text.length) return g.finish()
    seen.textContent = line.text.slice(0, n)
    rest.textContent = line.text.slice(n)
  }, 30)
}

function advance() {
  if (!G?.play) return
  if (G.hidden) return hide()
  if (G.intro?.phase === 'card') return begin(true)
  if (G.typing) return G.finish()
  const n = skipTo(G.i, frames(allTurns()).boxes.length)
  if (n === null) return
  G.i = n
  render()
}

function autoOn(stopped) {
  clearTimeout(G.autoT)
  if (!G.auto || stopped || G.typing || G.over || G.hidden) return
  const voice = G.speech?.state()
  if (voice === 'playing') return   // its end comes back here
  // 45 s: longer than the app lets a line take to be made
  G.autoT = setTimeout(advance, voice === 'waiting' ? 45000 : voice === 'ended' ? BREATH : autoMs(G.$.text.textContent, G.prefs))
}

// ---------- the voice

const speaks = () => !!G.speech && G.voice.engine !== 'off'

function voice(boxes, carded, own) {
  const g = G
  g.$.sound.hidden = !speaks() || carded || own || !!boxes[g.i]?.think || !(boxes[g.i]?.who || g.voice.narrator)
  if (!speaks() || muted || g.skipping) return soundMark()
  const { now, ahead } = toSpeak(boxes, g.i, g.voice.narrator)
  // over the chapter page nothing is said yet, but the lines are asked for
  if (carded) g.speech.show('card', null, [now, ...ahead].filter(Boolean).slice(0, 3))
  else if (!g.over && !g.hidden) {
    g.speech.show(`${g.i}|${own}|${boxes[g.i]?.text}`, own ? null : now, own ? [] : ahead, g.quietArrival)
    g.quietArrival = false
  }
  soundMark()
}

function soundMark() {
  const state = G.speech?.state()
  G.$.sound.className = `pl-sound${muted ? ' pl-muted' : state ? ` pl-${state}` : ''}`
  G.$.sound.title = muted ? 'Voices are muted (M)' : 'Hear it again (V), mute (M)'
  G.$.sound.setAttribute('aria-label', G.$.sound.title)
}

function voiceChanged(seconds) {
  if (seconds > 0 && Number.isFinite(seconds) && G.typing) G.retime?.(seconds)
  soundMark()
  if (G.speech.state() !== 'playing') autoOn(!!G.$.root.querySelector('.pl-strip') || (writing() && G.i >= frames(allTurns()).boxes.length - 1))
  else clearTimeout(G.autoT)
}

function player(url, on) {
  const audio = G.audio = new Audio(url)
  audio.volume = G.voice.volume
  audio.onloadedmetadata = () => on.length(audio.duration)
  audio.onended = () => on.end(true)
  audio.onerror = () => on.end(false)
  audio.play()?.catch(() => on.end(false))
  return { fade() {
    audio.onloadedmetadata = audio.onended = audio.onerror = null
    const from = audio.volume
    let left = 4
    const t = setInterval(() => { audio.volume = from * --left / 4; if (!left) { clearInterval(t); audio.pause() } }, 20)
  } }
}

function hear() {
  if (!G?.play || !speaks()) return
  muted = false
  const box = frames(allTurns()).boxes[G.i]
  if (!box?.think) G.speech.replay(box)
}

function mute() {
  if (!speaks()) return
  muted = !muted
  if (muted) G.speech.stop(); else hear()
  soundMark()
  note(muted ? 'Voices muted.' : 'Voices on.')
}

function skip(on) {
  const was = G.skipping
  clearInterval(G.skipT)
  G.skipping = on
  if (on) G.speech?.hush()
  else if (was) G.quietArrival = true   // skipping stays silent where it lands too (V says the line)
  bar()
  if (!on) return
  G.skipT = setInterval(() => {
    if (G.typing) return G.finish()
    if (G.over || skipTo(G.i, frames(allTurns()).boxes.length) === null) return skip(false)
    advance()
  }, 90)
}

function drawChoices(choices, count) {
  const $ = G.$
  G.$.root.classList.toggle('pl-asking', !!choices)
  const { left, right } = choiceSpan(count)
  $.choices.style.left = `${left}px`
  $.choices.style.right = `${1600 - right}px`
  $.choices.classList.toggle('pl-side', count > 2)
  const key = choices ? JSON.stringify([G.play.turns.length, choices, G.play.odds]) : ''
  if (G.choiceKey === key) return
  G.choiceKey = key
  if (!choices) return $.choices.replaceChildren()
  const input = h('input', { value: G.draft, maxLength: 500, placeholder: 'Or your own words', 'aria-label': 'Your own words', autocomplete: 'off', oninput: () => { G.draft = input.value; go.textContent = input.value.trim() ? 'Do it' : 'Go on' } })
  const go = h('button', null, G.draft.trim() ? 'Do it' : 'Go on')
  $.choices.replaceChildren(
    ...choices.map((c, k) => {
      const chance = chanceOf(G.play.odds, c, k)
      return h('button.pl-strip', { onclick: () => send(c.choice) }, h('span', null, c.choice),
        c.stat && G.play.dice !== false && h('em', { title: 'A risk: the dice decide' }, c.stat, chance === null ? null : h('b', null, `${chance}%`)))
    }),
    h('form.pl-strip.pl-own', { onsubmit: e => { e.preventDefault(); send(input.value.trim()) } }, input, go))
}

const shownTags = () => tagsOf(G.play.pages, Object.fromEntries(Object.entries(PAGES).map(([k, v]) => [k, v[0]])), G.off)

function charms() {
  const tags = shownTags()
  const key = JSON.stringify(tags)
  if (G.charmKey === key) return
  G.charmKey = key
  G.$.charms.classList.toggle('pl-many', tags.length > 8)
  G.$.charms.replaceChildren(...tags.map(t => h('button', { onclick: () => openPage(t.key), 'aria-label': t.badge ? `${t.title}, ${t.badge} new` : t.title },
    icon(t.title === 'Letters' ? LETTER : PAGES[t.key][1]), h('span', null, t.title), t.badge && h('b.pl-badge', null, t.badge))))
}

function bar() {
  if (!G?.play) return
  const item = (label, fn, on, off) => h('button', { onclick: fn, disabled: !!off, className: on ? 'pl-on' : '' }, label)
  const key = [G.auto, G.skipping, writing(), G.play.canRewind].join()
  if (G.barKey === key) return
  G.barKey = key
  G.$.bar.replaceChildren(
    item('Log', () => open('log')),
    item('Auto', () => { G.auto = !G.auto; render() }, G.auto),
    item('Skip', () => skip(!G.skipping), G.skipping),
    item('Hide', hide),
    item('Save', quickSave, false, writing()),
    item('Back', rewind, false, writing() || !G.play.canRewind),
    item('Menu', () => open('menu')))
}

function hide() {
  G.hidden = !G.hidden
  G.$.root.classList.toggle('pl-hidden', G.hidden)
  if (G.hidden) G.speech?.stop()
  autoOn(false)
}

async function quickSave() {
  if (!G.play || writing()) return
  document.activeElement?.blur()   // or Enter would save again instead of reading on
  const got = await vn().saveAs(`Quick save, ${frames(G.play.turns).boxes.at(-1)?.scene?.place || G.play.title}`.slice(0, 60))
  note(got.error || 'Saved.', got.error ? '' : '保存')
}

async function rewind() {
  if (!G.play?.canRewind || writing() || G.rewinding) return
  const g = G
  g.rewinding = true
  const play = await vn().rewind()
  g.rewinding = false
  if (G !== g) return
  if (play.error) return note(play.error)
  rewound(play)
}

async function rewindTo(turnNo) {
  if (writing() || G.rewinding) return
  const g = G
  g.rewinding = true
  const play = await vn().rewindTo(turnNo)
  g.rewinding = false
  if (G !== g) return
  if (play.error) return note(play.error)
  rewound(play)
}

function rewound(play) {
  const g = G
  g.fresh = false
  g.intro = null
  g.said.clear()
  g.speech?.hush()
  g.quietArrival = true
  take(play)
  g.i = Math.max(0, frames(play.turns).boxes.length - 1)
  g.shown = null
  close()
}

function note(text, seal = '') {
  if (!G || !text) return
  const el = h('p.pl-note', null, seal && h('i', { lang: 'ja' }, seal), h('span', null, text))
  G.$.notes.append(el)
  setTimeout(() => { el.classList.add('pl-gone'); setTimeout(() => el.remove(), 500) }, 6000)
}

function fail(sentence, retry) {
  const g = G
  g.error = sentence
  clearInterval(g.skipT)
  const shut = () => { g.error = null; g.$.slip.replaceChildren(); if (!g.play) location.hash = ''; else { g.choiceKey = null; render() } }
  if (!g.play) clearOver()
  g.$.slip.replaceChildren(h('div.pl-slip', { role: 'alertdialog', 'aria-label': sentence },
    h('p', null, sentence),
    retry && h('button', { onclick: () => { g.error = null; g.$.slip.replaceChildren(); retry() } }, 'Try again'),
    h('button.pl-quiet', { onclick: shut }, g.play ? 'Not now' : 'Back to the shelf')))
  g.$.slip.querySelector('button').focus()
  if (g.play) render()
}

// ---------- things laid over the scene: log, menu, save, load, text, pages

function clearOver() {
  G.overKey = null
  G.$.over.replaceChildren()
}

function close() {
  G.over = null
  G.page = null
  clearOver()
  G.choiceKey = null
  render()
}

function open(what, ...nodes) {
  G.over = what
  skip(false)
  if (what === 'log' || what === 'load') G.speech?.stop()
  const make = {
    log: () => [drawLog(allTurns(), !writing() && vn().rewindTo && G.play.canRewindTo || [], rewindTo), h('button.pl-away', { onclick: close }, 'Back to the story')],
    recap: () => drawRecap(G.play.recap, goOn), help: () => drawHelp(() => open('menu')), peek: () => drawPeek(() => vn().peek(), () => open('menu')),
    menu: drawMenu, save: drawSave, load: drawLoad, text: drawText, voices: drawVoices
  }[what]
  G.overKey = what
  G.$.over.replaceChildren(h(`div.pl-veil.pl-is-${what}`, { onclick: e => { if (what === 'recap') goOn(); else if (e.target === e.currentTarget) close() } }, make ? make() : nodes))
  render()
  G.$.over.querySelector('.pl-log')?.scrollTo(0, 1e7)
  G.$.over.querySelector('input,button,.pl-log')?.focus()
}

function drawMenu() {
  const item = (label, jp, fn, off) => h('button', { onclick: fn, disabled: !!off }, label, h('small', { lang: 'ja' }, jp))
  return h('div.pl-menu', null,
    h('h2', null, G.play.title),
    item('Back to the story', 'もどる', close),
    writing() && item('Stop the writing', '中止', async () => { close(); const p = await vn().stop(); if (G && !p.error) { take(p); G.i = Math.min(G.i, frames(p.turns).boxes.length - 1); render() } else note(p.error) }),
    item('Save', '保存', () => open('save'), writing()),
    item('Load', '読み込む', () => open('load'), writing()),
    item('Text and reading', '設定', () => open('text')),
    speaks() && vn().voices && item('Voices', '声', () => open('voices')),
    item('Back to the shelf', '本棚', () => { location.hash = '' }),
    h('div.pl-links', null, shownTags().map(t => h('button', { onclick: () => openPage(t.key) }, t.badge ? `${t.title} (${t.badge})` : t.title))),
    h('div.pl-links', null, h('button', { onclick: () => open('help') }, 'How to play'),
      vn().peek && h('button', { onclick: () => open('peek') }, 'What the AI got'),
      vn().savePicture && h('button', { onclick: savePicture }, 'Save this picture')))
}

async function savePicture() {
  if (!G.painted) return note('There is no painted picture here yet.')
  close()
  const got = await vn().savePicture(G.painted)
  note(got.error || 'Saved to Pictures, RealVN.', got.error ? '' : '保存')
}

/** A print of a painting; `image` is a CSS background-image. */
function photo(image) {
  const el = h('span.pl-photo')
  if (image) el.style.backgroundImage = image
  return el
}

function drawSave() {
  const input = h('input', { maxLength: 60, value: G.play.chapter?.title || G.play.title, 'aria-label': 'Name of the save' })
  return h('form.pl-paper.pl-small.pl-polaroid', { onsubmit: async e => {
    e.preventDefault()
    const got = await vn().saveAs(input.value.trim() || G.play.title)
    if (!G) return
    close()
    note(got.error || 'Saved.', got.error ? '' : '保存')
  } }, photo(G.$.bg.lastElementChild?.style.backgroundImage), h('h2', null, 'Keep this moment'), input, h('button', null, 'Save'), h('button.pl-quiet', { type: 'button', onclick: () => open('menu') }, 'Back'))
}

function drawLoad() {
  const list = h('div.pl-saves')
  const g = G
  vn().library().then(books => {
    if (G !== g) return
    if (books.error) return list.replaceChildren(h('p', null, books.error))
    const book = books.find(b => b.id === g.storyId)
    const saves = book?.runs.flatMap(r => r.saves) || []
    list.replaceChildren(...saves.length ? saves.map(s => h('button', { onclick: () => goTo(s.id) },
      photo(`url("${String(s.room || standIn(s.kind, g.play.setting)).replace(/["\\\n\r\f]/g, c => encodeURIComponent(c))}")`),
      h('b', null, s.name || s.place || 'Saved moment'), h('span', null, `${s.auto ? 'Autosave, ' : ''}${chapterWord(s.chapter, book.chapters.length)}, ${new Date(s.at).toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })}`)))
      : [h('p', null, 'No saves yet. Press S to make one.')])
  })
  return h('div.pl-load', null, h('h2', null, 'Go back to a save'), list, h('button.pl-quiet', { onclick: () => open('menu') }, 'Back'))
}

/** Also reloads the save that is already open. */
function goTo(saveId) {
  const hash = `#play/${G.storyId}/${saveId}`
  G.key = null
  if (location.hash === hash) route(); else location.hash = hash
}

function drawText() {
  const row = (label, key, picks) => h('fieldset', null, h('legend', null, label), picks.map(v => h('button', {
    className: (G.text?.[key] ?? 'normal') === v ? 'pl-on' : '',
    onclick: () => { G.text = { ...G.text, [key]: v }; G.prefs = textPrefs(G.text); vn().setSettings?.({ text: G.text }); open('text') }
  }, v)))
  return h('div.pl-paper.pl-small', null, h('h2', null, 'Text and reading'),
    row('Letters appear', 'speed', ['slow', 'normal', 'fast', 'instant']),
    row('Auto waits', 'auto', ['short', 'normal', 'long']),
    h('button.pl-quiet', { onclick: () => open('menu') }, 'Back'))
}

function drawVoices() {
  const g = G
  const list = h('div.pl-cast', null, h('p', null, 'Listening for who is here…'))
  const keep = part => { g.voice = { ...g.voice, ...part }; vn().setSettings?.({ voice: g.voice }) }
  const volume = h('input', { type: 'range', min: 0, max: 1, step: .05, value: g.voice.volume, 'aria-label': 'Volume', oninput: () => { keep({ volume: +volume.value }); if (g.audio) g.audio.volume = g.voice.volume } })
  const narrator = h('button', { 'aria-pressed': String(g.voice.narrator), onclick: () => { keep({ narrator: !g.voice.narrator }); narrator.textContent = said(); narrator.setAttribute('aria-pressed', String(g.voice.narrator)) } })
  const said = () => g.voice.narrator ? 'Narrator reads aloud' : 'Narrator is silent'
  narrator.textContent = said()
  const fill = async focus => {
    const got = await vn().voices()
    if (G !== g || !list.isConnected) return
    if (got.error) return list.replaceChildren(h('p', null, got.error))
    const boxes = frames(allTurns()).boxes.slice(0, g.i + 1), speakers = got.speakers
    list.replaceChildren(...got.people.length ? got.people.map(p => {
      const last = boxes.findLast(b => b.who === p.name)
      const arrow = step => h('button.pl-arrow', { 'aria-label': `${step < 0 ? 'Previous' : 'Next'} voice for ${p.name}`, onclick: async () => {
        const got = await vn().setVoice(p.name, turnVoice(speakers, p.speaker, step))
        if (G !== g) return
        if (got?.error) return note(got.error)
        g.speech.hush()
        fill(`${p.name}|${step}`)
      }, 'data-at': `${p.name}|${step}` }, step < 0 ? '‹' : '›')
      const about = got.speakers.find(s => s.id === p.speaker)?.about
      return h('div.pl-voice', null, h('b', null, p.name), arrow(-1),
        h('span', null, p.speaker ? p.speaker.replace(/_/g, ' ') : 'silent', about && h('small', null, about)), arrow(1),
        h('button.pl-hear', { disabled: !last || !p.speaker, onclick: () => { muted = false; g.speech.hush(); g.speech.replay(last) } }, 'Hear'))
    }) : [h('p', null, 'Nobody has been met yet.')])
    if (focus) [...list.querySelectorAll('[data-at]')].find(b => b.dataset.at === focus)?.focus()
  }
  queueMicrotask(fill)
  return [h('div.pl-paper.pl-log.pl-voices', { tabIndex: 0 }, h('h2', null, 'Voices'), h('div.pl-loud', null, h('label', null, 'Volume', volume), narrator), list),
    h('button.pl-away', { onclick: () => open('menu') }, 'Back')]
}

async function openPage(key) {
  const g = G, sheet = h('div.pl-sheet')
  open('page', sheet, h('button.pl-away', { onclick: close }, 'Put it away'))
  const link = `pages/${key}.css`
  if (!document.querySelector(`link[href="${link}"]`)) document.head.append(h('link', { rel: 'stylesheet', href: link }))
  g.page = { key, sheet }
  try {
    g.page.module = (await import(`./pages/${key}.js`)).default
    if (G === g && g.page?.sheet === sheet) drawPage()
  } catch (error) {
    console.warn(`page ${key}:`, error.message)
    sheet.replaceChildren(h('p.pl-missing', null, `The ${(shownTags().find(t => t.key === key)?.title || PAGES[key][0]).toLowerCase()} page cannot be opened.`))
  }
}

function drawPage() {
  const { key, sheet, module } = G.page || {}
  if (!module) return
  const data = key => G.play.pages.find(p => p.key === key)?.data
  try {
    module.draw(sheet, data(key), { act: action => act(key, action), money: data('money'), weather: data('weather'), art: G.art })
  } catch (error) {
    console.warn(`page ${key}:`, error.message)
    sheet.replaceChildren(h('p.pl-missing', null, `The ${(shownTags().find(t => t.key === key)?.title || PAGES[key][0]).toLowerCase()} page cannot be opened.`))
  }
}

async function act(key, action) {
  const g = G
  if (writing()) return { error: 'The story is still being written.' }
  const got = await vn().act(key, action)
  if (G !== g) return {}
  if (got.error) return { error: got.error }
  g.fresh = false   // act brings its own notices
  take(got.play)
  got.notices?.forEach(t => note(t))
  if (got.turn) { close(); send(got.turn) } else { drawPage(); render() }
  return {}
}

// ---------- hands

function clicked(e) {
  if (!e.target.isConnected) return   // the click that closed a page
  if (e.target.closest('button,input,form,.pl-over>.pl-veil,.pl-slip')) return
  if (G.skipping) return skip(false)
  advance()
}

function wheeled(e) {
  if (G?.play && !G.over && !G.hidden && e.deltaY < 0 && G.intro?.phase !== 'card') open('log')
}

addEventListener('keydown', e => {
  if (!G) return
  if (e.key === 'Escape') {
    e.stopPropagation()   // the shelf behind must not hear it
    if (G.hidden) return hide()
    if (G.over === 'recap') return goOn()
    if (G.over) return close()
    if (!G.play) { location.hash = ''; return }
    if (G.play && !G.error) open('menu')
    return
  }
  if (G.over === 'recap') { if (e.key !== 'Tab') { e.preventDefault(); if (!e.repeat) goOn() } return }
  if (!G.play || G.over || G.error) return
  if (e.key === 'Control') { if (!e.repeat) skip(true); return }
  if (e.ctrlKey || e.metaKey || e.altKey) return skip(false)
  if (e.target.matches?.('input')) return
  if (e.key === 'Enter' || e.key === ' ') { if (!e.target.matches?.('button')) { e.preventDefault(); advance() } }
  else if (['h', 'p'].includes(e.key.toLowerCase())) hide()
  else if (e.key.toLowerCase() === 'v' && !e.repeat) hear()
  else if (e.key.toLowerCase() === 'm' && !e.repeat) mute()
  else if (e.key.toLowerCase() === 's' && !e.repeat) quickSave()
}, true)
addEventListener('keyup', e => { if (G && e.key === 'Control') skip(false) })
addEventListener('blur', () => { if (G?.skipping) skip(false) })
addEventListener('drop', e => { if (G) { e.preventDefault(); e.stopPropagation() } }, true)
addEventListener('hashchange', route)
document.addEventListener('visibilitychange', () => { if (document.hidden) G?.speech?.stop() })
route()

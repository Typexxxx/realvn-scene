import './mock.js'
import { pickOf } from './folder.js'
import { ENGINES, voicing, FEATURES, SPEEDS, WAITS, reading, flip, album, step, SORTS, ROOMS, SIZES, LOOKS, lookSet, presetOf, noKey, esc, cssUrl, safeColour, cut, title, chapterNo, progress, finished, actions, summary, when, sortBooks, search, grouped, look, volumes, width, rows, slipFor } from './parts.js'

const vn = window.vn
const $ = s => document.querySelector(s)
const stage = $('#stage'), over = $('#over'), back = $('#back')
const S = { books: [], open: null, tab: 'profile', q: '', sort: 'Last played', say: '', top: 0, settings: null, gallery: null, leaf: 0, sure: null, away: false, fresh: null, slip: null, rules: [], presets: {}, howTop: 0, bare: false, look: lookSet() }

const PLACE = { cafe: 'the cafe, after closing', hall: 'the great hall, by candlelight', garden: 'the garden, in the rain', attic: 'the attic, by moonlight' }
const LIGHT = { cafe: '#3f8fd8', hall: '#ff8a2a', garden: '#3fa0a8', attic: '#4a6cff' }
const MOON = '<svg viewBox="0 0 18 22" aria-hidden="true"><path d="M5 1c9 2 14 9 11 15-2 4-8 6-13 4 6-1 10-4 10-9 0-4-3-8-8-10z" fill="currentColor"/></svg>'
const LOGO = `<svg class="logo" viewBox="0 0 330 190" role="img" aria-label="RealVN"><defs><linearGradient id="g" x2="0" y2="1"><stop stop-color="#fff"/><stop offset=".5" stop-color="#ffefd2"/><stop offset="1" stop-color="#eba45c"/></linearGradient></defs>
<g stroke-linejoin="round" font-family="Gabriola"><g fill="#fff" stroke="#fff" stroke-width="17" opacity=".92"><path d="M262 22c26 5 42 26 38 52-3 22-22 36-44 35 20-6 32-20 32-39 0-20-10-36-26-48z"/><text x="4" y="132" font-size="176">R</text><text x="92" y="118" font-size="112">eal</text><g font-family="Palatino Linotype" font-weight="700"><text x="196" y="142" font-size="84">V</text><text x="246" y="152" font-size="72">N</text></g></g>
<g fill="url(#g)" stroke="#3a1030" stroke-width="12" paint-order="stroke fill"><path d="M262 22c26 5 42 26 38 52-3 22-22 36-44 35 20-6 32-20 32-39 0-20-10-36-26-48z" fill="#ffd36e"/><text x="4" y="132" font-size="176">R</text><text x="92" y="118" font-size="112">eal</text><g font-family="Palatino Linotype" font-weight="700"><text x="196" y="142" font-size="84">V</text><text x="246" y="152" font-size="72">N</text></g></g></g>
<path d="M66 147c46 18 94 6 132 1" fill="none" stroke="#3a1030" stroke-width="9" stroke-linecap="round"/><path d="M66 147c46 18 94 6 132 1" fill="none" stroke="#ffd36e" stroke-width="3" stroke-linecap="round"/><text x="70" y="181" font-family="Yu Gothic" font-weight="700" font-size="17" letter-spacing="8" fill="#fff" stroke="#3a1030" stroke-width="5" paint-order="stroke fill">リアルノベル</text></svg>`
const MENU = { continue: ['Continue', 'つづきから'], import: ['Import a story', '読み込む'], gallery: ['Gallery', 'ギャラリー'], settings: ['Settings', '設定'], help: ['How to play', '遊び方'], quit: ['Quit', '終了'] }
const NOKEY = 'There is no writer key yet, so no story can be written.'
const ACT = { start: 'Start the story', build: 'Change how it is built', continue: 'Continue', again: 'Read it again', new: 'New story', gallery: 'Gallery' }

/* what a book brings */
const byId = id => S.books.find(b => b.id === id)
const face = b => b.art?.face || b.art?.card || b.art?.figure
const cont = () => sortBooks(S.books.filter(b => b.last && !b.broken), 'Last played')[0]
const isPicture = a => /[/.]/.test(a || '')
/** The painted room when there is one, else one of the four that come with the app. */
function roomOf(b) {
  const kind = b?.runs[0]?.saves[0]?.kind
  let name = ROOMS.includes(kind) ? kind : b ? look(b).room : 'attic'
  if (name === 'cafe' && b.world !== 'modern') name = 'attic'   // the painted cafe is of today
  return { name, src: isPicture(b?.last?.room) ? b.last.room : `art/${name}.webp`, own: isPicture(b?.last?.room) }
}

function vars(b, obi = look(b).obi) {
  const l = look(b), c = safeColour(b.colour), dark = `color-mix(in srgb,${c} 62%,#12060f)`
  return esc(`--c:${c};--dark:${dark};--f:${face(b) ? cssUrl(face(b)) : 'none'};--o:${obi[0]};--oi:${obi[1]};--ink:${l.pale ? (l.kind === 'two' ? '#1d1420' : dark) : '#fff'};--edge:${l.pale ? c : '#fff'};--base:${l.pale ? '#f3ece0' : l.kind === 'two' ? `color-mix(in srgb,${c} 45%,#170b1c)` : c}`)
}
const label = b => esc(`${title(b)}${b.name ? `, with ${b.name}` : ''}. ${progress(b)}`)
const status = b => b.broken ? 'Damaged' : !b.runs.length ? 'Not started' : finished(b) ? 'Finished' : `Chapter ${chapterNo(b, b.runs[0].chapter)}`
const quoted = q => q ? `“${q.replace(/^["“]|["”]$/g, '')}”` : ''
const lettering = b => look(b).font

function cover(b, w, tag = 'button') {
  const l = look(b), fig = b.art?.figure, card = !fig && b.art?.card
  const kind = b.broken ? 'plain gone' : fig ? (fig.includes('/portraits/') ? 'soft' : l.flip ? 'flip' : '') : card ? 'portrait' : 'plain'
  const bg = b.broken ? '' : fig ? `;background-image:${cssUrl(roomOf(b).src)};--bp:${20 + l.k % 60}%` : card ? `;background-image:${cssUrl(card)}` : ''
  const line = b.broken ? 'This story file cannot be read.' : quoted(cut(b.quote, 80))
  return `<${tag} class="cover ${kind}${b.id === S.fresh ? ' arrive' : ''}" data-id="${esc(b.id)}" aria-label="${label(b)}" style="${vars(b)};--cw:${w}px${esc(bg)}">${b.broken || (!fig && !card) ? MOON : fig ? `<img class="fig" src="${esc(fig)}" alt="">` : ''}<b style="font:${lettering(b)};line-height:.98">${esc(cut(title(b), 64))}</b><u><s>${status(b)}</s><q>${esc(line)}</q></u></${tag}>`
}

const inner = (b, no) => {
  const l = look(b)
  const mark = no ?? (b.broken ? '!' : !b.runs.length ? 'new' : finished(b) ? MOON : chapterNo(b, b.runs[0].chapter))
  return `${l.kind === 'pic' ? '<i></i>' : ''}<b style="font:${lettering(b)};font-size:21px${l.long ? ';white-space:normal;text-wrap:balance;text-align:center;font-size:17px;line-height:1.08;padding:4px 0;overflow-wrap:anywhere' : ''}"><span>${esc(cut(title(b), 64))}</span></b><em>${mark}</em>`
}

function spine(b, lean) {
  const l = look(b), gone = b.broken ? ' gone' : '', fresh = b.id === S.fresh ? ' arrive' : '', id = esc(b.id)
  if (volumes(b) === 1) return `<button class="spine ${l.kind}${lean ? ' lean' : ''}${gone}${fresh}" data-id="${id}" aria-label="${label(b)}" style="${vars(b)};--w:${l.w}px;--h:${l.h}px">${inner(b)}</button>`
  const spines = b.runs.slice(0, 3).map((run, r) => `<span class="spine ${l.kind}" style="${vars(b, look({ id: b.id + r }).obi)};--w:${l.w - 3}px;--h:${l.h}px">${inner(b, chapterNo(b, run.chapter))}</span>`).join('')
  return `<button class="box${fresh}" data-id="${id}" aria-label="${label(b)}. ${b.runs.length} stories" style="${vars(b)}">${spines}</button>`
}

/* the shelf */
function shelfHtml() {
  const hit = search(sortBooks(S.books, S.sort), S.q), plain = S.sort === 'Last played' && !S.q
  if (!hit.length) return `<p class="none">No volume called “${esc(cut(S.q, 40))}” here. Try a name, or import the story.</p>`
  if (S.books.length <= 6 && !S.q) {
    const per = hit.length < 5 ? 2 : 3
    let html = ''
    for (let k = 0; k < hit.length; k += per) html += `<div class="row front">${hit.slice(k, k + per).map(b => cover(b, per === 2 ? 244 : 222)).join('')}</div>`
    return html
  }
  const front = plain ? hit.filter(b => !b.broken && b.runs.length && !finished(b)).slice(0, 4) : S.q ? hit.slice(0, 4) : []
  const rest = hit.filter(b => !front.includes(b))
  let html = front.length ? `<div class="row front">${front.map(b => cover(b, 160)).join('')}</div>` : ''
  for (const row of rows(plain ? grouped(rest) : rest, 740)) {
    const used = row.reduce((x, s) => x + width(s), 0)
    // the last volume of a row with room to spare leans against the others
    html += `<div class="row">${row.map((s, j) => s.div ? `<div class="div">${s.div}</div>` : spine(s, j === row.length - 1 && j > 3 && volumes(s) === 1 && used < 712)).join('')}</div>`
  }
  return html
}

function caseHtml() {
  if (!S.books.length) return `<div class="case"><div class="frame"><div class="wood"><div class="empty"><div class="stand"></div><p>Your shelf is empty. Drop a character card here, or import one.</p><button data-menu="import">Import a story</button></div></div></div></div>`
  return `<div class="case"><div class="tools"><label><svg viewBox="0 0 20 20" fill="none" stroke="#ffdfa8" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><circle cx="8.5" cy="8.5" r="6"/><path d="M13 13l5 5"/></svg><input class="find" aria-label="Find a story" placeholder="${S.books.length === 1 ? 'Find your story' : `Find one of your ${S.books.length} stories`}" value="${esc(S.q)}"></label><div class="sort" role="group" aria-label="Sort">${SORTS.map(k => `<button class="${k === S.sort ? 'on' : ''}" aria-pressed="${k === S.sort}" data-sort="${k}">${k}</button>`).join('')}</div></div><div class="frame"><div class="wood">${shelfHtml()}</div></div><div class="tag"></div></div>`
}

/* how this story plays: presets, then every slider and switch */
function howHtml(b) {
  const game = b.game || {}, mine = presetOf(game, S.presets), names = Object.keys(S.presets)
  const presets = names.length ? `<div class="presets" role="group" aria-label="Preset">${names.map(n => `<button class="word" data-preset="${esc(n)}" aria-pressed="${n === mine}">${esc(n)}</button>`).join('')}</div><p class="mix">${mine ? '' : 'Your own mix.'}</p>` : ''
  const one = r => r.kind === 'slider'
    ? `<label class="slide"><b>${esc(r.label)}</b><input type="range" data-rule="${esc(r.key)}" min="${+r.min}" max="${+r.max}" step="1" value="${+(game[r.key] ?? (+r.min + +r.max) / 2)}" aria-label="${esc(r.label)}"><small><i>${esc(r.words?.[0])}</i><i>${esc(r.words?.[1])}</i></small></label>`
    : `<button type="button" class="switch" role="switch" aria-checked="${!!game[r.key]}" data-rule="${esc(r.key)}"><b>${esc(r.label)}</b><span>${esc(r.hint)}</span><em>${game[r.key] ? 'On' : 'Off'}</em></button>`
  const list = [...S.rules].sort((x, y) => (y.kind === 'slider') - (x.kind === 'slider'))
  return `<h2 style="font:400 46px/1 Gabriola">How it plays</h2>${presets}${list.map(one).join('')}`
}

async function rule(game) {
  const b = byId(S.open)
  if (problem(await vn.setStory(b.id, { game }))) return
  const now = byId(S.open)
  if (now) { now.game = game; draw('still') }
}

/* a book taken off the shelf */
function flap(b) {
  const heading = t => `<h2 style="font:400 46px/1 Gabriola">${t}</h2>`
  if (S.tab === 'chapters') {
    const now = b.runs.length && !finished(b) ? chapterNo(b, b.runs[0].chapter) : 0
    const reached = finished(b) ? Infinity : now
    return `${heading('Chapters')}<p>${b.chapters.length ? progress(b) : 'The chapters are planned when you start the story.'}</p><ol class="list">${b.chapters.map((c, k) => `<li class="${k + 1 === now ? 'now' : k + 1 > reached ? 'later' : ''}"><span>${k + 1}</span><span>${k + 1 > reached ? 'Not written yet' : esc(c.title)}</span></li>`).join('')}</ol>`
  }
  if (S.tab === 'saves') {
    const nth = ['First', 'Second', 'Third', 'Fourth', 'Fifth']
    const list = b.runs.map((run, r) => `<h4>${nth[b.runs.length - 1 - r] ? `${nth[b.runs.length - 1 - r]} story` : `Story ${b.runs.length - r}`}</h4>${run.saves.map(s => {
      const pic = isPicture(s.room) ? s.room : `art/${ROOMS.includes(s.kind) ? s.kind : look(b).room}.webp`
      if (S.sure === s.id) return `<div class="keep">${sure('Delete this save?', s.id)}</div>`
      return `<div class="keep"><button class="save" data-save="${esc(s.id)}"><span class="room-pic" style="${esc(`background-image:${cssUrl(pic)}`)}"></span><span><b>Chapter ${chapterNo(b, s.chapter)}</b>${esc(cut(s.place, 60))}<br>${s.auto ? 'Saved by itself' : 'Saved by you'}</span></button><button class="del" data-ask="${esc(s.id)}" aria-label="Delete this save">Delete</button></div>`
    }).join('')}`).join('')
    return `${heading('Saves')}<p>${b.runs.length ? `${b.runs.length} ${b.runs.length > 1 ? 'stories' : 'story'}${b.name ? ` with ${esc(b.name)}` : ''}` : 'Nothing saved yet. Start the story and it saves by itself.'}</p><div class="list">${list}</div>`
  }
  if (b.broken) return `${heading(esc(cut(title(b), 60)))}<p class="q">This story file is damaged.</p><p>It cannot be opened. Your other stories are not affected.</p>`
  const last = b.last, total = b.chapters.length
  const done = !b.runs.length ? 0 : finished(b) ? total : chapterNo(b, b.runs[0].chapter)
  const place = last?.place ? `in ${esc(cut(last.place, 60))}` : `at chapter ${last && chapterNo(b, last.chapter)}`
  const bare = !face(b)
  return `${bare ? '' : '<div class="face"></div>'}<h2 style="font:${lettering(b)};font-size:${lettering(b).includes('Gabriola') ? 74 : 54}px;line-height:1.02">${esc(cut(b.name || title(b), 60))}</h2><p class="sum">${esc(summary(b))}</p>${b.quote ? `<p class="q">${esc(quoted(cut(b.quote, 90)))}</p>` : ''}${last ? `<p>You stopped ${place}, ${when(last.at)}.</p>` : ''}${total ? `<div class="bar" role="img" aria-label="${progress(b)}">${b.chapters.map((_, k) => `<i class="${k < done ? 'd' : ''}"></i>`).join('')}</div>` : ''}<p style="font-size:16px">${progress(b)}.${b.from ? ` Imported from ${esc(cut(b.from, 40))}.` : ''}</p>${last?.recap ? `<h3>Last time</h3><p>${esc(cut(last.recap, 260))}</p>` : ''}`
}

const sure = (question, what) => `<p class="sure">${question} <button data-drop="${esc(what)}">Delete</button><button data-ask="">Keep it</button></p>`

function bookHtml(b) {
  const profile = S.tab === 'profile'
  const body = S.tab === 'how' && !b.broken ? `<div class="body how">${howHtml(b)}</div>` : profile ? `<div class="body${face(b) && !b.broken ? '' : ' bare'}">${flap(b)}</div><div class="acts">${actions(b).map(a => `<button data-act="${a}">${ACT[a]}</button>`).join('')}${S.sure === 'story' ? sure('Sure? It goes to the trash folder.', 'story') : '<button class="del" data-ask="story">Delete this story</button>'}</div>` : flap(b)
  return `<div class="book" style="${vars(b)}">${cover(b, 360, 'div')}<div class="flap${b.broken ? ' gone' : ''}">${body}</div><div class="tabs" role="tablist">${b.broken ? '' : [['profile', 'Profile'], ['chapters', 'Chapters'], ['saves', 'Saves'], ...S.rules.length ? [['how', 'How it plays']] : []].map(([k, t]) => `<button role="tab" aria-selected="${S.tab === k}" class="${S.tab === k ? 'on' : ''}" data-tab="${k}">${t}</button>`).join('')}</div><button class="back" data-back>Put it back on the shelf</button></div>`
}

function settingsHtml() {
  const c = S.settings
  const line = (name, label, value, more = '') => `<label class="field"><span>${label}</span><input name="${name}" value="${esc(value)}" spellcheck="false" autocomplete="off" ${more}></label>`
  const ai = (part, head) => `<h3>${head}</h3>${line(`${part}.url`, 'Address', c[part]?.url)}${line(`${part}.model`, 'Model', c[part]?.model)}<div class="field"><span>Key</span><input name="${part}.key" type="password" aria-label="Key" autocomplete="off" placeholder="${c[part]?.shared ? 'Uses the other key. Type for one of its own.' : c[part]?.key ? 'A key is saved. Type to change it.' : 'No key of your own yet'}">${c[part]?.key && !c[part].shared ? `<button type="button" data-forget="${part}">Remove it</button>` : ''}</div>`
  const t = reading(c.text)
  const row = (name, label, options) => `<div class="field" role="group" aria-label="${label}"><span>${label}</span>${options.map(([value, word]) => `<button type="button" class="word" data-set="${name}" data-value="${value}" aria-pressed="${value === t[name]}">${word}</button>`).join('')}</div>`
  const switches = FEATURES.map(([key, name, what]) => {
    const on = !c.off?.includes(key)
    return `<button type="button" class="switch" role="switch" aria-checked="${on}" data-feature="${key}"><b>${name}</b><span>${what}</span><em>${on ? 'On' : 'Off'}</em></button>`
  }).join('')
  const seen = lookSet(c.look)
  const sizes = SIZES.map(([value, word]) => `<button type="button" class="word" data-look="size" data-value="${value}" aria-pressed="${value === seen.size}">${word}</button>`).join('')
  const looks = LOOKS.map(([key, word]) => `<button type="button" class="word" data-look="${key}" aria-pressed="${seen[key]}">${word}</button>`).join('')
  const v = voicing(c.voice)
  const engines = ENGINES.map(([value, word, what]) => `<button type="button" class="pick" data-voice="engine" data-value="${value}" aria-pressed="${value === v.engine}"><span>${word}</span><span>${what}</span></button>`).join('')
  const narrator = [[false, 'Silent'], [true, 'Read aloud']].map(([value, word]) => `<button type="button" class="word" data-voice="narrator" data-value="${value}" aria-pressed="${value === v.narrator}">${word}</button>`).join('')
  const painting = c.pictures ? `<h3>Pictures</h3><div class="field painters" role="group" aria-label="Who paints">${PAINTERS.map(([value, word]) => `<button type="button" class="word" data-painter="${value}" aria-pressed="${value === c.pictures.service}">${word}</button>`).join('')}</div><div class="painter">${painterHtml(c)}</div>` : ''
  const voices = `<h3>Voices</h3>${engines}<div class="field" role="group" aria-label="Narrator"><span>Narrator</span>${narrator}</div>${line('voice.volume', 'Volume', v.volume, 'type="range" min="0" max="1" step="0.05"')}<label class="field"><span>Qwen folder</span><textarea name="voice.qwen" rows="1" spellcheck="false">${esc(v.qwen)}</textarea></label>`
  return `<form class="sheet paper"><h2>Settings</h2>${noKey(c) ? `<p class="nokey">${NOKEY} Type it under "Writing the scenes".</p>` : ''}<div class="leaves"><div>${line('player', 'Your name', c.player)}${ai('plan', 'Planning the story')}${ai('write', 'Writing the scenes')}${voices}<h3>Characters from the extension</h3>${line('characters', 'Folder', c.characters, 'placeholder="Extension\'s characters folder. Empty: beside the app" aria-label="Extension\'s characters folder"')}</div><div><h3>Reading</h3>${row('speed', 'Speed', SPEEDS)}${row('auto', 'Auto wait', WAITS)}<h3>Easy on the eyes</h3><div class="field" role="group" aria-label="Text size"><span>Text size</span>${sizes}</div><div class="looks">${looks}</div>${painting}<h3>Around the story</h3>${switches}</div></div><p class="hint" role="status">${esc(S.say)}</p><div class="go"><button>Keep these</button><button type="button" data-close>Put it away</button></div></form>`
}

/* who paints: ComfyUI here, or an online service with the player's own key */
const PAINTERS = [['comfy', 'ComfyUI here'], ['openrouter', 'OpenRouter'], ['venice', 'Venice'], ['runpod', 'RunPod'], ['openai', 'Another address']]
const PAINTER_SAYS = {
  comfy: 'Free. Painted on your own graphics card while you read.',
  openrouter: 'Nano Banana and others. They refuse adult pictures.',
  venice: 'Anime. Draws adult pictures when they are on.',
  runpod: 'Your own serverless endpoint running the ComfyUI worker. The model is a checkpoint file on it.',
  openai: 'Any service that answers at /images/generations.'
}
function painterHtml(c) {
  const p = c.pictures, on = p.service
  const line = (name, label, value, more = '') => `<label class="field"><span>${label}</span><input name="${name}" value="${esc(value || '')}" spellcheck="false" autocomplete="off" ${more}></label>`
  if (on === 'comfy') return `<p class="says">${PAINTER_SAYS.comfy}</p>${line('comfy', 'Address', c.comfy)}`
  const s = p.services[on]
  const address = on === 'runpod' ? line('pictures.url', 'Endpoint', s.url, 'placeholder="The ID of your endpoint"') : on === 'openai' ? line('pictures.url', 'Address', s.url) : ''
  const key = `<div class="field"><span>Key</span><input name="pictures.key" type="password" aria-label="Picture key" autocomplete="off" placeholder="${s.shared ? 'Uses your writing key. Type for one of its own.' : s.key ? 'A key is saved. Type to change it.' : 'No key of your own yet'}">${s.key && !s.shared ? `<button type="button" data-unkey="${on}">Remove it</button>` : ''}</div>`
  const adult = [[false, 'Off'], [true, 'On']].map(([value, word]) => `<button type="button" class="word" data-adult="${value}" aria-pressed="${value === !!p.adult}">${word}</button>`).join('')
  return `<p class="says">${PAINTER_SAYS[on]} Each picture is paid from your own account.</p>${address}${line('pictures.model', 'Model', s.model)}${key}<div class="field" role="group" aria-label="Adult pictures"><span>Adult pictures</span>${adult}</div><p class="says">Only ever grown characters: nobody without a stated adult age is painted online.</p>`
}

/* the picture album: every print loads only when its page comes near */
const print = s => `<button class="print ${s.kind === 'person' ? 'person' : s.kind === 'room' ? 'room' : 'scene'}" data-shot="${s.i}" aria-label="${esc(`${s.name || s.kind}, ${s.story}`)}"><img src="${esc(s.url)}" alt="" loading="lazy" decoding="async"><span>${esc(cut(s.name, 40))}</span></button>`
function albumHtml() {
  const one = byId(S.gallery.story), { pages } = album(sortBooks(S.books, 'Last played'), S.gallery.id)
  const which = one ? `<div class="which" role="group" aria-label="Which pictures">${[[one.id, cut(title(one), 40)], ['', 'All stories']].map(([id, word]) => `<button data-album="${esc(id)}" aria-pressed="${(S.gallery.id || '') === id}">${esc(word)}</button>`).join('')}</div>` : ''
  const body = pages.map(p => `<section>${S.gallery.id ? '' : `<h3>${esc(cut(p.title, 64))}</h3>`}${p.scenes.length ? `<div class="scenes">${p.scenes.map(print).join('')}</div>` : ''}${p.small.length ? `<div class="small">${p.small.map(print).join('')}</div>` : ''}</section>`).join('')
  return `<div class="album"><div class="leaf paper"><header><h2>Gallery</h2>${which}<button class="away" data-close>Put it away</button></header><div class="prints">${body || '<div class="slots" aria-hidden="true"><i></i><i></i><i></i></div><p class="none">No pictures yet. They are painted while you read, and kept here.</p>'}</div></div></div>`
}

/* drawing */
let painted = ''
function backdrop(b) {
  const room = roomOf(b), fig = b && !b.broken && b.art?.figure, card = b && !b.broken && !fig && b.art?.card
  const key = `${room.src}|${fig || card || ''}`
  if (key !== painted) {
    painted = key
    back.innerHTML = `<div class="room" style="${esc(`background-image:${cssUrl(room.src)}`)}"></div><div class="pin">${fig ? `<img class="who${fig.includes('/portraits/') ? ' card' : ''}" src="${esc(fig)}" alt="">` : card ? `<img class="who card" src="${esc(card)}" alt="">` : ''}</div><div class="light" style="background:radial-gradient(60% 80% at 22% 30%,${LIGHT[room.name]},transparent)"></div><div class="shade"></div>`
  }
  return room.own ? '' : room.name
}

function draw(how = '') {
  const open = byId(S.open), latest = cont(), newest = sortBooks(S.books, 'Last played')[0]
  if (S.open && !open) S.open = null
  const wood = stage.querySelector('.wood')
  if (wood) S.top = wood.scrollTop
  const prints = stage.querySelector('.prints')
  if (prints) S.leaf = prints.scrollTop
  const how_ = stage.querySelector('.how')
  S.howTop = how_ ? how_.scrollTop : 0
  const room = backdrop(open || latest || newest)
  stage.className = how
  const menu = Object.entries(MENU).filter(([k]) => k !== 'continue' || latest).map(([k, [en, ja]]) => `<button data-menu="${k}">${MOON}${en}<small lang="ja">${ja}</small>${k === 'continue' ? `<q>${esc(cut(title(latest), 34))}, ${finished(latest) ? 'finished' : `chapter ${chapterNo(latest, latest.last.chapter)}`}</q>` : ''}</button>`).join('')
  stage.innerHTML = `<canvas id="air" width="1600" height="900"></canvas>${LOGO}<nav class="menu" aria-label="Main menu">${menu}</nav><p class="say" role="status">${S.settings ? '' : esc(S.say)}</p>${S.bare && !S.settings && !S.gallery ? `<div class="firstkey paper"><p>${NOKEY}</p><button data-menu="settings">Put your key in Settings</button></div>` : ''}${S.settings ? settingsHtml() : S.gallery ? albumHtml() : open ? bookHtml(open) : caseHtml()}`
  fitText()
  const now = stage.querySelector('.wood')
  if (now) now.scrollTop = S.top
  const leaf = stage.querySelector('.prints')
  if (leaf) leaf.scrollTop = S.leaf
  const list = stage.querySelector('.how')
  if (list) list.scrollTop = S.howTop
  if (!S.settings) S.say = ''
  air(room)
}

/** Shrink titles until they fit where they are printed. */
function fitText() {
  const shrink = (el, over) => { for (let k = 0; k < 12; k++) { if (!over(el)) return; el.style.fontSize = `${parseFloat(getComputedStyle(el).fontSize) * .92}px` } }
  stage.querySelectorAll('.spine b').forEach(b => shrink(b, e => e.scrollHeight > e.clientHeight || e.scrollWidth > e.clientWidth))
  stage.querySelectorAll('.cover b').forEach(b => shrink(b, e => e.offsetHeight > e.parentElement.clientHeight * .46 || e.scrollWidth > e.clientWidth + 1))
  stage.querySelectorAll('.body:not(.how) h2').forEach(h => shrink(h, e => e.offsetHeight > 150))
}

// rain in the garden, dust in the light everywhere else
let raf = 0
function air(room) {
  cancelAnimationFrame(raf)
  $('#air').getContext('2d').clearRect(0, 0, 1600, 900)
  if (S.look.calm || matchMedia('(prefers-reduced-motion:reduce)').matches) return
  const c = $('#air').getContext('2d'), rain = room === 'garden'
  const P = (air.p?.rain === rain && air.p.list) || Array.from({ length: rain ? 90 : 42 }, () => ({ x: Math.random() * 1600, y: Math.random() * 900, s: .4 + Math.random() }))
  air.p = { rain, list: P }
  const go = () => {
    c.clearRect(0, 0, 1600, 900)
    c.strokeStyle = c.fillStyle = rain ? 'rgba(200,230,240,.33)' : room === 'hall' ? '#ffc36b' : '#cfe6ff'
    for (const p of P) {
      if (rain) { p.y += 15 * p.s; p.x -= 1.6 * p.s; c.beginPath(); c.moveTo(p.x, p.y); c.lineTo(p.x + 2, p.y - 20 * p.s); c.stroke() }
      else { p.y -= .22 * p.s; p.x += Math.sin(p.y / 60 + p.s * 9) * .25; c.globalAlpha = .16 + .3 * Math.abs(Math.sin(p.y / 45 + p.s * 7)); c.beginPath(); c.arc(p.x, p.y, 1.1 + p.s, 0, 7); c.fill() }
      if (p.y > 930) { p.y = -20; p.x = Math.random() * 1700 }
      if (p.y < -10) p.y = 910
    }
    c.globalAlpha = 1
    raf = requestAnimationFrame(go)
  }
  go()
}

/* slips of paper */
function slip(next) {
  S.slip = next
  over.innerHTML = !next ? '' : next.kind === 'shot' ? shotHtml(next) : `<div class="veil"></div><div class="slip paper" role="dialog" aria-modal="true">${SLIP[next.kind](next)}</div>`
  over.querySelector('input,.go button,.shot [data-close]')?.focus()
}
function shotHtml({ shots, i }) {
  const s = shots[i], many = shots.length > 1
  const turn = (dir, word, mark) => many ? `<button data-turn="${dir}" aria-label="${word}">${mark}</button>` : ''
  return `<div class="veil"></div><div class="shot" role="dialog" aria-modal="true">${turn(-1, 'Picture before', '‹')}<figure class="paper ${s.kind === 'person' ? 'person' : ''}"><img src="${esc(s.url)}" alt="${esc(s.name)}"><figcaption><span>${esc(cut(s.name, 60))}<small>${esc(cut(s.story, 60))} · ${i + 1} of ${shots.length}</small></span><button data-close>Close</button></figcaption></figure>${turn(1, 'Next picture', '›')}</div>`
}
const leafTo = dir => slip({ ...S.slip, i: step(S.slip.i, dir, S.slip.shots.length) })
const picks = (name, chosen, options) => options.map(([value, word, line]) => `<button type="button" class="pick" data-pick="${name}" data-value="${value}" aria-pressed="${value === chosen}"><span>${word}</span><span>${line}</span></button>`).join('')
const SLIP = {
  error: s => `<h2>Something got in the way</h2><p>${esc(s.text)}</p><div class="go"><button data-close>All right</button></div>`,
  writing: s => `${MOON.replace('<svg', '<svg class="moon"')}<h2 style="text-align:center">Writing your story</h2><div class="ink" aria-hidden="true"><i></i><i></i><i></i></div><p class="note" role="status" style="text-align:center">${esc(s.note || 'This can take a minute.')}</p>${vn.stopPlan ? '<div class="go"><button data-stop>Cancel</button></div>' : ''}`,
  help: () => `<h2>How to play</h2>${HELP.map(([head, text]) => `<h3>${head}</h3><p>${text}</p>`).join('')}<div class="go"><button data-close>All right</button></div>`,
  ask: s => `<h2>${s.only ? 'How it is built' : 'Before the first page'}</h2>${s.name ? `<label class="field"><span>Your name</span><input class="player" maxlength="40" autocomplete="off" placeholder="What should they call you?"></label>` : ''}${s.build ? `<h3>How long</h3>${picks('length', s.length, [['short', 'Short', 'Three chapters, an evening or two.'], ['season', 'A season', 'Eight to twelve chapters.'], ['open', 'Open', 'Five chapters at first, and no set end.']])}<h3>How much may it invent</h3>${picks('invent', s.invent, [['close', 'Close', 'Keeps to what the card says, with one new face at most.'], ['some', 'Some', 'Adds a few people and places where the story needs them.'], ['free', 'Free', 'Starts from the card and fills a whole cast around it.']])}` : ''}<p class="hint" role="status"></p><div class="go"><button data-begin>${s.only ? 'Keep it so' : 'Begin'}</button><button data-close>Not yet</button></div>`
}

const HELP = [
  ['Import', 'Drop a character card or a Janitor chat on the window, or press Import a story. Put your writer key in Settings first.'],
  ['Start', 'Take the book off the shelf and press Start the story. It plans the chapters, then writes as you go. How it plays, on the side of the book, sets how hard it is.'],
  ['Play', 'Click to read on. Pick a choice or type your own line. The menu in the story saves, loads and opens the pages around it.'],
  ['Pictures', 'Painting needs ComfyUI running on this computer. Without it you play with the pictures that come along.'],
  ['Voices', 'Settings picks who reads: Qwen (needs the graphics card), Kokoro, or nobody.']]
const problem = answer => { const text = slipFor(answer); if (text) slip({ kind: 'error', text }); return !!text }
const play = (b, saveId) => { location.hash = `play/${b.id}/${saveId}` }

async function prepare(b, act) {
  const config = await vn.settings()
  if (problem(config)) return
  const ask = { kind: 'ask', id: b.id, only: act === 'build', build: act === 'build' || (act === 'start' && !b.planned), name: act !== 'build' && !config.player, length: b.setting?.length || 'season', invent: b.setting?.invent || 'some', player: config.player }
  if (ask.build || ask.name) slip(ask)
  else begin(ask)
}

async function begin(a) {
  let player = a.player
  if (a.name) {
    player = over.querySelector('.player').value.trim()
    if (!player) { over.querySelector('.hint').textContent = 'Type a name first.'; return over.querySelector('.player').focus() }
    if (problem(await vn.setSettings({ player }))) return
  }
  if (a.build && problem(await vn.setStory(a.id, { length: a.length, invent: a.invent }))) return
  if (a.only) { slip(null); return reload() }
  slip({ kind: 'writing', id: a.id })
  const answer = await vn.start(a.id, { player })
  if (answer?.stopped) { slip(null); return reload() }
  if (problem(answer)) return reload()
  slip(null)
  await reload()
  play({ id: a.id }, answer.saveId)
}

async function reload() {
  const [books, config, rules, presets] = await Promise.all([vn.library(), vn.settings(), vn.gameSettings?.(), vn.gamePresets?.()])
  if (problem(books)) return
  if (!config?.error) wear(config?.look, config)
  S.rules = Array.isArray(rules) ? rules : []
  S.presets = presets && !presets.error ? presets : {}
  S.books = books
  if (!S.settings && !S.away) draw('still')
}

/** The look goes on <html>, where every screen's style reads it. */
function wear(look, config) {
  S.look = lookSet(look)
  const root = document.documentElement
  root.dataset.size = S.look.size
  for (const [key] of LOOKS) if (S.look[key]) root.dataset[key] = 'true'; else delete root.dataset[key]
  if (config) S.bare = noKey(config)
}

async function imported(answer) {
  if (!answer || problem(answer)) return
  Object.assign(S, { open: null, settings: null, gallery: null, q: '', fresh: answer.id })
  await reload()
  const el = stage.querySelector('.wood .arrive'), wood = stage.querySelector('.wood')
  if (el) wood.scrollTop = el.closest('.row').offsetTop - 30
  setTimeout(() => { S.fresh = null }, 1200)
}

function take(el) {
  const r = el.getBoundingClientRect(), f = stage.getBoundingClientRect(), k = f.width / 1600
  Object.assign(S, { open: el.dataset.id, tab: 'profile', sure: null })
  draw('opening')
  const c = stage.querySelector('.book .cover')
  c.style.setProperty('--fx', `${(r.left - f.left + r.width / 2) / k - 880}px`)
  c.style.setProperty('--fy', `${(r.top - f.top + r.height / 2) / k - 410}px`)
  stage.querySelector('.acts button,.back').focus({ preventScroll: true })
}

function putBack() {
  const id = S.open
  Object.assign(S, { open: null, sure: null })
  draw()
  stage.querySelector(`.case [data-id="${CSS.escape(id)}"]`)?.focus({ preventScroll: true })
}

function close() {
  const was = S.slip
  if (was) {
    slip(null)
    if (was.kind === 'shot') stage.querySelector(`[data-shot="${was.i}"]`)?.focus()
    return
  }
  const tried = S.settings
  Object.assign(S, { settings: null, gallery: null, say: '' })
  if (tried) { wear(S.kept); air(backdrop(byId(S.open) || cont())) }
  draw()
}

function openAlbum(story) {
  Object.assign(S, { gallery: { story, id: story }, settings: null, leaf: 0 })
  draw('still')
  stage.querySelector('.away').focus()
}

async function drop(what) {
  if (problem(await (what === 'story' ? vn.removeStory(S.open) : vn.removeSave(S.open, what)))) return
  if (what === 'story') S.open = null
  S.sure = null
  await reload()
}

async function menu(which) {
  if (which === 'help') slip({ kind: 'help' })
  else if (which === 'continue') { const b = cont(); play(b, b.last.saveId) }
  else if (which === 'import') imported(await vn.importFile())
  else if (which === 'gallery') openAlbum(null)
  else if (which === 'quit') vn.quit()
  else {
    const config = await vn.settings()
    if (problem(config)) return
    S.kept = lookSet(config.look)
    Object.assign(S, { settings: config, gallery: null, open: null, say: '' })
    draw()
  }
}

document.addEventListener('click', async e => {
  if (S.away) return
  if (S.slip?.kind === 'shot' && e.target.matches('.veil,.shot')) return close()
  const el = e.target.closest('button')
  if (!el) return
  const d = el.dataset
  if ('close' in d) close()
  else if ('begin' in d) begin(S.slip)
  else if ('stop' in d) { el.disabled = true; over.querySelector('.note').textContent = 'Stopping…'; problem(await vn.stopPlan(S.slip.id)) }
  else if (d.preset) rule({ ...byId(S.open).game, ...S.presets[d.preset] })
  else if (d.rule) rule({ ...byId(S.open).game, [d.rule]: !byId(S.open).game?.[d.rule] })
  else if (d.look) {
    S.settings.look = lookSet({ ...lookSet(S.settings.look), [d.look]: d.look === 'size' ? d.value : el.getAttribute('aria-pressed') !== 'true' })
    stage.querySelectorAll(`[data-look="${d.look}"]`).forEach(p => p.setAttribute('aria-pressed', d.look === 'size' ? p === el : S.settings.look[d.look]))
    wear(S.settings.look)
    air(backdrop(byId(S.open) || cont()))
  }
  else if (d.pick) { S.slip[d.pick] = d.value; over.querySelectorAll(`[data-pick="${d.pick}"]`).forEach(p => p.setAttribute('aria-pressed', p === el)) }
  else if (d.menu) menu(d.menu)
  else if ('back' in d) putBack()
  else if ('ask' in d) { S.sure = d.ask || null; draw('still'); stage.querySelector('.sure [data-ask],[data-ask]')?.focus({ preventScroll: true }) }
  else if (d.drop) drop(d.drop)
  else if (d.shot) slip({ kind: 'shot', i: +d.shot, shots: album(sortBooks(S.books, 'Last played'), S.gallery.id).shots })
  else if (d.turn) { leafTo(+d.turn); over.querySelector(`[data-turn="${d.turn}"]`).focus() }
  else if ('album' in d) { Object.assign(S.gallery, { id: d.album || null }); stage.querySelector('.prints').scrollTop = 0; draw('still') }
  else if (d.set) {
    S.settings.text = { ...reading(S.settings.text), [d.set]: d.value }
    stage.querySelectorAll(`[data-set="${d.set}"]`).forEach(p => p.setAttribute('aria-pressed', p === el))
  } else if (d.painter) {
    S.settings.pictures.service = d.painter
    stage.querySelectorAll('[data-painter]').forEach(p => p.setAttribute('aria-pressed', p === el))
    stage.querySelector('.painter').innerHTML = painterHtml(S.settings)
  } else if (d.adult) {
    S.settings.pictures.adult = d.adult === 'true'
    stage.querySelectorAll('[data-adult]').forEach(p => p.setAttribute('aria-pressed', p === el))
  } else if (d.unkey) {
    if (problem(await vn.setSettings({ pictures: { forget: d.unkey } }))) return
    S.settings.pictures.services[d.unkey].key = false
    S.say = 'The key is removed.'
    draw('still')
  } else if (d.voice) {
    S.settings.voice = { ...voicing(S.settings.voice), [d.voice]: d.voice === 'narrator' ? d.value === 'true' : d.value }
    stage.querySelectorAll(`[data-voice="${d.voice}"]`).forEach(p => p.setAttribute('aria-pressed', p === el))
  } else if (d.feature) {
    S.settings.off = flip(S.settings.off, d.feature)
    const on = !S.settings.off.includes(d.feature)
    el.setAttribute('aria-checked', on)
    el.querySelector('em').textContent = on ? 'On' : 'Off'
  } else if (d.tab) { S.tab = d.tab; S.sure = null; draw('still'); stage.querySelector(`[data-tab="${d.tab}"]`).focus() }
  else if (d.sort) { S.sort = d.sort; S.top = 0; stage.querySelector('.wood').scrollTop = 0; draw('still') }
  else if (d.save) play(byId(S.open), d.save)
  else if (d.forget) {
    if (problem(await vn.setSettings({ [d.forget]: { key: '' } }))) return
    S.settings[d.forget].key = false
    for (const part of [S.settings.plan, S.settings.write]) if (part.shared) part.key = part.shared = false
    S.say = 'The key is removed.'
    draw('still')
  } else if (d.act) {
    const b = byId(S.open)
    if (d.act === 'continue') play(b, b.last.saveId)
    else if (d.act === 'again') play(b, b.runs[0].saves[0]?.id ?? b.last.saveId)
    else if (d.act === 'gallery') openAlbum(b.id)
    else prepare(b, d.act)
  } else if (d.id) take(el)
})

document.addEventListener('submit', async e => {
  if (S.away) return
  e.preventDefault()
  const part = { plan: {}, write: {}, text: reading(S.settings.text), off: S.settings.off || [], voice: voicing(S.settings.voice), look: lookSet(S.settings.look) }
  if (S.settings.pictures) part.pictures = { service: S.settings.pictures.service, adult: !!S.settings.pictures.adult }
  for (const [name, value] of new FormData(e.target)) {
    const [group, field] = name.split('.')
    if (!field) part[group] = value.trim()
    else if (field !== 'key' || value) part[group][field] = value.trim()
  }
  part.voice = voicing(part.voice)
  if (problem(await vn.setSettings(part))) return
  const config = await vn.settings()
  if (problem(config)) return
  S.kept = part.look
  wear(part.look, config)
  Object.assign(S, { settings: { ...config, look: part.look }, say: 'Kept.' })
  draw('still')
})

document.addEventListener('change', e => {
  if (!S.away && e.target.matches('input[data-rule]')) rule({ ...byId(S.open).game, [e.target.dataset.rule]: +e.target.value })
})

document.addEventListener('input', e => {
  if (!e.target.matches('.find')) return
  S.q = e.target.value
  const wood = stage.querySelector('.wood')
  wood.innerHTML = shelfHtml()
  wood.scrollTop = 0
  fitText()
})

document.addEventListener('keydown', e => {
  if (S.away) return
  if (S.slip?.kind === 'shot' && e.key.startsWith('Arrow')) {
    const dir = { ArrowRight: 1, ArrowLeft: -1 }[e.key]
    if (dir && S.slip.shots.length > 1) { e.preventDefault(); leafTo(dir) }
    return
  }
  if (e.key === 'Escape') {
    if (S.slip) return S.slip.kind === 'writing' ? undefined : close()
    if (S.settings || S.gallery) return close()
    if (S.open) putBack()
    return
  }
  if (e.key === 'Enter' && e.target.matches('.player')) return begin(S.slip)
  const dir = { ArrowRight: 1, ArrowLeft: -1 }[e.key]
  if (!dir || S.open || S.slip || S.settings || S.gallery || e.target.matches('input')) return
  const all = [...stage.querySelectorAll('.wood [data-id]')], at = all.indexOf(document.activeElement)
  all[(at + dir + all.length) % all.length]?.focus()
})

// the little tag that names a spine
function tag(e) {
  const t = stage.querySelector('.tag')
  if (!t) return
  const el = e.target.closest?.('.spine[data-id],.box')
  if (!el) return t.classList.remove('on')
  const b = byId(el.dataset.id), f = stage.querySelector('.case').getBoundingClientRect(), r = el.getBoundingClientRect(), k = f.width / 818
  t.style.cssText = `--c:${safeColour(b.colour)};left:${Math.min(Math.max(0, (r.left - f.left) / k - 60), 500)}px`
  t.innerHTML = `<b style="font:${lettering(b)};font-size:${lettering(b).includes('Gabriola') ? 27 : 20}px;line-height:1.15">${esc(title(b))}</b>${b.name ? `with ${esc(b.name)}<br>` : ''}${b.broken ? 'This story file is damaged.' : progress(b)}${b.runs.length > 1 ? `<br>${b.runs.length} stories in this box` : ''}`
  const top = (r.top - f.top) / k - t.offsetHeight - 8
  t.style.top = `${top > 0 ? top : (r.bottom - f.top) / k + 8}px`
  t.classList.add('on')
}
document.addEventListener('mouseover', tag)
document.addEventListener('focusin', tag)
document.addEventListener('mousemove', e => {
  back.style.setProperty('--mx', S.look.calm ? 0 : (e.clientX / innerWidth - .5) * 2)
  back.style.setProperty('--my', S.look.calm ? 0 : (e.clientY / innerHeight - .5) * 2)
})

// a card dropped anywhere on the window
document.addEventListener('dragover', e => e.preventDefault())
document.addEventListener('drop', async e => {
  if (S.away) return
  e.preventDefault()
  const entry = e.dataTransfer.items[0]?.webkitGetAsEntry?.()
  let file = e.dataTransfer.files[0], along = ''
  if (!file || S.slip?.kind === 'writing') return
  slip(null)
  if (entry?.isDirectory) {   // a whole folder: its card, with its chat
    const inside = await new Promise((yes, no) => entry.createReader().readEntries(yes, no)).catch(() => [])
    const open = name => new Promise((yes, no) => inside.find(f => f.name === name).file(yes, no))
    const { card, chat } = pickOf(inside.filter(f => f.isFile).map(f => f.name))
    if (!card) return void problem({ error: 'There is no character card or chat in that folder.' })
    file = await open(card)
    if (chat) along = await (await open(chat)).text()
  }
  imported(await vn.importBytes(file.name, new Uint8Array(await file.arrayBuffer()), along))
})

// a book from Janitor arrives with a flourish, unless something is open
vn.on('library', got => got?.arrived && !S.open && !S.settings && !S.gallery && !S.away ? imported({ id: got.arrived }) : reload())
vn.on('planning', p => {
  if (S.slip?.kind === 'writing' && p.storyId === S.slip.id && p.note) over.querySelector('.note').textContent = p.note
})

// while the play screen lies over the shelf, the shelf sleeps
const route = () => {
  const away = location.hash.startsWith('#play/')
  if (away === S.away) return
  S.away = away
  if (away) { slip(null); cancelAnimationFrame(raf) }
  else { Object.assign(S, { open: null, settings: null, gallery: null, sure: null }); reload() }
}
addEventListener('hashchange', route)

const noise = (f, m, o) => `url("data:image/svg+xml,${encodeURIComponent(`<svg xmlns='http://www.w3.org/2000/svg' width='600' height='600'><filter id='n' x='0' y='0' width='100%' height='100%'><feTurbulence type='fractalNoise' baseFrequency='${f}' numOctaves='4' seed='4' stitchTiles='stitch'/><feColorMatrix values='${m}'/></filter><rect width='600' height='600' fill='${o}'/><rect width='600' height='600' filter='url(#n)'/></svg>`)}")`
const root = document.documentElement.style
root.setProperty('--wood', noise('.006 .16', '0 0 0 0 .2  0 0 0 0 .07  0 0 0 0 .02  2.6 0 0 0 -.95', '#c98a56'))
root.setProperty('--paper', noise('.7', '0 0 0 0 .45  0 0 0 0 .36  0 0 0 0 .34  .5 0 0 0 -.2', '#fff'))

const fit = () => root.setProperty('--k', Math.min(innerWidth / 1600, innerHeight / 900))
addEventListener('resize', fit)
fit()

await document.fonts.ready
await reload()
route()

// The shelf's logic that needs no window.
export const SORTS = ['Last played', 'Name', 'Newest', 'Colour']
export const FONT = ['400 1.62em Gabriola', '400 1.3em Impact', "italic 700 1.2em 'Palatino Linotype'", "700 1.02em 'Segoe Print'", '700 1.16em Bahnschrift',
  '700 1.22em Constantia', "italic 700 1.12em 'Trebuchet MS'", "400 1.16em 'Javanese Text'", '400 1.2em Georgia', '700 1.16em Georgia']
const OBI = [['#f6efe2', '#3a1420'], ['#e8c43a', '#2a1500'], ['#cf3329', '#fff'], ['#fff', '#26222e'], ['#231d35', '#ffd98a']]
export const ROOMS = ['cafe', 'hall', 'garden', 'attic']

const ENT = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }
export const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ENT[c])
export const cssUrl = s => `url("${String(s).replace(/["\\\n\r\f]/g, c => encodeURIComponent(c))}")`
export const safeColour = c => /^#[0-9a-f]{6}$/i.test(c) ? c : '#6b5a4a'
export const cut = (s, n) => { const a = [...String(s ?? '')]; return a.length > n ? a.slice(0, n - 1).join('') + '…' : a.join('') }
export const hash = s => [...String(s)].reduce((h, c) => (h * 31 + c.codePointAt(0)) >>> 0, 7)

export const title = b => b.title || b.name || 'Unreadable story'
export const finished = b => b.runs[0]?.state === 'finished'
/** The chapter being read, counted from 1. The saved number starts at 0 and reaches the count at the very end. */
export const chapterNo = (b, chapter) => Math.min((chapter || 0) + 1, b.chapters.length || Infinity)
export function progress(b) {
  if (b.broken) return 'Damaged'
  if (!b.runs.length) return 'Not started'
  if (finished(b)) return 'Finished'
  const n = chapterNo(b, b.runs[0].chapter)
  return b.chapters.length ? `Chapter ${n} of ${b.chapters.length}` : `Chapter ${n}`
}

export const actions = b => b.broken ? [] : !b.runs.length ? ['start', ...(b.planned ? [] : ['build']), 'gallery']
  : [finished(b) ? 'again' : 'continue', 'new', 'gallery']

export const summary = b => b.age ? `${b.age}, ${b.who || ''}`.replace(/, $/, '') : (b.who || '').replace(/^./, c => c.toUpperCase())

export function when(at, now = new Date()) {
  const d = new Date(at)
  const days = Math.round((new Date(now).setHours(0, 0, 0, 0) - new Date(d).setHours(0, 0, 0, 0)) / 864e5)
  if (days <= 0) return 'earlier today'
  if (days === 1) return 'yesterday'
  return days < 7 ? `on ${d.toLocaleDateString('en-US', { weekday: 'long' })}` : 'a while ago'
}

const hue = colour => {
  const [r, g, b] = [1, 3, 5].map(i => parseInt(safeColour(colour).slice(i, i + 2), 16) / 255)
  const max = Math.max(r, g, b), d = max - Math.min(r, g, b)
  return d < .12 ? 400 + max : ((max === r ? (g - b) / d + 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4) % 6) * 60
}

export function sortBooks(list, how) {
  const newest = (a, b) => String(b.created).localeCompare(String(a.created))
  const by = {
    'Last played': (a, b) => String(b.last?.at ?? '').localeCompare(String(a.last?.at ?? '')) || newest(a, b),
    Name: (a, b) => String(a.name || title(a)).localeCompare(String(b.name || title(b))),
    Newest: newest,
    Colour: (a, b) => hue(a.broken ? '' : a.colour) - hue(b.broken ? '' : b.colour)
  }
  return [...list].sort(by[how])
}

export const search = (list, q) => list.filter(b => `${title(b)} ${b.name ?? ''} ${b.who ?? ''}`.toLowerCase().includes(q.toLowerCase()))

export function grouped(list) {
  const group = b => b.broken ? 3 : !b.runs.length ? 1 : finished(b) ? 2 : 0
  return ['Reading', 'Not started', 'Finished', 'Damaged'].flatMap((div, k) => {
    const g = list.filter(b => group(b) === k)
    return g.length ? [{ div }, ...g] : []
  })
}

/** How a volume looks from the side; made from the book alone, so it stays the same. */
export function look(b) {
  const k = hash(b.id), t = [...title(b)].length, face = b.art?.face || b.art?.card
  const w = t > 40 ? 68 : t > 28 ? 56 : t > 16 ? 46 : 32 + k % 4 * 4
  const kind = t > 16 ? (k % 2 && t < 19 ? 'two' : 'line') : face && t < 14 && k % 3 ? 'pic' : k % 2 ? 'two' : 'line'
  return { w, h: t > 40 ? 230 : 200 + k % 6 * 5, long: t > 16, kind, pale: k % 5 < 2, obi: OBI[k % 5], flip: !!(k >> 3 & 1),
    room: ROOMS[(k >>> 5) % 4], font: FONT[b.lettering] ?? FONT[0], k }
}

export const volumes = b => Math.min(b.runs.length, 3) || 1
export const width = s => s.div ? 32 : volumes(s) > 1 ? (look(s).w - 2) * volumes(s) + 14 : look(s).w + 1

export function rows(items, max) {
  const out = []
  let row = [], x = 0
  for (const s of items) {
    if (row.length && x + width(s) > max) {
      // a divider never stands alone at the end of a shelf
      const carry = row.at(-1).div ? [row.pop()] : []
      if (row.length) out.push(row)
      row = carry
      x = carry.length ? width(carry[0]) : 0
    }
    row.push(s)
    x += width(s)
  }
  if (row.length) out.push(row)
  return out
}

/* the switches and the reading in the settings; speed and auto are the words ui/play-logic.js reads */
export const FEATURES = [['map', 'Map', 'A folded map of the places you know; go there from it.'], ['people', 'People', 'Who you have met and where you stand with them.'],
  ['journal', 'Journal', 'What happened so far, written down.'], ['calendar', 'Calendar', 'The days, and what is coming up.'],
  ['jobs', 'Work', 'Take a job and earn money.'], ['shop', 'Shop & bag', 'Buy things, carry them, give them away.'],
  ['casino', 'Casino', 'Games of chance with your money.'], ['stocks', 'Stocks', 'Buy shares and watch the prices move.'],
  ['phone', 'Phone', 'Write to people, and they write to you (letters in old worlds).'], ['chess', 'Chess', 'Play whoever is here, for fun or for money.'],
  ['weather', 'Weather', 'Rain, snow and storms that change what you can do.'], ['make', 'Making things', 'Cook, sew, brew or build from what is in your bag.']]
export const SPEEDS = [['slow', 'Slow'], ['normal', 'Normal'], ['fast', 'Fast'], ['instant', 'At once']]
export const WAITS = [['short', 'Short'], ['normal', 'Normal'], ['long', 'Long']]
const known = (list, v) => list.some(x => x[0] === v) ? v : 'normal'
export const reading = t => ({ speed: known(SPEEDS, t?.speed), auto: known(WAITS, t?.auto) })
export const flip = (off = [], key) => off.includes(key) ? off.filter(k => k !== key) : [...off, key]

export const ENGINES = [['qwen', 'Qwen', 'The best voices; uses the graphics card.'], ['kokoro', 'Kokoro', 'Plainer voices; leaves the card to the pictures.'], ['off', 'Nobody', 'No voices, only text.']]
export function voicing(v) {
  const volume = Number(v?.volume ?? 0.9)
  return { engine: ENGINES.some(e => e[0] === v?.engine) ? v.engine : 'kokoro', narrator: v?.narrator === true, volume: volume >= 0 ? Math.min(volume, 1) : 0.9, qwen: String(v?.qwen ?? '') }
}

/** The pictures of one story, or of all: scenes first, then rooms and people, numbered in the order they are shown. */
export function album(books, id) {
  const shots = []
  const pages = books.filter(b => !id || b.id === id).flatMap(b => {
    const all = (b.gallery || []).filter(g => g.url)
    if (!all.length) return []
    const add = list => list.map(g => { const s = { ...g, story: title(b), i: shots.length }; shots.push(s); return s })
    return [{ id: b.id, title: title(b), scenes: add(all.filter(g => g.kind === 'scene')), small: add(all.filter(g => g.kind !== 'scene')) }]
  })
  return { pages, shots }
}
export const step = (i, dir, n) => (i + dir + n) % n

/** A call into the app answers with { error } when it failed; null means the player cancelled. */
export const slipFor = answer => answer?.error || null

export const SIZES = [['normal', 'Normal'], ['large', 'Large'], ['huge', 'Huge']]
export const LOOKS = [['contrast', 'Strong contrast'], ['calm', 'Calm motion'], ['shapes', 'Signs next to colours']]
export const lookSet = l => ({ size: SIZES.some(s => s[0] === l?.size) ? l.size : 'normal', ...Object.fromEntries(LOOKS.map(([k]) => [k, l?.[k] === true])) })
/** The preset the settings are exactly, or null: the player's own mix. */
export const presetOf = (game, presets) => Object.keys(presets || {}).find(n => Object.entries(presets[n]).every(([k, v]) => game?.[k] === v)) ?? null
export const noKey = c => c?.plan?.key === false && c?.write?.key === false

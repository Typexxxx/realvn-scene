// The map, drawn by hand in SVG from what the rules say: the same story always gives the same lines.
const NS = 'http://www.w3.org/2000/svg'
const svg = (tag, attrs = {}, ...kids) => {
  const el = document.createElementNS(NS, tag)
  for (const k in attrs) el.setAttribute(k, attrs[k])
  el.append(...kids)
  return el
}
const html = (tag, cls, ...kids) => {
  const el = document.createElement(tag)
  if (cls) el.className = cls
  el.append(...kids)
  return el
}

function dice(seed) {
  let a = seed >>> 0
  return () => {
    a = a + 0x6D2B79F5 >>> 0
    let t = Math.imul(a ^ a >>> 15, a | 1)
    t ^= t + Math.imul(t ^ t >>> 7, t | 61)
    return ((t ^ t >>> 14) >>> 0) / 4294967296
  }
}

/** A line through the points as a pen would draw it: never quite straight. */
function wobble(points, r, shake = 2, step = 26, closed = false) {
  const all = closed ? [...points, points[0]] : points, out = [all[0]]
  for (let i = 1; i < all.length; i++) {
    const [ax, ay] = all[i - 1], [bx, by] = all[i], n = Math.max(1, Math.round(Math.hypot(bx - ax, by - ay) / step))
    for (let k = 1; k <= n; k++) out.push([ax + (bx - ax) * k / n + (r() - .5) * shake * 2, ay + (by - ay) * k / n + (r() - .5) * shake * 2])
  }
  const p = q => q.map(v => v.toFixed(1)).join(' ')
  let d = `M${p(out[0])}`
  for (let i = 1; i < out.length - 1; i++) d += `Q${p(out[i])} ${p([(out[i][0] + out[i + 1][0]) / 2, (out[i][1] + out[i + 1][1]) / 2])}`
  return d + `L${p(out.at(-1))}` + (closed ? 'Z' : '')
}

// Small drawn pieces, about 56 x 40, standing on y = 0.
const ICONS = {
  house: ['wash:M-18 0V-18L0 -33L18 -18V0Z', 'roof:M-23 -15L0 -35L23 -15Z', 'M-5 0V-12H5V0', 'M10 -30V-37H15V-26', 'M-13 -14H-8V-9H-13Z'],
  cafe: ['wash:M-22 0V-27H22V0Z', 'roof:M-26 -18L-22 -30H22L26 -18Q21 -12 16 -18Q11 -12 5 -18Q0 -12 -5 -18Q-11 -12 -16 -18Q-21 -12 -26 -18Z', 'M-16 0V-13H-4V0', 'M4 -12H16V-4H4Z', 'M-6 -36Q-10 -41 -5 -45M4 -35Q0 -40 5 -44'],
  market: ['roof:M-27 -20L-18 -33H18L27 -20Z', 'M-23 -20V0M23 -20V0M-9 -33L-12 -20M9 -33L12 -20', 'wash:M-18 0V-9H18V0Z', 'M-12 -12a3 3 0 1 0 6 0a3 3 0 1 0 -6 0M3 -12a3 3 0 1 0 6 0a3 3 0 1 0 -6 0'],
  church: ['wash:M-20 0V-19L-6 -28H18V0Z', 'wash:M-20 0V-34H-7V0Z', 'roof:M-23 -34L-13.5 -46L-4 -34Z', 'M-13.5 -46V-53M-17 -50H-10', 'M2 0V-9a5 5 0 0 1 10 0V0', 'M-16 -26H-11'],
  castle: ['wash:M-26 0V-30H-20V-25H-16V-30H-10V-18H10V-30H16V-25H20V-30H26V0Z', 'M-6 0V-8a6 6 0 0 1 12 0V0', 'M18 -30V-42L28 -39L18 -36', 'M-20 -15V-10M20 -15V-10'],
  tower: ['wash:M-13 0V-40H13V0Z', 'roof:M-16 -40L0 -48L16 -40Z', 'M-7 -32H-2V-26H-7ZM3 -32H8V-26H3ZM-7 -20H-2V-14H-7ZM3 -20H8V-14H3Z', 'M-4 0V-8H4V0'],
  trees: ['leaf:M-16 -10C-30 -10 -28 -28 -18 -27C-20 -42 0 -42 -3 -26C8 -27 6 -10 -4 -10Z', 'leaf:M12 -8C2 -8 3 -22 11 -21C9 -34 28 -33 24 -20C32 -20 30 -8 22 -8Z', 'M-11 -10V0M17 -8V0M-26 1H28'],
  water: ['wash:M-20 -12H20L13 -3H-12Z', 'roof:M0 -40L17 -17H0Z', 'M0 -12V-42M-3 -34L-14 -17H-3', 'M-27 2q7 -6 13 0t13 0t13 0t13 0'],
  hill: ['wash:M-28 0L-8 -34L2 -20L11 -30L28 0Z', 'M-14 -23L-8 -18L-3 -26', 'M-6 0V-6a5 5 0 0 1 10 0V0'],
  station: ['wash:M-26 0V-20H26V0Z', 'roof:M-28 -20Q0 -38 28 -20Z', 'M0 -26v3h3', 'M-18 0V-11H-10V0M-4 0V-11H4V0M10 0V-11H18V0']
}
const KINDS = [
  ['water', /harbou?r|port|dock|pier|beach|coast|sea|lake|river|bay|quay|wharf|island|pool|onsen|spring/],
  ['trees', /park|forest|wood|garden|grove|meadow|field|farm|orchard|camp|clearing/],
  ['hill', /mountain|hill|cave|mine|cliff|ruin|valley|pass/],
  ['church', /church|temple|shrine|chapel|cathedral|abbey|monastery/],
  ['castle', /castle|palace|fort|keep|manor|mansion|court|throne|citadel|gate/],
  ['cafe', /cafe|café|bar|pub|tavern|inn|diner|restaurant|bakery|shop|store|club|teahouse|kitchen/],
  ['market', /market|bazaar|stall|fair|square|plaza|street|alley|arcade/],
  ['station', /station|hall|museum|library|theat|university|college|gym|bath|guild|arena|hangar|deck|bridge/],
  ['tower', /tower|office|apartment|flat|hotel|hospital|lab|spire|block|company|studio/]
]
const iconOf = text => KINDS.find(([, re]) => re.test(text.toLowerCase()))?.[0] || 'house'

function drawing(kind, x, y, cls, size = 1) {
  const g = svg('g', { class: cls, transform: `translate(${x} ${y}) scale(${size})` })
  for (const line of ICONS[kind]) {
    const [fill, d] = line.includes(':') ? line.split(':') : ['line', line]
    g.append(svg('path', { d, class: `map-${fill}` }))
  }
  return g
}

/** A name on at most two lines; what will not fit is cut. */
function lines(name) {
  const out = ['']
  for (const word of name.split(/\s+/)) {
    const last = out.at(-1)
    if (!last) out[out.length - 1] = word
    else if (`${last} ${word}`.length <= 17) out[out.length - 1] = `${last} ${word}`
    else out.push(word)
  }
  const two = out.length > 2 ? [out[0], `${out[1]}…`] : out
  return two.map(l => l.length > 19 ? `${l.slice(0, 18)}…` : l)
}

const distance = ([x, y], [ax, ay], [bx, by]) => {
  const t = Math.max(0, Math.min(1, ((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / ((bx - ax) ** 2 + (by - ay) ** 2 || 1)))
  return Math.hypot(x - ax - t * (bx - ax), y - ay - t * (by - ay))
}
const along = (at, line) => Math.min(...line.slice(1).map((b, i) => distance(at, line[i], b)))

/** The country and the town: houses crowd round the known places and thin out, none under a name, a road or water. */
function terrain(data, r, ways) {
  const g = svg('g', { 'aria-hidden': 'true' }), { w, h } = data
  const ink = (d, cls) => g.append(svg('path', { d, class: cls }))
  if (data.setting === 'scifi') {
    for (let x = 40; x < w; x += 76) ink(`M${x} 14V${h - 14}`, 'map-grid')
    for (let y = 40; y < h; y += 76) ink(`M14 ${y}H${w - 14}`, 'map-grid')
    for (let i = 0; i < 90; i++) g.append(svg('circle', { cx: 20 + r() * (w - 40), cy: 20 + r() * (h - 40), r: r() * 1.5 + .3, class: 'map-star' }))
    for (const rad of [150, 270]) g.append(svg('circle', { cx: w / 2, cy: h / 2, r: rad, class: 'map-orbit' }))
  }
  // a sea along the foot of the sheet, or a river through it
  let course = []
  if (data.coast) {
    const shore = Array.from({ length: 9 }, (_, i) => [10 + i * (w - 20) / 8, h - 64 + (r() - .5) * 38])
    const edge = wobble(shore, r, 4, 18)
    ink(`${edge}L${w - 10} ${h - 10}L10 ${h - 10}Z`, 'map-sea')
    ink(edge, 'map-ink')
    for (const off of [8, 17]) ink(wobble(shore.map(([x, y]) => [x, y + off]), r, 3, 22), 'map-ripple')
  } else {
    let x = w * (r() < .5 ? .32 : .68)
    course = Array.from({ length: 9 }, (_, i) => [x += (r() - .5) * 70, 10 + i * (h - 20) / 8])
    const bed = wobble(course, r, 4, 20)
    ink(bed, 'map-river-bank')
    ink(bed, 'map-river')
  }
  const known = data.places.filter(p => !p.fog), taken = []
  const clear = ([x, y], gap) => x > 32 && x < data.w - 32 && y > 56 && y < data.h - (data.coast ? 90 : 22) &&
    data.places.every(p => Math.abs(p.x - x) > 84 || y < p.y - 62 || y > p.y + 68) &&
    ways.every(way => along([x, y], way) > 21) && (!course.length || along([x, y], course) > 30) &&
    taken.every(([a, b]) => Math.hypot(a - x, (b - y) * 1.25) > gap)
  const put = (at, kind, size) => {
    taken.push(at)
    if (data.setting !== 'scifi') return g.append(drawing(kind, at[0], at[1], 'map-small', size))
    const [x, y] = at, s = 9 * size / .6
    ink(kind === 'house' ? `M${x - s} ${y}V${y - s}L${x} ${y - s * 1.6}L${x + s} ${y - s}V${y}Z` : `M${x - s} ${y - s / 2}l${s} ${-s / 2}l${s} ${s / 2}l${-s} ${s / 2}Z`, 'map-blip map-town')
  }
  for (const p of known) {
    if (/water|trees|hill/.test(iconOf(`${p.kind} ${p.name}`))) continue
    for (let tries = 90, made = 0; tries && made < 11; tries--) {
      const angle = r() * 6.283, out = 62 + r() * r() * 90, at = [p.x + Math.cos(angle) * out * 1.25, p.y - 10 + Math.sin(angle) * out]
      if (!clear(at, 24)) continue
      made++
      put(at, 'house', .5 + r() * .14)
    }
  }
  // farther out: woods, hills, tufts and hardly a roof
  for (let y = 70; y < data.h - 30; y += 58) for (let x = 45; x < data.w - 35; x += 62) {
    const at = [x + (r() - .5) * 40, y + (r() - .5) * 30], pick = r()
    if (pick > .45 || !clear(at, 46)) continue
    if (data.setting === 'scifi') ink(pick < .25 ? `M${at[0] - 5} ${at[1]}h10m-5 -5v10` : `M${at[0] - 7} ${at[1]}l7 -4l7 4l-7 4Z`, 'map-blip')
    else if (pick < .04) put(at, 'house', .55)
    else if (pick < .11 && data.setting !== 'modern') put(at, 'hill', .7)
    else if (pick < .3) put(at, 'trees', .55 + r() * .25)
    else ink(`M${at[0] - 8} ${at[1]}l3 -7l2 7M${at[0] + 2} ${at[1] + 3}l3 -8l3 8`, 'map-tuft')
  }
  const frame = i => wobble([[i, i], [w - i, i], [w - i, h - i], [i, h - i]], r, 1.6, 40, true)
  ink(frame(9), 'map-frame')
  ink(frame(15), 'map-hair')
  return g
}

function compass(x, y) {
  return svg('g', { class: 'map-compass', transform: `translate(${x} ${y})`, 'aria-hidden': 'true' },
    svg('circle', { r: 19, class: 'map-hair' }), svg('path', { d: 'M0 -31L6 -6L31 0L6 6L0 31L-6 6L-31 0L-6 -6Z', class: 'map-wash' }),
    svg('path', { d: 'M0 -31L6 -6L0 0ZM31 0L6 6L0 0ZM0 31L-6 6L0 0ZM-31 0L-6 -6L0 0Z', class: 'map-solid' }),
    svg('text', { y: -35, 'text-anchor': 'middle' }, 'N'))
}

const PICTURE = (art, place) => Object.entries(art?.rooms || {}).find(([key]) => place.names.some(n => key.toLowerCase().startsWith(`${n.toLowerCase()}|`)))?.[1]
/** Rain, snow, mist or heat over the sheet, drawn in the same ink. */
function skies(data) {
  const g = svg('g', { class: `map-sky map-sky-${data.weather}`, 'aria-hidden': 'true' }), r = dice(data.seed + 1), { w, h } = data
  const stroke = (d, cls) => g.append(svg('path', { d, class: cls }))
  if (data.weather === 'storm') g.append(svg('rect', { x: 0, y: 0, width: w, height: h, class: 'map-dim' }))
  const count = { rain: 150, storm: 260, snow: 170, fog: 16, heat: 1, cloudy: 7 }[data.weather] || 0
  for (let i = 0; i < count; i++) {
    const x = 20 + r() * (w - 40), y = 20 + r() * (h - 50)
    if (data.weather === 'rain') stroke(`M${x} ${y}l-4 12`, 'map-drop')
    else if (data.weather === 'storm') stroke(`M${x} ${y}l-9 17`, 'map-drop')
    else if (data.weather === 'snow') g.append(svg('circle', { cx: x, cy: y, r: 1.5 + r() * 2.5, class: 'map-flake' }))
    else if (data.weather === 'fog') g.append(svg('ellipse', { cx: x, cy: y, rx: 70 + r() * 80, ry: 12 + r() * 14, class: 'map-mist', filter: 'url(#map-blur)' }))
    else if (data.weather === 'cloudy') stroke(`M${x} ${y}q4 -14 20 -9q8 -16 26 -5q18 -3 17 14Z`, 'map-cloud')
    else stroke(`M${w - 70} 46a14 14 0 1 0 .1 0M${w - 70} 28v-9M${w - 70} 92v-9M${w - 102} 60h-9M${w - 29} 60h-9M${w - 93} 37l-7 -7M${w - 40} 90l-7 -7M${w - 47} 37l7 -7M${w - 100} 90l7 -7`, 'map-sun')
  }
  return g
}

/** The small switches for what the weather may do. */
function switches(data, act) {
  const box = html('fieldset', 'map-harsh', html('legend', '', 'The weather may'))
  for (const [key, words] of [['roads', 'close far ways'], ['prices', 'raise winter prices'], ['health', 'give you a cold']]) {
    const input = html('input')
    input.type = 'checkbox'
    input.checked = data.harsh[key]
    input.dataset.key = `harsh-${key}`
    input.onchange = async () => { if ((await act({ harsh: { [key]: input.checked } }))?.error) input.checked = !input.checked }
    box.append(html('label', '', input, ` ${words}`))
  }
  return box
}

const far = mins => `about ${mins} minutes from here`

function note(el, data, { act, art }) {
  const state = el.map
  const p = data.places.find(p => p.name === state.picked) || data.places.find(p => p.here) || data.places.find(p => !p.fog)
  const aside = html('aside', 'map-note', html('p', 'map-jp', '地図'), html('h2', 'map-title', data.title || 'Map'))
  if (data.words) aside.append(html('p', 'map-weather', `Outside: ${data.words}.`))
  const foot = () => { if (data.harsh) aside.append(switches(data, act)); return aside }
  if (!p) return foot()
  const pic = PICTURE(art, p)
  if (pic) {
    const img = html('img')
    img.src = pic
    img.alt = p.name
    aside.append(html('figure', 'map-photo', img))
  }
  aside.append(html('h3', '', p.name))
  if (p.kind) aside.append(html('p', 'map-kind', p.kind))
  aside.append(html('p', '', p.here ? 'You are here.' : `${p.been ? 'You have been here' : 'Only heard of'}, ${far(p.mins)}.`))
  if (p.people.length) aside.append(html('ul', '', ...p.people.map(q => html('li', '', html('b', '', q.name), ` ${q.how}`))))
  if (p.closed) aside.append(html('p', 'map-alert', 'The way there is closed until the weather turns.'))
  else if (!p.here) {
    const go = html('button', 'map-go', data.setting === 'scifi' ? 'Set course' : 'Go there')
    go.dataset.key = 'go'
    go.onclick = async () => {
      go.disabled = true
      const got = await act({ go: p.name })
      if (got?.error) {
        go.disabled = false
        aside.querySelector('[role=alert]').textContent = got.error
      }
    }
    aside.append(go)
  }
  const alert = html('p', 'map-alert')
  alert.setAttribute('role', 'alert')
  aside.append(alert)
  return foot()
}

function paint(el, data, tools) {
  const r = dice(data.seed), state = el.map
  const picked = data.places.find(p => p.name === state.picked) || data.places.find(p => p.here)
  const sheet = svg('svg', { viewBox: `0 0 ${data.w} ${data.h}`, class: 'map-sheet', role: 'group', 'aria-label': 'Map' })
  const ways = data.roads.map(([a, b]) => {
    const p = data.places[a], q = data.places[b], bend = (r() - .5) * 40
    return [[p.x, p.y + 2], [(p.x + q.x) / 2 + (p.y === q.y ? 0 : bend), (p.y + q.y) / 2 + (p.y === q.y ? bend : 0)], [q.x, q.y + 2]]
  })
  sheet.append(svg('defs', {}, svg('filter', { id: 'map-blur', x: '-60%', y: '-60%', width: '220%', height: '220%' }, svg('feGaussianBlur', { stdDeviation: 7 }))), terrain(data, r, ways))
  data.roads.forEach(([a, b], i) => {
    const p = data.places[a], q = data.places[b], shut = p.closed || q.closed
    sheet.append(svg('path', { d: wobble(ways[i], r, 2.2, 22), class: `map-road${p.fog || q.fog ? ' map-faint' : ''}${shut ? ' map-shut' : ''}` }))
  })
  for (const p of data.places.filter(p => p.fog)) {
    const g = svg('g', { class: 'map-fog', 'aria-hidden': 'true' })
    const puffs = svg('g', { filter: 'url(#map-blur)' })
    for (let i = 0; i < 7; i++) puffs.append(svg('ellipse', { cx: p.x + (r() - .5) * 90, cy: p.y - 6 + (r() - .5) * 36, rx: 24 + r() * 20, ry: 16 + r() * 12 }))
    g.append(puffs)
    for (const dy of [-16, 4]) g.append(svg('path', { d: `M${p.x - 40} ${p.y + dy}q10 -13 22 -3q10 -16 26 -4q16 -6 18 8`, class: 'map-curl' }))
    g.append(svg('text', { x: p.x, y: p.y + 24, 'text-anchor': 'middle' }, '?'))
    sheet.append(g)
  }
  for (const p of data.places.filter(p => !p.fog)) {
    const g = svg('g', { class: `map-place${p === picked ? ' map-picked' : ''}${p.been ? '' : ' map-unvisited'}${p.closed ? ' map-closed' : ''}`, tabindex: 0, role: 'button', 'data-key': p.name,
      'aria-pressed': p === picked, 'aria-label': `${p.name}${p.here ? ', you are here' : p.closed ? ', the way is closed' : ''}` })
    g.append(svg('rect', { x: p.x - 66, y: p.y - 46, width: 132, height: 88, class: 'map-hit' }))
    if (p === picked) g.append(svg('path', { d: wobble(Array.from({ length: 12 }, (_, i) => [p.x + Math.cos(i / 12 * 6.28) * 46, p.y - 18 + Math.sin(i / 12 * 6.28) * 34]), r, 2.5, 14, true), class: 'map-ring' }))
    g.append(drawing(iconOf(`${p.kind} ${p.name}`), p.x, p.y, 'map-icon'))
    lines(p.name).forEach((line, i) => g.append(svg('text', { x: p.x, y: p.y + 22 + i * 19, 'text-anchor': 'middle', class: 'map-name' }, line)))
    if (p.people.length) g.append(svg('g', { class: 'map-folk', transform: `translate(${p.x + 34} ${p.y - 30})` },
      svg('circle', { r: 11 }), svg('text', { y: 6, 'text-anchor': 'middle' }, p.people.length > 1 ? String(p.people.length) : [...p.people[0].name][0])))
    if (p.closed) g.append(svg('path', { d: `M${p.x - 28} ${p.y - 38}L${p.x + 28} ${p.y - 2}M${p.x + 28} ${p.y - 38}L${p.x - 28} ${p.y - 2}`, class: 'map-cross' }))
    if (p.here) g.append(svg('g', { class: 'map-you', transform: `translate(${p.x - 38} ${p.y - 16})` },
      svg('path', { d: 'M0 14C-4 4 -12 -2 -12 -11a12 12 0 0 1 24 0C12 -2 4 4 0 14Z' }), svg('circle', { cy: -11, r: 4.5 })))
    const pick = () => { state.picked = p.name; paint(el, data, state.tools) }
    g.onclick = pick
    g.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick() } }
    sheet.append(g)
  }
  // the sky lies over the country but under nothing you have to press
  sheet.insertBefore(skies(data), sheet.querySelector('.map-fog, .map-place'))
  // the compass takes an empty corner, when there is one
  const corner = [[58, 62], [data.w - 58, 62], [58, data.h - 58], [data.w - 58, data.h - 58]].find(([x, y]) => data.places.every(p => Math.abs(p.x - x) > 108 || Math.abs(p.y - y) > 90))
  if (corner) sheet.append(compass(...corner))

  const had = el.contains(document.activeElement) ? document.activeElement.dataset.key : null
  const root = html('div', `map-root map-${['fantasy', 'historical'].includes(data.setting) ? 'old' : data.setting === 'scifi' ? 'scifi' : 'modern'}`, sheet, note(el, data, tools))
  el.replaceChildren(root)
  // no name is wider than its own ground, whatever the font
  for (const t of sheet.querySelectorAll('.map-name')) if (t.getComputedTextLength() > 136) { t.setAttribute('textLength', 136); t.setAttribute('lengthAdjust', 'spacingAndGlyphs') }
  if (had) [...root.querySelectorAll('[data-key]')].find(n => n.dataset.key === had)?.focus()
}

export default {
  key: 'map', title: 'Map', jp: '地図',
  draw(el, data, tools) {
    if (!data) return el.replaceChildren()
    el.map ||= {}
    // a new whereabouts: the note goes back to where the player stands
    const here = data.places.find(p => p.here)?.name
    if (here !== el.map.here) { el.map.here = here; el.map.picked = null }
    el.map.tools = tools
    paint(el, data, tools)
  }
}

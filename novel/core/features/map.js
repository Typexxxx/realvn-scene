// The map: the story's places, fog over those not heard of, who to expect where. The page draws it; no painted picture.
// Weather (if on) closes far ways and slows the rest; its switches come in through here.
// The sheet is a grid with one place to a cell, so names can never run into each other.
import weather, { harshOf } from './weather.js'

const W = 840, H = 720, COLS = 5, ROWS = 6, DX = 150, DY = 112
const WATER = /harbou?r|port|dock|pier|beach|coast|shore|sea|bay|lighthouse|quay|wharf|island/i
const FAR = 20     // minutes: in a storm or deep snow nothing farther can be reached
const NEARBY = 2   // planned places everyone knows from the start, those nearest the opening

/** "The Cafe", "cafe" and "the café." are one place. */
const norm = s => String(s ?? '').normalize('NFKD').replace(/\p{M}|['’]/gu, '').toLowerCase()
  .replace(/[^\p{L}\p{N}]+/gu, ' ').trim().replace(/^(the|an?) /, '')
const hash = s => [...String(s)].reduce((h, c) => Math.imul(h ^ c.codePointAt(0), 16777619) >>> 0, 2166136261)
const seedOf = story => hash(`${story.id}|${story.title}`)
/** 0..1, always the same for the same words. */
const fixed = (...words) => (Math.imul(hash(words.join('|')), 2654435761) >>> 0) / 4294967296

const scenes = save => (save.turns || []).flatMap(t => t.beats.flatMap(b => b.scene ? [b.scene] : []))

/** Every place there is, planned ones first, then in the order the story reached them. */
function places(story, save) {
  const all = new Map()
  const add = (name, kind, from) => {
    const key = norm(name)
    if (!key) return
    const p = all.get(key) || all.set(key, { key, name: String(name).trim().slice(0, 60), kind: '', names: [] }).get(key)
    p.kind ||= kind || ''
    if (!p.names.includes(name)) p.names.push(name)
    if (from) p[from] = true
    return p
  }
  for (const p of story.plan?.places || []) add(p.name, p.kind, 'planned')
  for (const s of scenes(save)) add(s.place, s.kind, 'been')
  for (const p of save.game.places || []) add(p.name, '', 'listed')
  const here = add(save.place, '', 'been')
  if (here) here.here = true
  return [...all.values()]
}

const at = cell => ({ col: cell % COLS, row: Math.floor(cell / COLS) })
function spot(story, key, cell) {
  const { col, row } = at(cell), seed = seedOf(story)
  const shift = (row % 2 ? 20 : -20) + (fixed(seed, key, 'x') - .5) * 6
  return { x: Math.round(W / 2 + (col - (COLS - 1) / 2) * DX + shift), y: Math.round(48 + row * DY + (fixed(seed, key, 'y') - .5) * 10) }
}
const apart = (a, b) => Math.hypot((at(a).col - at(b).col) * DX, (at(a).row - at(b).row) * DY)

/** Gives a cell to every place that has none. Those already given are never moved. */
function settle(ctx, list) {
  const { story, save } = ctx, spots = save.world.map.spots, seed = seedOf(story)
  const free = new Set(Array.from({ length: COLS * ROWS }, (_, i) => i))
  for (const key in spots) free.delete(spots[key])
  const middle = 2 * COLS + 2
  const opening = norm(story.plan?.opening?.place)
  const order = [...list.filter(p => p.key === opening), ...list.filter(p => p.key !== opening)]
  let last = spots[opening] ?? middle
  const trail = scenes(save).map(s => norm(s.place))
  for (const p of order) {
    if (p.key in spots || !free.size) continue
    let score
    if (p.planned) {
      // planned places spread over the sheet; water goes to the shore at the bottom
      const taken = Object.values(spots)
      score = c => fixed(seed, p.key, c) * 160 + (taken.length ? Math.min(230, ...taken.map(t => apart(c, t))) : 500 - apart(c, middle)) +
        (WATER.test(`${p.kind} ${p.name}`) ? at(c).row * 90 : 0) - apart(c, middle) * .25
    } else {
      const i = trail.indexOf(p.key)
      const from = i > 0 ? spots[trail[i - 1]] ?? last : last
      score = c => fixed(seed, p.key, c) * 40 - apart(c, from)
    }
    const cell = [...free].reduce((a, b) => score(b) > score(a) ? b : a)
    spots[p.key] = last = cell
    free.delete(cell)
  }
}

const part = hour => hour >= 5 && hour < 11 ? 'morning' : hour >= 11 && hour < 17 ? 'day' : hour >= 17 && hour < 22 ? 'evening' : 'night'
const partOf = word => {
  const clock = String(word).match(/\b(\d{1,2}):\d\d/)
  if (clock) return part(Number(clock[1]))
  return /morning|dawn|sunrise|breakfast/i.test(word) ? 'morning' : /noon|midday|lunch/i.test(word) ? 'day'
    : /evening|dusk|sunset|twilight/i.test(word) ? 'evening' : /night|late/i.test(word) ? 'night' : /day/i.test(word) ? 'day' : ''
}

/** place key -> who to expect there now. One place for each person. */
function whereabouts({ story, save, mins }) {
  const seen = scenes(save), now = part(Math.floor(mins / 60) % 24), out = new Map()
  const names = new Map()
  for (const n of [...Object.values(save.game.people || {}).map(p => p.name), ...(story.plan?.cast || []).map(c => c.name)])
    if (n && !names.has(norm(n).split(' ')[0])) names.set(norm(n).split(' ')[0], n)
  const here = norm(save.place), present = (save.game.present || []).map(n => norm(n).split(' ')[0])
  for (const [first, name] of names) {
    const sightings = seen.filter(s => s.present?.some(n => norm(n).split(' ')[0] === first))
    const count = {}
    for (const s of sightings) if (partOf(s.time) === now) count[norm(s.place)] = (count[norm(s.place)] || 0) + 1
    const usual = Object.entries(count).sort((a, b) => b[1] - a[1])[0]
    const [key, how] = present.includes(first) && here ? [here, 'with you']
      : usual ? [usual[0], usual[1] > 1 ? 'often here' : 'was here at this hour']
      : sightings.length ? [norm(sightings.at(-1).place), 'last seen here'] : []
    if (key) out.set(key, [...out.get(key) || [], { name, how }])
  }
  return out
}

/** Which places the player knows. The rest lie under fog. */
function knownKeys(ctx, list) {
  const { story, save } = ctx, spots = save.world.map.spots
  const said = ` ${norm((save.turns || []).flatMap(t => [t.you, ...t.beats.flatMap(b => [b.text, b.say, b.choice, b.scene?.place])]).filter(Boolean).join(' . '))} `
  const known = new Set(list.filter(p => p.been || p.listed || said.includes(` ${p.key} `)).map(p => p.key))
  const opening = norm(story.plan?.opening?.place)
  const home = spots[opening] ?? spots[list[0]?.key]
  if (opening in spots) known.add(opening)
  list.filter(p => p.planned && p.key !== opening && p.key in spots)
    .sort((a, b) => apart(spots[a.key], home) - apart(spots[b.key], home)).slice(0, NEARBY).forEach(p => known.add(p.key))
  return known
}

/** The shortest net of roads that reaches every place, and a few short ways round. */
function roads(cells) {
  const out = [], reached = new Set([0])
  while (reached.size < cells.length) {
    let best
    for (const a of reached) cells.forEach((c, b) => {
      if (!reached.has(b) && (!best || apart(cells[a], c) < best[2])) best = [a, b, apart(cells[a], c)]
    })
    out.push([best[0], best[1]])
    reached.add(best[1])
  }
  const spare = cells.flatMap((a, i) => cells.map((b, j) => [i, j, apart(a, b)]).filter(([, j, d]) => j > i && d < 200))
    .filter(([i, j]) => !out.some(([a, b]) => a === i && b === j || a === j && b === i))
  return [...out, ...spare.filter((_, i) => i % 4 === 1).map(([a, b]) => [a, b])]
}

function chart(ctx) {
  const all = places(ctx.story, ctx.save)
  settle(ctx, all)
  const { spots } = ctx.save.world.map
  const list = all.filter(p => p.key in spots)
  const known = knownKeys(ctx, list), folk = whereabouts(ctx), here = list.find(p => p.here)
  const sky = ctx.has('weather') ? ctx.save.world.weather : null, shut = !!sky?.now.closed && harshOf(ctx.story, sky).roads
  const shown = list.map(p => {
    const { x, y } = spot(ctx.story, p.key, spots[p.key])
    if (!known.has(p.key)) return { x, y, fog: true }
    const from = here && spot(ctx.story, here.key, spots[here.key])
    const mins = p.here ? 0 : from ? Math.max(5, Math.round(Math.hypot(x - from.x, y - from.y) / 70) * 5) : 10
    return { x, y, fog: false, closed: false, name: p.name, names: p.names, kind: p.kind, here: !!p.here, been: !!p.been, mins, people: folk.get(p.key) || [] }
  })
  if (shut) {
    const open = shown.filter(p => !p.fog && !p.here)
    const nearest = Math.min(...open.map(p => p.mins))
    for (const p of open) {
      // there is always somewhere left to go
      p.closed = p.mins > Math.max(FAR, nearest)
      p.mins = Math.ceil(p.mins * 1.5 / 5) * 5
    }
  }
  return { list, shown, spots, sky }
}

export default {
  key: 'map',
  start: () => ({ spots: {} }),
  view(ctx) {
    const { list, shown, spots, sky } = chart(ctx)
    if (!list.length) return null
    const { plan, title } = ctx.story
    return {
      w: W, h: H, seed: seedOf(ctx.story), setting: plan?.setting || 'modern', title: plan?.title || title,
      weather: sky?.now.kind || '', words: sky?.now.words || '', harsh: sky ? harshOf(ctx.story, sky) : null,
      coast: list.some(p => WATER.test(`${p.kind} ${p.name}`)), places: shown, roads: roads(list.map(p => spots[p.key]))
    }
  },
  act(ctx, action) {
    if (action?.harsh) return ctx.has('weather') ? weather.act(ctx, action) : {}
    const { list, shown } = chart(ctx)
    const to = shown[list.findIndex(p => p.key === norm(action?.go))]
    if (!to || to.fog) return { error: 'You do not know the way there.' }
    if (to.here) return { error: 'You are there already.' }
    if (to.closed) return { error: `The ${ctx.save.world.weather.now.kind === 'snow' ? 'snow' : 'storm'} has closed the way there.` }
    const from = shown.find(p => p.here)?.name
    return { turn: `I go to ${to.name}.`, happened: `The player travelled ${from ? `from ${from} ` : ''}to ${to.name}, about ${to.mins} minutes on the way.` }
  },
  tell: () => '',
  // only keeps the spots of places the turn brought
  hear(ctx) {
    settle(ctx, places(ctx.story, ctx.save))
    return []
  }
}

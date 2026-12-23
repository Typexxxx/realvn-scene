const sw = (key, label, group, more = {}) => ({ key, label, group, kind: 'switch', def: true, ...more })
const level = (key, label) => ({ key, label, group: 'Director', kind: 'level', def: 2 })

export const SETTINGS = [
  sw('game', 'Story game', 'Game'),
  sw('time', 'Day and time', 'World'),
  sw('places', 'New places', 'World'),
  sw('codex', 'Codex', 'World'),
  sw('recap', 'Recap', 'World'),
  sw('people', 'People', 'People'),
  sw('bonds', 'Where you stand', 'People'),
  sw('gossip', 'A little gossip', 'People'),
  sw('breakup', 'Breakups', 'Harsh', { harsh: true }),
  sw('jealousy', 'Jealousy and rivals', 'Harsh', { harsh: true }),
  sw('hard', 'Hard mode', 'Harsh', { harsh: true, def: false }),
  sw('stats', 'Stats', 'Play'),
  sw('dice', 'Dice', 'Play'),
  sw('goals', 'Goals and promises', 'Play'),
  sw('statuses', 'Status effects', 'Play'),
  level('pace', 'Pace'),
  level('romance', 'Romance'),
  level('drama', 'Drama'),
  level('danger', 'Danger'),
  level('humour', 'Humour'),
  level('length', 'Reply length')
]

export function preset(settings, name) {
  const n = String(name).toLowerCase()
  if (!['relaxed', 'normal', 'hard'].includes(n)) return
  settings.breakup = settings.jealousy = n !== 'relaxed'
  settings.hard = n === 'hard'
}

export function setSetting(settings, key, value) {
  const d = SETTINGS.find(x => x.key === key)
  if (!d) return
  if (d.kind === 'switch') settings[key] = value === true || value === 'true' || value === 1
  else if (Number.isFinite(Number(value))) settings[key] = Math.min(4, Math.max(0, Math.round(Number(value))))
}

export const defaults = () => Object.fromEntries(SETTINGS.map(d => [d.key, d.def]))

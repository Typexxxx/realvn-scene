const sw = (key, label, group, hint, more = {}) => ({ key, label, group, hint, kind: 'switch', def: true, ...more })
// words: what the two ends of the slider mean; the middle leaves it to the story
const level = (key, label, hint, ...words) => ({ key, label, group: 'Director', hint, words, kind: 'level', def: 2 })

export const SETTINGS = [
  sw('game', 'Story game', 'Game', 'All the game rules together.'),
  sw('time', 'Day and time', 'World', 'A clock and days that pass as you play.'),
  sw('places', 'New places', 'World', 'Places the story finds are remembered.'),
  sw('codex', 'Codex', 'World', 'What you learn is written down.'),
  sw('recap', 'Recap', 'World', 'A short "previously" after time away.'),
  sw('people', 'People', 'People', 'The people you meet and what they think of you.'),
  sw('bonds', 'Where you stand', 'People', 'Friends, dating, rivals and the like.'),
  sw('gossip', 'A little gossip', 'People', 'What one person sees can reach another.'),
  sw('breakup', 'Breakups', 'Harsh', 'A neglected partner can leave.', { harsh: true }),
  sw('jealousy', 'Jealousy and rivals', 'Harsh', 'Attention to others is noticed.', { harsh: true }),
  sw('hard', 'Hard mode', 'Harsh', 'Worse odds, and slower forgiveness.', { harsh: true, def: false }),
  sw('stats', 'Stats', 'Play', 'Your strength, wits, charm and so on.'),
  sw('dice', 'Dice', 'Play', 'Risky choices can fail.'),
  sw('goals', 'Goals and promises', 'Play', 'What you set out to do is kept track of.'),
  sw('statuses', 'Status effects', 'Play', 'Tired, hurt, happy: it lasts a while.'),
  level('pace', 'Pace', 'How fast things happen.', 'slow', 'fast'),
  level('romance', 'Romance', 'How much romance.', 'none', 'heart of it'),
  level('drama', 'Drama', 'How much tension and conflict.', 'calm', 'dramatic'),
  level('danger', 'Danger', 'How dangerous the world is.', 'safe', 'deadly'),
  level('humour', 'Humour', 'How much to laugh.', 'serious', 'funny'),
  level('length', 'Reply length', 'How much each reply says.', 'short', 'long')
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

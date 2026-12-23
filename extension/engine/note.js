// The hidden note for the next reply: most important first, never over the limit.
import { copy, presentNames } from './state.js'
import { obj, str, clip, findKey, words, isPlayer } from './text.js'
import { stands, together } from './people.js'
import { dayOf, weekday, part, clock } from './time.js'

export const NOTE_MAX = 1500

const STANDS = {
  stranger: 'are strangers', acquaintance: 'are only acquaintances', friend: 'are friends', 'close friend': 'are close friends, not a couple',
  dating: 'are dating', partner: 'are partners', rival: 'are rivals', enemy: 'are enemies', 'broken up': 'have broken up'
}
const SHOWS = {
  quiet: 'goes quiet and silent about it', confronts: 'brings it up and confronts them', schemes: 'hides it and works against the rival'
}
const DIRECT = {
  pace: ['Move very slowly, one small moment at a time.', 'Keep the pace slow.', 'Keep things moving.', 'Move fast: something new happens in every reply.'],
  romance: ['No romance.', 'Keep romance light and rare.', 'Lean into romantic moments.', 'Make romance the heart of each reply.'],
  drama: ['No drama, keep it calm.', 'Keep drama low.', 'Add some tension.', 'Make it dramatic, with strong conflict.'],
  danger: ['Nothing dangerous happens.', 'Danger stays rare and mild.', 'Let real risks appear.', 'The world is dangerous and can harm people.'],
  humour: ['No jokes, stay serious.', 'Little humour.', 'Add some humour.', 'Make it funny.'],
  length: ['Reply in a few lines.', 'Keep replies short.', 'Write longer replies.', 'Write long, detailed replies.']
}
const TRUST = t => t < 25 ? 'does not trust them yet' : t < 55 ? 'trusts them a little' : t < 80 ? 'trusts them' : 'trusts them fully'
const WARMTH = w => w < 25 ? 'is cool' : w < 55 ? 'is civil' : w < 80 ? 'is warm' : 'is very warm'

function standing(s, p, player, full) {
  if (!s.settings.bonds) return full && p.nature ? `${p.name}: ${p.nature}.` : ''
  let t = `${p.name} and ${player} ${STANDS[stands(p)]}. ${p.name} ${WARMTH(p.axes.warmth)} and ${TRUST(p.axes.trust)}${p.axes.hurt >= 30 ? ', and is hurt' : ''}.`
  if (p.held && !p.child) t += ' It is too soon for more; do not rush it.'
  if (full && p.nature) t += ` Nature: ${clip(p.nature, 110)}.`
  return t
}

function tagLines(set, young, missing, ideas) {
  const risky = set.dice && ideas !== false
  const example = ['time +LENGTH', 'feel NAME: trust up a little, because REASON', 'goal new: TEXT', 'risk 2: STAT LEVEL']
    .filter((_, i) => [set.time, set.people, set.goals, risky][i])
  const more = [
    set.people && `feel axes warmth, trust${young ? '' : ', desire'}, respect, hurt`,
    set.people && set.bonds && `bond NAME: friends/close${young ? '' : '/dating/partner'}/rivals/enemies/broke up/made up`,
    set.statuses && 'status NAME: +tired 4h or -tired',
    set.goals && 'goal done: TEXT | promise WHO: TEXT',
    set.codex && 'fact SUBJECT: TEXT',
    set.places && 'place NAME: LOOK',
    set.people && (set.gossip || set.jealousy) && 'saw NAME: WHAT'
  ].filter(Boolean)
  const risk = risky && 'For each suggested next idea that could fail (danger, a lie, a hard task, a bold move), give its risk, with the number of that idea. STAT: strength, agility, wits, charm, nerve, senses; LEVEL: easy/normal/hard/extreme. Like: risk 2: wits hard.'
  if (!example.length && !more.length) return ''
  return (missing ? 'The last reply left the hidden line out: do not forget it.\n' : '')
    + 'End EVERY reply with this hidden line, last of all. '
    + (set.time ? 'Always give time, the length of story time this reply took (+5m, +40m, +4h, next morning); the rest only for what changed' : 'Write only what changed, or none when nothing changed')
    + `: [[game: ${example.join(' | ') || 'fact SUBJECT: TEXT'}]]`
    + (more.length ? `\nAlso: ${more.join('; ')}.` : '')
    + (risk ? `\n${risk}` : '')
}

export function note(state, scene) {
  const s = copy(state)
  const set = s.settings
  if (!set.game) return ''
  const { present, last, missing, ideas } = obj(scene)
  let names = presentNames(present)
  if (!names.length) names = s.present.length ? s.present : [s.main]
  const player = s.player || 'the player'
  const here = [...new Set(names.map(n => findKey(s.people, n)).filter(Boolean))]
    .sort((a, b) => s.people[b].main - s.people[a].main)
  const folk = set.people ? here.map(k => s.people[k]) : []
  const lines = []
  // First and whatever is switched off: this line must never fall out of the note.
  const kids = [...here.filter(k => s.people[k].child).map(k => s.people[k].name), ...(s.playerChild ? [player] : [])]
  const young = kids.length > 0
  if (young) lines.push(`${kids.join(' and ')} ${kids.length > 1 ? 'are children' : 'is a child'}: never anything romantic or sexual.`)

  if (set.dice && s.roll) lines.push(`The player tries: ${s.roll.text}. The dice say it ${s.roll.ok ? 'SUCCEEDS' : 'FAILS'} (rolled ${s.roll.rolled}, needed ${s.roll.chance} or less). Write that outcome, do not soften it.`)
  folk.slice(0, 3).forEach((p, i) => lines.push(standing(s, p, player, i === 0)))
  const jealous = set.jealousy && folk.find(p => p.jealous && !p.child)
  if (jealous) lines.push(`${jealous.name} is jealous (${jealous.jealous.what}) and ${SHOWS[jealous.jealousy]}.`)
  if (set.breakup && set.bonds) for (const p of folk) if (p.warnedAt !== null && together(p))
    lines.push(s.mins >= p.warnedAt + 1440 ? `${p.name} has been distant and may end it now, if it fits.` : `${p.name} has been distant. Show it; do not end things yet.`)
  if (set.gossip) for (const g of s.gossip) if (g.to && here.includes(g.to) && set.people)
    lines.push(`${s.people[g.to].name} heard from ${g.by}: ${g.what}. ${s.people[g.to].name} may act on it once.`)
  if (folk[0]?.secret && !folk[0].revealed) lines.push(`Secret: ${clip(folk[0].secret, 100)} (only ${folk[0].name} knows this).`)
  if (set.time) lines.push(`Day ${dayOf(s.mins)}, ${weekday(s.mins)} ${part(s.mins)}, ${clock(s.mins)}.`)
  if (set.statuses) {
    const by = {}
    for (const x of s.statuses) if (x.until > s.mins && (x.who === 'You' || names.some(n => findKey({ x: { name: x.who } }, n))))
      (by[x.who === 'You' ? player : x.who] ||= []).push(x.text)
    const t = Object.entries(by).map(([w, v]) => `${w}: ${v.join(', ')}`).join('; ')
    if (t) lines.push(`Right now ${t}.`)
  }
  if (set.goals) {
    const open = s.goals.filter(g => g.state === 'open').slice(-3)
    if (open.length) lines.push(`Open goals, already saved: ${open.map(g => clip(g.text, 60)).join('; ')}.`)
  }
  if (set.codex) {
    const said = words(Array.isArray(last) ? last.map(m => str(m) || str(obj(m).content)).join(' ') : str(last))
    const hit = s.facts.map(f => [words(f.subject).filter(w => said.includes(w)).length * 3 + words(f.text).filter(w => w.length > 3 && said.includes(w)).length, f])
      .filter(([n]) => n > 1).sort((a, b) => b[0] - a[0]).slice(0, 3)
    for (const [, f] of hit) lines.push(`${f.subject}: ${clip(f.text, 120)}`)
  }
  if (set.places && s.place) {
    const p = s.places.find(x => x.text && x.name.toLowerCase() === s.place.toLowerCase())
    if (p) lines.push(`${p.name} looks like this: ${clip(p.text, 120)}`)
  }
  const director = Object.entries(DIRECT).filter(([k]) => !(young && k === 'romance')).map(([k, v]) => set[k] === 2 ? '' : v[set[k] > 2 ? set[k] - 1 : set[k]]).filter(Boolean).join(' ')
  if (director) lines.push(director)

  const tail = tagLines(set, young, missing, ideas)
  let out = ''
  for (const line of lines.filter(Boolean)) if (out.length + line.length + tail.length + 2 <= NOTE_MAX) out += `${line}\n`
  return (out + tail).trim()
}

// What is laid over the play screen besides the menu's own pages: the recap, help, the peek, and the log.
import { roads, findLines } from './play-logic.js'

/** h('div.pl-a', { onclick }, children...) - everything from a story goes in as text. */
export function h(tag, props, ...kids) {
  const [name, ...cls] = tag.split('.')
  const el = document.createElement(name || 'div')
  if (cls.length) el.className = cls.join(' ')
  for (const [k, v] of Object.entries(props || {})) k in el && k !== 'list' ? el[k] = v : el.setAttribute(k, v)
  el.append(...kids.flat(Infinity).filter(k => k || k === 0))
  return el
}

export const drawRecap = ({ text, days }, goOn) => h('div.pl-paper.pl-recap', null,
  h('h2', null, 'Previously'),
  days > 0 && h('small', null, days === 1 ? 'A day ago' : `${Math.round(days)} days ago`),
  h('p', null, text),
  h('button', { onclick: goOn }, 'Go on'))

const HELP = [
  ['Keys', [['Enter, Space or a click', 'the next line'], ['Ctrl (hold)', 'skip'], ['Wheel up', 'the log'], ['Esc', 'the menu, or put away what is open'],
    ['S', 'quick save'], ['H or P', 'hide everything, for a clean view'], ['V', 'hear the line again'], ['M', 'mute the voices']]],
  ['Buttons', [['Log', 'all that has happened; go back, or search it'], ['Auto', 'reads on by itself'], ['Skip', 'runs ahead'], ['Back', 'takes the last turn back'], ['Menu', 'saves, settings, this page']]],
  ['Tags', [['Along the top', 'the pages of this story: map, phone, shop and so on'], ['Red number', 'something new there'], ['By the place', 'what is on you now; point at one to read it'], ['Red stamp on a choice', 'a risk: the dice decide, with your chance']]]
]
export const drawHelp = back => h('div.pl-paper.pl-log.pl-help', { tabIndex: 0 }, h('h2', null, 'How to play'),
  HELP.map(([title, rows]) => [h('h3', null, title), h('dl', null, rows.map(([a, b]) => [h('dt', null, a), h('dd', null, b)]))]),
  h('button.pl-quiet', { onclick: back }, 'Back'))

export function drawPeek(ask, back) {
  const sheet = h('div.pl-paper.pl-log.pl-peek', { tabIndex: 0 }, h('h2', null, 'What the AI got'), h('p', null, 'Looking…'))
  const show = got => sheet.replaceChildren(h('h2', null, 'What the AI got'), ...got.error || !(got.sent || got.answer)
    ? [h('p', null, got.error || 'Nothing has been sent in this story yet.')]
    : [h('h3', null, 'Sent'), h('pre', null, got.sent || ''), h('h3', null, 'Its answer'), h('pre', null, got.answer || '')],
  h('button.pl-quiet', { onclick: back }, 'Back'))
  ask().then(got => show(got || {}), () => show({ error: 'It could not be read.' }))
  return sheet
}

/** The log: every line, with the roads not taken, a search, and "Go back here" where `canGo` allows it. */
export function drawLog(turns, canGo, goBack) {
  const lines = []   // [element, its words]
  const line = (el, words) => { lines.push([el, words]); return el }
  const said = turns.map((t, n) => {
    const not = roads(turns, n)
    return [
      canGo.includes(n) && backHere(n, goBack),
      t.you && line(h('p.pl-you', null, t.you), t.you),
      ...t.beats.map(b => {
        if (b.scene) { const where = [b.scene.place, b.scene.time].filter(Boolean).join(', '); return line(h('h3', null, where), where) }
        const words = b.say || b.think || b.text
        if (!words) return null
        const who = b.say || b.think ? b.who || '' : ''
        return line(h(b.think ? 'p.pl-thought' : b.say ? 'p' : 'p.pl-told', null, who && h('b', null, who, b.does && h('small', null, b.does)), words), `${who} ${words}`)
      }),
      not.length > 0 && h('ul.pl-roads', { 'aria-label': 'Not taken' }, not.map(c => h('li', null, c)))
    ]
  })
  let found = [], at = 0
  const count = h('span', { role: 'status' })
  const show = () => {
    for (const [el] of lines) el.classList.remove('pl-found')
    count.textContent = !input.value.trim() ? '' : found.length ? `${at + 1} of ${found.length}` : 'Not found'
    const el = found.length && lines[found[at]][0]
    if (!el) return
    el.classList.add('pl-found')
    log.scrollTop = el.offsetTop - log.clientHeight / 2
  }
  const input = h('input', { type: 'search', placeholder: 'Find in the story', 'aria-label': 'Find in the story', autocomplete: 'off',
    oninput: () => { found = findLines(lines.map(l => l[1]), input.value); at = found.length - 1; show() } })   // the newest first
  const form = h('form.pl-find', { onsubmit: e => { e.preventDefault(); if (found.length) { at = (at + found.length - 1) % found.length; show() } } }, input, count)
  const log = h('div.pl-paper.pl-log', { tabIndex: 0 }, h('h2', null, 'What has happened'), form, said.flat())
  return log
}

function backHere(n, goBack) {
  const spot = h('div.pl-goback')
  const offer = () => spot.replaceChildren(h('button', { onclick: () => {
    spot.replaceChildren(h('span', null, 'Everything after this is undone. A save of now is kept.'),
      h('button.pl-sure', { onclick: () => goBack(n) }, 'Yes, go back'), h('button', { onclick: offer }, 'No'))
  } }, 'Go back here'))
  offer()
  return spot
}

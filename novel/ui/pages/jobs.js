// The job board: a cork board, tavern wall or hull panel with pinned notes, and the slips you have taken beside it.

/** h('button.a.b', { onclick }, 'text', child). Text always goes in as text. */
export function h(spec, props, ...kids) {
  const [tag, ...names] = spec.split('.')
  const el = Object.assign(document.createElement(tag || 'div'), props)
  if (names.length) el.className = names.join(' ')
  el.append(...kids.flat().filter(k => k || k === 0))
  return el
}
/** Draws again without losing the focused control, the scroll or a message. `k` marks what to find again. */
export function redraw(el, ...kids) {
  const focused = el.contains(document.activeElement) && document.activeElement.dataset.k
  const scrolls = [...el.querySelectorAll('[data-scroll]')].map(n => n.scrollTop)
  el.replaceChildren(...kids)
  el.querySelectorAll('[data-scroll]').forEach((n, i) => { n.scrollTop = scrolls[i] || 0 })
  if (focused) el.querySelector(`[data-k="${CSS.escape(focused)}"]`)?.focus()
}
export function button(k, label, onclick, props = {}, cls = '') {
  const b = h('button' + cls, { type: 'button', onclick, ...props }, label)
  b.dataset.k = k
  return b
}
export const seed = s => [...String(s)].reduce((n, c) => (n * 31 + c.codePointAt(0)) >>> 0, 7)

const HEAD = { modern: 'Help wanted', fantasy: 'Work for willing hands', historical: 'Situations offered', scifi: 'Open contracts' }
const PAPERS = ['plain', 'lined', 'grid', 'torn', 'taped', 'card']

export default {
  key: 'jobs', title: 'Work', jp: '仕事',
  draw(el, d, { act }) {
    if (!d) return el.replaceChildren()
    const ui = el.jobsUi ||= { wish: '', say: '', wants: false, asked: '' }
    const say = h('p.jobs-say', { role: 'status' }, ui.say)
    const go = async action => {
      ui.say = ''
      const got = await act(action)
      if (got?.error) { ui.say = got.error; el.querySelector('.jobs-say').textContent = got.error }
      else if (action.type === 'want') { ui.wants = true; this.draw(el, el.jobsData, { act }) }
    }
    el.jobsData = d
    const full = d.taken.length >= 3
    const note = (j, i) => {
      const n = seed(j.title + j.from + i)
      const sheet = h(`article.jobs-note.jobs-${PAPERS[(n + i) % PAPERS.length]}.jobs-ink${n % 3}.jobs-pin${(n >> 3) % 4}`, {},
        h('h3', {}, j.title), h('p.jobs-from', {}, j.offered ? `offered by ${j.from}` : `ask for ${j.from}`), h('p.jobs-text', {}, j.note),
        h('p.jobs-meta', {}, `${j.level} ${j.stat} · ${j.hours} h`),
        h('div.jobs-foot', {}, h('strong', {}, `${d.sign}${j.pay}`), button('take' + j.id, 'Take it', () => go({ type: 'take', id: j.id }), { disabled: full })))
      sheet.style.rotate = `${(n % 9 - 4) * 0.7}deg`
      sheet.style.translate = `0 ${(n >> 5) % 12}px`
      return sheet
    }
    const showWants = ui.wants && d.wants.length
    const input = h('input', { value: ui.wish, placeholder: 'bounty hunter, barista…', maxLength: 60, oninput: e => { ui.wish = e.target.value } })
    input.dataset.k = 'wish'
    input.setAttribute('aria-label', 'What you want to be')
    const wish = h('form.jobs-wish', { onsubmit: e => { e.preventDefault(); go({ type: 'want', text: ui.wish }) } },
      h('label', {}, 'I want to be a'), input, button('ask', 'Ask around', null, { type: 'submit' }),
      d.wants.length ? button('flip', showWants ? 'Back to the board' : `Offers: ${d.wish}`, () => { ui.wants = !ui.wants; this.draw(el, d, { act }) }) : null)
    const slips = d.taken.map(j => h('li', {},
      h('h4', {}, j.title), h('p', {}, `${j.from} · ${d.sign}${j.pay} · ${j.hours} h`),
      j.playing ? h('p.jobs-now', {}, 'You are on this one now.') : h('div', {},
        button('play' + j.id, 'Play it', () => go({ type: 'play', id: j.id })),
        button('skip' + j.id, `Skip through it (${j.chance}%)`, () => go({ type: 'skip', id: j.id }))),
      button('drop' + j.id, 'give up', () => go({ type: 'cancel', id: j.id }), {}, '.jobs-drop')))
    redraw(el, h(`div.jobs-wall.jobs-${d.setting}`, {},
      h('section.jobs-board', {},
        h('header', {}, h('h2', {}, showWants ? `Asking about: ${d.wish}` : HEAD[d.setting]), h('span', {}, d.place)),
        h('div.jobs-notes', {}, (showWants ? d.wants : d.board).map(note),
          !showWants && !d.board.length ? h('p.jobs-bare', {}, 'Nothing left pinned up here today.') : null),
        wish),
      h('aside.jobs-mine', {},
        h('h3', {}, 'Your slips'), h('p.jobs-rank', {}, `${d.rank} · ${d.done} done` + (d.next ? ` · ${d.next} to the next name` : '')),
        h('ul', {}, slips), slips.length ? null : h('p.jobs-bare', {}, 'No work in your pocket. Take up to three notes.'),
        d.last ? h('p.jobs-last', {}, d.last) : null, say)))
    const key = `${d.place}|${d.day}`
    if ((!d.asked || !d.ranked) && ui.asked !== key) { ui.asked = key; act({ type: 'board' }).then(() => act({ type: 'ranks' })) }
  }
}

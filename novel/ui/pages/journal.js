import { h, redraw } from './people.js'

const MARK = { open: 'M4 4h16v16H4z', done: 'M4 4h16v16H4z M6 11l5 7L23 1', failed: 'M4 4h16v16H4z M5 5l14 14M19 5L5 19' }
const SAID = { open: 'open', done: 'done', failed: 'failed' }

export default {
  key: 'journal', title: 'Journal', jp: '日記',
  draw(el, data, { act } = {}) {
    if (!data) return el.replaceChildren()
    const st = el.journalState ||= { draft: '', error: '' }
    st.data = data
    const again = () => this.draw(el, st.data, { act })
    const send = async (action, wrote) => {
      const got = await act(action)
      st.error = got?.error || ''
      if (wrote && !st.error) st.draft = ''
      again()
    }
    const part = (title, ...kids) => h('section', {}, h('h3', {}, title), ...kids)
    const none = text => h('p', { class: 'journal-none' }, text)
    const bySubject = Object.entries(Object.groupBy(data.codex, f => f.subject))
    const left = h('div', { class: 'journal-leaf', 'data-scroll': 'left', tabindex: 0 },
      h('h2', {}, 'Journal', h('small', {}, '日記')),
      part('The story so far', data.recap ? h('p', {}, data.recap) : none('Nothing to look back on yet.')),
      data.chapters.length > 0 && part('Chapters', h('ol', {}, data.chapters.map(t => h('li', {}, t)))),
      part('What I mean to do', data.goals.length ? h('ul', { class: 'journal-goals' }, data.goals.map(g => h('li', { class: `journal-${g.state}` },
        h('svg', { viewBox: '0 0 24 24', 'aria-label': SAID[g.state] }, h('path', { d: MARK[g.state] })),
        h('span', {}, g.kind === 'promise' ? 'Promise: ' : '', g.text)))) : none('No plans written down.')))
    const right = h('div', { class: 'journal-leaf', 'data-scroll': 'right', tabindex: 0 },
      part('What I know', bySubject.length ? h('dl', {}, bySubject.map(([s, facts]) => [h('dt', {}, s), facts.map(f => h('dd', {}, f.text))])) : none('Nothing learnt yet.')),
      part('My own notes', none('Only for you. The story never reads these.'),
        data.notes.map(n => h('div', { class: 'journal-note' }, h('p', {}, h('b', {}, `Day ${n.day} `), n.text),
          h('button', { 'data-k': `tear${n.id}`, 'aria-label': `Tear out the note: ${n.text}`, onclick: () => send({ removeNote: n.id }) }, 'tear out'))),
        h('form', { onsubmit: e => { e.preventDefault(); send({ note: st.draft }, true) } },
          h('textarea', { 'data-k': 'note', rows: 3, maxlength: 500, 'aria-label': 'A new note', placeholder: 'Write it down…', oninput: e => st.draft = e.target.value }, st.draft),
          h('button', { 'data-k': 'write' }, 'Write it in'),
          h('p', { class: 'journal-error', role: 'alert' }, st.error))))
    redraw(el, h('div', { class: 'journal-book' }, left, right, h('i', { class: 'journal-ribbon' })))
  }
}

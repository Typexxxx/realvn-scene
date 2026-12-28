import { h, redraw } from './people.js'

const DATE = { set: 'Meeting', kept: 'You met', missed: 'Missed', over: 'Missed' }

export default {
  key: 'phone', title: 'Phone', jp: '電話',
  draw(el, data, { act } = {}) {
    if (!data) return el.replaceChildren()
    const st = el.phoneState ||= { open: null, draft: {}, error: '', busy: false }
    st.data = data
    const again = () => this.draw(el, st.data, { act })
    const send = async action => {
      if (st.busy) return
      st.busy = true; st.error = ''; again()
      const got = await act(action).catch(() => ({ error: 'It could not get through. Try again.' }))
      st.busy = false
      st.error = got?.error || ''
      if (action.send && !st.error) st.draft[action.send] = ''
      again()
    }
    const post = data.title === 'Letters'
    const open = name => { st.open = name; st.error = ''; again(); if (data.contacts.find(c => c.name === name)?.unread) send({ read: name }) }
    // on the desk a letter is always in front of you
    const now = data.contacts.find(c => c.name === st.open) || (post ? data.contacts[0] : null)
    // once per letter: while a turn is written the app says no, and asking again at once would never end
    const letter = now && `${now.name}|${now.msgs.length}`
    if (post && now?.unread && !st.busy && st.tried !== letter) { st.tried = letter; queueMicrotask(() => send({ read: now.name })) }

    const names = data.contacts.map(c => h('button', { class: 'phone-contact', 'data-k': `c${c.name}`, 'aria-pressed': String(c === now), onclick: () => open(c.name) },
      h('i', {}, [...c.name][0]),
      h('span', {}, h('b', {}, c.name), h('small', {}, c.msgs.at(-1)?.text || (post ? 'No letters yet' : c.number ? 'No messages yet' : 'No number'))),
      c.unread > 0 && h('em', { 'aria-label': `${c.unread} new` }, String(c.unread))))
    const nobody = !data.contacts.length && h('p', { class: 'phone-none' }, post ? 'Nobody to write to yet. Go and meet someone.' : 'No contacts yet. Go and meet someone.')

    const thread = now && [
      now.dates.filter(d => d.state !== 'over').map(d => h('p', { class: `phone-date phone-${d.state}` }, `${DATE[d.state]}: ${d.place}, day ${d.day} at ${d.time}`)),
      now.msgs.map(m => h('div', { class: `phone-msg phone-from-${m.from}` }, h('p', {}, m.text), h('small', {}, `${m.from === 'you' ? 'You' : now.name}, day ${m.day}, ${m.time}`)))]
    const write = now && (now.child
      ? h('p', { class: 'phone-none' }, 'Only what the story brings reaches this thread.')
      : !now.number
        ? h('div', { class: 'phone-nonumber' }, h('p', {}, `You do not have ${now.name}’s number.`),
          now.canAsk && h('button', { 'data-k': 'ask', class: 'phone-send', disabled: st.busy, onclick: () => send({ ask: now.name }) }, 'Ask for it'))
        : h('form', { onsubmit: e => { e.preventDefault(); send({ send: now.name, text: st.draft[now.name] || '' }) } },
          h('textarea', {
            'data-k': 'text', rows: post ? 3 : 2, maxlength: 300, 'aria-label': `Write to ${now.name}`, placeholder: post ? `Dear ${now.name}…` : 'Message…',
            oninput: e => st.draft[now.name] = e.target.value, onkeydown: e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); e.target.form.requestSubmit() } }
          }, st.draft[now.name] || ''),
          h('button', { 'data-k': 'send', class: 'phone-send', disabled: st.busy }, st.busy ? (post ? 'Sealing…' : 'Sending…') : post ? 'Seal and send' : 'Send')))
    const error = h('p', { class: 'phone-error', role: 'alert' }, st.error)

    const root = post
      ? h('div', { class: 'phone-desk' },
        h('div', { class: 'phone-pile', 'data-scroll': 'pile' }, h('h2', {}, 'Letters', h('small', {}, '手紙')), names, nobody),
        h('div', { class: 'phone-paper' },
          h('div', { class: 'phone-thread', 'data-scroll': `t${now?.name}` }, now ? thread : h('p', { class: 'phone-none' }, 'The paper waits.')),
          write, error),
        h('svg', { class: 'phone-quill', viewBox: '0 0 150 300', 'aria-hidden': 'true' },
          h('path', { class: 'phone-feather', d: 'M140 8C80 30 52 100 62 190l10 2C118 140 142 80 140 8z' }), h('path', { class: 'phone-shaft', d: 'M138 12L58 240' }),
          h('path', { class: 'phone-ink', d: 'M22 232h66l10 16v40q0 8-8 8H20q-8 0-8-8v-40z' }), h('rect', { class: 'phone-neck', x: 34, y: 218, width: 42, height: 16, rx: 3 })))
      : h('div', { class: `phone-scene phone-${data.setting === 'scifi' ? 'scifi' : 'modern'}` },
        h('div', { class: 'phone-body' },
          h('div', { class: 'phone-screen' },
            h('div', { class: 'phone-status' }, h('span', {}, data.time), h('i', { class: 'phone-ear' }), h('span', {}, '電話')),
            now ? [
              h('div', { class: 'phone-head' }, h('button', { 'data-k': 'back', 'aria-label': 'Back to contacts', onclick: () => open(null) }, '‹ Back'), h('h2', {}, now.name)),
              h('div', { class: 'phone-thread', 'data-scroll': `t${now.name}` }, thread), write, error
            ] : [h('h2', {}, 'Contacts'), h('div', { class: 'phone-list', 'data-scroll': 'list' }, names, nobody), error]),
          h('i', { class: 'phone-homebar' })))
    const before = el.querySelector('.phone-thread')?.childElementCount
    redraw(el, root)
    // a new message is read from the bottom
    const box = el.querySelector('.phone-thread')
    if (box && box.childElementCount !== before) box.scrollTop = box.scrollHeight
  }
}

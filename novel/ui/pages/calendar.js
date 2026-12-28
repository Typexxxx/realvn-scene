import { h, redraw } from './people.js'

const WEEK = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
const MONTH = 28 // a story month: four whole weeks, so day 1 is its first Monday
const NAMES = { fantasy: 'Moon', historical: 'Month', scifi: 'Cycle' }
// the painted strip at the head of the sheet: sky, then what stands against it
// the painting at the head of the sheet; the app's own, none of them of another world
const at = name => new URL(`../art/${name}.webp`, import.meta.url).href
const ART = { modern: at('cafe'), fantasy: at('garden'), historical: at('hall'), scifi: at('attic') }
const VIEWS = {
  modern: ['#2f6fb5', 'M0 90V60h60V35h40v25h50V20h55v45h70V42h45v22h90V30h35v34h80V50h60V18h50v46h85V44h120V90z'],
  fantasy: ['#4a2a6b', 'M0 90V70l90-40 60 30 50-20h20V15l15 20 15-20v25h25l90 30 120-55 110 50 80-25 165 45V90z'],
  historical: ['#9a5a1c', 'M0 90V62l50-28 50 28V45l60-20 60 20v22l90-30 40 18V20h14v45l110-25 70 25 90-30 156 30V90z'],
  scifi: ['#14505c', 'M0 90V55h40V20l12-14 12 14v45h80V40a50 50 0 01100 0v20h90V8h8v52h110V45h60l30-30 30 30v20h170v25z']
}
const ring = () => h('svg', { class: 'calendar-ring', viewBox: '0 0 100 70', preserveAspectRatio: 'none', 'aria-hidden': 'true' },
  h('path', { d: 'M62 6C30 0 4 16 5 36s26 31 52 29 40-17 37-34S70 5 44 9' }))

export default {
  key: 'calendar', title: 'Calendar', jp: '暦',
  draw(el, data, { act, weather } = {}) {
    if (!data) return el.replaceChildren()
    const st = el.calendarState ||= { draft: '', error: '' }
    if (st.today !== data.today) Object.assign(st, { today: data.today, pick: data.today, month: Math.floor((data.today - 1) / MONTH) })
    st.data = data
    const again = () => this.draw(el, st.data, { act, weather })
    const send = async (action, wrote) => {
      const got = await act(action)
      st.error = got?.error || ''
      if (wrote && !st.error) st.draft = ''
      again()
    }
    const notes = day => data.reminders.filter(r => r.day === day)
    const turnTo = step => { st.month += step; st.pick = st.month * MONTH + 1; st.error = ''; again() }
    const name = NAMES[data.setting] || 'Month'
    const [sky, land] = VIEWS[data.setting] || VIEWS.modern
    const cells = Array.from({ length: MONTH }, (_, i) => {
      const day = st.month * MONTH + i + 1, d = data.days.find(d => d.day === day), own = notes(day)
      return h('button', {
        class: `calendar-day${day < data.today ? ' calendar-past' : ''}`, 'data-k': `day${day}`, 'aria-pressed': String(day === st.pick),
        'aria-current': day === data.today ? 'date' : false, 'aria-label': `Day ${day}${day === data.today ? ', today' : ''}`,
        onclick: () => { st.pick = day; st.error = ''; again() }
      }, h('b', {}, String(i + 1)), d && h('span', {}, d.places.at(-1) || d.met.join(', ')), own.length > 0 && h('em', {}, own[0].text), day === data.today && ring())
    })
    const d = data.days.find(d => d.day === st.pick)
    const sheet = h('div', { class: 'calendar-sheet' },
      h('div', { class: 'calendar-rings' }, Array.from({ length: 16 }, () => h('i'))),
      h('div', { class: 'calendar-view', style: `background:${sky};--view:url(${ART[data.setting] || ART.modern})` },
        h('svg', { viewBox: '0 0 700 90', preserveAspectRatio: 'none', 'aria-hidden': 'true' }, h('circle', { cx: 610, cy: 28, r: 17 }), h('path', { d: land })),
        h('h2', {}, `${name} ${st.month + 1}`, h('small', {}, '暦'))),
      h('div', { class: 'calendar-turn' },
        h('button', { 'data-k': 'back', disabled: st.month <= 0, onclick: () => turnTo(-1) }, '‹ earlier'),
        h('button', { 'data-k': 'on', onclick: () => turnTo(1) }, 'later ›')),
      h('div', { class: 'calendar-grid' }, WEEK.map(w => h('i', {}, w)), cells))
    const air = st.pick === data.today ? weather?.now?.words : weather?.forecast?.find(f => f.day === st.pick)?.words
    const line = (label, list) => list.length > 0 && h('p', {}, h('b', {}, `${label} `), list.join(', '))
    const slip = h('aside', { class: 'calendar-slip', 'data-scroll': 'slip' },
      h('h3', {}, st.pick === data.today ? `Today, day ${st.pick}` : `Day ${st.pick}`),
      h('p', { class: 'calendar-week' }, ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'][(st.pick - 1) % 7], air && `, ${st.pick === data.today ? '' : 'looks like '}${air}`),
      d ? [h('p', { class: 'calendar-line' }, d.line), line('Where:', d.places), line('Met:', d.met)]
        : h('p', { class: 'calendar-none' }, st.pick > data.today ? 'Not written yet.' : 'Nothing written.'),
      notes(st.pick).map(r => h('p', { class: 'calendar-own' }, h('span', {}, r.text),
        h('button', { 'data-k': `rub${r.id}`, 'aria-label': `Cross out: ${r.text}`, onclick: () => send({ remove: r.id }) }, 'cross out'))),
      st.pick >= data.today && h('form', { onsubmit: e => { e.preventDefault(); send({ remind: { day: st.pick, text: st.draft } }, true) } },
        h('input', { 'data-k': 'text', maxlength: 120, 'aria-label': 'A reminder for this day', placeholder: 'Remember…', value: st.draft, oninput: e => st.draft = e.target.value }),
        h('button', { 'data-k': 'mark' }, 'Mark the day')),
      h('p', { class: 'calendar-error', role: 'alert' }, st.error),
      data.promises.length > 0 && [h('h4', {}, 'Promised'), h('ul', {}, data.promises.map(p => h('li', {}, p)))])
    redraw(el, h('div', { class: 'calendar-wall' }, sheet, slip))
  }
}

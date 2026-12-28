/** h('div', { class }, child, 'text'): text is always text. Shared with the journal and calendar pages. */
export function h(tag, props = {}, ...kids) {
  const svg = tag === 'svg' || tag === 'path' || tag === 'circle' || tag === 'rect'
  const e = svg ? document.createElementNS('http://www.w3.org/2000/svg', tag) : document.createElement(tag)
  for (const [k, v] of Object.entries(props)) {
    if (k.startsWith('on')) e[k] = v
    else if (v !== false && v != null) e.setAttribute(k, v === true ? '' : v)
  }
  e.append(...kids.flat(Infinity).filter(k => k !== false && k != null))
  return e
}

/** A page drawn again keeps what was scrolled ([data-scroll]) and focused ([data-k]). */
export function redraw(el, root) {
  const scrolled = [...el.querySelectorAll('[data-scroll]')].map(e => [e.dataset.scroll, e.scrollTop])
  const at = el.contains(document.activeElement) ? document.activeElement : null
  el.replaceChildren(root)
  for (const [k, top] of scrolled) { const e = el.querySelector(`[data-scroll="${k}"]`); if (e) e.scrollTop = top }
  if (at?.dataset.k) el.querySelector(`[data-k="${CSS.escape(at.dataset.k)}"]`)?.focus()
}

const picture = (art, p) => {
  const url = art?.people?.[p.name]?.neutral || art?.people?.[p.name]?.url
  if (url) return h('img', { src: url, alt: '' })
  const s = h('svg', { viewBox: '0 0 100 120', 'aria-hidden': 'true' },
    h('circle', { cx: 50, cy: 44, r: 23 }), h('path', { d: 'M8 120c2-32 20-46 42-46s40 14 42 46z' }))
  return h('span', { class: 'people-shade' }, s, h('b', {}, [...p.name][0]))
}

const AGO = n => !n ? 'just now' : n === 1 ? 'one exchange ago' : `${n} exchanges ago`

const MARK = { reached: '\u2713', here: '\u25cf', lost: '\u2715', ahead: '\u25cb' }
const SAID = { reached: 'reached', here: 'you are here', lost: 'lost', ahead: 'not yet' }
const SPEND = { shift: 'Work a shift together', hour: 'Spend a free hour' }

function entry(p, art, spend, say) {
  const l = p.last
  const row = (label, value) => [h('dt', {}, label), h('dd', {}, value)]
  return h('div', { class: 'people-page people-one', 'data-scroll': 'one' },
    h('figure', { class: 'people-big' }, picture(art, p), h('figcaption', {}, p.name)),
    p.stands && h('p', { class: 'people-stamp' }, p.stands),
    h('p', { class: 'people-who' }, [p.age && `${p.age} years old`, p.role].filter(Boolean).join(', ')),
    h('p', { class: 'people-impression' }, p.impression ? `${p.name.split(' ')[0]} ${p.impression}.` : 'You have only met in passing.'),
    p.ladder && h('ol', { class: 'people-ladder', 'aria-label': 'Where you stand' }, p.ladder.steps.map(x =>
      h('li', { class: `people-${x.state}`, title: SAID[x.state] }, h('b', { 'aria-hidden': 'true' }, MARK[x.state]), x.name, h('small', {}, SAID[x.state])))),
    p.ladder && h('p', { class: 'people-next' }, p.ladder.next),
    p.can?.length > 0 && h('div', { class: 'people-spend' }, p.can.map(how => h('button', { 'data-k': how, onclick: () => spend(how, p.name) }, SPEND[how]))),
    say && h('p', { class: 'people-next', role: 'status' }, say),
    h('dl', {},
      p.axes ? p.axes.map(a => row(a.label, String(a.value))) : p.impression && row('The rest', 'You do not know each other well enough yet.'),
      p.likes && row('Likes', p.likes),
      l && row('Last met', [l.place, [l.day && `day ${l.day}`, l.time].filter(Boolean).join(', '), AGO(l.ago)].filter(Boolean).join(' · '))),
    p.note && h('p', { class: 'people-secret' }, p.note))
}

export default {
  key: 'people', title: 'People', jp: '人物',
  draw(el, data, { art, act } = {}) {
    const st = el.peopleState ||= {}
    const list = data?.people || []
    const now = list.find(p => p.name === st.pick) || list[0]
    const again = () => this.draw(el, data, { art, act })
    const spend = async (how, name) => { const got = await act?.({ type: 'together', how, name }); if (got?.error) { st.say = got.error; again() } }
    const say = st.say
    st.say = ''
    const album = h('div', { class: 'people-album' },
      h('div', { class: 'people-page people-many', 'data-scroll': 'many' },
        h('h2', {}, 'People', h('small', {}, '人物')),
        h('div', { class: 'people-grid' }, list.map(p => h('button', {
          class: 'people-photo', 'data-k': p.name, 'aria-pressed': String(p === now), onclick: () => { st.pick = p.name; again() }
        }, picture(art, p), h('span', {}, p.name)))),
        data?.others && h('p', { class: 'people-others' }, list.length ? '…and others you haven’t met.' : 'Empty corners, waiting for people you haven’t met.'),
        !list.length && !data?.others && h('p', { class: 'people-others' }, 'No photographs yet.')),
      now ? entry(now, art, spend, say) : h('div', { class: 'people-page people-one' }, h('div', { class: 'people-blank' }, 'The first photograph goes here.')))
    redraw(el, album)
  }
}

// The workbench or kitchen table from above: your things lie on it, you put some in the middle and write down the wish.
import { h, redraw, button, seed } from './jobs.js'
import { drawn } from './shop.js'

const HEAD = { modern: 'Kitchen table', fantasy: 'The workbench', historical: 'The work table', scifi: 'Fabrication bench' }
const KINDS = ['cook', 'sew', 'brew', 'build']

export default {
  key: 'make', title: 'Make', jp: '作る',
  draw(el, d, { act }) {
    if (!d) return el.replaceChildren()
    const ui = el.makeUi ||= { picked: [], wish: '', kind: 'cook', say: '', busy: false }
    ui.picked = ui.picked.filter(id => d.bag.some(i => i.id === id))
    const again = () => this.draw(el, el.makeData, { act })
    el.makeData = d
    const toggle = id => {
      if (ui.picked.includes(id)) ui.picked = ui.picked.filter(x => x !== id)
      else if (ui.picked.length < 5) ui.picked.push(id)
      else ui.say = 'Five things are enough for one go.'
      again()
    }
    const thing = (i, on) => {
      const b = button('i' + i.id, '', () => toggle(i.id), { ariaPressed: String(on) }, '.make-thing')
      b.replaceChildren(drawn(i, 'make-art'), h('span', {}, i.name))
      b.style.rotate = `${seed(i.id + i.name) % 13 - 6}deg`
      return b
    }
    const go = async () => {
      ui.busy = true; ui.say = ''; again()
      const got = await act({ type: 'make', parts: ui.picked, wish: ui.wish, kind: ui.kind })
      ui.busy = false
      if (got?.error) ui.say = got.error
      else ui.wish = ''
      again()
    }
    const wish = h('textarea', { value: ui.wish, maxLength: 80, rows: 2, placeholder: 'a stew, a warm scarf…', oninput: e => { ui.wish = e.target.value } })
    wish.dataset.k = 'wish'
    const shelf = h('div.make-things', {}, d.bag.length ? d.bag.filter(i => !ui.picked.includes(i.id)).map(i => thing(i, false)) : h('div.make-none', {},
      h('div', {}, ['egg', 'bowl', 'fruit'].map(type => drawn({ name: '', type }, 'make-art'))),
      h('h3', {}, 'Nothing to work with yet'),
      h('p', {}, 'Buy a few things at a shop, or let the story hand you some. Then lay them on the cloth and say what you hope to make.')))
    shelf.dataset.scroll = '1'
    const mat = ui.picked.map(id => thing(d.bag.find(i => i.id === id), true))
    redraw(el, h(`div.make-room.make-${d.setting}`, {},
      h('section.make-table', {},
        h('h2', {}, HEAD[d.setting]),
        h('div.make-mat', { ariaLabel: 'Laid out to work with' }, mat.length ? mat : h('p', {}, 'Put two to five things here.')),
        shelf),
      h('aside.make-side', {},
        h('form.make-slip', { onsubmit: e => { e.preventDefault(); go() } },
          h('label', {}, 'I want to make', wish),
          h('div.make-kinds', {}, KINDS.map(k => button('k' + k, k, () => { ui.kind = k; again() }, { ariaPressed: String(ui.kind === k) }))),
          button('make', ui.busy ? 'Working…' : 'Set to work', null, { type: 'submit', disabled: ui.busy }, '.make-go'),
          h('p.make-say', { role: 'status' }, ui.say)),
        d.last ? h(`div.make-last.make-${d.last.quality}`, {},
          h('em', {}, d.last.quality), h('h3', {}, d.last.name), h('p', {}, d.last.note), h('small', {}, `from ${d.last.used.join(', ')}`)) : null)))
  }
}

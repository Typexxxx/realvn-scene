// The shop: goods drawn on the shelves of a counter, and your open bag beside it.
import { h, redraw, button } from './jobs.js'

// One drawn shape per kind of thing: [paths, fill] on a 64x64 field.
const ART = {
  food: [['M8 38q0-22 24-22t24 22z', '#d99a4e'], ['M8 38h48v9H8z', '#a8672c'], ['M20 26l5 6M32 22l4 7M44 27l3 5', '']],
  drink: [['M22 6h12v12q9 5 9 16v24H13V34q0-11 9-16z', '#3f7a58'], ['M17 36h22v13H17z', '#f1e4c4'], ['M45 34h12l-4 14h-4zM51 48v10M45 58h12', '#c0485a']],
  flower: [['M22 40l10 20 10-20z', '#d9c19a'], ['M24 26l8 18M32 18v26M42 28l-9 16', ''], ['M24 16a9 9 0 1 0 .1 0M40 18a9 9 0 1 0 .1 0M32 6a9 9 0 1 0 .1 0', '#d4566e']],
  book: [['M14 8h36v46H14z', '#8a3b2e'], ['M20 8v46M14 54q-3 5 3 6h33v-6', '#efe3c6'], ['M27 18h16v10H27z', '#e6bd5a']],
  tool: [['M24 6h16v8H24zM20 14h24l4 8H16z', '#6e6253'], ['M20 22h24v26H20z', '#f5c65a'], ['M16 48h32v8H16zM32 22v26', '#6e6253']],
  weapon: [['M32 4l7 10v26H25V14z', '#c9d2da'], ['M16 40h32v6H16z', '#b58a3a'], ['M28 46h8v13h-8z', '#5a3822'], ['M32 10v30', '']],
  clothing: [['M20 8l12 8 12-8 14 12-7 11-6-4v31H19V27l-6 4-7-11z', '#3f5d8c'], ['M32 16v42', ''], ['M20 8l12 8 12-8', '#e9dfc8']],
  jewel: [['M32 26a17 17 0 1 0 .1 0zM32 33a10 10 0 1 1-.1 0z', '#e2b84c'], ['M22 20l5-12h10l5 12-10 10z', '#6fc3df']],
  potion: [['M26 6h12v6H26z', '#8a6a48'], ['M28 12h8v12q14 6 14 20 0 15-18 15T14 44q0-14 14-20z', '#dcecea'], ['M16 40h32q2 17-16 17T16 40z', '#8e4bb0']],
  cup: [['M12 24h32v16q0 16-16 16T12 40z', '#e8ddc8'], ['M44 29h5q9 8-5 17', ''], ['M15 29h26v6H15z', '#6b3f24'], ['M22 6q6 6 0 13M34 6q6 6 0 13', '']],
  bowl: [['M22 4l14 26M32 4l12 26', ''], ['M14 30q4-10 12-4t14 0q8-6 12 4z', '#e9c46a'], ['M8 30h48q-2 22-18 24H26Q10 52 8 30z', '#b8473a'], ['M24 54h16v5H24z', '#8a2f26']],
  packet: [['M6 22l6 4-6 4 6 4-6 4 6 4h46l6-4-6-4 6-4-6-4 6-4z', '#b9c4cc'], ['M18 22h28v20H18z', '#d98232'], ['M23 29h18M23 35h12', '']],
  fruit: [['M32 20q-6-6-14-3Q8 22 10 36q3 18 16 20 6-3 12 0 13-2 16-20 2-14-8-19-8-3-14 3z', '#cf4a3c'], ['M32 20q0-8 5-14', ''], ['M34 14q4-9 15-7-3 9-15 7z', '#6d9a4a']],
  egg: [['M23 14q14 14 12 28-2 12-12 12T11 42q-2-14 12-28z', '#f3e6cf'], ['M43 20q12 12 10 24-2 10-10 10t-10-10q-2-12 10-24z', '#e3c39a']],
  coil: [['M32 12a21 21 0 1 0 .1 0zM32 26a7 7 0 1 1-.1 0z', '#c9a468'], ['M32 17a16 16 0 1 0 .1 0M32 22a11 11 0 1 0 .1 0M49 46l9 10', '']],
  cake: [['M10 44L52 22v22z', '#f1d9a8'], ['M10 44h42v12H10z', '#d9a25c'], ['M10 50h42', ''], ['M10 44L52 22v7L22 44z', '#f6efe4'], ['M46 17a5 5 0 1 0 .1 0z', '#c0322a']],
  thing: [['M10 24h44v32H10z', '#b98a55'], ['M7 16h50v10H7z', '#cfa06a'], ['M28 16h8v40h-8z', '#a83c34'], ['M32 16q-16-14-12 0zM32 16q16-14 12 0z', '#a83c34']]
}
const SHOP_WORD = { modern: 'Open', fantasy: 'By the guild’s leave', historical: 'Est. long ago', scifi: 'Trade licence valid' }

// words in the name say more about the look than the type does
const NAMED = [['cake', /\bcakes?\b/i], ['bowl', /\b(noodles?|soup|stew|ramen|porridge|bowl|curry)\b/i], ['packet', /\b(ration|flour|sugar|rice|packet|sachet|chocolate|biscuits?|jerky)\b/i],
  ['fruit', /\b(fruits?|apples?|oranges?|lemons?|plums?|pears?|\w*berr(y|ies)|cherr(y|ies))\b/i], ['egg', /\beggs?\b/i], ['coil', /\b(rope|ribbon|string|twine|thread|yarn|wire|cable)\b/i],
  ['cup', /\b(coffee|tea|teacup|cup|mug|cocoa|latte|espresso)\b/i]]
export const shapeOf = item => NAMED.find(([, re]) => re.test(item.name))?.[0] || (ART[item.type] ? item.type : 'thing')

export function drawn(item, cls) {
  const NS = 'http://www.w3.org/2000/svg'
  const svg = document.createElementNS(NS, 'svg')
  svg.setAttribute('viewBox', '0 0 64 64')
  svg.setAttribute('class', cls)
  svg.setAttribute('aria-hidden', 'true')
  for (const [d, fill] of ART[shapeOf(item)]) {
    const path = document.createElementNS(NS, 'path')
    path.setAttribute('d', d)
    path.setAttribute('fill', fill || 'none')
    svg.append(path)
  }
  return svg
}

export default {
  key: 'shop', title: 'Shop & bag', jp: '買い物',
  draw(el, d, { act }) {
    if (!d) return el.replaceChildren()
    const ui = el.shopUi ||= { say: '', asked: '', to: '' }
    const go = async action => {
      ui.say = ''
      const got = await act(action)
      if (got?.error) { ui.say = got.error; el.querySelector('.shop-say').textContent = got.error }
    }
    const signs = d.shops.map(s => button('at' + s.name, s.name, () => go({ type: 'visit', shop: s.name }), { ariaPressed: String(s.name === d.shop) }, '.shop-sign'))
    const goods = d.goods.map(g => h('div.shop-good', { title: g.note }, drawn(g, 'shop-art'),
      h('div.shop-tag', {}, h('span', {}, g.name), h('strong', {}, `${d.sign}${g.price}`, g.price < g.was ? h('s', {}, String(g.was)) : null)),
      button('buy' + g.id, 'Buy', () => go({ type: 'buy', id: g.id }), { ariaLabel: `Buy ${g.name}` })))
    const shelves = [goods.slice(0, 4), goods.slice(4, 8)].map(row => h('div.shop-shelf', {}, row))
    const bag = d.bag.slice().reverse().map(i => {
      const to = h('select', { onchange: e => { ui.to = e.target.value } }, d.people.map(n => h('option', { value: n, selected: n === ui.to }, n)))
      to.dataset.k = 'to' + i.id
      to.setAttribute('aria-label', `Who to give the ${i.name} to`)
      return h('li', {}, drawn(i, 'shop-small'),
        h('div', {}, h('b', {}, i.name), h('small', {}, `${i.type} · ${i.from ? `from ${i.from} · ` : ''}day ${i.day}`),
          h('p', {}, button('use' + i.id, 'Use', () => go({ type: 'use', id: i.id })),
            d.people.length ? button('give' + i.id, 'Give to', () => go({ type: 'give', id: i.id, to: to.value })) : null,
            d.people.length ? to : null,
            d.shop && i.sells ? button('sell' + i.id, `Sell ${d.sign}${i.sells}`, () => go({ type: 'sell', id: i.id })) : null)))
    })
    const list = h('ul', {}, bag)
    list.dataset.scroll = '1'
    redraw(el, h(`div.shop-room.shop-${d.setting}`, {},
      h('section.shop-front', {},
        h('nav', {}, signs),
        h('h2', {}, d.shop || 'No shop found yet'),
        d.shop ? shelves : h('p.shop-none', {}, 'When the story takes you somewhere that sells things, its counter shows up here.'),
        h('footer', {},
          h('span', {}, SHOP_WORD[d.setting]),
          h('p.shop-say', { role: 'status' }, ui.say),
          d.shop ? button('haggle', d.haggled ? (d.haggled.cut ? `${d.haggled.cut * 100}% off today` : 'No haggling left today') : 'Haggle', () => go({ type: 'haggle' }), { disabled: !!d.haggled }) : null)),
      h('aside.shop-bag', {},
        h('div.shop-flap', {}, h('h3', {}, 'Your bag'), h('span', {}, `${d.money} ${d.coin}`)),
        bag.length ? list : h('div.shop-empty', {},
          h('div', {}, ['food', 'flower', 'book'].map(type => drawn({ name: '', type }, 'shop-art'))),
          h('h4', {}, 'Room for something good'),
          h('p', {}, d.shop ? 'Buy from the counter and it drops in here.' : 'What the story hands you lands here.'),
          h('p', {}, 'Then use it, give it to someone, or make something of it.')))))
    const key = `${d.shop}`
    if (d.shop && !d.asked && ui.asked !== key) { ui.asked = key; act({ type: 'visit', shop: d.shop }) }
  }
}

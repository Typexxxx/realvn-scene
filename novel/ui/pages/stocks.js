// The market as a thing in the story's world: a newspaper page, a wire terminal, a chalk board or a ledger.
// What can be done (buy, sell, holdings with gain, price history, news) follows Heartmorrow's MarketApp.tsx
// (app/apps/web/src/components/phone, public domain, app/LICENSE.md). Look and code are our own.
const WORDS = {
  modern: { head: 'The Evening Ledger', sub: 'Markets · late edition', list: 'Closing quotes', slip: 'Broker’s slip', news: 'From the trading floor', unit: 'share', board: 'the exchange' },
  scifi: { head: 'EXCHANGE WIRE', sub: 'live feed · all docks', list: 'LISTINGS', slip: 'ORDER TICKET', news: 'WIRE', unit: 'share', board: 'the wire' },
  fantasy: { head: 'The Guild Board', sub: 'shares in caravans, ships and guilds', list: 'Today’s chalk', slip: 'Your mark', news: 'Heard in the hall', unit: 'share', board: 'the guild hall' },
  historical: { head: 'The Exchange Ledger', sub: 'ventures, fleets and companies', list: 'Prices entered', slip: 'Order to the broker', news: 'Intelligence received', unit: 'share', board: 'the exchange' }
}
const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
const weekday = mins => DAYS[((Math.floor(mins / 1440) % 7) + 7) % 7]
const clock = mins => `${Math.floor((mins % 1440 + 1440) % 1440 / 60)}:${String(Math.floor((mins % 60 + 60) % 60)).padStart(2, '0')}`
const move = n => n > 0 ? `▲ +${n}` : n < 0 ? `▼ −${-n}` : '– 0'

function h(tag, props = {}, ...kids) {
  const svg = ['svg', 'path', 'line', 'text', 'circle'].includes(tag)
  const e = svg ? document.createElementNS('http://www.w3.org/2000/svg', tag) : document.createElement(tag)
  for (const [k, v] of Object.entries(props)) {
    if (k.startsWith('on')) e[k] = v
    else if (v !== false && v != null) e.setAttribute(k, v === true ? '' : v)
  }
  e.append(...kids.flat().filter(k => k !== false && k != null))
  return e
}

function chart(c, news) {
  const W = 640, H = 270, L = 46, R = 58, T = 18, B = 34
  const pts = c.history, prices = pts.map(p => p.price)
  const spread = Math.max(...prices) - Math.min(...prices)
  const step = [1, 2, 5, 10, 20, 25, 50, 100, 200, 500].find(s => spread / s <= 4) || 1000
  const lo = Math.max(0, Math.floor(Math.min(...prices) / step) * step - (spread < step ? step : 0))
  const hi = Math.ceil(Math.max(...prices) / step) * step + (spread < step ? step : 0)
  const x = i => L + i * (W - L - R) / Math.max(1, pts.length - 1), y = p => T + (hi - p) * (H - T - B) / (hi - lo || 1)
  const out = []
  for (let p = lo; p <= hi; p += step) out.push(h('line', { class: 'stocks-grid', x1: L, x2: W - R, y1: y(p), y2: y(p) }),
    h('text', { x: L - 8, y: y(p) + 5, 'text-anchor': 'end' }, String(p)))
  let labelled = -100
  pts.forEach((p, i) => {
    if (i && Math.floor(p.mins / 1440) !== Math.floor(pts[i - 1].mins / 1440)) {
      out.push(h('line', { class: 'stocks-tick', x1: x(i), x2: x(i), y1: H - B, y2: H - B + 6 }))
      if (x(i) - labelled > 44) { out.push(h('text', { x: x(i), y: H - 8, 'text-anchor': 'middle' }, weekday(p.mins))); labelled = x(i) }
    }
  })
  out.push(h('line', { class: 'stocks-axis', x1: L, x2: W - R, y1: H - B, y2: H - B }), h('line', { class: 'stocks-axis', x1: L, x2: L, y1: T, y2: H - B }))
  out.push(h('path', { class: 'stocks-line', d: pts.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)} ${y(p.price).toFixed(1)}`).join('') }))
  for (const n of news.filter(n => n.id === c.id)) {
    const i = pts.findIndex(p => p.mins === n.mins)
    if (i >= 0) out.push(h('text', { class: 'stocks-mark', x: x(i), y: y(pts[i].price) + (n.up ? -10 : 22), 'text-anchor': 'middle' }, n.up ? '▲' : '▼'))
  }
  const last = pts.length - 1
  out.push(h('circle', { class: 'stocks-dot', cx: x(last), cy: y(c.price), r: 4 }), h('text', { class: 'stocks-last', x: x(last) + 9, y: y(c.price) + 6 }, String(c.price)))
  return h('svg', { class: 'stocks-chart', viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: 'img',
    'aria-label': `${c.name}: price over the last quotes, from ${prices[0]} to ${c.price}, lowest ${Math.min(...prices)}, highest ${Math.max(...prices)}` }, out)
}

function draw(el, data, { act }) {
  const state = el.stocks ||= { id: null, qty: 1, said: '' }
  const focused = el.contains(document.activeElement) ? document.activeElement.dataset.f : null
  const scrolled = el.querySelector('.stocks-list')?.scrollTop
  const w = WORDS[data.setting], c = data.companies.find(c => c.id === state.id) || data.companies.find(c => c.shares) || data.companies[0]
  state.id = c.id
  const redraw = () => draw(el, data, { act })
  const total = () => c.price * state.qty, fee = () => Math.max(1, Math.ceil(total() / 100))
  const sums = h('p', { class: 'stocks-sums' })
  const count = () => {
    const ok = Number.isInteger(state.qty) && state.qty > 0
    sums.textContent = !ok ? 'Write a whole number of shares.'
      : `${state.qty} × ${c.price} = ${total()}, fee ${fee()}. Buying costs ${total() + fee()}; selling pays ${total() - fee()}.`
  }
  count()
  const order = type => async () => {
    state.said = ''
    const { error } = await act({ type, id: c.id, shares: state.qty }) || {}
    if (error) { state.said = error; el.querySelector('.stocks-said').textContent = error }
  }
  const held = data.companies.filter(c => c.shares)
  const worth = held.reduce((n, c) => n + c.worth, 0), gain = held.reduce((n, c) => n + c.gain, 0)

  el.replaceChildren(h('div', { class: `stocks-sheet stocks-${data.setting}` },
    h('header', { class: 'stocks-head' },
      h('h1', {}, w.head),
      h('p', { class: 'stocks-sub' }, `${w.sub} · ${weekday(data.mins)} ${clock(data.mins)}`),
      h('p', { class: 'stocks-purse' }, `Purse ${data.have} ${data.money} · Shares worth ${worth}${held.length ? ` (${move(gain)})` : ''}`)),
    h('section', { class: 'stocks-list' },
      h('h2', {}, w.list),
      h('div', { class: 'stocks-cols', 'aria-hidden': 'true' }, h('span', {}, 'Company'), h('span', {}, 'Price'), h('span', {}, 'Change'), h('span', {}, 'Yours')),
      data.companies.map(o => h('button', { class: 'stocks-row', 'data-f': o.id, 'aria-pressed': String(o.id === c.id), onclick: () => { state.id = o.id; state.said = ''; redraw() } },
        h('span', { class: 'stocks-name' }, o.name, h('small', {}, o.about)),
        h('span', { class: 'stocks-num' }, String(o.price)),
        h('span', { class: 'stocks-num' }, move(o.change)),
        h('span', { class: 'stocks-num' }, o.shares ? String(o.shares) : '·'))),
      h('div', { class: 'stocks-news' }, h('h2', {}, w.news),
        data.news.length ? data.news.slice(0, 3).map(n => h('p', {}, h('b', {}, `${n.up ? '▲' : '▼'} ${weekday(n.mins)} ${clock(n.mins)} `), n.text))
          : h('p', {}, 'A quiet week. Nothing worth printing.'))),
    h('section', { class: 'stocks-detail' },
      h('h2', {}, c.name),
      h('p', { class: 'stocks-yours' }, c.shares ? `You hold ${c.shares}, worth ${c.worth} ${data.money}. Paid ${c.paid}: ${move(c.gain)} ${c.gain > 0 ? 'gain' : c.gain < 0 ? 'loss' : 'even'}.`
        : `You hold no ${w.unit}s here.`),
      chart(c, data.news),
      h('div', { class: 'stocks-slip' },
        h('h3', {}, w.slip),
        h('label', {}, 'Number of shares ', h('input', { type: 'number', min: 1, step: 1, value: state.qty, 'data-f': 'qty', oninput: e => { state.qty = Number(e.target.value); count() } })),
        h('button', { class: 'stocks-go', 'data-f': 'buy', disabled: !data.open, onclick: order('buy') }, 'Buy'),
        h('button', { class: 'stocks-go', 'data-f': 'sell', disabled: !data.open || !c.shares, onclick: order('sell') }, 'Sell'),
        sums,
        h('p', { class: 'stocks-said', 'aria-live': 'polite' }, state.said),
        !data.open && h('p', { class: 'stocks-closed' }, `Closed for the night. ${w.board[0].toUpperCase() + w.board.slice(1)} opens at ${data.opens}.`)))))
  if (scrolled) el.querySelector('.stocks-list').scrollTop = scrolled
  if (focused) el.querySelector(`[data-f="${focused}"]`)?.focus({ preventScroll: true })
}

export default { key: 'stocks', title: 'Stocks', jp: '株', draw }

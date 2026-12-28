// The casino page: a room with five tables. The rules and every payout are in core/features/casino.js.
// How each game is played follows Heartmorrow's screens (apps/web/.../phone/gambling, Unlicense).
const WHEEL = [0, 32, 15, 19, 4, 21, 2, 25, 17, 34, 6, 27, 13, 36, 11, 30, 8, 23, 10, 5, 24, 16, 33, 1, 20, 14, 31, 9, 22, 18, 29, 7, 28, 12, 35, 3, 26]
const RED = [1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36]
const TABLES = ['blackjack', 'roulette', 'slots', 'poker', 'dice']
const WORLDS = {
  modern: { house: 'The Marigold Casino', who: 'the dealer', names: ['Blackjack', 'Roulette', 'Slots', 'Draw poker', 'Dice'] },
  fantasy: { house: 'The Crooked Candle, a gambling den', who: 'the house', names: ['Twenty-one', 'The wheel', 'Rune drums', 'Five-card draw', 'Three bones'] },
  historical: { house: 'The Card Parlour', who: 'the banker', names: ['Vingt-et-un', 'Roulette', 'Brass machine', 'Five-card draw', 'Three dice'] },
  scifi: { house: 'Neon Hall 7', who: 'the dealer unit', names: ['Neon 21', 'Orbit wheel', 'Holo reels', 'Data poker', 'Tri-cubes'] }
}
const ODDS = {
  blackjack: 'No splitting, the house stands on 17, a natural pays 3 to 2: careful play gets back about 99 of every 100 laid.',
  roulette: 'One zero, 37 pockets: every bet on this cloth gets back 97.3 of every 100 laid.',
  slots: 'Gets back 90.5 of every 100 laid. Three sevens come once in 7,415 pulls.',
  poker: 'Jacks or better, 8 and 5 table: the best possible holds get back about 96 of every 100 laid.',
  dice: 'Low is 4 to 10, high is 11 to 17, any triple loses. Your call wins 48.6 of 100 rolls and pays 1 to 1.'
}
const HANDS = { royalFlush: 'Royal flush', straightFlush: 'Straight flush', fourKind: 'Four of a kind', fullHouse: 'Full house', flush: 'Flush', straight: 'Straight', threeKind: 'Three of a kind', twoPair: 'Two pair', jacks: 'Jacks or better', none: 'Nothing' }
const PIPS = { c: '♣', d: '♦', h: '♥', s: '♠' }
const SYMBOLS = {
  seven: '<path d="M12 10h40v9L32 56H18l19-35H12z" fill="#c8202c" stroke="#5c0a10" stroke-width="2"/>',
  bar: '<rect x="5" y="19" width="54" height="26" fill="#1d1a22" stroke="#d9ab4a" stroke-width="3"/><text x="32" y="40" text-anchor="middle" font-size="21" font-weight="700" fill="#f6e2a4">BAR</text>',
  bell: '<path d="M32 7c-15 0-15 17-17 29-1 5-5 7-7 10h48c-2-3-6-5-7-10-2-12-2-29-17-29z" fill="#e3ac26" stroke="#6d4a08" stroke-width="2"/><circle cx="32" cy="52" r="6" fill="#6d4a08"/>',
  cherry: '<path d="M20 40Q26 14 46 8Q36 22 44 40" fill="none" stroke="#3d6b22" stroke-width="3"/><circle cx="19" cy="44" r="12" fill="#c51d33"/><circle cx="45" cy="44" r="12" fill="#a80f26"/>',
  plum: '<ellipse cx="32" cy="36" rx="19" ry="22" fill="#6a2f7c"/><path d="M32 15q2-8 10-10" fill="none" stroke="#3d6b22" stroke-width="3"/>',
  lemon: '<path d="M6 33q5-3 8-9 8-10 20-10t20 12q3 6 6 7-3 2-6 8-8 11-20 11T14 41q-3-6-8-8z" fill="#efd233" stroke="#8a7410" stroke-width="2"/>'
}
const NAMES = Object.keys(SYMBOLS)

function h(tag, cls, ...kids) {
  const e = document.createElement(tag)
  if (cls) e.className = cls
  e.append(...kids.filter(k => k != null && k !== false))
  return e
}
function button(cls, key, on, ...kids) {
  const b = h('button', cls, ...kids)
  b.type = 'button'; b.dataset.k = key; b.onclick = on
  return b
}
// Fixed drawings only, never words from the save or the story.
const svg = (cls, box, inner) => { const t = document.createElement('template'); t.innerHTML = `<svg class="${cls}" viewBox="${box}" aria-hidden="true">${inner}</svg>`; return t.content.firstChild }
const move = (el, frames, duration, delay = 0) => el.animate(frames, { duration, delay, easing: 'cubic-bezier(.2,.7,.25,1)', fill: 'backwards' })

function card(c, fresh, order) {
  const e = h('span', c ? `casino-card${'dh'.includes(c.s) ? ' casino-red' : ''}` : 'casino-card casino-back')
  if (c) e.append(h('b', '', c.r), h('i', '', PIPS[c.s]))
  e.setAttribute('aria-label', c ? `${c.r} of ${{ c: 'clubs', d: 'diamonds', h: 'hearts', s: 'spades' }[c.s]}` : 'a card face down')
  if (fresh) queueMicrotask(() => move(e, [{ translate: '330px -210px', rotate: '40deg', opacity: 0 }, { translate: '0 0', rotate: '0deg', opacity: 1 }], 300, order * 130))
  return e
}

const chipArt = () => svg('casino-disc', '0 0 64 64', '<circle cx="32" cy="32" r="30" fill="currentColor"/><circle cx="32" cy="32" r="27" fill="none" stroke="#f7ecd6" stroke-width="6" stroke-dasharray="9 12"/><circle cx="32" cy="32" r="19" fill="#f7ecd6" stroke="currentColor" stroke-width="2"/>')
const chip = (value, i) => h('span', `casino-chip casino-c${i}`, chipArt(), h('b', '', String(value)))
const tier = (data, value) => Math.max(0, data.chips.findLastIndex(v => v <= value))

function wheel() {
  const step = 360 / 37, at = (r, a) => `${100 + r * Math.sin(a * Math.PI / 180)} ${100 - r * Math.cos(a * Math.PI / 180)}`
  return svg('casino-wheel', '0 0 200 200', '<circle cx="100" cy="100" r="99" class="casino-wood"/><circle cx="100" cy="100" r="90" class="casino-metal"/>' + WHEEL.map((n, i) => {
    const a = i * step
    return `<path d="M100 100L${at(87, a - step / 2)}A87 87 0 0 1 ${at(87, a + step / 2)}z" fill="${n === 0 ? '#1c7a3e' : RED.includes(n) ? '#a51d28' : '#17131a'}"/>` +
      `<text transform="rotate(${a} 100 100)" x="100" y="23" text-anchor="middle" font-size="9" fill="#fff">${n}</text>`
  }).join('') + '<circle cx="100" cy="100" r="58" class="casino-wood"/><circle cx="100" cy="100" r="20" class="casino-metal"/><path d="M100 50v100M50 100h100" class="casino-spoke"/>')
}

const die = n => {
  const at = { 1: [4], 2: [0, 8], 3: [0, 4, 8], 4: [0, 2, 6, 8], 5: [0, 2, 4, 6, 8], 6: [0, 2, 3, 5, 6, 8] }[n]
  const e = svg('casino-die', '0 0 60 60', '<rect x="2" y="2" width="56" height="56" rx="9"/>' + at.map(i => `<circle cx="${14 + i % 3 * 16}" cy="${14 + (i / 3 | 0) * 16}" r="5.5"/>`).join(''))
  e.setAttribute('aria-hidden', 'false'); e.setAttribute('aria-label', String(n))
  return e
}
const symbol = s => h('span', 'casino-symbol', svg('', '0 0 64 64', SYMBOLS[s]))

function said(hand, data) {
  const back = hand.paid - hand.bet
  return back > 0 ? `You win ${back} ${data.name}.` : back < 0 ? `You lose ${-back} ${data.name}.` : `Your ${hand.bet} ${data.name} come back to you.`
}

// One function a table: fills the felt and returns the buttons under it.
const DRAW = {
  blackjack(felt, data, v) {
    const hand = data.blackjack, live = hand && !hand.over, seen = v.old
    const row = (cards, had) => h('div', 'casino-cards', ...cards.map((c, i) => card(c, v.fresh && i >= had, i - had)))
    felt.append(h('span', 'casino-shoe'))
    if (!hand || live) felt.append(h('p', 'casino-print casino-arc', 'A natural pays 3 to 2. The house stands on all 17s.'))
    if (hand) {
      const same = seen?.n === hand.n, theirs = live ? [...hand.dealer, null] : hand.dealer
      felt.append(
        h('div', 'casino-seat casino-top', h('p', 'casino-tag', live ? `${v.world.who} shows one card` : `${v.world.who} has ${hand.dealerTotal}`), row(theirs, same ? (live ? 2 : seen.over ? 9 : 1) : 0)),
        h('div', 'casino-seat casino-bottom', row(hand.player, same ? seen.player.length : 0), h('p', 'casino-tag', `You have ${hand.total}`)),
        h('div', 'casino-pot', chip(hand.bet, tier(data, hand.bet))))
      if (!live) felt.append(v.result(hand.over === 'push' ? said(hand, data) : `${hand.over === 'blackjack' ? 'Twenty-one on the deal. ' : ''}${said(hand, data)}`))
    } else felt.append(h('p', 'casino-hint', `Lay a chip, and ${v.world.who} will deal.`), h('div', 'casino-pot', chip(v.bet, tier(data, v.bet))))
    if (!live) return [v.chips(), v.go(`Deal for ${v.bet}`, { do: 'deal', bet: v.bet })]
    return [v.go('Hit', { do: 'hit' }), v.go('Stand', { do: 'stand' }), hand.player.length === 2 && v.go(`Double (${hand.bet} more)`, { do: 'double' })]
  },

  poker(felt, data, v) {
    const hand = data.poker, live = hand && !hand.over, st = v.state
    if (!hand || st.holdsFor !== hand.n) Object.assign(st, { holds: [false, false, false, false, false], holdsFor: hand?.n })
    const pays = h('ol', 'casino-plaque', ...Object.entries(data.pays.poker).filter(([k]) => k !== 'none')
      .map(([k, x]) => h('li', hand?.over === k ? 'casino-hit' : '', h('span', '', HANDS[k]), h('b', '', `${x} for 1`))))
    const cards = (hand?.cards || [null, null, null, null, null]).map((c, i) => {
      const was = v.old?.n === hand?.n ? v.old : null
      const fresh = v.fresh && (!was || !was.over && hand.over && !hand.held[i])
      if (!live) return h('div', 'casino-slot', card(c, fresh, i), h('span', 'casino-kept', hand?.held[i] ? 'held' : ''))
      const b = button('casino-slot', `hold${i}`, () => { st.holds[i] = !st.holds[i]; v.redraw() }, card(c, fresh, i), h('span', 'casino-kept', st.holds[i] ? 'held' : 'hold?'))
      b.setAttribute('aria-pressed', String(st.holds[i]))
      return b
    })
    felt.append(pays, h('div', 'casino-draw', ...cards))
    if (hand?.over) felt.append(v.result(`${HANDS[hand.over]}. ${said(hand, data)}`))
    else felt.append(h('p', 'casino-hint', live ? 'Keep what you like, then draw the rest.' : 'Five cards, one change.'))
    return live ? [v.go('Draw', { do: 'draw', holds: st.holds })] : [v.chips(), v.go(`Deal for ${v.bet}`, { do: 'poker', bet: v.bet })]
  },

  roulette(felt, data, v) {
    const last = data.roulette, st = v.state
    st.bets ||= []
    const total = st.bets.reduce((t, b) => t + b.stake, 0)
    const spot = (kind, value, text, cls, style) => {
      const laid = st.bets.filter(b => b.kind === kind && b.value === value).reduce((t, b) => t + b.stake, 0)
      const b = button(`casino-spot ${cls}`, `${kind}${value}`, () => {
        if (total + v.bet > data.most) return v.error(`The table takes at most ${data.most} ${data.name} a spin.`)
        st.bets.push({ kind, value, stake: v.bet }); v.redraw()
      }, text, laid > 0 && chip(laid, tier(data, laid)))
      b.style.gridArea = style
      b.setAttribute('aria-label', `${kind} ${kind === 'straight' || kind === 'dozen' || kind === 'column' ? value : ''}${laid ? `, ${laid} laid` : ''}`)
      return b
    }
    const cells = [spot('straight', 0, '0', 'casino-zero', '1 / 1 / 4 / 2')]
    for (let n = 1; n <= 36; n++) cells.push(spot('straight', n, String(n), RED.includes(n) ? 'casino-r' : 'casino-b', `${3 - (n - 1) % 3} / ${Math.ceil(n / 3) + 1}`))
    for (const c of [1, 2, 3]) cells.push(spot('column', c, '2:1', '', `${4 - c} / 14`))
    for (const d of [1, 2, 3]) cells.push(spot('dozen', d, `${['1st', '2nd', '3rd'][d - 1]} 12`, '', `4 / ${d * 4 - 2} / 5 / ${d * 4 + 2}`))
    ;[['low', '1-18'], ['even', 'Even'], ['red', 'Red'], ['black', 'Black'], ['odd', 'Odd'], ['high', '19-36']]
      .forEach(([k, t], i) => cells.push(spot(k, undefined, t, k === 'red' ? 'casino-r' : k === 'black' ? 'casino-b' : '', `5 / ${i * 2 + 2} / 6 / ${i * 2 + 4}`)))
    const disc = wheel()
    if (last) {
      const angle = -WHEEL.indexOf(last.number) * 360 / 37
      disc.style.rotate = `${angle}deg`
      if (v.fresh) move(disc, [{ rotate: `${angle - 1440}deg` }, { rotate: `${angle}deg` }], 2200)
    }
    felt.append(h('div', 'casino-bowl', disc, h('span', 'casino-ball')), h('div', 'casino-cloth', ...cells))
    if (last && !st.bets.length) felt.append(v.result(`${last.number} ${last.number === 0 ? 'green' : RED.includes(last.number) ? 'red' : 'black'}. ${said(last, data)}`, 2100))
    else felt.append(h('p', 'casino-hint', total ? `${total} ${data.name} on the cloth.` : 'Take a chip and set it on the cloth.'))
    return [v.chips(),
      st.bets.length ? button('casino-go casino-quiet', 'clear', () => { st.bets = []; v.redraw() }, 'Take them back')
        : last && button('casino-go casino-quiet', 'again', () => { st.bets = last.bets.map(b => ({ ...b })); v.redraw() }, 'Same bets again'),
      v.go('Spin', { do: 'roulette', bets: st.bets }, () => { st.bets = [] })]
  },

  slots(felt, data, v) {
    const last = data.slots
    const reels = [0, 1, 2].map(i => {
      const end = last ? last.reels[i] : ['seven', 'bell', 'cherry'][i]
      const beside = d => NAMES[(NAMES.indexOf(end) + d + 6) % 6]
      const run = v.fresh && last ? Array.from({ length: 14 + i * 5 }, (_, k) => NAMES[(k * 5 + i) % 6]) : []
      const strip = h('div', 'casino-strip', ...[beside(-1), end, beside(1), ...run].map(symbol))
      if (run.length) move(strip, [{ translate: `0 ${-run.length * 96}px` }, { translate: '0 0' }], 1100 + i * 450)
      return h('div', 'casino-reel', strip)
    })
    const box = h('div', 'casino-machine', h('p', 'casino-crown', v.world.names[2]), h('div', 'casino-reels', ...reels, h('span', 'casino-line')))
    if (last) box.setAttribute('aria-label', `The reels show ${last.reels.join(', ')}`)
    const pays = h('ol', 'casino-plaque', ...Object.entries(data.pays.slots).map(([k, x]) => h('li', last?.line === k ? 'casino-hit' : '',
      h('span', 'casino-three', ...(k === 'twoCherries' ? ['cherry', 'cherry'] : [k, k, k]).map(symbol)), h('b', '', `${x} for 1`))))
    felt.append(box, pays)
    if (last) felt.append(v.result(said(last, data), 2000))
    return [v.chips(), v.go(`Pull for ${v.bet}`, { do: 'slots', bet: v.bet })]
  },

  dice(felt, data, v) {
    const last = data.dice
    const dice = (last?.dice || [6, 5, 4]).map((n, i) => {
      const d = die(n)
      if (v.fresh && last) queueMicrotask(() => move(d, [{ translate: '-260px -130px', rotate: `${-500 - i * 90}deg` }, { translate: '0 0', rotate: getComputedStyle(d).rotate }], 800, i * 110))
      return d
    })
    const call = (pick, title, range) => h('div', `casino-call${last?.pick === pick ? ' casino-called' : ''}`, h('b', '', title), h('span', '', range), last?.pick === pick && chip(last.bet, tier(data, last.bet)))
    felt.append(call('low', 'Low', '4 to 10'), call('high', 'High', '11 to 17'), h('div', 'casino-tray', ...dice))
    felt.append(last ? v.result(`${last.triple ? `Three ${last.dice[0]}s, the house takes all.` : `${last.sum}, ${last.sum > 10 ? 'high' : 'low'}.`} ${said(last, data)}`, 900) : h('p', 'casino-hint', 'Call low or high and the dice fall.'))
    return [v.chips(), v.go(`Call low, ${v.bet}`, { do: 'dice', pick: 'low', bet: v.bet }), v.go(`Call high, ${v.bet}`, { do: 'dice', pick: 'high', bet: v.bet })]
  }
}

function draw(el, data, { act }) {
  if (!data) return el.replaceChildren()
  let st = el.casino
  if (!st || !el.firstChild?.classList.contains('casino')) {
    st = el.casino = { table: TABLES.includes(data.at) ? data.at : 'blackjack', seen: structuredClone(data), busy: false, error: '' }
    el.replaceChildren(h('div', 'casino'))
  }
  // A hand or spin just played is shown at its table.
  if (data.at && data.at !== st.at) st.table = data.at
  st.at = data.at; st.data = data; st.act = act
  render(el, st)
}

function render(el, st) {
  const { data, table } = st, root = el.firstChild
  const stamp = JSON.stringify([data, table, st.bet, st.holds, st.bets, st.error])
  if (st.stamp === stamp) return
  st.stamp = stamp
  const world = WORLDS[data.setting] || WORLDS.modern
  root.className = `casino casino-${WORLDS[data.setting] ? data.setting : 'modern'}`
  const focus = root.contains(document.activeElement) ? document.activeElement.dataset.k : null
  const redraw = () => { st.error = ''; render(el, st) }
  const old = st.seen[table], fresh = !!data[table] && JSON.stringify(data[table]) !== JSON.stringify(old)
  st.seen[table] = structuredClone(data[table])
  const bet = data.chips.includes(st.bet) ? st.bet : data.chips[0]
  const view = {
    state: st, world, old, fresh, bet, redraw,
    error: text => { st.error = text; render(el, st) },
    result: (text, after = 500) => {
      const p = h('p', 'casino-result', text)
      p.setAttribute('role', 'status')
      if (fresh) queueMicrotask(() => move(p, [{ opacity: 0, scale: .85 }, { opacity: 1, scale: 1 }], 250, after))
      return p
    },
    chips: () => h('div', 'casino-rail', ...data.chips.map((value, i) => {
      const b = button('casino-pick', `chip${i}`, () => { st.bet = value; redraw() }, chip(value, i))
      b.setAttribute('aria-pressed', String(value === bet)); b.setAttribute('aria-label', `chip of ${value} ${data.name}`)
      return b
    })),
    go: (text, action, then) => {
      const b = button('casino-go', `go-${action.do}-${action.pick || ''}`, async () => {
        if (st.busy) return
        st.busy = true; st.error = ''
        const kept = st.bets
        then?.()
        const got = await st.act(structuredClone(action.bets ? { ...action, bets: kept } : action))
        st.busy = false
        if (got?.error) { st.error = got.error; st.bets = kept }
        render(el, st)
      }, text)
      return b
    }
  }
  const felt = h('div', `casino-felt casino-at-${table}`)
  const buttons = DRAW[table](felt, data, view)
  const signs = h('nav', 'casino-signs', ...TABLES.map((t, i) => {
    const b = button('casino-sign', `at-${t}`, () => { st.table = t; redraw() }, world.names[i])
    if (t === table) b.setAttribute('aria-current', 'page')
    return b
  }))
  const error = h('p', 'casino-error', st.error)
  error.setAttribute('role', 'alert')
  root.replaceChildren(
    h('header', 'casino-head', h('h2', '', world.house), h('p', 'casino-purse', h('b', '', `${data.sign} ${data.have}`), h('span', '', `${data.name} in your purse. The house takes ${data.left} more today.`))),
    signs, h('div', 'casino-table', felt), h('div', 'casino-bar', ...buttons.filter(Boolean)), h('p', 'casino-odds', ODDS[table]), error)
  // A click on the table skips whatever is still moving.
  felt.addEventListener('pointerdown', () => felt.getAnimations({ subtree: true }).forEach(a => a.finish()))
  if (focus) (root.querySelector(`[data-k="${focus}"]`) || root.querySelector('.casino-go'))?.focus({ preventScroll: true })
}

export default { key: 'casino', title: 'Casino', jp: 'カジノ', draw }

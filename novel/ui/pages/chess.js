// The chess page: a board on a table of this world. The rules are in core/features/chess.js.
const WORLDS = {
  modern: { title: 'The chess table', sheet: 'Score' }, fantasy: { title: 'The war table', sheet: 'Chronicle' },
  historical: { title: 'The club board', sheet: 'Record' }, scifi: { title: 'The holo board', sheet: 'Move log' }
}
const NAMES = { p: 'pawn', n: 'knight', b: 'bishop', r: 'rook', q: 'queen', k: 'king' }
const BASE = '<path d="M11 39h23l-2-5H13z"/>'
const SHAPES = {
  p: '<circle cx="22.5" cy="14" r="6"/><path d="M17 21h11l-2.5 3c1 5 3 7 5 10H14.500c2-3 4-5 5-10z"/>',
  n: '<path d="M14 34c0-8 6-10 8-15l-7 4-5-3 8-11 3-5 3 4c8 2 11 10 9 26z"/><circle cx="20" cy="13" r="1.400" class="chess-eye"/>',
  b: '<circle cx="22.5" cy="7" r="3"/><path d="M22.5 10c-9 7-10 13-5 19l-3 5h16l-3-5c5-6 4-12-5-19z"/><path d="M22.5 15v10M18.500 20h8" class="chess-cut"/>',
  r: '<path d="M11 9h5v4h4V9h5v4h4V9h5v10l-4 3v9l3 3H12l3-3v-9l-4-3z"/>',
  q: '<path d="M9 12l6 12 2-16 5.500 15L28 8l2 16 6-12-4 22H13z"/><circle cx="9" cy="11" r="2.500"/><circle cx="17" cy="7" r="2.500"/><circle cx="28" cy="7" r="2.500"/><circle cx="36" cy="11" r="2.500"/>',
  k: '<path d="M20.500 3h4v4h4v4h-4v5h-4v-5h-4V7h4z"/><path d="M14 34c-9-9-7-18 2-17q5 1 6.500 6 1.500-5 6.500-6c9-1 11 8 2 17z"/>'
}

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
function piece(letter) {
  const t = document.createElement('template')
  t.innerHTML = `<svg class="chess-man ${letter === letter.toUpperCase() ? 'chess-light' : 'chess-dark'}" viewBox="0 0 45 45" aria-hidden="true">${SHAPES[letter.toLowerCase()]}${BASE}</svg>`
  return t.content.firstChild
}
const square = i => 'abcdefgh'[i & 7] + (8 - (i >> 3))
const move = (el, frames, duration) => el.animate(frames, { duration, easing: 'cubic-bezier(.3,.7,.3,1)', fill: 'backwards' })

function board(st, v) {
  const g = st.data.game, flip = !!g && !g.youWhite
  const cells = g?.board || 'rnbqkbnrpppppppp' + '.'.repeat(32) + 'PPPPPPPPRNBQKBNR'
  const grid = h('div', 'chess-board')
  grid.setAttribute('role', 'grid'); grid.setAttribute('aria-label', 'chess board')
  const targets = st.from == null ? [] : (g?.legal || []).filter(m => m.startsWith(square(st.from))).map(m => m.slice(2, 4))
  for (let n = 0; n < 64; n++) {
    const i = flip ? 63 - n : n, letter = cells[i] === '.' ? '' : cells[i]
    const cls = ['chess-sq', ((i >> 3) + (i & 7)) % 2 ? 'chess-deep' : 'chess-pale', g?.last?.includes(i) && 'chess-was', st.from === i && 'chess-picked',
      targets.includes(square(i)) && 'chess-to', g?.check === i && 'chess-checked'].filter(Boolean).join(' ')
    const b = button(cls, `sq${i}`, () => v.tap(i, letter), letter && piece(letter),
      n % 8 === 0 && h('span', 'chess-rank', String(8 - (i >> 3))), n >= 56 && h('span', 'chess-file', 'abcdefgh'[i & 7]))
    b.setAttribute('aria-label', `${square(i)}${letter ? `, ${letter === letter.toUpperCase() ? 'white' : 'black'} ${NAMES[letter.toLowerCase()]}` : ''}`)
    b.tabIndex = i === st.cursor ? 0 : -1
    b.onkeydown = e => {
      const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -8, ArrowDown: 8 }[e.key]
      if (!step) return
      e.preventDefault()
      const to = n + step
      if (to < 0 || to > 63 || Math.abs(step) === 1 && (to >> 3) !== (n >> 3)) return
      const next = grid.children[to]
      st.cursor = flip ? 63 - to : to
      b.tabIndex = -1; next.tabIndex = 0; next.focus()
    }
    grid.append(b)
  }
  // What has moved since the last picture of this board slides there.
  if (g?.last && v.moved) {
    const [from, to] = g.last, at = i => flip ? 63 - i : i
    const man = grid.children[at(to)].querySelector('.chess-man'), size = 66
    const dx = ((at(from) & 7) - (at(to) & 7)) * size, dy = ((at(from) >> 3) - (at(to) >> 3)) * size
    if (man) queueMicrotask(() => move(man, [{ translate: `${dx}px ${dy}px` }, { translate: '0 0' }], 420))
  }
  return grid
}

/** No game yet, or the last one is over: who, which side, for how much. */
function invite(st, v) {
  const data = st.data
  if (!data.here.length) return h('div', 'chess-invite', h('p', '', 'Nobody is here to play. The pieces wait.'))
  const who = data.here.find(p => p.name === st.who) || data.here[0]
  const stakes = [0, data.most / 3, data.most * 2 / 3, data.most].filter(s => s <= data.have)
  const stake = stakes.includes(st.stake) ? st.stake : 0
  const pick = (label, list) => h('fieldset', 'chess-pick', h('legend', '', label), ...list.map(([key, text, on, chosen]) => {
    const b = button('chess-choice', key, () => { on(); v.redraw() }, text)
    b.setAttribute('aria-pressed', String(chosen))
    return b
  }))
  return h('div', 'chess-invite',
    pick('Sit down with', data.here.map((p, i) => [`who${i}`, p.name, () => { st.who = p.name }, p === who])),
    h('p', 'chess-style', who.style || 'You have not seen them play yet.'),
    pick('You take', [['white', 'White'], ['black', 'Black'], ['either', 'Either']].map(([key, text]) => [key, text, () => { st.colour = key }, st.colour === key])),
    pick('Play for', stakes.map(s => [`stake${s}`, s ? `${data.sign} ${s}` : 'fun', () => { st.stake = s }, s === stake])),
    v.go('start', 'Set the pieces', { do: 'start', who: who.name, colour: st.colour, stake }))
}

function ending(data) {
  const { over, who, stake } = data.game
  const head = over.result === 'win' ? 'You win' : over.result === 'loss' ? `${who} wins` : 'A draw'
  const money = !stake ? '' : over.result === 'win' ? ` You take ${stake * 2} ${data.name}.` : over.result === 'draw' ? ` Your ${stake} ${data.name} come back.` : ` Your ${stake} ${data.name} are lost.`
  return `${head}: ${over.how}.${money}`
}

function side(st, v) {
  const g = st.data.game
  if (!g || g.over && st.again === g.n) return [invite(st, v)]
  const rows = []
  for (let i = 0; i < g.sheet.length; i += 2) rows.push(h('li', '', h('span', '', g.sheet[i]), h('span', '', g.sheet[i + 1] || '')))
  const sheet = h('ol', 'chess-sheet', ...rows)
  queueMicrotask(() => { sheet.scrollTop = sheet.scrollHeight })
  const turn = g.over ? ending(st.data) : st.busy ? `${g.who} thinks.` : g.check != null ? 'Check. Your move.' : 'Your move.'
  const status = h('p', g.over ? 'chess-status chess-end' : 'chess-status', turn)
  status.setAttribute('role', 'status')
  const tray = h('p', 'chess-taken', ...[...g.captured].map(piece))
  tray.setAttribute('aria-label', `taken: ${[...g.captured].map(p => NAMES[p.toLowerCase()]).join(', ') || 'nothing'}`)
  return [
    h('div', 'chess-who', h('h3', '', `Across from you: ${g.who}`), h('p', 'chess-style', g.style), h('p', '', g.stake ? `${st.data.sign} ${g.stake} on the game` : 'Playing for fun')),
    status, h('p', 'chess-note', g.over ? '' : g.note), h('h4', '', v.world.sheet), sheet, tray,
    g.over ? button('chess-go', 'again', () => { st.again = g.n; v.redraw() }, 'Another game')
      : h('div', 'chess-actions',
        g.canTakeBack && v.go('takeback', 'Take back', { do: 'takeback' }),
        v.go('draw', 'Offer a draw', { do: 'draw' }),
        v.go('resign', st.sure === g.n ? 'Really give up?' : 'Resign', { do: 'resign' }, () => { if (st.sure === g.n) return true; st.sure = g.n; v.redraw() }))
  ]
}

function render(el, st) {
  const { data } = st, root = el.firstChild
  const stamp = JSON.stringify([data, st.from, st.who, st.colour, st.stake, st.again, st.sure, st.promo, st.error, st.busy])
  if (st.stamp === stamp) return
  st.stamp = stamp
  const setting = WORLDS[data.setting] ? data.setting : 'modern'
  root.className = `chess chess-${setting}`
  const focus = root.contains(document.activeElement) ? document.activeElement.dataset.k : null
  const g = data.game, seen = `${g?.n}:${g?.moves}`
  const send = async action => {
    if (st.busy) return
    st.busy = true; st.error = ''; st.from = null; st.promo = null; st.sure = null
    render(el, st)
    // a breath, so that "thinks" is on the screen before the other side takes its time
    await new Promise(done => setTimeout(done, 30))
    const got = await st.act(action)
    st.busy = false
    st.error = got?.error || ''
    render(el, st)
  }
  const v = {
    world: WORLDS[setting], moved: st.seen !== undefined && st.seen !== seen,
    redraw: () => { st.error = ''; render(el, st) },
    go: (key, text, action, first) => button('chess-go', key, () => { if (!first || first()) send(action) }, text),
    tap: (i, letter) => {
      if (!g || g.over || st.busy) return
      const found = st.from == null ? [] : g.legal.filter(m => m.startsWith(square(st.from) + square(i)))
      st.cursor = i
      if (found.length > 1) st.promo = found
      else if (found.length) return send({ do: 'move', move: found[0] })
      else { st.promo = null; st.from = letter && st.from !== i && g.legal.some(m => m.startsWith(square(i))) ? i : null }
      v.redraw()
    }
  }
  st.seen = seen
  const promo = st.promo && h('div', 'chess-promo', h('p', '', 'Your pawn becomes'), ...st.promo.map(m => {
    const b = button('chess-choice', `promo${m[4]}`, () => send({ do: 'move', move: m }), piece(g.youWhite ? m[4].toUpperCase() : m[4]))
    b.setAttribute('aria-label', NAMES[m[4]])
    return b
  }))
  const error = h('p', 'chess-error', st.error)
  error.setAttribute('role', 'alert')
  root.replaceChildren(
    h('header', 'chess-head', h('h2', '', v.world.title), h('p', '', `${data.sign} ${data.have} ${data.name} in your purse`)),
    h('div', 'chess-frame', board(st, v), promo), h('aside', 'chess-side', ...side(st, v)), error)
  if (focus) (root.querySelector(`[data-k="${focus}"]`) || root.querySelector(`[data-k="sq${st.cursor}"]`))?.focus({ preventScroll: true })
}

function draw(el, data, { act }) {
  if (!data) return el.replaceChildren()
  let st = el.chess
  if (!st || !el.firstChild?.classList.contains('chess')) {
    st = el.chess = { from: null, cursor: 52, colour: 'white', stake: 0 }
    el.replaceChildren(h('div', 'chess'))
  }
  // another position: whatever was picked up is put down again
  if (st.data?.game?.moves !== data.game?.moves || st.data?.game?.n !== data.game?.n) { st.from = null; st.promo = null }
  st.data = data; st.act = act
  render(el, st)
}

export default { key: 'chess', title: 'Chess', jp: 'チェス', draw }

// Chess rules, written for this app. A square is 0 (a8) to 63 (h1); pieces are 1 to 6 (pawn, knight, bishop, rook,
// queen, king), white above nothing and black below.
export const START = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1'
export const LETTERS = ' PNBRQK'
const name = sq => 'abcdefgh'[sq & 7] + (8 - (sq >> 3))
const square = text => text === '-' ? -1 : (8 - text[1]) * 8 + 'abcdefgh'.indexOf(text[0])

// Where each square looks: lists of squares along every ray or jump.
const rays = (steps, far) => Array.from({ length: 64 }, (_, sq) => steps.map(([dx, dy]) => {
  const list = []
  for (let x = (sq & 7) + dx, y = (sq >> 3) + dy; x >= 0 && x < 8 && y >= 0 && y < 8; x += dx, y += dy) {
    list.push(y * 8 + x)
    if (!far) break
  }
  return list
}).filter(l => l.length))
const DIAG = [[1, 1], [1, -1], [-1, 1], [-1, -1]], LINE = [[1, 0], [-1, 0], [0, 1], [0, -1]]
const KNIGHT = rays([[1, 2], [2, 1], [-1, 2], [-2, 1], [1, -2], [2, -1], [-1, -2], [-2, -1]]), KING = rays([...DIAG, ...LINE])
const BISHOP = rays(DIAG, true), ROOK = rays(LINE, true), QUEEN = rays([...DIAG, ...LINE], true)
// Moving from or to these squares ends castling rights (bits: K Q k q).
const KEEP = Array(64).fill(15)
for (const [sq, bits] of [[60, 3], [63, 1], [56, 2], [4, 12], [7, 4], [0, 8]]) KEEP[sq] = 15 & ~bits

export function fromFen(fen) {
  const [rows, turn, castle, ep, half, full] = fen.split(' ')
  const board = new Int8Array(64)
  let sq = 0
  for (const c of rows) {
    if (c === '/') continue
    if (c >= '1' && c <= '8') sq += Number(c)
    else board[sq++] = LETTERS.indexOf(c.toUpperCase()) * (c === c.toUpperCase() ? 1 : -1)
  }
  return { board, turn: turn === 'w' ? 1 : -1, castle: [...'KQkq'].reduce((n, c, i) => n | (castle.includes(c) << i), 0), ep: square(ep), half: Number(half) || 0, full: Number(full) || 1 }
}

export function attacked(board, sq, by) {
  const y = sq >> 3, x = sq & 7, py = y + by   // a white pawn attacks upwards, so it stands one row below
  if (py >= 0 && py < 8 && (x > 0 && board[py * 8 + x - 1] === by || x < 7 && board[py * 8 + x + 1] === by)) return true
  for (const [s] of KNIGHT[sq]) if (board[s] === 2 * by) return true
  for (const [s] of KING[sq]) if (board[s] === 6 * by) return true
  for (const [lines, piece] of [[BISHOP, 3], [ROOK, 4]]) {
    for (const ray of lines[sq]) for (const s of ray) {
      if (!board[s]) continue
      if (board[s] === piece * by || board[s] === 5 * by) return true
      break
    }
  }
  return false
}
export const inCheck = (pos, side = pos.turn) => attacked(pos.board, pos.board.indexOf(6 * side), -side)

function pseudo(pos) {
  const { board, turn, ep, castle } = pos, out = []
  const add = (from, to, extra) => out.push({ from, to, promo: 0, ...extra })
  for (let from = 0; from < 64; from++) {
    const piece = board[from] * turn
    if (piece <= 0) continue
    if (piece === 1) {
      const step = -8 * turn, x = from & 7, one = from + step
      const pawn = (to, extra) => {
        if (to < 8 || to >= 56) for (const promo of [5, 4, 3, 2]) add(from, to, { promo })
        else add(from, to, extra)
      }
      if (!board[one]) {
        pawn(one)
        if ((from >> 3) === (turn === 1 ? 6 : 1) && !board[one + step]) add(from, one + step, { double: true })
      }
      for (const dx of [-1, 1]) {
        if (x + dx < 0 || x + dx > 7) continue
        if (board[one + dx] * turn < 0) pawn(one + dx)
        else if (one + dx === ep) add(from, ep, { passing: true })
      }
      continue
    }
    for (const ray of (piece === 2 ? KNIGHT : piece === 3 ? BISHOP : piece === 4 ? ROOK : piece === 5 ? QUEEN : KING)[from]) {
      for (const to of ray) {
        if (board[to] * turn > 0) break
        add(from, to)
        if (board[to]) break
      }
    }
    if (piece !== 6) continue
    const home = turn === 1 ? 60 : 4, bits = turn === 1 ? castle : castle >> 2
    if (from !== home || !(bits & 3) || attacked(board, home, -turn)) continue
    if (bits & 1 && !board[home + 1] && !board[home + 2] && board[home + 3] === 4 * turn && !attacked(board, home + 1, -turn)) add(from, home + 2, { rook: [home + 3, home + 1] })
    if (bits & 2 && !board[home - 1] && !board[home - 2] && !board[home - 3] && board[home - 4] === 4 * turn && !attacked(board, home - 1, -turn)) add(from, home - 2, { rook: [home - 4, home - 1] })
  }
  return out
}

export function apply(pos, m) {
  const board = pos.board.slice(), piece = board[m.from], taken = board[m.to]
  board[m.to] = m.promo ? m.promo * pos.turn : piece
  board[m.from] = 0
  if (m.passing) board[m.to + 8 * pos.turn] = 0
  if (m.rook) { board[m.rook[1]] = board[m.rook[0]]; board[m.rook[0]] = 0 }
  return {
    board, turn: -pos.turn, castle: pos.castle & KEEP[m.from] & KEEP[m.to], ep: m.double ? (m.from + m.to) / 2 : -1,
    half: taken || piece === pos.turn ? 0 : pos.half + 1, full: pos.full + (pos.turn === -1)
  }
}

/** Every legal move with the position it leads to. */
export function children(pos) {
  const out = []
  for (const move of pseudo(pos)) {
    const next = apply(pos, move)
    if (!inCheck(next, pos.turn)) out.push({ move, next })
  }
  return out
}
export const legalMoves = pos => children(pos).map(c => c.move)
export const uci = m => name(m.from) + name(m.to) + (m.promo ? LETTERS[m.promo].toLowerCase() : '')
export const perft = (pos, depth) => depth === 0 ? 1 : children(pos).reduce((n, c) => n + (depth === 1 ? 1 : perft(c.next, depth - 1)), 0)

const key = p => `${p.board.join()} ${p.turn} ${p.castle} ${p.ep}`
/** How the game stands after `history` (every position so far): 'mate', 'stalemate', 'fifty', 'repetition', 'material' or ''. */
export function outcome(history) {
  const pos = history.at(-1)
  if (!children(pos).length) return inCheck(pos) ? 'mate' : 'stalemate'
  if (pos.half >= 100) return 'fifty'
  const now = key(pos)
  if (history.filter(p => key(p) === now).length >= 3) return 'repetition'
  const rest = [...pos.board].map(Math.abs).filter(p => p && p !== 6)
  return !rest.length || rest.length === 1 && (rest[0] === 2 || rest[0] === 3) ? 'material' : ''
}

// A small chess player: alpha-beta, deeper while the clock allows, made weaker to fit a rating of 400 to 1900.
import { children, inCheck } from './chess-rules.js'

const WORTH = [0, 100, 320, 330, 500, 900, 0]
// From white's side, a8 first. Built from simple wishes: the middle is good, pawns advance, the king hides.
const table = f => Array.from({ length: 64 }, (_, sq) => f(sq & 7, sq >> 3, 3.5 - Math.max(Math.abs((sq & 7) - 3.5), Math.abs((sq >> 3) - 3.5))))
const PLACE = [null,
  table((x, y, mid) => y === 0 || y === 7 ? 0 : (6 - y) * (6 - y) * 3 + (x > 1 && x < 6 ? mid * 9 : 0) - (y === 6 && (x === 3 || x === 4) ? 15 : 0)),
  table((x, y, mid) => mid * 18 - 30),
  table((x, y, mid) => mid * 9 - 10 - (y === 7 ? 10 : 0)),
  table((x, y) => (y === 1 ? 15 : 0) + (x === 3 || x === 4 ? 6 : 0)),
  table((x, y, mid) => mid * 5 - 5),
  table((x, y, mid) => y === 7 ? (x === 6 || x === 2 || x === 1 ? 30 : 0) : -20 - (7 - y) * 8)]
const KING_LATE = table((x, y, mid) => mid * 20 - 30)

/** How good the position is for the side to move, in hundredths of a pawn. */
export function evaluate({ board, turn }) {
  let score = 0, heavy = 0
  for (let sq = 0; sq < 64; sq++) if (Math.abs(board[sq]) > 1 && Math.abs(board[sq]) < 6) heavy += WORTH[Math.abs(board[sq])]
  for (let sq = 0; sq < 64; sq++) {
    const p = board[sq]
    if (!p) continue
    const side = p > 0 ? 1 : -1, kind = p * side, at = side === 1 ? sq : sq ^ 56
    score += side * (WORTH[kind] + (kind === 6 && heavy < 2600 ? KING_LATE : PLACE[kind])[at])
  }
  return score * turn
}

const MATE = 100000
const OUT = Symbol('out of time')
const guess = (pos, c) => (pos.board[c.move.to] ? 10 * WORTH[Math.abs(pos.board[c.move.to])] - WORTH[Math.abs(pos.board[c.move.from])] / 10 + 1000 : 0) + c.move.promo * 100

function search(pos, depth, alpha, beta, job, ply) {
  if (job.deadline && !(++job.nodes & 255) && job.now() > job.deadline) throw OUT
  const quiet = depth <= 0
  if (quiet) {
    const stand = evaluate(pos)
    if (!job.captures || stand >= beta || depth <= -6) return stand
    alpha = Math.max(alpha, stand)
  }
  let list = children(pos)
  if (!list.length) return inCheck(pos) ? ply - MATE : 0
  if (pos.half >= 100) return 0
  if (quiet) list = list.filter(c => pos.board[c.move.to] || c.move.promo)
  for (const c of list.sort((a, b) => guess(pos, b) - guess(pos, a))) {
    const score = -search(c.next, depth - 1, -beta, -alpha, job, ply + 1)
    if (score >= beta) return score
    alpha = Math.max(alpha, score)
  }
  return alpha
}

/** How a player of this rating plays: how far ahead, how often carelessly, how blurred the judgement. */
export function strength(rating) {
  const weak = Math.min(1, Math.max(0, (1900 - rating) / 1500))
  return { depth: rating < 800 ? 1 : rating < 1150 ? 2 : rating < 1500 ? 3 : 6, slip: weak * weak * .45, noise: weak * 160, captures: rating >= 800 }
}

/** The move to play, or null when there is none. `ms` is the most it may think. */
export function think(pos, { rating = 1000, rng = Math.random, now = Date.now, ms = 220 } = {}) {
  const { depth, slip, noise, captures } = strength(rating)
  let list = children(pos)
  if (!list.length) return null
  if (rng() < slip) return list[Math.floor(rng() * list.length)].move
  list.sort((a, b) => guess(pos, b) - guess(pos, a))
  const job = { now, captures, nodes: 0, deadline: 0 }
  const end = now() + ms
  let best = list[0]
  try {
    for (let d = 1; d <= depth; d++) {
      let top = -Infinity, pick = null
      for (const c of list) {
        // A blurred judgement needs every move's own value; a clear one may cut off early.
        const score = -search(c.next, d - 1, -Infinity, noise ? Infinity : -top, job, 1) + (noise ? (rng() - .5) * 2 * noise : 0)
        if (score > top) { top = score; pick = c }
        if (job.deadline && now() > end) throw OUT
      }
      best = pick
      list = [pick, ...list.filter(c => c !== pick)]
      if (top > MATE - 100 || now() > end) break
      job.deadline = end   // the first look always finishes
    }
  } catch (error) { if (error !== OUT) throw error }
  return best.move
}

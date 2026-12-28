// Chess against whoever is here, for fun or for story money. The rules and the player are in games/chess-*.js.
import { coin, have, pay, earn } from './money.js'
import { START, fromFen, apply, legalMoves, outcome, uci, inCheck, attacked, LETTERS } from './games/chess-rules.js'
import { think, evaluate } from './games/chess-engine.js'

const most = story => coin(story).day * 3
const player = save => save.game.player
const here = save => [...new Set(save.game.present || [])].filter(n => n && n !== player(save) && !/^you$/i.test(n))
const own = (object, key) => Object.hasOwn(object, key) ? object[key] : undefined

/** The moves of a game played again: every position, and each move with its short writing. */
function replay(game) {
  const history = [fromFen(game.fen || START)], made = []
  for (const text of game.moves) {
    const pos = history.at(-1), move = legalMoves(pos).find(m => uci(m) === text)
    if (!move) break
    const piece = Math.abs(pos.board[move.from]), taken = !!pos.board[move.to] || !!move.passing
    const next = apply(pos, move)
    const short = move.rook ? (move.to > move.from ? 'O-O' : 'O-O-O')
      : (piece > 1 ? LETTERS[piece] : taken ? text[0] : '') + (taken ? 'x' : '') + text.slice(2, 4) + (move.promo ? `=${LETTERS[move.promo]}` : '') + (inCheck(next) ? '+' : '')
    history.push(next)
    made.push({ move, short })
  }
  return { history, made }
}

const HOW = { mate: 'by mate', resign: 'by giving up', stalemate: 'no move left', fifty: 'nothing happening for fifty moves', repetition: 'the same position three times', material: 'too little left to mate', agreed: 'agreed' }

/** Ends the game, pays it out and tells the story once. */
function finish(ctx, result, why) {
  const { save, story } = ctx, game = save.world.chess.game
  game.over = { result, why, how: HOW[why] }
  if (game.stake && result !== 'loss') earn(save, game.stake * (result === 'win' ? 2 : 1), `chess with ${game.who}`)
  if (result === 'draw') return {}
  const { history } = replay(game), last = history.at(-1)
  const lead = Math.abs([...last.board].reduce((n, p) => n + Math.sign(p) * [0, 1, 3, 3, 5, 9, 0][Math.abs(p)], 0))
  const went = game.moves.length >= 80 ? 'after a long fight' : lead >= 8 ? 'in a crushing win' : game.moves.length <= 30 ? 'in a short game' : 'in a close game'
  const money = game.stake ? `, with ${game.stake} ${coin(story).name} on it` : ''
  return { happened: result === 'win' ? `The player beat ${game.who} at chess ${went}${money}.` : `The player lost at chess to ${game.who} ${why === 'resign' ? 'and gave up' : went}${money}.` }
}

/** After a move: is it over, and if not, the other side answers. */
function goOn(ctx) {
  const game = ctx.save.world.chess.game
  for (;;) {
    const { history } = replay(game), pos = history.at(-1), end = outcome(history)
    const yours = pos.turn === game.colour
    if (end) return finish(ctx, end !== 'mate' ? 'draw' : yours ? 'loss' : 'win', end)
    if (yours) return {}
    game.moves.push(uci(think(pos, { rating: game.rating, rng: ctx.rng })))
  }
}

function begin(ctx, action, judged) {
  const { save, rng } = ctx, c = save.world.chess
  if (action.stake && !pay(save, action.stake, `stake at chess with ${action.who}`)) return { error: 'You do not have that much.' }
  const colour = action.colour === 'black' ? -1 : action.colour === 'white' ? 1 : rng() < .5 ? 1 : -1
  c.game = { n: ++c.count, who: action.who, rating: judged.rating, style: judged.style, colour, stake: action.stake, moves: [], took: false, over: null, note: '' }
  return goOn(ctx)
}

function person(story, name) {
  const cast = story.plan?.cast?.find(c => c.name === name), card = story.card?.name === name ? story.card : null
  return [`Name: ${name}`, cast?.age && `Age: ${cast.age}`, cast?.role && `Role: ${cast.role}`, card?.description && `Description: ${String(card.description).slice(0, 600)}`,
    card?.personality && `Personality: ${String(card.personality).slice(0, 300)}`, story.plan?.premise && `The story: ${story.plan.premise}`].filter(Boolean).join('\n')
}

const going = c => c.game && !c.game.over
const NO_GAME = { error: 'There is no game on the board.' }
const AWAY = { error: 'They are not at the table. The board waits for them.' }

function act(ctx, action) {
  const { save, story } = ctx, c = save.world.chess, game = c.game
  switch (action.do) {
    case 'start': {
      if (going(c)) return { error: 'Finish the game on the board first.' }
      if (!here(save).includes(action.who)) return { error: 'They are not here.' }
      if (!Number.isInteger(action.stake) || action.stake < 0 || action.stake > most(story)) return { error: `The stake is at most ${most(story)} ${coin(story).name}.` }
      if (action.stake > have(save)) return { error: 'You do not have that much.' }
      const judged = own(c.ratings, action.who)
      return judged ? begin(ctx, action, judged) : {
        ask: {
          system: 'You judge how well a person in a story would play chess. Answer with JSON only: {"rating": a number from 400 (barely knows the moves) to 1900 (very strong), "style": "one short sentence on how they play"}.',
          prompt: person(story, action.who), max: 150
        }
      }
    }
    case 'move': {
      if (!going(c)) return NO_GAME
      if (!here(save).includes(game.who)) return AWAY
      const pos = replay(game).history.at(-1)
      if (!legalMoves(pos).some(m => uci(m) === action.move)) return { error: 'That piece cannot go there.' }
      game.moves.push(action.move)
      game.note = ''
      return goOn(ctx)
    }
    case 'takeback': {
      if (!going(c)) return NO_GAME
      if (game.took) return { error: 'You have had your one take-back.' }
      // back to before your last move: their answer and yours
      const back = game.moves.length - (game.colour === 1 ? 0 : 1)
      if (back < 2) return { error: 'You have not moved yet.' }
      game.moves.length -= 2
      game.took = true
      game.note = `${game.who} lets you have that one back.`
      return {}
    }
    case 'resign': return going(c) ? finish(ctx, 'loss', 'resign') : NO_GAME
    case 'draw': {
      if (!going(c)) return NO_GAME
      if (!here(save).includes(game.who)) return AWAY
      const pos = replay(game).history.at(-1)
      // They agree when the game is some way along and they see no gain in going on.
      const theirs = evaluate(pos) * (pos.turn === game.colour ? -1 : 1)
      if (pos.full >= 20 && theirs < 60) return finish(ctx, 'draw', 'agreed')
      game.note = `${game.who} shakes their head: play on.`
      return {}
    }
    default: return { error: 'That is not a move at this board.' }
  }
}

function answer(ctx, action, text) {
  let got
  try { got = JSON.parse(String(text).match(/\{[\s\S]*\}/)[0]) } catch { got = null }
  const number = Number(got?.rating)
  const judged = {
    rating: Number.isFinite(number) && number > 0 ? Math.round(Math.min(1900, Math.max(400, number))) : 1000,
    style: typeof got?.style === 'string' ? got.style.replace(/\s+/g, ' ').trim().slice(0, 140) : ''
  }
  // Only a real judgement is kept; after nonsense they are asked about again next time.
  if (Number.isFinite(number) && number > 0) ctx.save.world.chess.ratings = { ...ctx.save.world.chess.ratings, [action.who]: judged }
  return begin(ctx, action, judged)
}

const letter = p => !p ? '.' : p > 0 ? LETTERS[p] : LETTERS[-p].toLowerCase()

function shown(game) {
  const { history, made } = replay(game), pos = history.at(-1), last = made.at(-1)?.move
  const taken = history[0].board.reduce((n, p) => { if (p) n[letter(p)] = (n[letter(p)] || 0) + 1; return n }, {})
  for (const p of pos.board) if (p && taken[letter(p)]) taken[letter(p)]--
  const king = pos.board.indexOf(6 * pos.turn)
  return {
    n: game.n, who: game.who, rating: game.rating, style: game.style, youWhite: game.colour === 1, stake: game.stake, note: game.note, over: game.over,
    board: [...pos.board].map(letter).join(''), moves: made.length, sheet: made.map(m => m.short), last: last ? [last.from, last.to] : null,
    check: attacked(pos.board, king, -pos.turn) ? king : null, captured: Object.entries(taken).flatMap(([p, n]) => Array(Math.max(0, n)).fill(p)).join(''),
    legal: game.over ? [] : legalMoves(pos).map(uci), canTakeBack: !game.over && !game.took && made.length - (game.colour === 1 ? 0 : 1) >= 2
  }
}

export default {
  key: 'chess',
  start: () => ({ ratings: {}, game: null, count: 0 }),
  view({ story, save }) {
    const c = save.world.chess
    return {
      setting: story.plan?.setting || 'modern', ...coin(story), have: have(save), most: most(story),
      here: here(save).map(name => ({ name, ...own(c.ratings, name) })), game: c.game ? shown(c.game) : null
    }
  },
  act, answer,
  tell({ save }) {
    const c = save.world.chess
    return going(c) && here(save).includes(c.game.who) ? `A chess game between the player and ${c.game.who} stands unfinished on the board (${c.game.moves.length} moves made).` : ''
  }
}

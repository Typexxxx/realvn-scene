import test from 'node:test'
import assert from 'node:assert/strict'
import { newGame } from '../../../extension/engine/index.js'
import { act, pages, tell } from '../features/index.js'
import { have } from '../features/money.js'
import { START, fromFen, legalMoves, apply, uci, perft, outcome } from '../features/games/chess-rules.js'
import { think } from '../features/games/chess-engine.js'

const story = { card: { name: 'Mira' }, plan: { setting: 'modern', cast: [{ name: 'Mira', age: 52, role: 'runs the cafe' }] }, settings: {} }
const fresh = () => ({ id: 's', game: { ...newGame({ seed: 1, main: 'Mira' }), present: ['Mira'] }, turns: [] })
const seq = (...v) => { let i = 0; return () => v[i++ % v.length] }
const judge = async () => '{"rating": 400, "style": "Mira grabs whatever she can."}'
const play = (save, action, more = {}) => act(story, save, 'chess', action, { rng: seq(.9, .4, .1, .7), askAi: judge, ...more })
const view = save => pages(story, save).find(p => p.key === 'chess').data
const moves = (fen, list) => list.reduce((p, m) => apply(p, legalMoves(p).find(x => uci(x) === m)), fromFen(fen))
const start = async (extra = {}) => (await play(fresh(), { do: 'start', who: 'Mira', colour: 'white', stake: 120, ...extra })).save

test('the rules count the positions right', () => {
  for (const [fen, depth, nodes] of [[START, 4, 197281],
    ['r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1', 3, 97862],
    ['8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1', 4, 43238],
    ['r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1', 3, 9467]]) assert.equal(perft(fromFen(fen), depth), nodes, fen)
})

test('mate, stalemate, bare kings, repetition', () => {
  assert.equal(outcome([moves(START, ['f2f3', 'e7e5', 'g2g4', 'd8h4'])]), 'mate')
  assert.equal(outcome([fromFen('7k/5Q2/6K1/8/8/8/8/8 b - - 0 1')]), 'stalemate')
  assert.equal(outcome([fromFen('7k/8/6K1/8/8/8/8/6B1 b - - 0 1')]), 'material')
  const history = [fromFen(START)]
  for (const m of ['g1f3', 'g8f6', 'f3g1', 'f6g8', 'g1f3', 'g8f6', 'f3g1', 'f6g8'])
    history.push(apply(history.at(-1), legalMoves(history.at(-1)).find(x => uci(x) === m)))
  assert.equal(outcome(history), 'repetition')
})

test('a strong one finds the mate, and nobody thinks past the clock', () => {
  const mate = fromFen('6k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 1')
  assert.equal(uci(think(mate, { rating: 1900, rng: seq(.5) })), 'd1d8')
  let t = 0
  const pos = fromFen('r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1')
  let calls = 0
  const move = think(pos, { rating: 1900, rng: seq(.5), ms: 100, now: () => { calls++; return t += 40 } })
  assert.ok(legalMoves(pos).some(m => uci(m) === uci(move)))
  assert.ok(calls < 10, String(calls))
  const began = Date.now()
  think(pos, { rating: 1900, rng: seq(.5) })
  assert.ok(Date.now() - began < 320, String(Date.now() - began))
})

test('one question per person, junk and wild numbers are kept in bounds', async () => {
  let asked = 0
  const ask = text => ({ askAi: async () => { asked++; return text } })
  let got = await play(fresh(), { do: 'start', who: 'Mira', colour: 'white', stake: 0 }, ask('sure! {"rating": 9000, "style": "Cold."}'))
  assert.equal(view(got.save).game.rating, 1900)
  got = await play(got.save, { do: 'resign' }, ask('x'))
  got = await play(got.save, { do: 'start', who: 'Mira', colour: 'white', stake: 0 }, ask('x'))
  assert.equal(asked, 1)
  for (const junk of ['', 'not json', '{"rating":"best"}', '{"style": 4}', '{broken']) {
    const g = await play(fresh(), { do: 'start', who: 'Mira', colour: 'white', stake: 0 }, ask(junk))
    assert.equal(view(g.save).game.rating, 1000)
    assert.equal(typeof view(g.save).game.style, 'string')
  }
})

test('a move is answered, taken back once, and the game stays in the save', async () => {
  let save = await start()
  save = JSON.parse(JSON.stringify((await play(save, { do: 'move', move: 'e2e4' })).save))
  assert.equal(view(save).game.moves, 2)
  assert.equal(view(save).game.board[36], 'P')
  assert.match(tell(story, save), /chess/i)
  save = (await play(save, { do: 'takeback' })).save
  assert.equal(view(save).game.moves, 0)
  save = (await play(save, { do: 'move', move: 'd2d4' })).save
  assert.ok((await play(save, { do: 'takeback' })).error)
})

test('playing black, the other side begins', async () => {
  const save = await start({ colour: 'black' })
  assert.equal(view(save).game.moves, 1)
  assert.equal(view(save).game.youWhite, false)
})

test('money moves once: the stake at the start, double back for a win, told once', async () => {
  let save = await start()
  assert.equal(have(save), 360)
  const lost = await play(save, { do: 'resign' })
  assert.equal(have(lost.save), 360)
  assert.equal(lost.save.world.happened.length, 1)
  assert.match(lost.save.world.happened[0], /lost.*chess.*Mira/i)
  assert.ok((await play(lost.save, { do: 'resign' })).error)
  // the player mates in one
  save = await start()
  Object.assign(save.world.chess.game, { fen: '6k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 1' })
  const won = await play(save, { do: 'move', move: 'd1d8' })
  assert.equal(have(won.save), 600)
  assert.equal(view(won.save).game.over.result, 'win')
  assert.match(won.save.world.happened[0], /beat Mira/)
  assert.ok((await play(won.save, { do: 'move', move: 'g1h1' })).error)
})

test('a draw is taken only when the other side is not ahead', async () => {
  let save = await start()
  let got = await play(save, { do: 'draw' })
  assert.equal(view(got.save).game.over, null)
  Object.assign(save.world.chess.game, { fen: '6k1/8/8/8/8/8/5PPP/3Q2K1 w - - 0 30' })
  got = await play(save, { do: 'draw' })
  assert.equal(view(got.save).game.over.result, 'draw')
  assert.equal(have(got.save), 480)
  assert.equal(got.save.world.happened.length, 0)
})

test('a refused act changes nothing; an old save has no board; nobody here, no game', async () => {
  const going = await start()
  const poor = fresh(); poor.world = { money: { have: 5, log: [] } }
  const bad = [[fresh(), { do: 'start', who: 'Nobody', stake: 0 }], [fresh(), { do: 'start', who: 'Mira', stake: -1 }], [fresh(), { do: 'start', who: 'Mira', stake: 361 }],
    [fresh(), { do: 'start', who: 'Mira', stake: 1.5 }], [poor, { do: 'start', who: 'Mira', stake: 10 }], [fresh(), { do: 'move', move: 'e2e4' }], [fresh(), { do: 'takeback' }],
    [going, { do: 'start', who: 'Mira', stake: 0 }], [going, { do: 'move', move: 'e2e5' }], [going, { do: 'move' }], [going, { do: 'takeback' }], [fresh(), { do: 'xyz' }]]
  for (const [save, action] of bad) {
    const got = await play(save, action)
    assert.ok(got.error, JSON.stringify(action))
    assert.equal(got.save, save)
  }
  assert.equal(view(fresh()).game, null)
  assert.deepEqual(view(fresh()).here.map(p => p.name), ['Mira'])
})
test('the board waits when the other one has left', async () => {
  const s = await start()
  s.game.present = []
  assert.match((await play(s, { do: 'move', move: 'e2e4' })).error, /not at the table/)
  assert.match((await play(s, { do: 'draw' })).error, /not at the table/)
  assert.ok(view((await play(s, { do: 'resign' })).save).game.over)
})

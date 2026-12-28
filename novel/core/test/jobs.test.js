import test from 'node:test'
import assert from 'node:assert/strict'
import { newGame } from '../../../extension/engine/index.js'
import { act, hear, pages, tell } from '../features/index.js'
import { have } from '../features/money.js'

const story = { card: { name: 'Mira' }, settings: {}, plan: { setting: 'modern', places: [{ name: 'The Last Order', kind: 'cafe' }] } }
const save = () => ({ id: 's', place: 'The Last Order', game: { ...newGame({ seed: 1, main: 'Mira' }), place: 'The Last Order' }, turns: [] })
const view = s => pages(story, s).find(p => p.key === 'jobs').data
const low = () => 0, high = () => 0.999
const job = (title, pay, more = {}) => ({ title, from: 'Mira', note: 'Help out.', stat: 'charm', level: 'easy', hours: 3, pay, ...more })
const says = (...jobs) => ({ askAi: async () => 'Sure!\n```json\n' + JSON.stringify(jobs) + '\n```' })
const run = async (s, action, opts) => act(story, s, 'jobs', action, opts)

test('an old save shows a board written in code; nothing is asked yet', () => {
  const v = view(save())
  assert.ok(v.board.length >= 3 && v.board.length <= 5)
  assert.equal(v.asked, false)
  assert.equal(v.taken.length, 0)
})
test('the board is asked once per place and day, pay kept in bounds, no minors', async () => {
  let asked = 0
  const askAi = async () => { asked++; return JSON.stringify([job('Barista', 99999), job('Sweeper', 1), job('Babysit the kids', 100), job('Tutor a 15 year old', 100), job('Courier', 'lots', { note: 'The counter girl is out.' }), null]) }
  const a = await run(save(), { type: 'board' }, { askAi })
  const b = await run(a.save, { type: 'board' }, { askAi })
  assert.equal(asked, 1)
  const board = view(b.save).board
  assert.equal(board[0].pay, 600)
  assert.equal(board[1].pay, 36)
  assert.ok(board.some(j => j.title === 'Courier'))
  assert.doesNotMatch(JSON.stringify(board), /kid|15 year/i)
  const next = { ...b.save, game: { ...b.save.game, mins: b.save.game.mins + 1440 } }
  await run(next, { type: 'board' }, { askAi })
  assert.equal(asked, 2)
})
test('junk from the AI leaves the code board', async () => {
  const a = await run(save(), { type: 'board' }, { askAi: async () => 'no idea [ {' })
  assert.ok(view(a.save).board.length >= 3)
  assert.equal(view(a.save).asked, true)
})
test('a wish gets at most 3 versions, a child wish none', async () => {
  const a = await run(save(), { type: 'want', text: 'bounty hunter' }, says(job('A', 100), job('B', 100), job('C', 100), job('D', 100)))
  assert.equal(view(a.save).wants.length, 3)
  assert.ok((await run(save(), { type: 'want', text: 'school teacher for kids' }, says(job('A', 100)))).error)
  assert.ok((await run(save(), { type: 'want', text: 'poet' }, { askAi: async () => 'hm' })).error)
})
async function taken(n = 1) {
  let s = (await run(save(), { type: 'board' }, says(job('A', 100), job('B', 100), job('C', 100), job('D', 100)))).save
  for (const j of view(s).board.slice(0, n)) s = (await run(s, { type: 'take', id: j.id })).save
  return s
}
test('up to 3 taken, cancel any time', async () => {
  const s = await taken(3)
  assert.equal(view(s).taken.length, 3)
  const no = await run(s, { type: 'take', id: view(s).board[0].id })
  assert.ok(no.error)
  assert.equal(no.save, s)
  assert.equal(view((await run(s, { type: 'cancel', id: view(s).taken[0].id })).save).taken.length, 2)
  assert.ok((await run(s, { type: 'skip', id: 'nope' })).error)
})
test('skipping rolls; only a success pays and counts', async () => {
  const s = await taken()
  const id = view(s).taken[0].id
  const won = await run(s, { type: 'skip', id }, { rng: low })
  assert.equal(have(won.save), 580)
  assert.equal(view(won.save).done, 1)
  assert.equal(view(won.save).taken.length, 0)
  assert.match(tell(story, won.save), /3 hours on the job "A".*went well/)
  const lost = await run(s, { type: 'skip', id }, { rng: high })
  assert.equal(have(lost.save), 480)
  assert.equal(view(lost.save).done, 0)
  assert.match(tell(story, lost.save), /badly/)
})
test('played as a scene: told to the AI, ended by the hidden line, paid once', async () => {
  const s = await taken(2)
  const [a, b] = view(s).taken
  assert.equal(have(hear(story, s, 'job: done', 0).save), 480)
  assert.doesNotMatch(tell(story, s), /job:/)
  const p = await run(s, { type: 'play', id: a.id })
  assert.match(p.turn, /^I /)
  const said = tell(story, p.save)
  assert.match(said, /"A".*job: done.*job: failed/s)
  assert.ok((await run(p.save, { type: 'play', id: b.id })).error)
  assert.ok((await run(p.save, { type: 'skip', id: a.id })).error)
  const d = hear(story, p.save, 'job: done | job: done', 30)
  assert.equal(have(d.save), 580)
  assert.equal(d.notices.length, 1)
  assert.equal(view(d.save).done, 1)
  const f = hear(story, p.save, 'job: failed', 30)
  assert.equal(have(f.save), 480)
  assert.equal(view(f.save).taken.length, 1)
})
test('rank grows with jobs done', () => {
  const s = hear(story, save(), '', 0).save
  const first = view(s).rank
  s.world.jobs.done = 9
  assert.notEqual(view(s).rank, first)
})
test('rank names are asked once; junk keeps the ones written here', async () => {
  let asked = 0
  const askAi = async () => { asked++; return '["Rookie","Hand","Fixer","Legend"]' }
  const a = await run(save(), { type: 'ranks' }, { askAi })
  await run(a.save, { type: 'ranks' }, { askAi })
  assert.equal(asked, 1)
  assert.equal(view(a.save).rank, 'Rookie')
  const b = await run(save(), { type: 'ranks' }, { askAi: async () => '["only one"]' })
  assert.equal(view(b.save).rank, 'New face')
  assert.equal(view(b.save).ranked, true)
})
test('a hidden side never reaches the page, only the AI while the job is played', async () => {
  let s = (await run(save(), { type: 'board' }, says(job('A', 100, { secret: 'The parcel ticks.' })))).save
  s = (await run(s, { type: 'want', text: 'courier' }, says(job('W', 100, { secret: 'Wrong address.' })))).save
  assert.doesNotMatch(JSON.stringify(view(s)), /ticks|Wrong address/)
  const id = view(s).board[0].id
  s = (await run(s, { type: 'take', id })).save
  assert.doesNotMatch(JSON.stringify(view(s)), /ticks/)
  assert.doesNotMatch(tell(story, s), /ticks/)
  assert.match(tell(story, (await run(s, { type: 'play', id })).save), /parcel ticks/)
})
test('work offered in the story becomes a note on the board and a notice', async () => {
  assert.match(tell(story, save()), /offer: /)
  const got = hear(story, save(), 'offer: Mira: fix the roof: 80 | offer: Tom: mind the kids: 50 | offer: Ana: sweep: 99999', 0)
  assert.equal(got.notices.length, 2)
  assert.match(got.notices[0], /Mira.*fix the roof.*80/)
  const [first, second] = view(got.save).board
  assert.deepEqual([first.from, first.title, first.pay, second.pay], ['Ana', 'sweep', 600, 80])
  const t = await run(got.save, { type: 'take', id: second.id })
  assert.equal(view(t.save).taken[0].title, 'fix the roof')
  assert.equal(view(t.save).board.filter(j => j.offered).length, 1)
  assert.equal(view(hear(story, t.save, 'offer: Ana: sweep: 40', 0).save).board.filter(j => j.offered).length, 1)
})

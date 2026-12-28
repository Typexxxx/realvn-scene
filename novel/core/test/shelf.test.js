import { test } from 'node:test'
import assert from 'node:assert/strict'
import * as p from '../../ui/parts.js'

const book = (id, over = {}) => ({ id, title: `Title ${id}`, name: `Name ${id}`, age: 30, who: 'x', quote: '', colour: '#1d6b55',
  lettering: 1, created: '2026-01-01', broken: false, chapters: [], runs: [], last: null, art: {}, ...over })
const reading = (at, chapter = 1) => ({ chapters: [{ title: 'a' }, { title: 'b' }, { title: 'c' }],
  runs: [{ id: 'r', chapter, state: 'reading', saves: [] }], last: { runId: 'r', saveId: 's', chapter, at } })

test('escape covers everything that can leave text or an attribute', () => {
  assert.equal(p.esc(`<img src=x onerror="a('&')">`), '&lt;img src=x onerror=&quot;a(&#39;&amp;&#39;)&quot;&gt;')
  assert.equal(p.esc(null), '')
})

test('css values from data cannot leave url() or be anything but a colour', () => {
  assert.equal(p.cssUrl('app://a/x".png\\\n'), 'url("app://a/x%22.png%5C%0A")')
  assert.equal(p.safeColour('red;}x'), '#6b5a4a')
  assert.equal(p.safeColour('#AABBCC'), '#AABBCC')
})

test('progress words', () => {
  assert.equal(p.progress(book(1)), 'Not started')
  assert.equal(p.progress(book(1, reading('2026', 0))), 'Chapter 1 of 3')
  assert.equal(p.progress(book(1, { ...reading('2026'), chapters: [] })), 'Chapter 2')
  assert.equal(p.progress(book(1, reading('2026', 3))), 'Chapter 3 of 3')
  const done = book(1, reading('2026', 3)); done.runs[0].state = 'finished'
  assert.equal(p.progress(done), 'Finished')
  assert.equal(p.progress(book(1, { broken: true })), 'Damaged')
})

test('sorting keeps every book', () => {
  const list = [book('a', { name: 'Zed', colour: '#ff0000', created: '1' }), book('b', { name: 'Amy', colour: '#00ff00', created: '3', ...reading('2026-02') }),
    book('c', { name: '', colour: 'bad', created: '2', broken: true }), book('d', { ...reading('2026-03'), created: '0' })]
  for (const s of p.SORTS) assert.deepEqual(p.sortBooks(list, s).map(b => b.id).sort(), ['a', 'b', 'c', 'd'])
  assert.deepEqual(p.sortBooks(list, 'Last played').map(b => b.id).slice(0, 2), ['d', 'b'])
  assert.deepEqual(p.sortBooks(list, 'Newest').map(b => b.id).slice(0, 2), ['b', 'c'])
  assert.equal(p.sortBooks(list, 'Name')[0].id, 'b')
})

test('search looks at title, name and who, without case', () => {
  const list = [book('a', { title: 'House of Wax' }), book('b', { name: 'Mira' }), book('c', { who: 'Night Editor' })]
  assert.deepEqual(['wax', 'MIRA', 'editor', 'nothing'].map(q => p.search(list, q).map(b => b.id).join()), ['a', 'b', 'c', ''])
})

test('dividers group the shelf and leave no book out', () => {
  const list = [book('a'), book('b', reading('1')), book('c', { broken: true })]
  assert.deepEqual(p.grouped(list).map(x => x.div ?? x.id), ['Reading', 'b', 'Not started', 'a', 'Damaged', 'c'])
  assert.deepEqual(p.grouped([]), [])
})

test('rows fit the shelf and no divider ends a row', () => {
  for (const n of [1, 4, 40, 120]) {
    const list = Array.from({ length: n }, (_, i) => book(`${i}`, { title: 'T'.repeat(1 + i % 60), ...(i % 3 ? {} : reading(`${i}`)) }))
    const items = p.grouped(list)
    const rows = p.rows(items, 740)
    assert.equal(rows.flatMap(r => r).length, items.length)
    for (const r of rows) {
      assert.ok(r.reduce((x, s) => x + p.width(s), 0) <= 740)
      assert.ok(!r.at(-1).div)
    }
  }
})

test('a box shows at most three volumes however often it was played', () => {
  const b = book('a', { runs: Array(9).fill({ id: 'r', chapter: 1, state: 'reading', saves: [] }) })
  assert.equal(p.volumes(b), 3)
  assert.ok(p.width(b) < 200)
})

test('long titles get a wider spine; a book never changes its look', () => {
  assert.ok(p.look(book('a', { title: 'x'.repeat(60) })).w > p.look(book('a', { title: 'short' })).w)
  assert.deepEqual(p.look(book('a')), p.look(book('a')))
  assert.notEqual(p.look(book('a', { art: {} })).kind, 'pic')
  assert.equal(p.cut('x'.repeat(200), 70).length, 70)
})

test('slip cases: what a failed or cancelled call shows', () => {
  assert.equal(p.slipFor(null), null)
  assert.equal(p.slipFor({ id: 'a' }), null)
  assert.equal(p.slipFor({ error: 'That file is not a character card.' }), 'That file is not a character card.')
  assert.equal(p.slipFor(undefined), null)
})

test('the story actions and the line under the name', () => {
  assert.deepEqual(p.actions(book(1)), ['start', 'build', 'gallery'])
  assert.deepEqual(p.actions(book(1, { planned: true })), ['start', 'gallery'])
  assert.deepEqual(p.actions(book(1, reading('1'))), ['continue', 'new', 'gallery'])
  const done = book(1, reading('1')); done.runs[0].state = 'finished'
  assert.deepEqual(p.actions(done), ['again', 'new', 'gallery'])
  assert.deepEqual(p.actions(book(1, { broken: true })), [])
  assert.equal(p.summary(book(1, { age: 52, who: 'runs a cafe' })), '52, runs a cafe')
  assert.equal(p.summary(book(1, { age: null, who: 'runs a cafe' })), 'Runs a cafe')
  const now = new Date(2026, 11, 22, 12)
  assert.equal(p.when(new Date(2026, 11, 22, 9), now), 'earlier today')
  assert.equal(p.when(new Date(2026, 11, 21, 23), now), 'yesterday')
  assert.equal(p.when(new Date(2026, 11, 20), now), 'on Sunday')
  assert.equal(p.when('nonsense', now), 'a while ago')
})

const shot = (kind, name) => ({ url: `app://data/${name}.png`, kind, name })

test('the album: scenes apart from rooms and people, one running order, stories without pictures left out', () => {
  const books = [book('a', { gallery: [shot('room', 'r'), shot('scene', 's'), shot('person', 'p'), { kind: 'scene' }] }),
    book('b'), book('c', { gallery: [shot('scene', 't')] })]
  const all = p.album(books)
  assert.deepEqual(all.pages.map(x => x.id), ['a', 'c'])
  assert.deepEqual(all.pages[0].scenes.map(x => x.name), ['s'])
  assert.deepEqual(all.pages[0].small.map(x => x.name), ['r', 'p'])
  assert.deepEqual(all.shots.map(x => x.name), ['s', 'r', 'p', 't'])
  assert.deepEqual(all.shots.map(x => x.i), [0, 1, 2, 3])
  assert.equal(all.shots[3].story, 'Title c')
  assert.deepEqual(p.album(books, 'c').shots.map(x => x.name), ['t'])
  assert.deepEqual(p.album(books, 'b'), { pages: [], shots: [] })
  assert.deepEqual(p.album([]).shots, [])
  assert.equal(p.album([book('a', { gallery: Array(300).fill(shot('room', 'x')) })]).shots.length, 300)
})

test('arrow keys go round the album', () => {
  assert.deepEqual([p.step(0, -1, 3), p.step(2, 1, 3), p.step(1, 1, 3), p.step(0, 1, 1)], [2, 0, 2, 0])
})

test('a switch for every feature, and the list of those that are off', () => {
  assert.deepEqual(p.FEATURES.map(f => f[0]), ['map', 'people', 'journal', 'calendar', 'jobs', 'shop', 'casino', 'stocks', 'phone', 'chess', 'weather', 'make'])
  assert.deepEqual(p.FEATURES.map(f => f[1]), ['Map', 'People', 'Journal', 'Calendar', 'Work', 'Shop & bag', 'Casino', 'Stocks', 'Phone', 'Chess', 'Weather', 'Making things'])
  assert.ok(p.FEATURES.every(f => f[2].length > 10))
  assert.deepEqual(p.flip(undefined, 'map'), ['map'])
  assert.deepEqual(p.flip(['map', 'shop'], 'map'), ['shop'])
})

test('reading speed and auto wait have a chosen value even before any was saved', () => {
  assert.deepEqual(p.reading(undefined), { speed: 'normal', auto: 'normal' })
  assert.deepEqual(p.reading({ speed: 'instant', auto: 'gone' }), { speed: 'instant', auto: 'normal' })
  // the words the play screen reads
  assert.deepEqual(p.SPEEDS.map(s => s[0]), ['slow', 'normal', 'fast', 'instant'])
  assert.deepEqual(p.WAITS.map(s => s[0]), ['short', 'normal', 'long'])
})

test('voice settings have a value for everything, whatever was saved', () => {
  assert.deepEqual(p.voicing(undefined), { engine: 'kokoro', narrator: false, volume: 0.9, qwen: '' })
  assert.deepEqual(p.voicing({ engine: 'qwen', narrator: true, volume: 0, qwen: 'D:/q' }), { engine: 'qwen', narrator: true, volume: 0, qwen: 'D:/q' })
  assert.deepEqual(p.voicing({ engine: 'gone', volume: '7' }), { engine: 'kokoro', narrator: false, volume: 1, qwen: '' })
  assert.deepEqual(p.ENGINES.map(e => e[0]), ['qwen', 'kokoro', 'off'])
})

test('a preset is named only while nothing differs from it', () => {
  const presets = { Relaxed: { hard: false, pace: 1 }, Hard: { hard: true, pace: 3 } }
  assert.equal(p.presetOf({ hard: true, pace: 3, other: 1 }, presets), 'Hard')
  assert.equal(p.presetOf({ hard: true, pace: 2 }, presets), null)
  assert.equal(p.presetOf({}, {}), null)
})
test('the look is always one of the known words, whatever came in', () => {
  assert.deepEqual(p.lookSet(undefined), { size: 'normal', contrast: false, calm: false, shapes: false })
  assert.deepEqual(p.lookSet({ size: 'giant', calm: 1, shapes: true }), { size: 'normal', contrast: false, calm: false, shapes: true })
})
test('the key hint shows only when neither part has a key', () => {
  assert.equal(p.noKey({ plan: { key: false }, write: { key: false } }), true)
  assert.equal(p.noKey({ plan: { key: true }, write: { key: false } }), false)
  assert.equal(p.noKey({}), false)
})

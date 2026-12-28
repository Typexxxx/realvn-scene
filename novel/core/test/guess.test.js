import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { openGuesser } from '../guess.js'

const file = () => join(mkdtempSync(join(tmpdir(), 'guess-')), 'guess.json')
const kinds = list => list.map(x => x.kind)

test('next beats the plan, the plan beats the usual places, best 3, seen left out', () => {
  const g = openGuesser(file())
  const plan = { places: [{ name: 'Old Pier', kind: 'pier', look: 'wooden pier' }] }
  const got = g.likely({ genre: 'modern', plan, next: ['rooftop'], seen: [] })
  assert.deepEqual(got.map(x => [x.kind, x.chance]), [['rooftop', 0.9], ['pier', 0.7], ['cafe', 0.4]])
  assert.equal(got[1].look, 'wooden pier')
  assert.equal(got[1].place, 'Old Pier')
  assert.ok(!kinds(g.likely({ genre: 'fantasy', seen: ['castle'] })).includes('castle'))
})

test('unknown genre has only next and the plan', () => {
  const g = openGuesser(file())
  assert.deepEqual(g.likely({ genre: 'noir' }), [])
  assert.deepEqual(kinds(g.likely({ genre: 'noir', next: ['alley'] })), ['alley'])
})

test('five unused guesses drop a kind, two uses bring it back, and it is kept on disk', () => {
  const f = file()
  const g = openGuesser(f)
  const seen = ['university', 'office', 'apartment', 'bar', 'park']
  const ask = x => kinds(x.likely({ genre: 'modern', seen }))
  for (let i = 0; i < 5; i++) g.closeStory({ genre: 'modern', guessed: ['cafe'], used: [] })
  assert.ok(!ask(g).includes('cafe'))
  assert.ok(!ask(openGuesser(f)).includes('cafe'))
  g.used({ genre: 'modern', kind: 'cafe' })
  g.used({ genre: 'modern', kind: 'Cafe' })
  assert.ok(ask(openGuesser(f)).includes('cafe'))
})

test('a kind that came up unguessed is learnt', () => {
  const g = openGuesser(file())
  g.used({ genre: 'noir', kind: 'alley' })
  g.closeStory({ genre: 'noir', guessed: [], used: ['docks'] })
  assert.deepEqual(kinds(g.likely({ genre: 'noir' })).sort(), ['alley', 'docks'])
})

test('a school is never returned, a university is', () => {
  const g = openGuesser(file())
  const plan = { places: [
    { name: 'Sakura High School', kind: 'courtyard', look: 'yard' },
    { name: 'Room 2B', kind: 'classroom', look: 'desks' },
    { name: 'Hill', kind: 'school', look: '' },
    { name: 'Lecture', kind: 'classroom', look: 'university lecture classroom' },
  ] }
  g.used({ genre: 'modern', kind: 'kindergarten' })
  g.closeStory({ genre: 'modern', guessed: [], used: ['schoolyard'] })
  const got = g.likely({ genre: 'modern', plan, next: ['high school', 'school rooftop'] })
  assert.ok(!got.some(x => /school|kindergarten/i.test(x.kind + x.look)))
  assert.ok(!got.some(x => x.kind === 'courtyard' || x.look === 'desks'))
  assert.equal(got[0].look, 'university lecture classroom')
})

test('a damaged file starts empty', () => {
  const f = file()
  writeFileSync(f, '{oops')
  assert.equal(openGuesser(f).likely({ genre: 'modern' }).length, 3)
})

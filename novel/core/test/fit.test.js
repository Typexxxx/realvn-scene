// Do the pieces fit: what the planner returns must be what the guesser can use.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { makePlan } from '../planner.js'
import { openGuesser } from '../guess.js'

const raw = {
  premise: 'A bakery, a debt.', genre: 'slow-burn romance', setting: 'Modern',
  cast: [{ name: 'Mia', age: 24, role: 'baker', look: 'red hair' }, { name: 'Jo', age: 30, role: 'lender', look: 'tall' }, { name: 'Ann', age: 40, role: 'aunt', look: 'grey bun' }],
  places: [['Bakery', 'bakery'], ['Pier', 'pier'], ['Bank', 'bank'], ['Lecture classroom', 'classroom']].map(([name, kind]) => ({ name, kind, look: 'stone' })),
  chapters: [1, 2, 3].map(n => ({ title: `C${n}`, goal: 'g' })), opening: { place: 'Bakery', time: 'morning', situation: 'Rain.' }
}

test('the setting of a plan gives the usual places; a classroom counts as a school', async () => {
  const story = { settings: { length: 'short', invent: 'some' }, card: { name: 'Mia', description: 'Mia, 24, baker.' } }
  const fetch = async () => new Response(`data: ${JSON.stringify({ choices: [{ delta: { content: JSON.stringify(raw) } }] })}\n\n`)
  const { plan } = await makePlan(story, { ai: { url: 'http://x' }, fetch })
  assert.equal(plan.setting, 'modern')
  assert.ok(!plan.places.some(p => p.kind === 'classroom'))
  const g = openGuesser(join(mkdtempSync(join(tmpdir(), 'fit-')), 'g.json'))
  const got = g.likely({ genre: plan.setting, plan, seen: plan.places.map(p => p.kind) })
  assert.ok(got.some(x => x.kind === 'cafe'))
})

test('the plan names the story; without a usable name the card keeps its own', async () => {
  const story = { settings: { length: 'short', invent: 'some' }, card: { name: 'Mia', description: 'Mia, 24, baker.' } }
  const plan = async title => (await makePlan(story, { ai: { url: 'http://x' }, fetch: async () => new Response(`data: ${JSON.stringify({ choices: [{ delta: { content: JSON.stringify({ ...raw, title }) } }] })}\n\n`) })).plan
  assert.equal((await plan('"Burnt Sugar"')).title, 'Burnt Sugar')
  assert.equal((await plan('x'.repeat(80))).title, '')
  assert.equal((await plan(undefined)).title, '')
})

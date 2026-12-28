import test from 'node:test'
import assert from 'node:assert/strict'
import { newGame } from '../../../extension/engine/index.js'
import { pages, act, tell } from '../features/index.js'

const story = { card: { name: 'Mira' }, settings: {}, plan: { setting: 'modern', chapters: ['One', 'Two', 'Three'].map(title => ({ title, goal: 'SECRETGOAL' })) } }
const save = () => ({ id: 's', chapter: 1, game: { ...newGame({ seed: 1, main: 'Mira' }), recap: 'So far.', goals: [{ id: 'g1', text: 'Fix the pump', kind: 'goal', state: 'done', who: '' }],
  facts: [{ subject: 'Harbour', text: 'floods' }] }, turns: [] })
const data = s => pages(story, s).find(p => p.key === 'journal').data

test('recap, chapters only up to now, goals and what you know', () => {
  const d = data(save())
  assert.equal(d.recap, 'So far.')
  assert.deepEqual(d.chapters, ['One', 'Two'])
  assert.equal(d.goals[0].state, 'done')
  assert.deepEqual(d.codex, [{ subject: 'Harbour', text: 'floods' }])
  assert.doesNotMatch(JSON.stringify(d), /Three|SECRETGOAL/)
})
test('own notes are written and torn out, and never reach the AI', async () => {
  const a = await act(story, save(), 'journal', { note: '  Ask about the key ' })
  assert.deepEqual(data(a.save).notes.map(n => n.text), ['Ask about the key'])
  assert.doesNotMatch(tell(story, a.save), /Ask about the key/)
  const b = await act(story, a.save, 'journal', { removeNote: data(a.save).notes[0].id })
  assert.deepEqual(data(b.save).notes, [])
})
test('a refused act changes nothing', async () => {
  const s = save()
  for (const action of [{ note: '  ' }, { note: 5 }, { removeNote: 99 }, {}]) {
    const got = await act(story, s, 'journal', action)
    assert.ok(got.error)
    assert.equal(got.save, s)
  }
})

import test from 'node:test'
import assert from 'node:assert/strict'
import { newGame, step } from '../index.js'

const play = (...bodies) => bodies.reduce((s, facts) => step(s, { type: 'reply', facts, present: ['Ann'] }).state, newGame({ main: 'Ann', player: 'Sam' }))
const goals = s => s.goals.map(g => [g.text, g.state])

test('a goal that only ends in "done" is a goal; one that closes an entry still closes it', () => {
  assert.deepEqual(goals(play('goal new: get the job done')), [['get the job done', 'open']])
  assert.deepEqual(goals(play('goal new: rebuild the pump', 'goal new: rebuild the pump done')), [['rebuild the pump', 'done']])
  assert.deepEqual(goals(play('goal new: rebuild the pump - done')), [])
  assert.deepEqual(goals(play('promise Sam: bring the rope', 'promise Sam: bring the rope - kept')), [['bring the rope', 'done']])
})

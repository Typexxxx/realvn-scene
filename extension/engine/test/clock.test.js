import test from 'node:test'
import assert from 'node:assert/strict'
import { timeWord, follow } from '../time.js'

const at = (day, h, m = 0) => (day - 1) * 1440 + h * 60 + m
const go = (from, text) => follow(from, timeWord(text))
test('a clock time in the scene is taken exactly, forward only', () => {
  assert.equal(go(at(1, 10), 'Monday evening, 18:20'), at(1, 18, 20))
  assert.equal(go(at(1, 18), 'Monday evening, 18:20'), at(1, 18, 20))
  assert.equal(go(at(1, 19), 'evening, 18:20'), at(1, 19))
  assert.equal(go(at(1, 9), '11:30 am'), at(1, 11, 30))
  assert.equal(go(at(1, 13), '6 pm'), at(1, 18))
  assert.equal(go(at(1, 13), 'morning, 9:00'), at(1, 13)) // drift, not a new day
  assert.equal(go(at(1, 22), '07:15'), at(2, 7, 15))
  assert.equal(go(at(1, 23), '1:30 am'), at(2, 1, 30))
  assert.equal(go(at(2, 0, 30), '1:30 am'), at(2, 1, 30))
  assert.equal(go(at(1, 12, 30), '12:45 pm'), at(1, 12, 45))
})
test('words still work', () => {
  assert.equal(go(at(1, 14), 'just after sunset'), at(1, 18))
  assert.equal(go(at(1, 19), 'evening'), at(1, 19))
  assert.equal(go(at(1, 22), 'midnight'), at(2, 0))
  assert.equal(go(at(1, 22), 'early morning'), at(2, 9))
})

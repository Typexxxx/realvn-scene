import { test } from 'node:test'
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'

test('cli answers every line, a broken one in the middle too', () => {
  const lines = [
    { id: 1, fn: 'newGame', args: [{ seed: 1, main: 'Ann', player: 'Bo' }] },
    '{broken',
    { id: 2, fn: 'nope', args: [] },
    { id: 3, fn: 'readTag', args: ['time +1h'] },
    { id: 4, fn: 'SETTINGS' },
    'null'
  ].map(x => typeof x === 'string' ? x : JSON.stringify(x)).join('\n') + '\n'
  const out = execFileSync(process.execPath, [fileURLToPath(new URL('../cli.js', import.meta.url))], { input: lines, timeout: 10000 })
    .toString().trim().split('\n').map(JSON.parse)
  assert.deepEqual(out.map(o => [o.id, o.ok]), [[1, true], [null, false], [2, false], [3, true], [4, true], [null, false]])
  assert.equal(out[0].value.v, 1)
  assert.equal(out[3].value.time, 60)
})

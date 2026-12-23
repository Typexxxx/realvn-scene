// JSON lines in {id, fn, args}, JSON lines out {id, ok, value|error}. args: the list of arguments.
import { createInterface } from 'node:readline'
import * as engine from './index.js'

const FNS = ['newGame', 'note', 'readTag', 'step', 'view', 'SETTINGS']

createInterface({ input: process.stdin, crlfDelay: Infinity }).on('line', line => {
  if (!line.trim()) return
  let id = null
  let out
  try {
    const req = JSON.parse(line)
    id = req.id ?? null
    if (!FNS.includes(req.fn)) throw new Error(`unknown fn: ${req.fn}`)
    const fn = engine[req.fn]
    const args = Array.isArray(req.args) ? req.args : req.args === undefined ? [] : [req.args]
    out = { id, ok: true, value: typeof fn === 'function' ? fn(...args) : fn }
  } catch (error) {
    out = { id, ok: false, error: String(error?.message || error) }
  }
  process.stdout.write(`${JSON.stringify(out)}\n`)
})

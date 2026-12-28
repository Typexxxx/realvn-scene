// What is exported on Janitor comes onto the shelf by itself. The bridge saves every export in a folder of its own
// (extension/janitor_proxy/characters: bundle.json, card.png, chat.jsonl); this only reads there.
import { readFile, readdir, rename, writeFile } from 'node:fs/promises'
import { join, basename } from 'node:path'
import { createHash } from 'node:crypto'
import { ImportError } from '../core/import.js'

const TRIES = 5

const read = file => readFile(file, 'utf8').then(JSON.parse).catch(() => null)
const sum = text => createHash('sha1').update(text).digest('hex')

/** `add(name, bytes, chat)` -> { id }; `more(storyId, chat)` keeps a newer chat as one more save. `ledger`: what was taken already. */
export function openJanitor({ dir, ledger, add, more, everyMs = 4000 }) {
  let busy = false
  const tries = new Map()

  async function take(dir, folder, known) {
    const bundle = await read(join(dir, folder, 'bundle.json'))
    if (!bundle?.id || !Array.isArray(bundle.files) || known[bundle.id]?.revision === bundle.revision) return false
    const had = known[bundle.id], now = known[bundle.id] = { ...had, revision: bundle.revision }
    const path = kind => { const f = bundle.files.find(f => f.kind === kind); return f && join(dir, folder, basename(String(f.name))) }
    try {
      const chat = path('chat') ? await readFile(path('chat'), 'utf8') : ''
      const same = now.chat === sum(chat)
      now.chat = sum(chat)
      // a book taken off the shelf stays off it
      if (had?.story) { if (chat && !same) await more(had.story, chat) }
      else now.story = (await add(basename(path('card')), await readFile(path('card')), chat)).id
    } catch (error) {
      console.error('janitor:', bundle.id, error.message)
      // a file that is busy is tried again; one that is no card waits until it is exported again
      const n = (tries.get(bundle.revision) || 0) + 1
      tries.set(bundle.revision, n)
      if (!(error instanceof ImportError) && n < TRIES) {
        if (had) known[bundle.id] = had; else delete known[bundle.id]
        return false
      }
    }
    return true
  }

  async function check() {
    if (busy) return
    busy = true
    try {
      const known = await read(ledger) || {}
      const at = typeof dir === 'function' ? await dir() : dir
      for (const d of await readdir(at, { withFileTypes: true }).catch(() => []))
        if (d.isDirectory() && await take(at, d.name, known)) {
          await writeFile(ledger + '.tmp', JSON.stringify(known, null, 2))
          await rename(ledger + '.tmp', ledger)
        }
    } catch (error) { console.error('janitor:', error.message) } finally { busy = false }
  }

  const timer = setInterval(check, everyMs)
  timer.unref?.()
  check()
  return { check, stop: () => clearInterval(timer) }
}

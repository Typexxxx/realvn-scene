// Runs voices/qwen_server.py and hands it one line at a time. Only ever stops the process it started itself.
import { spawn as realSpawn } from 'node:child_process'
import { existsSync } from 'node:fs'
import { join } from 'node:path'

const RESTARTS = 2

/** `folder()`: the model folder, read every time. It is only read, never written to. */
export function openQwen({ python, script, folder, spawn = realSpawn, lineMs = 40_000, loadMs = 180_000 }) {
  let run = null  // { child, model, ready, waiting: Map, deaths }
  let deaths = 0, seq = 0

  const available = () => !!python && existsSync(python) && !!folder() && existsSync(join(folder(), 'config.json')) && deaths <= RESTARTS

  function start() {
    if (run && run.model !== folder()) stop()
    if (run || !available()) return
    const model = folder()
    const child = spawn(python, ['-I', '-u', script, model], { stdio: ['pipe', 'pipe', 'ignore'], windowsHide: true })
    const mine = run = { child, model, ready: false, waiting: new Map(), loading: [] }
    let done
    mine.gone = new Promise(resolve => { done = resolve })
    const load = setTimeout(() => child.kill(), loadMs)
    const ended = () => {
      clearTimeout(load)
      mine.loading.splice(0).forEach(go => go(false))
      mine.waiting.forEach(go => go(false))
      mine.waiting.clear()
      done()
      if (run !== mine) return  // stopped on purpose
      run = null
      deaths++
      start()
    }
    child.once('exit', ended)
    child.once('error', ended)
    child.stdin.on('error', () => {})
    let rest = ''
    child.stdout.setEncoding('utf8')
    child.stdout.on('data', chunk => {
      const lines = (rest + chunk).split('\n')
      rest = lines.pop()
      for (const line of lines) {
        let got
        try { got = JSON.parse(line) } catch { continue }
        if (got.ready) {
          clearTimeout(load)
          mine.ready = true
          mine.loading.splice(0).forEach(go => go(true))
        } else mine.waiting.get(got.id)?.(!!got.ok)
      }
    })
  }

  /** True when the wav is written. Waits for the model when it is still loading. */
  async function say({ text, speaker, how, out }) {
    start()
    const mine = run
    if (!mine || !(mine.ready || await new Promise(go => mine.loading.push(go)))) return false
    const id = ++seq
    return new Promise(done => {
      const late = setTimeout(() => mine.child.kill(), lineMs)  // stuck: the exit handler starts a new one
      mine.waiting.set(id, ok => {
        clearTimeout(late)
        mine.waiting.delete(id)
        done(ok)
      })
      mine.child.stdin.write(JSON.stringify({ id, text, speaker, how, out }) + '\n')
    })
  }

  /** Frees the card: resolves when the process is gone. */
  function stop() {
    const old = run
    if (!old) return Promise.resolve()
    run = null
    old.child.kill()
    let late
    return Promise.race([old.gone, new Promise(done => { late = setTimeout(done, 5000) })]).finally(() => clearTimeout(late))
  }

  return { available, start, say, stop, ready: () => !!run?.ready && run.model === folder() }
}

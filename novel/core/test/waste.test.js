// No picture is paid for, or rendered on this PC, twice. Stand-ins only.
import test from 'node:test'
import assert from 'node:assert/strict'
import { mkdtemp, readFile, readdir } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { paintOnline } from '../images.js'
import { openPainter } from '../painter.js'

const b64 = Buffer.from('\x89PNG a picture', 'latin1').toString('base64')
const json = (value, status = 200) => new Response(JSON.stringify(value), { status })
const ask = () => ({ prompt: 'a lighthouse', negative: 'blurry', width: 832, height: 1216, adult: false })
const until = async fn => { for (let i = 0; i < 300; i++) { if (fn()) return; await new Promise(r => setTimeout(r, 10)) } assert.fail('timed out') }
const wait = (ms = 60) => new Promise(r => setTimeout(r, ms))
const folder = () => mkdtemp(join(tmpdir(), 'w-'))
const adult = { name: 'Ada', age: 34, gender: 'female', look: 'short brown hair, yellow raincoat' }
const cafe = { place: 'Blue Cup', kind: 'cafe', look: 'small warm cafe', genre: 'modern', time: 'evening' }
const attic = { ...cafe, place: 'Attic', kind: 'attic', look: 'brass lamp' }
const venice = { service: 'venice', key: 'K' }
const runpod = { service: 'runpod', key: 'K', url: 'abc123' }
const done = { id: 'j1', status: 'COMPLETED', output: { images: [{ type: 'base64', data: b64 }] } }
const timeout = () => Object.assign(new Error('slow'), { name: 'TimeoutError' })
const dropped = () => new TypeError('fetch failed', { cause: { code: 'UND_ERR_SOCKET' } })

/** A stand-in that can be made to hold its answers; `paid` counts the pictures ordered. */
const shop = answer => {
  const at = { paid: 0, sent: [], held: [], hold: false }
  at.fetch = async (url, o = {}) => {
    at.sent.push(url)
    if (o.method === 'POST' && /generate|generations|images$|\/run$/.test(url)) at.paid++
    if (at.hold) await new Promise((go, stop) => { at.held.push(go); o.signal?.addEventListener('abort', () => stop(o.signal.reason)) })
    return answer(url, at.sent.length)
  }
  at.release = () => { at.hold = false; at.held.splice(0).forEach(go => go()) }
  return at
}

test('a picture already paid for is kept when the settings change, and not ordered again', async () => {
  const dir = await folder(), at = shop(() => json({ images: [b64] })), ready = []
  at.hold = true
  const one = openPainter({ dir, fetch: at.fetch, online: venice })
  one.room(attic)
  one.room(cafe)                                 // the newest is painted first
  await until(() => at.paid === 1)
  one.stop()
  const two = openPainter({ dir, fetch: at.fetch, online: { ...venice, adult: true }, onReady: x => ready.push(x) })
  two.room(cafe)
  await wait()
  assert.equal(at.paid, 1)
  at.release()
  await until(() => two.room(cafe))
  assert.equal(at.paid, 1)                       // the one still waiting went with the old painter
  two.stop()
})

test('RunPod: a job sent before the app was closed is collected, not sent again', async () => {
  const dir = await folder(), at = shop(url => url.endsWith('/run') ? json({ id: 'j1', status: 'IN_QUEUE' }) : json({ id: 'j1', status: 'IN_PROGRESS' }))
  const one = openPainter({ dir, fetch: at.fetch, pollMs: 2, online: runpod })
  const file = () => one.room(cafe)
  file()
  await until(() => at.sent.some(u => u.includes('/status/')))
  one.stop(true)                                 // the app quits
  await wait()
  const later = shop(url => url.includes('/status/j1') ? json(done) : json({}, 500))
  const two = openPainter({ dir, fetch: later.fetch, pollMs: 2, online: runpod })
  two.room(cafe)
  await until(() => two.room(cafe))
  assert.equal(later.paid, 0)
  two.stop()
})

test('RunPod: a remembered job the service no longer knows is sent anew, once', async () => {
  const at = shop(url => url.includes('/status/old') ? json({}, 404) : json(done))
  await paintOnline(runpod, { ...ask(), job: 'old' }, { fetch: at.fetch, pollMs: 1 })
  assert.equal(at.paid, 1)
})

test('a paid order that timed out or lost its answer is not sent again by itself', async () => {
  for (const service of ['venice', 'openrouter']) for (const fail of [timeout, dropped, () => null, () => 504]) {
    const at = shop(() => { if (fail() === 504) return json({}, 504); if (fail() === null) return new Response('cut off'); throw fail() })
    let told = 0
    const painter = openPainter({ dir: await folder(), fetch: at.fetch, retryMs: 2, online: { service, key: 'K' }, onTrouble: () => told++ })
    painter.room(cafe)
    await until(() => told)
    await wait(30)
    assert.equal(at.paid, 1, `${service} ${fail}`)
    painter.stop()
  }
})

test('the picture that could not be fetched is fetched again, not painted again', async () => {
  for (const [service, first] of [['openrouter', { data: [{ url: 'https://files.example/x.png' }] }], ['runpod', { id: 'j1', status: 'COMPLETED', output: { images: [{ type: 's3_url', data: 'https://files.example/x.png' }] } }]]) {
    let fetched = 0
    const at = shop(url => {
      if (!url.includes('files.example')) return json(first)
      if (fetched++ < 1) throw new TypeError('fetch failed')
      return new Response(Buffer.from('\x89PNG a picture', 'latin1'))
    })
    const ready = []
    const painter = openPainter({ dir: await folder(), fetch: at.fetch, retryMs: 2, online: { service, key: 'K', url: 'abc123' }, onReady: x => ready.push(x) })
    painter.room(cafe)
    await until(() => ready.length)
    assert.equal(at.paid, 1, service)
    painter.stop()
  }
})

test('online: a refused picture is not ordered again while the app is open', async t => {
  let now = Date.now()
  t.mock.method(Date, 'now', () => now)
  for (const answer of [() => json({}, 400), () => json({ images: [] })]) {
    const at = shop(answer), painter = openPainter({ dir: await folder(), fetch: at.fetch, online: venice })
    painter.room(cafe)
    await wait()
    now += 3_600_000
    painter.room(cafe)
    await wait()
    assert.equal(at.paid, 1)
    painter.stop()
  }
})

test('online: what still waits when the story is left is not ordered', async () => {
  const at = shop(() => json({ images: [b64] })), ready = []
  at.hold = true
  const painter = openPainter({ dir: await folder(), fetch: at.fetch, online: venice, onReady: x => ready.push(x) })
  painter.room(cafe)
  painter.room(attic)
  await until(() => at.paid === 1)
  painter.drop()
  at.release()
  await until(() => ready.length === 1)
  await wait()
  assert.equal(at.paid, 1)
  painter.stop()
})

/** ComfyUI and the picture node: a render stays running until `finished`. */
function comfy() {
  const c = { made: 0, finished: false, state: null }
  c.fetch = async (url, o = {}) => {
    const p = new URL(url).pathname
    if (p === '/scene-memory/writer/make') return json({ recipe_id: 'r' + ++c.made })
    if (p.endsWith('/render')) return json(c.state || (c.finished ? { state: 'complete', images: ['pic.png'] } : { state: 'running' }))
    if (p === '/view') return new Response('PNG')
    return json({}, 404)
  }
  return c
}

test('ComfyUI: a render that was running when the app was closed is collected, not painted again', async () => {
  const dir = await folder(), c = comfy()
  const one = openPainter({ dir, fetch: c.fetch, pollMs: 2 })
  one.room(cafe)
  await until(() => c.made === 1)
  await wait(20)
  one.stop(true)
  c.finished = true
  const two = openPainter({ dir, fetch: c.fetch, pollMs: 2 })
  two.room(cafe)
  await until(() => two.room(cafe))
  assert.equal(c.made, 1)
  assert.equal(await readFile(two.room(cafe), 'utf8'), 'PNG')
  await until(() => two.state().painting === null)
  assert.deepEqual(await readdir(join(dir, 'jobs')), [])
  two.stop()
})

test('ComfyUI: a remembered render that failed or is gone is painted afresh', async () => {
  for (const state of [{ state: 'failed' }, { state: 'not queued' }]) {
    const dir = await folder(), c = comfy()
    const one = openPainter({ dir, fetch: c.fetch, pollMs: 2 })
    one.room(cafe)
    await until(() => c.made === 1)
    await wait(20)
    one.stop(true)
    const real = c.fetch
    const two = openPainter({ dir, pollMs: 2, retryMs: 2, fetch: (url, o) => {
      if (url.includes('/r1/render')) return Promise.resolve(json(state))
      c.finished = true
      return real(url, o)
    } })
    two.room(cafe)
    await until(() => two.room(cafe))
    assert.equal(c.made, 2, state.state)
    two.stop()
  }
})

test('ComfyUI: a render given up as too slow is waited for again, not ordered again', async t => {
  let now = Date.now()
  t.mock.method(Date, 'now', () => now)
  const c = comfy()
  let told = 0
  const painter = openPainter({ dir: await folder(), fetch: c.fetch, pollMs: 2, limitMs: 1000, onTrouble: () => told++ })
  painter.room(cafe)
  await until(() => c.made === 1)
  await wait(20)
  now += 2000                                    // past the limit
  await until(() => told)
  now += 3_600_000
  c.finished = true
  painter.room(cafe)
  await until(() => painter.room(cafe))
  assert.equal(c.made, 1)
  painter.stop()
})

test('ComfyUI: a face that was being painted is collected, not ordered again', async () => {
  const dir = await folder()
  let faces = 0, finished = false
  const fetch = async (url, o = {}) => {
    const p = new URL(url).pathname
    if (p === '/scene-memory/writer/make') return json({ recipe_id: 'r1' })
    if (p.endsWith('/render')) return json({ state: 'complete', images: ['pic.png'] })
    if (p.endsWith('/face')) {
      if (o.method === 'POST') { faces++; return json({}) }
      return json(finished ? { state: 'complete', images: ['face.png'] } : { state: 'running' })
    }
    if (p.endsWith('/cutout')) return json({ image: 'cut.png' })
    return p === '/view' ? new Response('PNG') : json({}, 404)
  }
  const her = { person: adult, mood: 'joy' }
  const one = openPainter({ dir, fetch, pollMs: 2 })
  one.sprite(her)
  await until(() => faces === 1)
  await wait(20)
  one.stop(true)
  finished = true
  const two = openPainter({ dir, fetch, pollMs: 2 })
  two.sprite(her)
  await until(() => two.sprite(her)?.endsWith('-joy.png'))
  assert.equal(faces, 1)
  two.stop()
})

test('ComfyUI: the card is given back, and the models stay in memory for the next picture', async () => {
  const c = comfy(), freed = []
  c.finished = true
  const real = c.fetch
  const painter = openPainter({ dir: await folder(), pollMs: 2, before: async () => {}, fetch: async (url, o = {}) => {
    const p = new URL(url).pathname
    if (p === '/queue') return json({ queue_running: [], queue_pending: [] })
    if (p === '/free') { freed.push(JSON.parse(o.body)); return json({}) }
    return real(url, o)
  } })
  painter.room(cafe)
  await until(() => freed.length)
  assert.deepEqual(freed[0], { unload_models: true, free_memory: false })
  painter.stop()
})

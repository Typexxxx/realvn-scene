import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, existsSync, readFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { openPainter } from '../painter.js'

const sleep = ms => new Promise(r => setTimeout(r, ms))
async function until(cond, what = 'condition') {
  for (let i = 0; i < 600; i++) { if (cond()) return; await sleep(5) }
  assert.fail('timed out: ' + what)
}

// The picture node and ComfyUI, faked. `made` is every make body in order.
function fake() {
  const f = { made: [], calls: [], closed: false, queue: 0, busy: 0, broken: false, hold: false }
  const json = (o, status = 200) => new Response(JSON.stringify(o), { status })
  f.fetch = async (url, o = {}) => {
    if (f.closed) throw new TypeError('fetch failed')
    const u = new URL(url), p = u.pathname, body = o.body ? JSON.parse(o.body) : null
    f.calls.push(`${o.method || 'GET'} ${p}${u.search}`)
    if (p === '/queue') return json({ queue_running: Array(f.queue).fill(0), queue_pending: [] })
    if (p === '/scene-memory/writer/make') {
      if (f.busy-- > 0) return new Response('busy', { status: 409 })
      if (f.broken) return new Response('no', { status: 400 })
      f.made.push(body)
      return json({ recipe_id: 'r' + f.made.length })
    }
    if (p.endsWith('/cutout')) return json({ image: 'cut.png' })
    if (p.endsWith('/render') || p.endsWith('/face')) {
      if (o.method === 'POST') return json({}, 202)
      return json(f.hold ? { state: 'running' } : { state: 'complete', images: ['sub/pic.png'] })
    }
    if (p === '/view') return new Response('PNG ' + u.searchParams.get('filename'))
    return new Response('?', { status: 404 })
  }
  return f
}

function open(f, ready = []) {
  const dir = mkdtempSync(join(tmpdir(), 'paint-'))
  const p = openPainter({ dir, fetch: f.fetch, comfy: 'http://127.0.0.1:8188', onReady: x => ready.push(x), pollMs: 5, retryMs: 10 })
  return { p, dir, ready }
}

const cafe = { place: 'Blue Cup', kind: 'cafe', look: 'small warm cafe', genre: 'modern', time: 'evening' }
const mia = { name: 'Mia', age: 24, look: 'red hair, green eyes' }

test('a room is queued, painted empty and wide, then returned', async () => {
  const f = fake(), { p, ready } = open(f)
  assert.equal(p.room(cafe), null)
  await until(() => ready.length === 1)
  assert.match(f.made[0].idea, /small warm cafe at evening/)
  assert.match(f.made[0].idea, /No people at all/)
  assert.equal(f.made[0].tier, 'quick')
  assert.match(f.made[0].request_id, /^[0-9a-f]{32}$/)
  assert.deepEqual(f.made[0].render_selection.render_settings, { width: 1216, height: 832 })
  const path = p.room(cafe)
  assert.equal(path, ready[0].path)
  assert.equal(readFileSync(path, 'utf8'), 'PNG pic.png')
  assert.ok(f.calls.includes('GET /view?filename=pic.png&subfolder=sub&type=output'))
  p.stop()
})

test('two cafes and two times of day are different pictures; the library stands in meanwhile', async () => {
  const f = fake(), { p, ready } = open(f)
  p.room(cafe)
  await until(() => ready.length === 1)
  const other = { ...cafe, place: 'Kiara\'s', look: 'dark wood, blue neon' }
  assert.equal(p.room(other), ready[0].path)              // stands in
  await until(() => ready.length === 2)
  assert.notEqual(p.room(other), ready[0].path)
  assert.equal(p.room(cafe), ready[0].path)               // the first cafe keeps its own
  assert.equal(p.room({ ...cafe, time: 'late at night' }), ready[0].path)
  await until(() => ready.length === 3)
  assert.equal(p.room({ ...cafe, time: 'night' }), ready[2].path)
  p.stop()
})

test('a place nobody described takes what the library has and paints nothing', async () => {
  const f = fake(), { p, ready } = open(f)
  p.ahead([{ kind: 'cafe', genre: 'modern', time: 'evening' }])
  await until(() => ready.length === 1)
  assert.equal(p.room({ place: 'some cafe', kind: 'cafe', genre: 'modern', time: 'evening' }), ready[0].path)
  assert.equal(p.state().waiting, 0)
  assert.equal(p.state().painting, null)
  p.stop()
})

test('a sprite is painted, cut out, and its mood repaints the face', async () => {
  const f = fake(), { p, ready } = open(f)
  assert.equal(p.sprite({ person: mia, outfit: 'blue dress', mood: 'neutral' }), null)
  await until(() => ready.length === 1)
  assert.match(f.made[0].idea, /^Mia: red hair, green eyes\n\nMia stands alone, full body/)
  assert.match(f.made[0].idea, /Wearing: Mia: blue dress/)
  assert.deepEqual(f.made[0].card_looks, { Mia: 'Mia: red hair, green eyes' })
  assert.equal(readFileSync(ready[0].path, 'utf8'), 'PNG cut.png')
  // until the face is there, the base pose stands in
  assert.equal(p.sprite({ person: mia, outfit: 'blue dress', mood: 'joy' }), ready[0].path)
  await until(() => ready.length === 2)
  assert.ok(f.calls.includes('POST /scene-memory/writer/recipes/r1/face'))
  assert.ok(f.calls.includes('POST /scene-memory/writer/recipes/r1/cutout?expression=joy'))
  assert.equal(p.sprite({ person: mia, outfit: 'blue dress', mood: 'joy' }), ready[1].path)
  assert.notEqual(ready[1].path, ready[0].path)
  assert.equal(f.made.length, 1)
  p.stop()
})

test('a child is never painted', async () => {
  const f = fake(), { p } = open(f)
  assert.equal(p.sprite({ person: mia, mood: 'joy', child: true }), null)
  assert.equal(p.sprite({ person: { ...mia, child: true } }), null)
  assert.equal(p.sprite({ person: { ...mia, age: 12 } }), null)
  p.ahead([{ person: mia, child: true }])
  await sleep(40)
  assert.deepEqual(f.calls, [])
  assert.equal(p.state().waiting, 0)
  p.stop()
})

test('order: the room on screen, then people present, then guesses; one at a time', async () => {
  const f = fake(), { p, ready } = open(f)
  f.closed = true
  p.ahead([{ kind: 'park', look: 'green park', genre: 'modern' }])
  p.sprite({ person: mia })
  p.room(cafe)
  f.closed = false
  await until(() => ready.length === 3)
  assert.match(f.made[0].idea, /cafe/)
  assert.match(f.made[1].idea, /Mia/)
  assert.match(f.made[2].idea, /park/)
  p.stop()
})

test('a real job does not stop a running guess, it goes next', async () => {
  const f = fake(), { p, ready } = open(f)
  f.hold = true
  p.ahead([{ kind: 'park', genre: 'modern' }, { kind: 'bar', genre: 'modern' }])
  await until(() => f.made.length === 1)
  p.room(cafe)
  p.room({ kind: 'park', genre: 'modern' })  // the one already being painted is not queued twice
  f.hold = false
  await until(() => ready.length === 3)
  assert.deepEqual(f.made.map(m => /park|bar|cafe/.exec(m.idea)[0]), ['park', 'cafe', 'bar'])
  p.stop()
})

test('a guess never starts while ComfyUI is busy, a real job does', async () => {
  const f = fake(), { p, ready } = open(f)
  f.queue = 1
  p.ahead([{ kind: 'park', genre: 'modern' }])
  await sleep(50)
  assert.equal(f.made.length, 0)
  p.room(cafe)
  await until(() => ready.length === 1)
  assert.match(f.made[0].idea, /cafe/)
  await sleep(30)
  assert.equal(f.made.length, 1)
  f.queue = 0
  await until(() => ready.length === 2)
  p.stop()
})

test('a newer ahead replaces the guesses not yet started', async () => {
  const f = fake(), { p, ready } = open(f)
  f.queue = 1
  p.ahead([{ kind: 'park', genre: 'modern' }])
  p.ahead([{ kind: 'bar', genre: 'modern' }])
  assert.equal(p.state().waiting, 1)
  f.queue = 0
  await until(() => ready.length === 1)
  assert.match(f.made[0].idea, /bar/)
  p.stop()
})

test('ComfyUI closed, then back: nothing is lost', async () => {
  const f = fake(), { p, ready } = open(f)
  f.closed = true
  assert.equal(p.room(cafe), null)
  await until(() => p.state().comfy === 'closed')
  assert.equal(p.state().waiting, 1)
  f.closed = false
  await until(() => ready.length === 1)
  assert.equal(p.state().comfy, 'ok')
  p.stop()
})

test('closed in the middle of a render: the same request is sent again', async () => {
  const f = fake(), { p, ready } = open(f)
  f.hold = true
  p.room(cafe)
  await until(() => f.made.length === 1)
  f.closed = true
  await until(() => p.state().comfy === 'closed')
  f.closed = false; f.hold = false
  await until(() => ready.length === 1)
  assert.equal(f.made.at(-1).request_id, f.made[0].request_id)
  p.stop()
})

test('a busy node is waited for; a refused job is dropped and not retried at once', async () => {
  const f = fake(), { p, ready } = open(f)
  f.busy = 2
  p.room(cafe)
  await until(() => ready.length === 1)
  f.broken = true
  p.room({ ...cafe, kind: 'bar' })
  await until(() => p.state().waiting === 0 && !p.state().painting)
  const n = f.calls.length
  assert.equal(p.room({ ...cafe, kind: 'bar' }), null)
  await sleep(30)
  assert.equal(f.calls.length, n)
  p.stop()
})

test('stop drops everything', async () => {
  const f = fake(), { p, dir } = open(f)
  f.hold = true
  p.room(cafe)
  await until(() => f.made.length === 1)
  p.stop()
  f.hold = false
  await sleep(30)
  assert.equal(p.state().waiting, 0)
  assert.equal(p.room({ ...cafe, kind: 'bar' }), null)
  await sleep(20)
  assert.equal(f.made.length, 1)
  assert.ok(!existsSync(join(dir, 'rooms')))
})


const moment = { id: 's1', person: mia, place: 'Blue Cup', look: 'small warm cafe', genre: 'modern', time: 'evening', situation: 'Mia wipes the counter and looks up at you.' }

test('a scene is a wide full-quality story illustration, kept in scenes/', async () => {
  const f = fake(), { p, dir, ready } = open(f)
  assert.equal(p.scene(moment), null)
  await until(() => ready.length === 1)
  const made = f.made[0]
  assert.equal(made.tier, 'quick')
  assert.deepEqual(made.render_selection.render_settings, { width: 1216, height: 832 })
  assert.deepEqual(made.card_looks, { Mia: 'Mia: red hair, green eyes' })
  assert.match(made.idea, /^Mia: red hair, green eyes\n/)
  assert.match(made.idea, /Mia stands .*foreground.*Blue Cup/)
  assert.match(made.idea, /small warm cafe/)
  assert.match(made.idea, /wipes the counter/)
  assert.match(made.idea, /Everyone is dressed as the story says/)
  assert.match(made.idea, /story illustration, not an erotic picture/)
  assert.equal(ready[0].type, 'scene')
  assert.equal(ready[0].id, 's1')
  assert.equal(dirname(ready[0].path), join(dir, 'scenes'))
  assert.equal(readFileSync(ready[0].path, 'utf8'), 'PNG pic.png')  // no cut-out
  assert.equal(p.scene(moment), ready[0].path)
  assert.equal(f.made.length, 1)
  p.stop()
})

test('a scene goes before every other job', async () => {
  const f = fake(), { p, ready } = open(f)
  f.closed = true
  p.sprite({ person: mia })
  p.room(cafe)
  p.scene(moment)
  f.closed = false
  await until(() => ready.length === 3)
  assert.deepEqual(ready.map(r => r.type), ['scene', 'room', 'sprite'])
  p.stop()
})

test('a scene with a child, or with somebody underage in it, is never painted', async () => {
  const f = fake(), { p } = open(f)
  assert.equal(p.scene({ ...moment, child: true }), null)
  assert.equal(p.scene({ ...moment, person: { ...mia, child: true } }), null)
  assert.equal(p.scene({ ...moment, person: { ...mia, age: 15 } }), null)
  assert.equal(p.scene({ ...moment, situation: 'Her brother, a 10 year old, waits.' }), null)
  await sleep(40)
  assert.deepEqual(f.calls, [])
  assert.equal(p.state().waiting, 0)
  p.stop()
})

test('a guess waits until it is calm, a real room does not', async () => {
  const f = fake(), said = []
  let quiet = false
  const p = openPainter({ dir: mkdtempSync(join(tmpdir(), 'paint-')), fetch: f.fetch, pollMs: 1, retryMs: 5, before: async () => { said.push('before') }, after: () => said.push('after'), calm: () => quiet })
  p.ahead([{ kind: 'park', genre: 'modern' }, { kind: 'pier', genre: 'modern' }])
  await sleep(40)
  assert.equal(f.made.length, 0)
  p.room({ place: 'Cafe', kind: 'cafe', genre: 'modern', time: 'noon' })
  await until(() => said.includes('after'))
  assert.equal(f.made.length, 2)   // the room, and one guess along with it
  quiet = true
  await until(() => f.made.length === 3)
  p.stop()
})

test('the card: before() ahead of the first job, after() when nothing is left, and not held while ComfyUI is closed', async () => {
  const f = fake(), ready = [], said = []
  const dir = mkdtempSync(join(tmpdir(), 'paint-'))
  const p = openPainter({ dir, fetch: f.fetch, onReady: x => ready.push(x), pollMs: 5, retryMs: 10,
    before: async () => { await sleep(5); said.push(`before ${f.made.length}`) }, after: () => said.push(`after ${f.made.length}`) })
  p.room(cafe)
  p.room({ ...cafe, time: 'night' })
  await until(() => said.length === 2)
  assert.deepEqual(said, ['before 0', 'after 2'])
  f.closed = true
  p.sprite({ person: mia })
  await sleep(40)
  assert.equal(said.length, 2, 'nothing is taken for a ComfyUI that is not there')
  f.closed = false
  await until(() => said.length === 4)
  p.stop()
})

// A node that also takes finished prompts: `planned` is every plan-recipe body in order.
function planning(f, refuse = () => null) {
  const inner = f.fetch
  f.planned = []
  f.fetch = async (url, o = {}) => {
    const p = new URL(url).pathname
    if (!f.closed && p.endsWith('/model-catalog')) return new Response(JSON.stringify({ profiles: [
      { id: 'other', checkpoint: 'x.safetensors', modality: 'image', enabled: true }, { id: 'plain', checkpoint: 'anima-base-v1.0.safetensors', modality: 'image', enabled: true }] }))
    if (!f.closed && p.endsWith('/plan-recipe')) {
      const body = JSON.parse(o.body), no = refuse(body)
      if (no) return new Response('no', { status: no })
      f.planned.push(body)
      return new Response(JSON.stringify({ id: 'p' + f.planned.length }))
    }
    return inner(url, o)
  }
  return f
}
test('rooms and people are described without the node\'s writer; a place keeps its seed at every hour', async () => {
  const f = planning(fake()), { p, ready } = open(f)
  p.room(cafe); p.room({ ...cafe, time: 'late night' }); p.sprite({ person: { ...mia, gender: 'female' } })
  await until(() => ready.length === 3)
  assert.equal(f.made.length, 0)
  const [night, evening, her] = f.planned
  assert.equal(night.seed, evening.seed)
  assert.equal(night.writer_profile, 'plain')
  assert.match(night.scene, /no humans.*cafe, indoors, small warm cafe, late night/)
  assert.match(her.scene, /1girl, solo, adult woman, 24 years old, mia, red hair, green eyes/)
  assert.deepEqual(her.render_settings, { width: 832, height: 1216 })
  assert.equal(JSON.parse(readFileSync(ready[2].path + '.json', 'utf8')).recipe, 'p3')
  p.stop()
})
test('a LoRA that is not here is left out; a node that refuses gets the idea instead', async () => {
  const f = planning(fake(), b => b.adapters.length ? 400 : null), a = open(f)
  a.p.room(cafe)
  await until(() => a.ready.length === 1)
  assert.deepEqual(f.planned[0].adapters, [])
  a.p.stop()
  const g = planning(fake(), () => 500), b = open(g)
  b.p.room(cafe)
  await until(() => b.ready.length === 1)
  assert.equal(g.made.length, 1)
  b.p.stop()
})
test('somebody of unknown gender, or who reads as young, goes the long way', async () => {
  const f = planning(fake()), { p, ready } = open(f)
  p.sprite({ person: mia }); p.sprite({ person: { name: 'Ann', age: 20, look: 'looks like a little girl', gender: 'female' } })
  await until(() => ready.length === 2)
  assert.equal(f.planned.length, 0)
  p.stop()
})
test('one guess rides along with a picture that was needed, the next one waits', async () => {
  const f = fake(), ready = []
  const p = openPainter({ dir: mkdtempSync(join(tmpdir(), 'paint-')), fetch: f.fetch, pollMs: 1, retryMs: 5, onReady: x => ready.push(x.place), calm: () => false, before: async () => {} })
  p.ahead([{ ...cafe, place: 'A', look: 'a' }, { ...cafe, place: 'B', look: 'b' }])
  await sleep(40)
  assert.deepEqual(ready, [])
  p.room({ ...cafe, place: 'C', look: 'c' })
  await until(() => ready.length === 2)
  await sleep(60)
  assert.deepEqual(ready, ['C', 'A'])
  p.stop()
})

test('the big chapter picture gets the model and LoRAs of rooms and sprites', async () => {
  const f = fake()
  const plain = f.fetch
  f.fetch = async (url, o) => new URL(url).pathname.endsWith('/model-catalog')
    ? new Response(JSON.stringify({ profiles: [{ id: 'base', enabled: true, modality: 'image', checkpoint: 'anima-base-v1.safetensors' }] }))
    : plain(url, o)
  const ready = []
  const { p } = open(f, ready)
  p.scene(moment)
  await until(() => f.made.length, 'a make')
  const body = f.made[0]
  assert.equal(body.tier, 'full')
  assert.equal(body.render_selection.writer_profile, 'base')
  assert.equal(body.render_selection.stages.refine, false)
  assert.equal(body.look_lock.loras.length, 2)
  p.stop()
})

test('state says what is being painted', async () => {
  const f = fake()
  f.hold = true
  let started = 0
  const p = openPainter({ dir: mkdtempSync(join(tmpdir(), 'p-')), fetch: f.fetch, pollMs: 5, retryMs: 5, onStart: () => started++ })
  p.room(cafe)
  p.sprite({ person: mia })
  await until(() => started, 'start')
  assert.deepEqual([p.state().painting, p.state().name, p.state().waiting], ['room', 'Blue Cup', 1])
  p.stop()
})

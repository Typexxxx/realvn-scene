// Online picture services: what is sent, what comes back, and what a failure means. No real service is called.
import test from 'node:test'
import assert from 'node:assert/strict'
import { mkdtemp, readFile } from 'node:fs/promises'
import { existsSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { paintOnline, PictureError, SERVICES } from '../images.js'
import { openPainter } from '../painter.js'
import { openVn } from '../../shell/library.js'

const PNG = Buffer.from('\x89PNG a picture', 'latin1')
const b64 = PNG.toString('base64')
const service = answer => {
  const sent = []
  const fetch = async (url, o = {}) => { sent.push({ url, auth: o.headers?.authorization, body: o.body && JSON.parse(o.body) }); return answer(url, sent.length) }
  return { sent, fetch }
}
const json = (value, status = 200) => new Response(JSON.stringify(value), { status })
const ask = { prompt: 'a lighthouse', negative: 'blurry', width: 832, height: 1216, adult: false }

test('OpenRouter: its images address, a shape by ratio, the picture from base64 or from a link', async () => {
  const one = service(() => json({ data: [{ b64_json: b64 }] }))
  assert.deepEqual(await paintOnline({ service: 'openrouter', key: 'K' }, ask, one), PNG)
  assert.deepEqual(one.sent[0], { url: 'https://openrouter.ai/api/v1/images', auth: 'Bearer K', body: { model: SERVICES.openrouter.model, prompt: 'a lighthouse', aspect_ratio: '2:3' } })
  const linked = service((url, n) => n === 1 ? json({ data: [{ url: 'https://files.example/x.png' }] }) : new Response(PNG))
  assert.deepEqual(await paintOnline({ service: 'openrouter', key: 'K' }, ask, linked), PNG)
  assert.deepEqual([linked.sent[1].url, linked.sent[1].auth], ['https://files.example/x.png', undefined])
})

test('any OpenAI-style address', async () => {
  const one = service(() => json({ data: [{ b64_json: b64 }] }))
  await paintOnline({ service: 'openai', url: 'http://127.0.0.1:9000/v1/', model: 'm' }, { ...ask, width: 1216, height: 832 }, one)
  assert.deepEqual(one.sent[0], { url: 'http://127.0.0.1:9000/v1/images/generations', auth: undefined, body: { model: 'm', prompt: 'a lighthouse', n: 1, size: '1536x1024' } })
})

test('Venice: safe mode is off only for adult pictures', async () => {
  const one = service(() => json({ images: [b64] }))
  assert.deepEqual(await paintOnline({ service: 'venice', key: 'K', model: 'v' }, ask, one), PNG)
  await paintOnline({ service: 'venice', key: 'K', model: 'v' }, { ...ask, adult: true }, one)
  assert.equal(one.sent[0].url, 'https://api.venice.ai/api/v1/image/generate')
  assert.deepEqual(one.sent.map(x => x.body.safe_mode), [true, false])
  assert.deepEqual([one.sent[0].body.negative_prompt, one.sent[0].body.width, one.sent[0].body.height], ['blurry', 832, 1216])
})

test('what a failure means', async () => {
  const why = async (answer) => (await paintOnline({ service: 'openrouter', key: 'K' }, ask, service(answer)).catch(e => e))
  for (const [status, kind] of [[401, 'key'], [402, 'key'], [429, 'busy'], [503, 'busy'], [400, 'failed'], [500, 'failed']])
    assert.equal((await why(() => json({}, status))).kind, kind, String(status))
  assert.equal((await why(() => { throw new TypeError('no network') })).kind, 'closed')
  assert.equal((await why(() => json({ data: [] }))).kind, 'failed')
  assert.ok((await why(() => json({}, 401))) instanceof PictureError)
})

// The painter in front of an online service.
const adult = { name: 'Ada', age: 34, gender: 'female', look: 'short brown hair, yellow raincoat' }
const online = async (answer, more = {}) => {
  const dir = await mkdtemp(join(tmpdir(), 'on-')), at = service(answer), ready = []
  const painter = openPainter({ dir, fetch: at.fetch, retryMs: 5, online: { service: 'venice', key: 'K', ...more }, onReady: x => ready.push(x) })
  return { dir, painter, ready, sent: at.sent }
}
const until = async fn => { for (let i = 0; i < 300; i++) { if (fn()) return; await new Promise(r => setTimeout(r, 10)) } assert.fail('timed out') }
const settle = () => new Promise(r => setTimeout(r, 40))
const good = () => json({ images: [b64] })

test('online: a person is one soft-edged portrait, a room has nobody in it', async () => {
  const { painter, ready, sent, dir } = await online(good)
  painter.sprite({ person: adult, child: false })
  painter.room({ place: 'Lantern Room', kind: 'attic', look: 'brass lamp', genre: 'mystery', time: 'evening' })
  await until(() => ready.length === 2)
  const file = painter.sprite({ person: adult, mood: 'joy', child: false })
  assert.ok(file.startsWith(join(dir, 'portraits')) && existsSync(file))
  assert.deepEqual(await readFile(file), PNG)
  await settle()
  assert.equal(sent.length, 2)                                  // no face variants: each would be paid for
  assert.match(sent.find(x => /no humans/.test(x.body.prompt)).body.prompt, /attic/)
  painter.stop()
})

test('online: nothing is painted on a guess', async () => {
  const { painter, sent } = await online(good)
  painter.ahead([{ kind: 'cafe', place: 'cafe', genre: 'x', time: '' }, { person: adult, child: false }])
  await settle()
  assert.equal(sent.length, 0)
  painter.stop()
})

test('online: nobody without a stated adult age, and nothing that reads young or school', async () => {
  const { painter, sent } = await online(good, { adult: true })
  const { age, ...ageless } = adult
  for (const person of [ageless, { ...adult, age: 17 }, { ...adult, look: 'school uniform' }, { ...adult, role: 'a teenage runaway' }, { ...adult, look: 'looks like a little girl' }]) {
    assert.equal(painter.sprite({ person, child: false }), null)
    assert.equal(painter.scene({ id: 'a', person, place: 'pier', situation: 'waiting' }) || null, null)
  }
  assert.equal(painter.sprite({ person: adult, outfit: 'gym class uniform from school', child: false }), null)
  assert.equal(painter.sprite({ person: adult, child: true }), null)
  assert.equal(painter.scene({ id: 'b', person: adult, place: 'the school yard', situation: 'waiting' }) || null, null)
  await settle()
  assert.equal(sent.length, 0)
  painter.stop()
})

test('online: minors stay in the list of what to avoid, adult or not; "safe" goes only when adult is on', async () => {
  for (const adultOn of [false, true]) {
    const { painter, sent, ready } = await online(good, { adult: adultOn })
    painter.scene({ id: 'c', person: adult, place: 'pier', situation: 'she watches the tide' })
    await until(() => ready.length === 1)
    assert.match(sent[0].body.negative_prompt, /child/)
    assert.equal(/\bsafe\b/.test(sent[0].body.prompt), !adultOn)
    assert.equal(sent[0].body.safe_mode, !adultOn)
    painter.stop()
  }
})

test('online: a bad key is said once and the picture is not waited for', async () => {
  let told = 0
  const dir = await mkdtemp(join(tmpdir(), 'on-'))
  const painter = openPainter({ dir, fetch: service(() => json({}, 401)).fetch, online: { service: 'venice', key: 'bad' }, onTrouble: () => told++ })
  const big = { id: 'd', person: adult, place: 'pier', situation: 'waiting' }
  painter.scene(big)
  await until(() => told)
  assert.deepEqual([painter.scene(big), painter.state().comfy], [false, 'key'])
  painter.stop()
})

test('RunPod: a ComfyUI workflow to your endpoint, waited for, and the key stays at RunPod', async () => {
  const one = service((url, n) => n === 1 ? json({ id: 'j1', status: 'IN_QUEUE' }) : json({ id: 'j1', status: 'COMPLETED', output: { images: [{ type: 'base64', data: b64 }] } }))
  assert.deepEqual(await paintOnline({ service: 'runpod', key: 'K', url: 'https://api.runpod.ai/v2/abc123/openai/v1', model: 'anime.safetensors' }, ask, { ...one, pollMs: 1 }), PNG)
  assert.deepEqual(one.sent.map(x => [x.url, x.auth]), [['https://api.runpod.ai/v2/abc123/run', 'Bearer K'], ['https://api.runpod.ai/v2/abc123/status/j1', 'Bearer K']])
  const graph = one.sent[0].body.input.workflow
  assert.deepEqual([graph[4].inputs.ckpt_name, graph[6].inputs.text, graph[7].inputs.text, graph[5].inputs.width], ['anime.safetensors', 'a lighthouse', 'blurry', 832])

  const linked = service((url, n) => n === 1 ? json({ status: 'COMPLETED', output: { images: [{ type: 's3_url', data: 'https://bucket.example/a.png' }] } }) : new Response(PNG))
  assert.deepEqual(await paintOnline({ service: 'runpod', key: 'K', url: 'abc123' }, ask, linked), PNG)
  assert.equal(linked.sent[1].auth, undefined)

  const elsewhere = service(() => json({}))
  await assert.rejects(paintOnline({ service: 'runpod', key: 'K', url: 'https://somewhere.example/v2/abc' }, ask, elsewhere), PictureError)
  await assert.rejects(paintOnline({ service: 'runpod', key: 'K', url: 'abc123' }, ask, service(() => json({ status: 'FAILED' }))), PictureError)
  assert.equal(elsewhere.sent.length, 0)
})

test('online: the name of the person is never sent', async () => {
  const { painter, sent, ready } = await online(good, { adult: true })
  painter.sprite({ person: { ...adult, name: 'Ada Quill' }, child: false })
  painter.scene({ id: 'n', person: { ...adult, name: 'Ada Quill' }, place: 'pier', situation: 'Ada watches the tide while Ada Quill hums' })
  await until(() => ready.length === 2)
  for (const x of sent) assert.doesNotMatch(x.body.prompt, /ada|quill/i)
  assert.match(sent.find(x => /tide/.test(x.body.prompt)).body.prompt, /she watches the tide while she hums/)
  painter.stop()
})

test('the settings: a key of your own per service, locked, never the bridge\'s, never moved to another address', async () => {
  const data = await mkdtemp(join(tmpdir(), 'set-'))
  const lock = { encrypt: t => `locked:${t}`, decrypt: t => t.replace(/^locked:/, '') }
  const vn = openVn({ data, lock, config: { openrouter_key: 'BRIDGE' } })
  const now = async () => (await vn.settings()).pictures
  assert.equal((await now()).service, 'comfy')
  assert.equal((await now()).services.openrouter.key, false)          // the bridge's key does not pay for pictures
  await vn.setSettings({ pictures: { service: 'venice', adult: true, key: ' V ' } })
  assert.deepEqual([(await now()).service, (await now()).adult, (await now()).services.venice.key, (await now()).services.runpod.key], ['venice', true, true, false])
  assert.doesNotMatch(JSON.stringify(await vn.settings()), /"V"|locked:/)

  await vn.setSettings({ write: { url: 'https://api.runpod.ai/v2/abc/openai/v1', model: 'm', key: 'R' } })
  assert.deepEqual([(await now()).services.runpod.key, (await now()).services.runpod.shared, (await now()).services.openrouter.key], [true, true, false])

  await vn.setSettings({ pictures: { service: 'openai', url: 'https://one.example/v1', key: 'O' } })
  await vn.setSettings({ pictures: { url: 'https://two.example/v1' } })
  assert.equal((await now()).services.openai.key, false)
  await vn.setSettings({ pictures: { forget: 'venice' } })
  assert.deepEqual([(await now()).services.venice.key, (await now()).service], [false, 'openai'])
  vn.close()
})

test('online: a room or a genre that reads young or school is not sent either', async () => {
  const { painter, sent } = await online(good, { adult: true })
  painter.room({ place: 'classroom', kind: 'school classroom', look: '', genre: 'drama', time: '' })
  painter.room({ place: 'den', kind: 'bedroom', look: 'a child\'s toys everywhere', genre: 'drama', time: '' })
  painter.room({ place: 'pier', kind: 'pier', look: '', genre: 'high school romance', time: '' })
  assert.equal(painter.scene({ id: 'g', person: adult, place: 'pier', genre: 'high school romance', situation: 'waiting' }) || null, null)
  await settle()
  assert.equal(sent.length, 0)
  painter.stop()
})

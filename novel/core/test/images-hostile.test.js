// Replies a real service could send that must not be saved as a picture or ordered (paid) twice.
import test from 'node:test'
import assert from 'node:assert/strict'
import { mkdtemp, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { paintOnline } from '../images.js'
import { openPainter } from '../painter.js'

const json = (v, status = 200) => new Response(JSON.stringify(v), { status })
const ask = () => ({ prompt: 'a lighthouse', negative: 'blurry', width: 832, height: 1216 })
const venice = { service: 'venice', key: 'K' }, router = { service: 'openrouter', key: 'K' }
const PNG = Buffer.from('\x89PNG\r\n a picture', 'latin1')

test('what is not a picture is never handed back as one', async () => {
  for (const body of ['<html>502 Bad Gateway</html>', '{"error":"expired"}', '']) {
    const e = await paintOnline(router, ask(), { fetch: async (u, o) => o.method === 'POST' ? json({ data: [{ url: 'https://f.example/x.png' }] }) : new Response(body) }).catch(e => e)
    assert.equal(e.again, false, body)
  }
  const e = await paintOnline(venice, ask(), { fetch: async () => json({ images: [Buffer.from('<html>').toString('base64')] }) }).catch(e => e)
  assert.equal(e.again, false)
})

test('a paid picture whose link fails, or a reply of null, is not ordered again', async () => {
  for (const status of [404, 500, 401]) {
    const e = await paintOnline(router, ask(), { fetch: async (u, o) => o.method === 'POST' ? json({ data: [{ url: 'https://f.example/x.png' }] }) : json({}, status) }).catch(e => e)
    assert.deepEqual([e.again, e.kind], [false, 'failed'], String(status))
  }
  for (const service of ['venice', 'openrouter']) {
    const e = await paintOnline({ service, key: 'K' }, ask(), { fetch: async () => json(null) }).catch(e => e)
    assert.equal(e.again, false, service)
  }
})

test('a RunPod job given up on is not ordered again by itself', async () => {
  const e = await paintOnline({ service: 'runpod', key: 'K', url: 'abc' }, ask(), { fetch: async () => json({ id: 'j', status: 'IN_QUEUE' }), limitMs: 0 }).catch(e => e)
  assert.equal(e.again, false)
})

test('a paid picture that cannot be written to disk is not ordered again', async t => {
  const dir = await mkdtemp(join(tmpdir(), 'hostile-'))
  await writeFile(join(dir, 'scenes'), 'in the way')
  let sent = 0, told = 0
  const painter = openPainter({ dir, online: venice, onTrouble: () => told++, fetch: async () => { sent++; return json({ images: [PNG.toString('base64')] }) } })
  const big = { id: 'd', person: { name: 'Ada', age: 34, gender: 'female', look: 'raincoat' }, place: 'pier', situation: 'waiting' }
  painter.scene(big)
  for (let i = 0; i < 200 && !told; i++) await new Promise(r => setTimeout(r, 10))
  const later = Date.now() + 3_600_000
  t.mock.method(Date, 'now', () => later)
  assert.equal(painter.scene(big), false)
  await new Promise(r => setTimeout(r, 40))
  assert.equal(sent, 1)
  painter.stop()
})

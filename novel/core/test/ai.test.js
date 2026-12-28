import test from 'node:test'
import assert from 'node:assert/strict'
import { ask, askAll, AiError } from '../ai.js'

const AI = { url: 'http://x/v1/', key: 'SECRET', model: 'm', temperature: 0.8, maxTokens: 100 }
const sse = t => `data: ${JSON.stringify({ choices: [{ delta: { content: t } }] })}\n\n`
const stream = (chunks, fail) => new Response(new ReadableStream({
  pull(c) {
    if (chunks.length) c.enqueue(new TextEncoder().encode(chunks.shift()))
    else if (fail) c.error(new TypeError('terminated'))
    else c.close()
  }
}))
const fake = (...replies) => {
  const calls = []
  const f = async (url, init) => {
    calls.push({ url, init })
    const r = replies.length > 1 ? replies.shift() : replies[0]
    if (r instanceof Error) throw r
    return r()
  }
  f.calls = calls
  return f
}
const status = n => () => new Response('{"error":"SECRET"}', { status: n })
const run = f => askAll(AI, [{ role: 'user', content: 'hi' }], { fetch: f, retryMs: 0 })

test('streams text split anywhere, and sends the request', async () => {
  const all = sse('Hel') + ': keep-alive\n\n' + sse('lo') + 'data: [DONE]\n\n'
  const f = fake(() => stream([all.slice(0, 11), all.slice(11, 60), all.slice(60)]))
  assert.equal(await run(f), 'Hello')
  assert.equal(f.calls[0].url, 'http://x/v1/chat/completions')
  assert.equal(f.calls[0].init.headers.authorization, 'Bearer SECRET')
  const body = JSON.parse(f.calls[0].init.body)
  assert.deepEqual([body.model, body.stream, body.max_tokens, body.temperature], ['m', true, 100, 0.8])
})

for (const [code, kind, calls] of [[401, 'key', 1], [402, 'money', 1], [403, 'refused', 1], [429, 'busy', 2], [503, 'busy', 2], [404, 'broken', 1]])
  test(`${code} is ${kind}`, async () => {
    const f = fake(status(code))
    await assert.rejects(run(f), e => e instanceof AiError && e.kind === kind && e.message.length > 10 && !e.message.includes('SECRET'))
    assert.equal(f.calls.length, calls)
  })

test('no connection: one retry, then offline', async () => {
  const f = fake(new TypeError('fetch failed'))
  await assert.rejects(run(f), { kind: 'offline' })
  assert.equal(f.calls.length, 2)
})

test('the retry can succeed', async () => {
  assert.equal(await run(fake(status(429), () => stream([sse('ok')]))), 'ok')
})

test('a connection lost after text is not retried', async () => {
  const f = fake(() => stream([sse('a')], true))
  const got = []
  await assert.rejects(async () => { for await (const t of ask(AI, [], { fetch: f, retryMs: 0 })) got.push(t) }, { kind: 'offline' })
  assert.deepEqual(got, ['a'])
  assert.equal(f.calls.length, 1)
})

test('a server that never answers is offline', async () => {
  const f = (url, { signal }) => new Promise((_, no) => signal.addEventListener('abort', () => no(signal.reason)))
  await assert.rejects(askAll(AI, [], { fetch: f, retryMs: 0, idleMs: 20 }), { kind: 'offline' })
})

test('the player stopping it is not an AiError', async () => {
  const stop = new AbortController()
  const f = (url, { signal }) => new Promise((_, no) => { signal.addEventListener('abort', () => no(signal.reason)); stop.abort() })
  await assert.rejects(askAll(AI, [], { fetch: f, signal: stop.signal }), { name: 'AbortError' })
})

test('an error inside the stream, and a filtered answer', async () => {
  await assert.rejects(run(fake(() => stream(['data: {"error":{"message":"x"}}\n\n']))), { kind: 'broken' })
  await assert.rejects(run(fake(() => stream(['data: {"choices":[{"delta":{},"finish_reason":"content_filter"}]}\n\n']))), { kind: 'refused' })
})

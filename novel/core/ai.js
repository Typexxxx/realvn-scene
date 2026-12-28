// Streamed chat completions from any OpenAI-compatible address. The messages of AiError are shown to the player.
import { setTimeout as sleep } from 'node:timers/promises'

const SAY = {
  key: 'The AI service did not accept your key. Check it in the settings.',
  money: 'Your AI account is out of credit.',
  busy: 'The AI is busy right now. Try again in a moment.',
  offline: 'Could not reach the AI, or the connection was lost. Check your internet and try again.',
  refused: 'The AI would not write this. Try saying it another way.',
  broken: 'The AI sent something that could not be read. Try again.'
}

export class AiError extends Error {
  constructor(kind) {
    super(SAY[kind])
    this.name = 'AiError'
    this.kind = kind
  }
}

const kindOf = status => status === 401 ? 'key' : status === 402 ? 'money' : status === 403 ? 'refused'
  : status === 408 || status === 429 || status >= 500 ? 'busy' : 'broken'

async function* once(ai, messages, { signal, fetch, idleMs }) {
  // A sleeping RunPod endpoint takes minutes to load its model before the first word.
  if (ai.url.includes('api.runpod.ai')) idleMs = Math.max(idleMs, 300_000)
  // The time limit is on silence, not on the whole answer.
  const idle = new AbortController()
  let timer
  const arm = () => { clearTimeout(timer); timer = setTimeout(() => idle.abort(), idleMs) }
  arm()
  try {
    const base = ai.url.replace(/\/+$/, '')
    const res = await fetch(base.endsWith('/chat/completions') ? base : `${base}/chat/completions`, {
      method: 'POST',
      headers: { 'content-type': 'application/json', ...(ai.key && { authorization: `Bearer ${ai.key}` }) },
      body: JSON.stringify({ model: ai.model, messages, temperature: ai.temperature, max_tokens: ai.maxTokens, stream: true,
        ...(ai.url.includes('openrouter.ai') && { reasoning: { enabled: !!ai.think } }) }),
      signal: signal ? AbortSignal.any([signal, idle.signal]) : idle.signal
    })
    if (!res.ok) throw new AiError(kindOf(res.status))
    const decoder = new TextDecoder()
    let buffer = ''
    for await (const chunk of res.body) {
      arm()
      const lines = (buffer + decoder.decode(chunk, { stream: true })).split('\n')
      buffer = lines.pop()
      for (const line of lines) {
        if (!line.startsWith('data:')) continue
        const data = line.slice(5).trim()
        if (data === '[DONE]') return
        let got
        try { got = JSON.parse(data) } catch { continue }
        if (got?.error) throw new AiError('broken')
        const choice = got?.choices?.[0]
        if (choice?.delta?.content) yield choice.delta.content
        if (choice?.finish_reason === 'content_filter') throw new AiError('refused')
      }
    }
  } catch (error) {
    signal?.throwIfAborted()
    throw error instanceof AiError ? error : new AiError('offline')
  } finally {
    clearTimeout(timer)
  }
}

export async function* ask(ai, messages, { signal, fetch = globalThis.fetch, retryMs = 1500, idleMs = 90000 } = {}) {
  for (let tries = 0; ; tries++) {
    let sent = false
    try {
      for await (const text of once(ai, messages, { signal, fetch, idleMs })) {
        sent = true
        yield text
      }
      return
    } catch (error) {
      if (sent || tries || !['busy', 'offline'].includes(error.kind)) throw error
      await sleep(retryMs, null, { signal })
    }
  }
}

export async function askAll(ai, messages, options) {
  let all = ''
  for await (const text of ask(ai, messages, options)) all += text
  return all
}

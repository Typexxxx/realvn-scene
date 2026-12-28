// Online picture services. One call makes one picture and hands back its bytes; the painter keeps them.
import { setTimeout as sleep } from 'node:timers/promises'

export const SERVICES = {
  openrouter: { url: 'https://openrouter.ai/api/v1', model: 'google/gemini-3.1-flash-image' },  // Nano Banana 2
  venice: { url: 'https://api.venice.ai/api/v1', model: 'wai-Illustrious' },                    // anime; safe mode can be off
  openai: { url: '', model: '' },                                                               // any OpenAI-style address
  // Your own serverless endpoint running runpod-workers/worker-comfyui; the model is a checkpoint file on it.
  runpod: { url: '', model: 'sd_xl_base_1.0.safetensors' },
}
/** A RunPod endpoint's address, from its ID or any of its links. Empty for anything that is not RunPod's. */
const runpod = typed => {
  const id = String(typed || '').trim().match(/^(?:https:\/\/api\.runpod\.ai\/v2\/)?([a-z0-9-]+)(?:\/.*)?$/i)?.[1]
  return id ? `https://api.runpod.ai/v2/${id}` : ''
}
/** The plainest text-to-picture workflow ComfyUI has, for any SDXL checkpoint. */
const workflow = (checkpoint, { prompt, negative, width, height }) => ({
  4: { class_type: 'CheckpointLoaderSimple', inputs: { ckpt_name: checkpoint } },
  5: { class_type: 'EmptyLatentImage', inputs: { width, height, batch_size: 1 } },
  6: { class_type: 'CLIPTextEncode', inputs: { text: prompt, clip: ['4', 1] } },
  7: { class_type: 'CLIPTextEncode', inputs: { text: negative, clip: ['4', 1] } },
  3: { class_type: 'KSampler', inputs: { seed: Math.floor(Math.random() * 2 ** 32), steps: 28, cfg: 6, sampler_name: 'euler_ancestral',
    scheduler: 'normal', denoise: 1, model: ['4', 0], positive: ['6', 0], negative: ['7', 0], latent_image: ['5', 0] } },
  8: { class_type: 'VAEDecode', inputs: { samples: ['3', 0], vae: ['4', 2] } },
  9: { class_type: 'SaveImage', inputs: { filename_prefix: 'realvn', images: ['8', 0] } },
})
const LIMIT_MS = 180_000

export class PictureError extends Error {
  /** kind: key | busy | closed | failed */
  constructor(kind, message) { super(message); this.kind = kind }
}
/** For what may be billed, or would only be refused again: not ordered again by itself. */
const never = message => Object.assign(new PictureError('failed', message), { again: false })
// The connection broke after the order was out (not: the service was never reached).
const SENT = /ECONNRESET|EPIPE|UND_ERR_SOCKET|UND_ERR_HEADERS_TIMEOUT|UND_ERR_BODY_TIMEOUT/

const kindOf = status => [401, 402].includes(status) ? 'key' : [408, 429, 502, 503, 504].includes(status) ? 'busy' : 'failed'
const bytesOf = b64 => Buffer.from(String(b64).replace(/^data:[^,]*,/, ''), 'base64')
// An error page or a note saved as .png would count as the finished picture for good.
const isPicture = b => ['89504e47', 'ffd8ff', '47494638'].some(h => b.toString('hex', 0, 4).startsWith(h)) ||
  b.toString('latin1', 0, 4) === 'RIFF' && b.toString('latin1', 8, 12) === 'WEBP'
const picture = bytes => { if (!isPicture(bytes)) throw never('The picture service sent something that is not a picture.'); return bytes }
const shape = (w, h) => w === h ? '1:1' : w < h ? '2:3' : '3:2'
const size = (w, h) => w === h ? '1024x1024' : w < h ? '1024x1536' : '1536x1024'

export async function paintOnline({ service, key, url, model }, ask, { fetch = globalThis.fetch, signal, pollMs = 2000, limitMs = 600_000, onJob } = {}) {
  const known = SERVICES[service]
  if (!known) throw new PictureError('failed', 'Unknown picture service.')
  // OpenRouter, Venice and RunPod have their own addresses: their keys never go anywhere else.
  const base = service === 'runpod' ? runpod(url) : String(known.url || url || '').replace(/\/+$/, '')
  if (!base) throw new PictureError('failed', 'The picture service has no address.')
  model ||= known.model

  async function call(address, body, { auth = true, file = false, paid = false } = {}) {
    const headers = { ...body && { 'content-type': 'application/json' }, ...auth && key && { authorization: `Bearer ${key}` } }
    const limit = AbortSignal.timeout(LIMIT_MS)
    let res
    try {
      res = await fetch(address, { method: body ? 'POST' : 'GET', headers, ...body && { body: JSON.stringify(body) }, signal: signal ? AbortSignal.any([signal, limit]) : limit })
      if (res.ok) return file ? Buffer.from(await res.arrayBuffer()) : await res.json() ?? {}
    } catch (e) {
      if (paid && (res?.ok || e.name === 'TimeoutError' || SENT.test(e.cause?.code))) throw never('The picture service took the order and sent no answer.')
      throw new PictureError(e.name === 'TimeoutError' ? 'busy' : e instanceof SyntaxError ? 'failed' : 'closed', 'The picture service did not answer.')
    }
    const said = `The picture service said ${res.status}.`
    const error = paid && [400, 403, 422, 504].includes(res.status) ? never(said) : new PictureError(kindOf(res.status), said)
    throw Object.assign(error, { status: res.status })
  }

  // The picture is made and paid for: if fetching it fails, only the fetching is tried again. Its address is kept on `ask`.
  const link = async address => {
    ask.link = address
    const bytes = await call(address, null, { auth: false, file: true }).catch(e => {
      // Whatever the link's host says, it is not about the key, and never a reason to order again.
      if (e instanceof PictureError) Object.assign(e, { again: false, kind: e.kind === 'key' ? 'failed' : e.kind })
      throw e
    })
    delete ask.link
    return picture(bytes)
  }
  if (ask.link) return link(ask.link)
  const { prompt, negative, width, height } = ask
  if (service === 'runpod') {
    // A job already sent is asked after, never sent again: each one is paid for. Its number is kept on `ask`.
    // `/run` gives the number at once, so it can be written down (`onJob`) before anything can go wrong.
    let got = ask.job && await call(`${base}/status/${encodeURIComponent(ask.job)}`).catch(e => { if (e.status !== 404) throw e })
    if (!got) {
      got = await call(`${base}/run`, { input: { workflow: workflow(model, ask) } }, { paid: true })
      ask.job = got.id
      if (got.id) onJob?.(got.id)
    }
    const end = Date.now() + limitMs  // a cold endpoint takes minutes to wake
    const waiting = () => ['IN_QUEUE', 'IN_PROGRESS'].includes(got.status)
    while (waiting() && Date.now() < end) {
      await sleep(pollMs, null, { signal })
      got = await call(`${base}/status/${encodeURIComponent(ask.job)}`)
    }
    delete ask.job
    const first = got.output?.images?.[0]
    if (first?.type === 's3_url' && /^https?:\/\//i.test(first.data)) return link(first.data)
    if (first?.type === 'base64') return picture(bytesOf(first.data))
    onJob?.()  // over, and nothing to collect
    if (waiting()) {
      await call(`${base}/cancel/${encodeURIComponent(got.id)}`, {}).catch(() => {})  // or it is paid and thrown away
      throw never('The picture service sent no picture.')
    }
  } else if (service === 'venice') {
    const got = await call(`${base}/image/generate`, { model, prompt, negative_prompt: negative, width, height, steps: 25, format: 'png', hide_watermark: true, safe_mode: !ask.adult }, { paid: true })
    if (got.images?.[0]) return picture(bytesOf(got.images[0]))
  } else {
    const got = service === 'openrouter'
      ? await call(`${base}/images`, { model, prompt, aspect_ratio: shape(width, height) }, { paid: true })
      : await call(`${base}/images/generations`, { model, prompt, n: 1, size: size(width, height) }, { paid: true })
    const first = got.data?.[0]
    if (first?.b64_json) return picture(bytesOf(first.b64_json))
    if (/^https?:\/\//i.test(first?.url || '')) return link(first.url)
  }
  throw never('The picture service sent no picture.')
}

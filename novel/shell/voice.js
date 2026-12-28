// Speech on the processor, so that the graphics card stays free for painting. Model: Kokoro-82M (Apache-2.0), files in voices/.
// Text preparation (tidy, sounds) after kokoro-js 1.2.1 by hexgrad and Xenova, Apache-2.0, https://github.com/hexgrad/kokoro
// phonemizer (npm) contains espeak-ng, which is GPL-3.0: fine for private use, to be replaced or named before the app is given away.
import { createHash } from 'node:crypto'
import { existsSync, readFileSync } from 'node:fs'
import { mkdir, readFile, rename, writeFile } from 'node:fs/promises'
import { join } from 'node:path'

const RATE = 24000, STYLE = 256, LONGEST = 509
// Best first (the makers' own grades); the weak ones only colour a mix.
export const VOICES = {
  female: ['af_heart', 'af_bella', 'bf_emma', 'af_nicole', 'af_aoede', 'af_kore', 'af_sarah', 'bf_isabella', 'af_nova', 'af_alloy', 'af_sky'],
  male: ['am_fenrir', 'am_michael', 'am_puck', 'bm_george', 'bm_fable', 'bm_lewis', 'am_echo', 'am_onyx', 'am_eric', 'bm_daniel']
}
// The model knows no feelings: tempo and a touch of pitch carry them.
const MOODS = { anger: [1.08, 1.01], annoyance: [1.05, 1], excitement: [1.12, 1.03], joy: [1.06, 1.02], amusement: [1.05, 1.02], love: [0.94, 1], caring: [0.94, 1],
  sadness: [0.88, 0.98], grief: [0.84, 0.97], remorse: [0.9, 0.98], fear: [1.1, 1.03], nervousness: [1.08, 1.02], embarrassment: [0.96, 1.02], surprise: [1.08, 1.04],
  confusion: [0.96, 1.01], desire: [0.9, 0.98], relief: [0.94, 1], disappointment: [0.92, 0.98] }

/** A voice of their own for everyone, always the same one: two voices mixed, and a pitch. */
export function cast(name, { gender, age } = {}) {
  const n = createHash('sha1').update(String(name).toLowerCase()).digest()
  const pool = VOICES[gender] || VOICES[n[4] % 2 ? 'female' : 'male']
  const main = pool[n[0] % Math.min(7, pool.length)]
  const others = pool.filter(v => v !== main)
  const old = age >= 50 ? -0.05 : age >= 35 ? -0.02 : 0.01
  return { main, mix: others[n[1] % others.length], share: 0.2 + n[2] % 3 * 0.1, pitch: Math.round((1 + old + (n[3] % 5 - 2) * 0.012) * 1000) / 1000 }
}

const year = t => {
  if (t.includes('.')) return t
  if (t.includes(':')) { const [h, m] = t.split(':').map(Number); return m === 0 ? `${h} o'clock` : m < 10 ? `${h} oh ${m}` : `${h} ${m}` }
  const n = parseInt(t.slice(0, 4), 10)
  if (n < 1100 || n % 1000 < 10) return t
  const a = t.slice(0, 2), b = parseInt(t.slice(2, 4), 10), s = t.endsWith('s') ? 's' : ''
  if (n % 1000 >= 100) { if (b === 0) return `${a} hundred${s}`; if (b < 10) return `${a} oh ${b}${s}` }
  return `${a} ${b}${s}`
}
const tidy = text => text.replace(/[‘’]/g, "'").replace(/[“”«»]/g, '"').replace(/[()[\]{}*_~#]/g, ' ').replace(/\s+/g, ' ')
  .replace(/\bD[Rr]\.(?= [A-Z])/g, 'Doctor').replace(/\bMr\./g, 'Mister').replace(/\bMs\./g, 'Miss').replace(/\bMrs\./g, 'Mrs')
  .replace(/\d*\.\d+|\b\d{4}s?\b|(?<!:)\b(?:[1-9]|1[0-2]):[0-5]\d\b(?!:)/g, year).replace(/(?<=\d),(?=\d)/g, '')
  .replace(/\$(\d+)/g, (m, d) => `${d} dollar${d === '1' ? '' : 's'}`).replace(/\d*\.\d+/g, m => { const [a, b] = m.split('.'); return `${a} point ${b.split('').join(' ')}` })
  .replace(/(?<=\d)-(?=\d)/g, ' to ').trim()
const MARKS = /(\s*[;:,.!?¡¿—…"]+\s*)+/g

async function sounds(text, british, phonemize) {
  const parts = []
  let from = 0
  text = tidy(text)
  for (const m of text.matchAll(MARKS)) {
    if (m.index > from) parts.push([text.slice(from, m.index)])
    parts.push(m[0])
    from = m.index + m[0].length
  }
  if (from < text.length) parts.push([text.slice(from)])
  let out = ''
  for (const p of parts) out += typeof p === 'string' ? p : (await phonemize(p[0], british ? 'en' : 'en-us')).join(' ')
  out = out.replace(/ʲ/g, 'j').replace(/r/g, 'ɹ').replace(/x/g, 'k').replace(/ɬ/g, 'l').replace(/(?<=[a-zɹː])(?=hˈʌndɹɪd)/g, ' ').replace(/ z(?=[;:,.!?¡¿—…" ]|$)/g, 'z')
  return (british ? out : out.replace(/(?<=nˈaɪn)ti(?!ː)/g, 'di')).trim()
}

/** 16-bit sound. The pitch sits in the rate it is played at; the tempo was corrected for it before. */
function wav(samples, rate) {
  const b = Buffer.alloc(44 + samples.length * 2)
  b.write('RIFF', 0); b.writeUInt32LE(36 + samples.length * 2, 4); b.write('WAVEfmt ', 8); b.writeUInt32LE(16, 16)
  b.writeUInt16LE(1, 20); b.writeUInt16LE(1, 22); b.writeUInt32LE(rate, 24); b.writeUInt32LE(rate * 2, 28); b.writeUInt16LE(2, 32); b.writeUInt16LE(16, 34)
  b.write('data', 36); b.writeUInt32LE(samples.length * 2, 40)
  for (let i = 0; i < samples.length; i++) b.writeInt16LE(Math.round(Math.max(-1, Math.min(1, samples[i])) * 32767), 44 + i * 2)
  return b
}

/** `files`: the voices folder of the app. `dir`: where finished lines are kept. */
export function openVoice({ files, dir, threads = 4 }) {
  const model = join(files, 'model', 'model_quantized.onnx')
  const styles = new Map()
  let engine = null
  let line = Promise.resolve()   // one line after the other: two at once only slow each other down
  const waiting = new Map()

  const start = () => engine ||= (async () => {
    const [{ default: ort }, { phonemize }] = await Promise.all([import('onnxruntime-node'), import('phonemizer')])
    const vocab = JSON.parse(readFileSync(join(files, 'model', 'tokenizer.json'), 'utf8')).model.vocab
    const session = await ort.InferenceSession.create(model, { intraOpNumThreads: threads, executionProviders: ['cpu'] })
    return { ort, phonemize, vocab, session }
  })()

  async function style(name) {
    if (!styles.has(name)) {
      const b = await readFile(join(files, 'voice', `${name}.bin`))
      styles.set(name, new Float32Array(b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength)))
    }
    return styles.get(name)
  }

  async function speak(text, voice, mood, file) {
    const { ort, phonemize, vocab, session } = await start()
    const ids = [...await sounds(text, voice.main.startsWith('b'), phonemize)].map(c => vocab[c]).filter(n => n !== undefined).slice(0, LONGEST)
    if (!ids.length) return null
    const [a, b] = [await style(voice.main), await style(voice.mix)]
    const at = STYLE * Math.min(ids.length, a.length / STYLE - 1)
    const mixed = Float32Array.from({ length: STYLE }, (_, i) => a[at + i] * (1 - voice.share) + b[at + i] * voice.share)
    const [tempo, lift] = MOODS[mood] || [1, 1]
    const pitch = voice.pitch * lift
    const got = await session.run({
      input_ids: new ort.Tensor('int64', BigInt64Array.from([0, ...ids, 0], BigInt), [1, ids.length + 2]),
      style: new ort.Tensor('float32', mixed, [1, STYLE]), speed: new ort.Tensor('float32', Float32Array.of(tempo / pitch), [1])
    })
    const out = got.waveform || Object.values(got)[0]
    await mkdir(dir, { recursive: true })
    await writeFile(`${file}.tmp`, wav(out.data, Math.round(RATE * pitch)))
    await rename(`${file}.tmp`, file)
    return file
  }

  return {
    ready: () => existsSync(model),
    /** The sound file of a line, made when it is not there yet; null when there is nothing to say. */
    say({ text, voice, mood = 'neutral' }) {
      if (!existsSync(model) || !/[\p{L}\p{N}]/u.test(text || '')) return Promise.resolve(null)
      const file = join(dir, `${createHash('sha1').update(JSON.stringify([text, voice, MOODS[mood] || 0])).digest('hex')}.wav`)
      if (existsSync(file)) return Promise.resolve(file)
      if (!waiting.has(file)) {
        const job = line.then(() => speak(text, voice, mood, file)).finally(() => waiting.delete(file))
        waiting.set(file, job)
        line = job.catch(() => {})
      }
      return waiting.get(file)
    }
  }
}

// Paints rooms and sprites through the Scene Memory picture node, one job at a time: the requests the bridge
// (janitor_proxy/proxy.py) sends. Finished pictures are copied into `dir`, so they are kept as a library.
// With `online` set, an online picture service (images.js) paints instead of the node.
import { existsSync, readFileSync, readdirSync, statSync, writeFileSync, mkdirSync, rmSync } from 'node:fs'
import { mkdir, writeFile, rename } from 'node:fs/promises'
import { createHash, randomBytes } from 'node:crypto'
import { join, dirname, basename, relative } from 'node:path'
import { soundsUnderage } from '../../extension/engine/text.js'
import { INDOORS } from '../ui/play-logic.js'
import { paintOnline, PictureError } from './images.js'

const ROOM_IDEA = (place, time) => `An empty ${place}${time ? ` at ${time}` : ''}, seen from where a visitor stands, as a wide ` +
  'visual-novel background. No people at all: write no humans and scenery, and no character, body or clothing tags.'
const SPRITE_IDEA = who => `${who} stands alone, full body, facing the viewer, relaxed neutral pose, plain white background, visual-novel character sprite.`
// The sentence about clothes comes before the story's own words, so a long one never cuts it off.
const SCENE_IDEA = (name, place, where, situation) => `A wide visual-novel story illustration of one moment, as the player sees it. ` +
  `${name} stands in the foreground of ${place}, close and large enough to be recognised, face clearly seen; the player is the viewer ` +
  'and is not drawn. Everyone is dressed as the story says, fit for the place and what they are doing. This is a story illustration, ' +
  `not an erotic picture.${where}\nWhat is happening: ${situation}`
// The node's Emotica faces (emotica_expressions.json). neutral is the sprite itself.
const FACES = new Set(('admiration amusement anger annoyance approval caring confusion curiosity desire disappointment ' +
  'disapproval disgust embarrassment excitement fear gratitude grief joy love nervousness optimism pride ' +
  'realization relief remorse sadness surprise').split(' '))
// Rooms and sprites are simple enough to be described here: the node's own writer (a language model on the graphics card)
// takes minutes for the same words. It still writes the big pictures, and these too where the short way is refused.
const GOOD = 'masterpiece, best quality, score_9, safe'
const DETAIL = { file: 'rand_detail_miao29\\background_detailer_v1-step00000200.safetensors', strength: 1 }
const FIGURE = { file: 'Anima_in_real_update_v2_epoch_20.safetensors', strength: 0.8 }
const LIGHTS = { night: 'night, dim lighting, lamplight', evening: 'evening, warm low light', day: 'daytime, soft daylight' }
const YOUNG = /child|\bkid|little (girl|boy)|\bloli|\bshota|teen|school/i
const tags = text => String(text || '').trim().replace(/[.;]\s*$/, '').replace(/[.;]\s+/g, ', ').toLowerCase()
const seedOf = (...parts) => parseInt(createHash('sha1').update(parts.map(word).join('|')).digest('hex').slice(0, 8), 16)
const ROOM_TAGS = (what, look, time) => [GOOD, 'no humans, scenery', word(what), INDOORS.has(word(what)) ? 'indoors' : 'outdoors', tags(look), tags(time),
  LIGHTS[light(time)], 'wide visual-novel background, wide shot, eye level, detailed background, depth of field'].filter(Boolean).join(', ')
const SPRITE_TAGS = ({ name, age, look, gender }, outfit) => [GOOD, gender === 'female' ? '1girl, solo, adult woman' : '1boy, solo, adult man', `${age} years old`,
  age >= 40 && (gender === 'female' ? 'mature female' : 'mature male'), tags(name), tags(look), outfit && `wearing ${tags(outfit)}`,
  'standing, full body, facing viewer, looking at viewer, relaxed neutral pose, simple background, white background, visual-novel character sprite'].filter(Boolean).join(', ')
// An online service has no node to check what it paints, so what the node would look at twice is not sent at all.
const YOUNG_SAID = /child|\bkid|little (girl|boy)|\bloli|\bshota|\bteen|school/i
const NEVER = 'child, loli, shota, teenager, school uniform, photorealistic, photo, real person, worst quality, low quality, bad anatomy, watermark, text'
const reads = (...said) => said.some(t => t && (YOUNG_SAID.test(t) || soundsUnderage(String(t))))
const grown = (person, ...said) => Number(person.age) >= 18 && !reads(person.role, person.look, ...said)
const WHO = { female: '1girl, solo, adult woman', male: '1boy, solo, adult man' }
// The name is never sent: a card named after somebody real must not pull their likeness.
const unnamed = (text, name, gender) => String(name || '').split(/\s+/).filter(n => n.length > 2).reduce((t, n) =>
  t.replace(new RegExp(`(?<![\\p{L}])${n.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?![\\p{L}])`, 'giu'), gender === 'male' ? 'he' : gender === 'female' ? 'she' : 'they'), String(name || '') && String(text || '').replaceAll(name, gender === 'male' ? 'he' : gender === 'female' ? 'she' : 'they'))
const IDEA_MAX = 3900
const RETRY_FAILED_MS = 600_000
const SCENE = -1, SCREEN = 0, PERSON = 1, GUESS = 2

class Later extends Error { constructor(why) { super(why); this.why = why } }  // keep the job, try again
class Failed extends Error { constructor(status, text = '') { super(`${status} ${text}`); this.status = status; this.text = text } }

// Online pictures being painted right now, by any painter: a new one (the settings changed) must not order them again.
const flying = new Set()
const alive = state => !!state && !['failed', 'not queued'].includes(state)

const word = v => String(v ?? '').trim().toLowerCase()
const slug = (...parts) => {  // readable, and still distinct for names with no latin letters
  const all = parts.map(word).join('|')
  const readable = all.replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 40)
  return `${readable}-${createHash('sha1').update(all).digest('hex').slice(0, 8)}`
}

const light = time => /night|midnight/i.test(time) ? 'night' : /evening|dusk|sunset|twilight/i.test(time) ? 'evening' : 'day'

export function openPainter({ dir, fetch = globalThis.fetch, comfy = 'http://127.0.0.1:8188', onReady = () => {},
  pollMs = 2000, retryMs = 5000, limitMs = 600_000, before, after, calm = () => true, onTrouble = () => {}, onStart = () => {}, online }) {
  const base = comfy.replace(/\/$/, '')
  const stopping = new AbortController()
  // A job that is out is written down (jobs/): asked after, also next time the app runs, instead of sent again.
  const noteOf = file => join(dir, 'jobs', createHash('sha1').update(relative(dir, file)).digest('hex') + '.json')
  const noted = file => { try { return JSON.parse(readFileSync(noteOf(file), 'utf8')) } catch { return {} } }
  const note = (file, job) => {
    if (!job) return rmSync(noteOf(file), { force: true })
    mkdirSync(join(dir, 'jobs'), { recursive: true })
    writeFileSync(noteOf(file), JSON.stringify(job))
  }
  const jobs = new Map()    // file -> job, waiting or running
  const failed = new Map()  // file -> when
  let running = null, pumping = false, comfyState = 'ok', seq = 0, wake = null, stopped = false
  let ride = false     // one guess may follow a picture that was needed: the card is ours already
  let holding = false  // the graphics card was asked for with before() and not yet given back
  const giveBack = async () => {
    if (!holding) return
    holding = false
    // ComfyUI keeps its models on the card, and whoever comes next would crawl. They stay in ordinary memory, so
    // that the next picture does not load them from the disk again.
    await call('POST', '/free', { unload_models: true, free_memory: false }, 5000).catch(() => {})
    after?.()
  }

  const sleep = ms => new Promise(done => {
    const end = () => { clearTimeout(timer); wake = null; done() }
    const timer = setTimeout(end, ms)
    wake = end
  })

  async function call(method, path, body, timeoutMs = 120_000) {
    let res, data
    try {
      res = await fetch(base + path, {
        method, signal: AbortSignal.any([stopping.signal, AbortSignal.timeout(timeoutMs)]),
        ...(body && { headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) }),
      })
      if (res.ok) data = path.startsWith('/view?') ? Buffer.from(await res.arrayBuffer()) : await res.json()
      else data = await res.text()
    } catch (e) { throw new Later(e.name === 'TimeoutError' ? 'busy' : 'closed') }  // slow is not closed
    if (res.ok) return data
    throw new Failed(res.status, data)
  }

  async function make(body) {
    let released = false
    for (;;) {
      try {
        return await call('POST', '/scene-memory/writer/make', body, 900_000)
      } catch (e) {
        // A writer killed mid-write leaves the node's GPU marker; ask it once to check the unload itself.
        if (e.status === 409 && !released && e.text.includes('release is unconfirmed')) {
          released = true
          await call('POST', '/scene-memory/writer/release-gpu')
        } else throw e.status === 409 || e.status === 503 ? new Later('busy') : e
      }
    }
  }

  /** A node that refuses the matching still paints the picture its own way. */
  async function makeScene(body) {
    const matched = await alike(body)
    try { return await make(matched) } catch (e) {
      if (matched === body || e.status !== 400) throw e
      return make(body)
    }
  }

  let profile = null  // the node's profile for the plain Anima model
  const baseProfile = async () => profile ??= (await call('GET', '/scene-memory/writer/model-catalog')).profiles
    ?.find(p => p.enabled && p.modality === 'image' && /^anima-base/i.test(p.checkpoint))?.id

  /** The big pictures are drawn like rooms and sprites: the same model and LoRAs. The node's quick tier would swap
   *  the model, so it is the full one with the quick tier's stages. */
  async function alike(body) {
    let id
    try { id = await baseProfile() } catch (e) { if (e instanceof Later) throw e }
    return !id ? body : {
      ...body, tier: 'full', look_lock: { profile: id, loras: [DETAIL.file, FIGURE.file], words: '' },
      render_selection: { ...body.render_selection, writer_auto: false, writer_profile: id, stage_loras: false,
        stages: { refine: false, background: false, detail: false, seedvr2: 'off' } },
    }
  }

  /** How a render of the node stands; nothing where the node doesn't know it. */
  const stateOf = async route => (await call('GET', route).catch(e => { if (e instanceof Later) throw e; return {} })).state

  /** A recipe from our own words, or null where the node can't take them. */
  async function plan({ scene, seed, size, loras }) {
    try {
      await baseProfile()
      if (!profile) return null
      const ask = adapters => call('POST', '/scene-memory/writer/plan-recipe', { scene, seed, mode: 'AI', writer_profile: profile, render_settings: size, adapters })
      const got = await ask(loras).catch(e => { if (e.status !== 400) throw e; return ask([]) })  // these LoRAs are not on this computer
      const route = `/scene-memory/writer/recipes/${got.id}`
      await call('POST', `${route}/render`)
      return got.id
    } catch (e) {
      if (e instanceof Later) throw e
      if (e.status === 409) throw new Later('busy')
      return null
    }
  }

  async function poll(route, ms = limitMs) {
    const end = Date.now() + ms
    while (Date.now() < end) {
      const status = await call('GET', route)
      if (status.state === 'complete') return status.images[0]
      if (status.state === 'failed') break
      if (status.state === 'not queued') throw new Later('again')  // ComfyUI restarted: send it again
      await sleep(pollMs)
      if (stopping.signal.aborted) throw new Later('closed')
    }
    throw new Failed('render', 'failed or timed out')
  }

  async function keep(name, file) {
    const parts = name.split(/[\\/]/)
    const query = new URLSearchParams({ filename: parts.pop(), subfolder: parts.join('/'), type: 'output' })
    const bytes = await call('GET', `/view?${query}`)
    await mkdir(dirname(file), { recursive: true })
    await writeFile(file + '.tmp', bytes)
    await rename(file + '.tmp', file)
  }

  /** What an online service is asked for. */
  const order = (scene, width, height, more = '') => ({
    prompt: `${online.adult ? scene.replace(', score_9, safe', ', score_9') : scene}, anime illustration`,
    negative: more + NEVER, width, height, adult: !!online.adult,
  })

  async function paint(job) {
    if (online) {
      job.order.job ??= noted(job.file).runpod
      flying.add(job.file)
      try {
        const bytes = await paintOnline(online, job.order, { fetch, signal: stopping.signal, pollMs, onJob: id => note(job.file, id && { runpod: id }) })
        try {
          await mkdir(dirname(job.file), { recursive: true })
          await writeFile(job.file + '.tmp', bytes)
          await rename(job.file + '.tmp', job.file)
        } catch (e) { throw Object.assign(e, { again: false }) }  // paid for: a full disk must not order it again and again
        return note(job.file)
      } finally { flying.delete(job.file) }
    }
    if (job.rank === GUESS) {
      const q = await call('GET', '/queue')
      if (q.queue_running.length || q.queue_pending.length) throw new Later('busy')
    }
    if (job.face) {
      let recipe
      try { recipe = JSON.parse(readFileSync(job.of + '.json', 'utf8')).recipe } catch { throw new Failed('face', 'no sprite') }
      const route = `/scene-memory/writer/recipes/${encodeURIComponent(recipe)}`
      const asked = `${route}/face?expression=${job.face}`
      if (!(noted(job.file).face && alive(await stateOf(asked)))) {
        try { await call('POST', `${route}/face`, { expression: job.face }) } catch (e) {
          throw e.status === 409 && !e.text.includes('no_') ? new Later('busy') : e
        }
        note(job.file, { face: true })
      }
      await poll(asked)
      const cut = await call('POST', `${route}/cutout?expression=${job.face}`)
      await keep(cut.image, job.file)
      return note(job.file)
    }
    // A render sent before the app was closed, or given up as too slow, is collected if the node still has it.
    const kept = !job.recipe && noted(job.file).comfy
    if (kept && alive(await stateOf(`/scene-memory/writer/recipes/${encodeURIComponent(kept)}/render`))) job.recipe = kept
    // The same request_id on a retry makes the node reuse its recipe instead of writing a new one.
    job.recipe ||= (job.own && await plan(job.own)) || (await (job.type === 'scene' ? makeScene(job.body) : make(job.body))).recipe_id
    note(job.file, { comfy: job.recipe })
    const route = `/scene-memory/writer/recipes/${encodeURIComponent(job.recipe)}`
    const name = await poll(`${route}/render`, job.type === 'scene' ? limitMs * 3 : limitMs)
    if (job.type !== 'sprite') await keep(name, job.file)
    else {
      const cut = await call('POST', `${route}/cutout`)
      await keep(cut.image, job.file)
      await writeFile(job.file + '.json', JSON.stringify({ recipe: job.recipe }))
    }
    note(job.file)
  }

  // Lowest rank first. The newest scene or room is the one on screen; everything else in the order asked.
  const nextJob = () => [...jobs.values()].sort((a, b) =>
    a.rank - b.rank || (a.rank <= SCREEN ? b.seq - a.seq : a.seq - b.seq))[0]

  async function pump() {
    if (pumping) return
    pumping = true
    for (let job; !stopped && (job = nextJob());) {
      if (job.rank === GUESS && !(ride && holding) && !calm()) {  // a guess never takes the card from someone who is speaking
        await giveBack()
        await sleep(retryMs)
        continue
      }
      running = job
      try {
        if (before && !holding) {
          await call('GET', '/queue')  // a ComfyUI that is closed takes nothing from anyone
          await before()
          holding = true
          running = null
          continue  // something more urgent may have been asked meanwhile
        }
        onStart()
        await paint(job)
        ride = job.rank !== GUESS
        comfyState = 'ok'
        jobs.delete(job.file)
        try { onReady({ type: job.type, path: job.file, ...job.about }) } catch (e) { console.error('onReady:', e.message) }
      } catch (error) {
        if (stopped) {
          if (!stopping.signal.aborted) onTrouble()  // the painter that took over skipped it: it is asked for again
          break
        }
        let e = error
        // Every try online may be paid for: a busy service gets three.
        if (e instanceof PictureError && (e.kind === 'closed' || e.kind === 'busy' && (job.tries = (job.tries || 0) + 1) < 3)) e = new Later(e.kind)
        if (e instanceof PictureError && e.kind === 'key') {  // the others would be turned away too
          for (const file of jobs.keys()) failed.set(file, Date.now())
          jobs.clear()
          comfyState = 'key'
          running = null
          onTrouble()
        } else if (e instanceof Later) {
          if (e.why === 'again') job.recipe = null
          const was = comfyState
          comfyState = e.why === 'again' ? 'busy' : e.why
          running = null
          if (comfyState === 'closed' && was !== 'closed') onTrouble()   // nobody else would say: no picture will arrive
          if (e.why === 'closed') await giveBack()
          await sleep(retryMs)
        } else {
          console.error('painting failed:', e.status ?? e.name)
          jobs.delete(job.file)
          failed.set(job.file, e.again === false ? Infinity : Date.now())
          if (!online && e.status !== 'render') note(job.file)  // nothing there to collect
          comfyState = 'failing'
          onTrouble()
        }
      }
      running = null
    }
    await giveBack()
    pumping = false
    if (jobs.size && !stopped) pump()  // asked while the card was given back
  }

  function add(job) {
    if (stopped || flying.has(job.file) || existsSync(job.file) || Date.now() - failed.get(job.file) < RETRY_FAILED_MS) return
    const old = jobs.get(job.file)
    if (!old) jobs.set(job.file, { ...job, seq: ++seq })
    else if (job.rank < old.rank) Object.assign(old, { rank: job.rank, seq: ++seq })
    else if (job.rank <= SCREEN) old.seq = ++seq
    wake?.()
    queueMicrotask(pump)  // so that everything asked in one go is ordered before the first starts
  }

  // Painted rooms of this kind, oldest first, so that a place doesn't change its look when new ones arrive.
  function library(folder) {
    if (!existsSync(folder)) return []
    return readdirSync(folder).filter(n => n.endsWith('.png')).map(n => join(folder, n))
      .sort((a, b) => statSync(a).mtimeMs - statSync(b).mtimeMs)
  }

  function room({ place, kind, look, genre, time }, rank = SCREEN) {
    const folder = join(dir, 'rooms', slug(genre, kind || place))
    const file = join(folder, `${light(time)}-${slug(look ? place : '', look)}.png`)
    if (existsSync(file)) return file
    const others = library(folder)
    const sameLight = others.find(f => basename(f).startsWith(light(time)))
    if (!look && sameLight) return sameLight
    const what = [kind || place, look].filter(Boolean).join(', ')
    if (online && reads(place, kind, look, genre)) return sameLight ?? others[0] ?? null  // the app's own painting stands in
    add({
      file, rank, type: 'room', about: { place, genre, kind, time },
      order: online && order(ROOM_TAGS(kind || place, look, time), 1216, 832, 'people, humans, '),
      // the same seed at every hour, so that a place keeps its shape
      own: { scene: ROOM_TAGS(kind || place, look, time), seed: seedOf(place, look), size: { width: 1216, height: 832 }, loras: [DETAIL] },
      body: {
        idea: ROOM_IDEA(what, time).slice(0, IDEA_MAX), tier: 'quick', request_id: randomBytes(16).toString('hex'),
        render_selection: { writer_auto: true, render_settings: { width: 1216, height: 832 } },
      },
    })
    return sameLight ?? others[0] ?? null  // stands in until its own picture is there
  }

  function sprite({ person, outfit, mood, child }, rank = PERSON) {
    // Safeguard (user rule): a child gets no picture.
    if (child || person.child || Number(person.age) < 18) return null
    if (online && !grown(person, outfit)) return null
    const { name, look } = person
    const key = slug(name, look, outfit) + '.png'
    // An online picture is not cut out: it is kept apart, and the screen softens its edges.
    const cutout = join(dir, 'sprites', key), portrait = join(dir, 'portraits', key)
    const file = existsSync(cutout) || !online && !existsSync(portrait) ? cutout : portrait
    const line = look ? `${name}: ${look}` : name
    const about = { name, outfit }
    if (online) {
      add({ file, rank, type: 'sprite', about, order: order(SPRITE_TAGS({ ...person, name: '' }, outfit), 832, 1216) })
      return existsSync(file) ? file : null  // no faces: each would be paid for
    }
    add({
      file, rank, type: 'sprite', about,
      // Safeguard: whoever reads as young goes the long way, past the node's own checks.
      own: ['female', 'male'].includes(person.gender) && person.age >= 18 && look && !YOUNG.test(`${person.role} ${look} ${outfit}`) && !soundsUnderage(`${person.role || ''}. ${look}. ${outfit || ''}`) &&
        { scene: SPRITE_TAGS(person, outfit), seed: seedOf(name, look), size: { width: 832, height: 1216 }, loras: [DETAIL, FIGURE] },
      body: {
        idea: `${line}\n\n${SPRITE_IDEA(name)}${outfit ? `\nWearing: ${name}: ${outfit}` : ''}`.slice(0, IDEA_MAX),
        tier: 'quick', request_id: randomBytes(16).toString('hex'), ...(look && { card_looks: { [name]: line } }),
      },
    })
    const face = word(mood)
    const own = existsSync(file) ? file : null
    if (!FACES.has(face)) return own
    const faceFile = file.replace(/\.png$/, `-${face}.png`)
    // A sprite painted without its recipe on disk can't be repainted.
    if (jobs.has(file) || existsSync(file + '.json'))
      add({ file: faceFile, rank, type: 'sprite', about: { ...about, mood: face }, face, of: file })
    return existsSync(faceFile) ? faceFile : own  // the base pose stands in until the face is there
  }

  function scene({ id, person, place, look, genre, time, situation, child }, rank = SCENE) {
    // Safeguard (user rule): no picture of a child, or of a moment with somebody underage in it.
    if (child || person.child || Number(person.age) < 18 ||
      [person.look, person.role, place, look, situation].some(soundsUnderage)) return null
    if (online && !grown(person, place, look, genre, situation)) return null
    const { name, look: own, age, gender } = person
    const file = join(dir, 'scenes', slug(id, name, own, place, look, light(time), situation) + '.png')
    if (existsSync(file)) return file
    if (Date.now() - failed.get(file) < RETRY_FAILED_MS) return false   // not coming: nobody should wait for it
    const line = own ? `${name}: ${own}` : name
    const where = `\nThe place: ${[place, look, genre && `${genre} setting`, time].filter(Boolean).join(', ')}.`
    add({
      file, rank, type: 'scene', about: { id, place, time, name },
      order: online && order([GOOD, WHO[gender] || 'solo, adult', `${age} years old`, tags(own), tags(place), tags(look), genre && `${tags(genre)} setting`,
        tags(time), LIGHTS[light(time)], tags(unnamed(situation, name, gender)), 'wide visual-novel illustration, detailed background'].filter(Boolean).join(', '), 1216, 832),
      body: {
        idea: `${line}\n\n${SCENE_IDEA(name, place, where, situation || 'a quiet first meeting')}`.slice(0, IDEA_MAX),
        tier: 'quick', request_id: randomBytes(16).toString('hex'), ...(own && { card_looks: { [name]: line } }),
        render_selection: { writer_auto: true, render_settings: { width: 1216, height: 832 } },
      },
    })
    return null
  }

  return {
    scene,
    room: a => room(a),
    sprite: a => sprite(a),
    // Guesses: room jobs { kind, look, place, genre, time } or sprite jobs { person, outfit, child }. Replaces older guesses.
    ahead(list) {
      if (online) return  // nothing is paid for on a guess
      for (const [file, job] of jobs) if (job.rank === GUESS && job !== running) jobs.delete(file)
      for (const g of list) g.person ? sprite(g, GUESS) : room(g, GUESS)
    },
    /** The story is left: online, what still waits is not paid for until it is wanted again. */
    drop() {
      if (online) for (const [file, job] of jobs) if (job !== running) jobs.delete(file)
    },
    state: () => ({ comfy: comfyState, painting: running?.type ?? null, name: running?.about.name ?? running?.about.place ?? '', waiting: jobs.size - (running ? 1 : 0) }),
    stop(quit) {
      stopped = true
      // Online, the picture being painted is paid for: it is let finish and kept, unless the app is going.
      if (!online || quit) stopping.abort()
      jobs.clear()
      running = null
      wake?.()
    },
  }
}

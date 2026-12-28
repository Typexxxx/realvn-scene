// One whole story in the real app, hidden and muted: node tools/playthrough.mjs <picture folder>
// The writer and ComfyUI are stand-ins on this computer, so nothing is paid for and no graphics card is used.
import { createServer } from 'node:http'
import { spawn } from 'node:child_process'
import { mkdtemp, mkdir, writeFile, readFile, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'

const root = resolve(import.meta.dirname, '..')
const out = resolve(process.argv[2] || join(root, 'tools', 'pictures'))
await mkdir(out, { recursive: true })

const PLAN = {
  title: 'The Salt Lantern', premise: 'A lighthouse keeper has lost her dog on the night the storm comes in. You row out to help.', genre: 'mystery', setting: 'modern',
  cast: [{ name: 'Ada Quill', age: 34, role: 'keeps the lighthouse and wants her dog home', look: 'short brown hair, yellow raincoat', gender: 'female' },
    { name: 'Tam Orrin', age: 61, role: 'ferryman who knows the tides and keeps one thing to himself', look: 'grey beard, blue wool cap', gender: 'male' },
    { name: 'Nell Ashby', age: 29, role: 'runs the harbour cafe', look: 'red hair, green apron', gender: 'female' }],
  places: [{ name: 'Lantern Room', kind: 'attic', look: 'brass lamp, round windows' }, { name: 'Shingle Beach', kind: 'beach', look: 'grey stones, foam' },
    { name: 'Harbour Cafe', kind: 'cafe', look: 'warm lamps, wet glass' }, { name: 'Old Chapel', kind: 'chapel', look: 'broken roof, moss' }],
  chapters: [{ title: 'The open door', goal: 'Find out when Biscuit was last seen.' }, { title: 'Tide tables', goal: 'Learn where Tam rowed last night.' }, { title: 'The lamp at night', goal: 'Bring the dog home, one way or another.' }],
  opening: { place: 'Lantern Room', time: 'evening', situation: 'The lamp turns and the dog basket is empty.', choices: ['Ask when she last saw Biscuit', 'Take the torch down to the beach', 'Put the kettle on first'] }
}
const PLACES = ['Lantern Room', 'Shingle Beach', 'Harbour Cafe', 'Old Chapel']
const KINDS = ['attic', 'beach', 'cafe', 'chapel']
const line = o => JSON.stringify(o)

/** A turn of the story. A chapter ends on every second one. */
function turn(n, you) {
  const at = n % 4
  return [
    line({ scene: { place: PLACES[at], kind: KINDS[at], time: at > 1 ? 'night' : 'evening', present: ['Ada Quill', ...at ? ['Tam Orrin'] : []] } }),
    line({ text: you ? `You ${you.charAt(0).toLowerCase()}${you.slice(1)}, and the wind answers first.` : 'The beam swings over black water.' }),
    line({ who: 'Ada Quill', say: 'Biscuit never goes out in weather. Never. Something called him.', mood: 'nervousness' }),
    line({ who: at ? 'Tam Orrin' : 'Ada Quill', say: at ? 'Tide turns at ten. A small dog could cross the bar till then.' : 'His lead is still on the hook.', mood: 'neutral' }),
    line({ text: 'Somewhere below the gulls, something barks once, and stops.' }),
    line({ choice: 'Call for Biscuit from the steps' }),
    line({ choice: 'Ask Tam what he saw', stat: 'charm', level: 'normal' }),
    line({ choice: 'Follow the paw prints' }),
    line({ next: ['beach'] }),
    ...n % 2 === 0 ? [line({ chapter: 'done' })] : [],
    '[[game: nothing]]'
  ].join('\n') + '\n'
}

let down = false
const server = createServer(async (req, res) => {
  let body = ''
  for await (const chunk of req) body += chunk
  const json = (code, value) => res.writeHead(code, { 'content-type': 'application/json' }).end(JSON.stringify(value))
  if (req.url === '/queue') return json(200, { queue_running: [], queue_pending: [] })
  if (req.url === '/free') return json(200, {})
  if (!req.url.endsWith('/chat/completions')) return json(404, {})   // ComfyUI without the picture node
  const { messages } = JSON.parse(body)
  const system = messages[0].content, you = messages.at(-1).content
  if (down || you.includes('pull the plug')) return json(500, {})
  const text = system.startsWith('You plan the story') ? JSON.stringify(PLAN)
    : system.startsWith('You write an interactive') ? turn(messages.filter(m => m.role === 'assistant').length + 1, /^(Continue|Begin) the story\.$/.test(you) ? '' : you)
      : 'Come up when you can. The lamp is lit and there is tea.'
  res.writeHead(200, { 'content-type': 'text/event-stream' })
  res.end(`data: ${JSON.stringify({ choices: [{ delta: { content: text } }] })}\n\ndata: [DONE]\n\n`)
})
await new Promise(done => server.listen(0, '127.0.0.1', done))
const url = `http://127.0.0.1:${server.address().port}`

const data = await mkdtemp(join(tmpdir(), 'realvn-play-'))
const empty = join(data, 'no-exports')
await mkdir(empty)
const ai = { url: `${url}/v1`, model: 'stand-in' }
const settings = { plan: ai, write: ai, comfy: 'http://127.0.0.1:1', voice: { engine: 'off' }, text: { speed: 'instant' } }
await writeFile(join(data, 'settings.json'), JSON.stringify(settings))

const run = phase => new Promise(done => {
  const env = { ...process.env, VN_DATA: data, VN_JANITOR: empty, VN_LIMIT: '200', PHASE: String(phase) }
  delete env.ELECTRON_RUN_AS_NODE
  const child = spawn(join(root, 'node_modules', 'electron', 'dist', 'electron.exe'), [join(root, 'tools', 'try-app.mjs'), join(root, 'tools', 'playthrough.steps.mjs'), out], { env, windowsHide: true })
  let said = ''
  for (const pipe of [child.stdout, child.stderr]) pipe.on('data', d => { said += d })
  child.on('exit', code => {
    const lines = said.split(/\r?\n/).filter(l => l.trim() && !/^\[\d+:|DevTools/.test(l))
    console.log(`--- run ${phase}: exit ${code}\n${lines.join('\n')}`)
    done(code)
  })
})

let code = await run(1)
if (!code) {
  // The second start: everything saved is still there, and ComfyUI now answers but cannot paint.
  const kept = JSON.parse(await readFile(join(data, 'settings.json'), 'utf8'))
  await writeFile(join(data, 'settings.json'), JSON.stringify({ ...kept, comfy: url }))
  code = await run(2)
}
server.close()
await rm(data, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }).catch(() => {})
console.log(code ? 'PLAY-THROUGH FAILED' : `PLAY-THROUGH PASSED, pictures in ${out}`)
process.exit(code)

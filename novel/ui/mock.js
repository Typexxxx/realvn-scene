// A pretend app for looking at the shelf in a plain browser: index.html?mock=40. Never used beside the real one.
const params = new URLSearchParams(location.search)

const RAW = `Last Orders|Mira|52|runs the cafe that never quite closes|2|#1d6b55
House of Wax and Roses|Elise|31|head maid, keeps the keys and the secrets|0|#8a2146
Silver Service|Sable|34|second maid, first with a knife|1|#3a3f8f
The Salt Road|Mirela|41|innkeeper on a smugglers' pass|5|#9a5a1c
Harbour Nine|Heather|34|boat mechanic|4|#1d7280
Second Draft|Aoi|29|night editor|6|#4b49b3
Rain Check|Noor|27|weather presenter who is always wrong|3|#2f6fb5
The Moth Queen|Isolde|38|rules a court that only meets at night|7|#4a2a6b
Knife Weather|Rook|30|bounty hunter with a bad knee|1|#a3261f
My Landlady Is a Dragon|Orsolya|900|collects rent in gold|9|#b5341e
I Was Hired to Guard a Princess Who Does Not Want Guarding!!|Rosalind Amaranth Vale-Harrowgate the Third|30|queen for nine days|7|#2f6b4d
Paper Lanterns|Hana|26|festival organiser|0|#d3482f
Sugar and Static|Bibi|25|pirate radio host|3|#c43c80
Neon Shrine|Akane|28|the last shrine keeper in the city|1|#c2255c
Good Bones|Beatrix|37|restores haunted houses|9|#7a5b3a`.split('\n').map(l => l.split('|'))
const CHAPTERS = ['The door left open', "Someone else's coat", 'What the till said', 'House rules', 'A name in the ledger', 'The wrong guest', 'Candle ends', "Eleven o'clock"]
const PLACE = { cafe: 'the cafe, after closing', hall: 'the great hall, by candlelight', garden: 'the garden, in the rain', attic: 'the attic, by moonlight' }
const ROOMS = Object.keys(PLACE)
const WHO = ['mira', 'elise', 'sable']

// ?gallery=300 gives the first story that many pictures
function pictures(i) {
  const n = i ? 3 : Number(params.get('gallery') ?? 14)
  return Array.from({ length: n }, (_, k) => {
    const kind = ['scene', 'room', 'person', 'room', 'person'][k % 5]
    const file = kind === 'person' ? `../mockups/art/${WHO[(i + k) % 3]}_big.webp` : `art/${ROOMS[(i + k) % 4]}.webp`
    return { url: `${file}?${i}-${k}`, kind, name: kind === 'person' ? RAW[(i + k) % RAW.length][1] : PLACE[ROOMS[(i + k) % 4]] }
  })
}

// pretend rules; the real list comes from the engine's settings
const RULE = (key, label, hint) => ({ key, label, hint, kind: 'switch' })
const DIAL = (key, label, a, b) => ({ key, label, hint: '', kind: 'slider', min: 0, max: 4, words: [a, b] })
const RULES = [RULE('dice', 'Dice', 'Chance decides risky things.'), RULE('breakup', 'Breakups', 'You can lose somebody.'), RULE('jealousy', 'Jealousy and rivals', 'People mind who you see.'),
  RULE('hard', 'Hard mode', 'Less forgiving rolls.'), RULE('stats', 'Stats', 'What you are good at.'), RULE('goals', 'Goals and promises', 'What you said you would do.'),
  DIAL('pace', 'Pace', 'slow', 'quick'), DIAL('drama', 'Drama', 'calm', 'wild'), DIAL('danger', 'Danger', 'safe', 'deadly')]
const NORMAL = { dice: true, breakup: true, jealousy: true, hard: false, stats: true, goals: true, pace: 2, drama: 2, danger: 2 }
const PRESETS = { Relaxed: { ...NORMAL, breakup: false, jealousy: false, drama: 1, danger: 1 }, Normal: NORMAL, Hard: { ...NORMAL, hard: true, drama: 3, danger: 3 } }

function book(i) {
  const [title, name, age, who, lettering, colour] = RAW[i % RAW.length]
  const force = params.get('art')
  // 0..2 painted, then only a card picture, only painted, nothing at all
  const look = force || (i < 3 ? 'full' : ['card', 'full', 'none', 'card'][i % 4])
  const p = WHO[i % 3], dir = '../mockups/art/'
  const art = look === 'full' ? { figure: `${dir}${p}_big.webp`, face: `${dir}${p}_big.webp`, card: null }
    : look === 'card' ? { figure: null, face: params.get('card') || `${dir}${p}_big.webp`, card: params.get('card') || `${dir}${p}_big.webp` } : { figure: null, face: null, card: null }
  const state = i % 7 === 5 ? 'finished' : i === 1 || i === 2 || i === 0 || i % 5 === 4 ? 'reading' : null
  const length = i === 1 ? 12 : 8
  const chapter = state === 'finished' ? length : i % 6
  const at = new Date(Date.now() - (i + 1) * 36e5 * 9).toISOString()
  const room = ROOMS[i % 4]
  const saves = run => [0, 1].map(k => ({ id: `s${i}-${run}-${k}`, chapter: Math.max(0, chapter - k), place: PLACE[room], kind: room, at, auto: !k, room: null }))
  const runs = !state ? [] : Array.from({ length: i === 1 ? 3 : i % 13 === 4 ? 2 : 1 }, (_, r) => ({ id: `r${i}-${r}`, chapter, state, saves: saves(r) }))
  return {
    game: structuredClone(NORMAL), id: `b${i}`, title: i >= RAW.length ? `${title} ${1 + (i / RAW.length | 0)}` : title, name, age: i % 9 === 8 ? null : +age, who, lettering: +lettering, colour,
    quote: ['Fine. One coffee. Then you go home.', 'You were not meant to find that door.', 'Stay behind me and look rich.', ''][i % 4],
    from: ['Janitor AI', 'card', 'SillyTavern'][i % 3], created: new Date(Date.now() - (200 - i) * 864e5).toISOString(), broken: i % 41 === 11,
    setting: { length: 'season', invent: 'some' }, planned: !!state, chapters: state ? CHAPTERS.concat(CHAPTERS).slice(0, length).map(t => ({ title: t })) : [],
    art, runs: i % 41 === 11 ? [] : runs, gallery: state && i % 41 !== 11 ? pictures(i) : [],
    last: state && i % 41 !== 11 ? { runId: runs[0].id, saveId: runs[0].saves[0].id, chapter, place: PLACE[room], at, room: null, recap: 'Closing time came and went. She found the letter from the bank under your cup, and did not ask how it got there.' } : null
  }
}

export function mockVn(count) {
  const books = Array.from({ length: count }, (_, i) => book(i))
  const settings = { player: params.get('player') ?? '', plan: { url: 'https://openrouter.ai/api/v1', model: 'deepseek/deepseek-v4.1-flash', key: !params.has('nokey') }, write: { url: 'https://openrouter.ai/api/v1', model: 'deepseek/deepseek-v4.1-flash', key: false }, comfy: '', characters: '', pictures: { service: params.get('painter') || 'comfy', adult: false, services: Object.fromEntries(['openrouter', 'venice', 'openai', 'runpod'].map(n => [n, { url: '', model: n === 'venice' ? 'wai-Illustrious' : '', key: false }])) }, off: ['stocks'], text: { speed: 'normal', auto: 'normal' }, voice: { engine: 'qwen', narrator: false, volume: 0.9, qwen: 'C:/Tools/qwen-voice/model' } }
  if (params.has('look')) settings.look = { size: params.get('look'), contrast: true, calm: true, shapes: true }
  let stop
  const listeners = {}
  const tell = name => listeners[name]?.forEach(fn => fn())
  const add = () => {
    const b = { ...book(3), id: `new${books.length}`, title: 'A Letter Just Arrived', created: new Date().toISOString() }
    books.push(b)
    tell('library')
    return { id: b.id }
  }
  return {
    library: async () => structuredClone(books),
    importFile: async () => add(),
    importBytes: async name => /\.(png|json)$/i.test(name) ? add() : { error: 'That file is not a character card.' },
    gameSettings: async () => RULES, gamePresets: async () => PRESETS,
    stopPlan: async () => { stop?.({ error: 'Stopped.', stopped: true }); return {} },
    start: async id => params.has('slow') ? new Promise(r => { stop = r }) : params.has('fail') ? { error: 'The AI service says the key is not accepted.' } : { saveId: `start-${id}` },
    setStory: async (id, part) => { if (part.game) books.find(b => b.id === id).game = part.game; return {} }, load: async () => ({ save: {} }),
    removeSave: async (id, saveId) => {
      const b = books.find(b => b.id === id)
      b.runs = b.runs.map(r => ({ ...r, saves: r.saves.filter(s => s.id !== saveId) })).filter(r => r.saves.length)
      if (!b.runs.length) b.last = null
      else if (b.last.saveId === saveId) b.last = { ...b.last, runId: b.runs[0].id, saveId: b.runs[0].saves[0].id }
      tell('library')
      return {}
    },
    removeStory: async id => { books.splice(books.findIndex(b => b.id === id), 1); tell('library'); return {} },
    settings: async () => structuredClone(settings),
    setSettings: async part => { for (const k of ['player', 'characters', 'off', 'text', 'voice', 'look']) if (k in part) settings[k] = part[k]; return {} },
    quit: async () => {},
    on: (name, fn) => { (listeners[name] ||= new Set()).add(fn); return () => listeners[name].delete(fn) }
  }
}

window.vn ??= mockVn(Number(params.get('mock') ?? 4))

// ?open=gallery|shot|settings|delete|saves shows that part by itself, for pictures of it
const want = params.get('open')
if (want) setTimeout(async () => {
  const press = async s => { document.querySelector(s)?.click(); await new Promise(r => setTimeout(r, 400)) }
  if (want === 'settings') return press('[data-menu="settings"]')
  if (want === 'help') return press('[data-menu="help"]')
  if (want === 'gallery') return press('[data-menu="gallery"]')
  if (want === 'shot') { await press('[data-menu="gallery"]'); return press('[data-shot="0"]') }
  await press('.case [data-id="b0"]')
  if (want === 'how') return press('[data-tab="how"]')
  if (want === 'saves') { await press('[data-tab="saves"]'); await press('.list [data-ask]') }
}, 800)

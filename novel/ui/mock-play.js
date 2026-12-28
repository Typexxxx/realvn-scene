// A pretend play session for a plain browser: index.html?mock=play#play/x/y. Never used beside the real one.
// &see=large|huge,contrast,calm,shapes sets the reader's switches.
// &at=recap|think|queue|help|peek|find|card|title|big|room|choices|log|menu|page|error|voice|voices|chapter|people3|people4|weather (&kind=rain|snow|fog|storm) puts the screen there by itself, for pictures.
import './mock.js'

const params = new URLSearchParams(location.search)
if (params.get('mock') === 'play') window.vn = { ...window.vn, ...mockPlay(params.get('at')) }

// No sound leaves this mock: the player is a stand-in that only keeps time ("app://mock/<seconds>.wav").
function silentAudio() {
  window.Audio = class {
    constructor(url) { this.duration = parseFloat(url.split('/').at(-1)); this.volume = 1 }
    play() {
      setTimeout(() => this.onloadedmetadata?.(), 10)
      this.end = setTimeout(() => this.onended?.(), this.duration * 1000)
      return Promise.resolve()
    }
    pause() { clearTimeout(this.end) }
  }
}

function mockPlay(at) {
  silentAudio()
  const see = (params.get('see') || '').split(',')
  // after the shelf has dressed the page from its own mock
  if (see[0]) setTimeout(() => { for (const v of see) document.documentElement.dataset[['large', 'huge'].includes(v) ? 'size' : v] = ['large', 'huge'].includes(v) ? v : 'true' }, 60)
  const speakers = [['serena', 'warm and gentle'], ['vivian', 'bright, a little sharp'], ['ono_anna', 'light and playful'], ['ryan', 'lively']].map(([id, about]) => ({ id, about }))
  const cast = [{ name: 'Elise', speaker: 'serena', by: 'qwen' }, { name: 'Sable', speaker: 'vivian', by: 'qwen' }]
  let voice = { engine: 'qwen', narrator: false, volume: .9 }
  const art = '../mockups/art/'
  const scene = (place, present, time = 'late evening') => ({ scene: { place, kind: 'house', time, present } })
  const say = (who, say, mood = 'neutral') => ({ who, say, mood })
  const TURNS = [
    [scene('The great hall', ['Elise']),
      { text: 'The front door had not been locked. By the time you noticed the candles, it had already swung shut behind you.' },
      { ...say('Elise', 'You are late. The letter said nine o’clock, and it is very nearly ten.', 'smile'), does: 'lifts the candle to your face' },
      { text: 'She does not look surprised to see you. She looks as if she has been counting.' },
      say('Elise', 'No matter. In this house we forgive one thing on the first night.'),
      scene('The great hall', ['Elise', 'Sable']),
      say('Sable', 'Only one? You are getting soft.', 'smug'),
      say('Elise', 'Sable. The guest has not had anything to drink.'),
      say('Sable', 'Then the guest can tell me how they got past the gate without a key.', 'smile'),
      { who: 'Sable', think: 'They are lying already. Good. This one might last the week.' },
      { choice: 'Show her the letter' }, { choice: 'Say the gate was open', stat: 'charm', level: 'hard' }, { choice: 'Ask who else is in the house' }],
    [say('Sable', 'Was it. How very careless of somebody.', 'smug'),
      { text: 'Elise sets down the candle. The flame leans toward the east wing, though no window is open.' },
      say('Elise', 'Nobody in this house is careless.'),
      scene('The cafe corner', ['Sable'], 'midnight'),
      { text: 'Sable leads you past the kitchens to a small table she clearly thinks of as hers.' },
      say('Sable', 'Sit. Now that she cannot hear us, ask me the thing you actually came to ask.'),
      { choice: 'Ask about the locked wing' }, { choice: 'Pick her pocket for the key', stat: 'nerve', level: 'hard' }],
    [say('Sable', 'The east wing. Of course.'),
      { text: 'For a long moment she only turns the key over in her fingers.' },
      say('Sable', 'Tomorrow, when the bells have stopped. Bring nothing that shines.'),
      { chapter: 'done' }, { choice: 'Agree' }],
    [scene('The great hall', ['Elise'], 'dawn'), say('Elise', 'Good morning. You slept in the wrong room.'), { choice: 'Apologise' }]
  ]
  const people = { Elise: { neutral: `${art}elise_big.webp` }, Sable: { neutral: `${art}sable_big.webp` } }
  const rooms = { 'The great hall|late evening': `${art}hall.webp`, 'The great hall|dawn': `${art}hall.webp`, 'The cafe corner|midnight': `${art}cafe.webp`, 'The harbour steps|late evening': `${art}garden.webp` }
  if (at === 'weather') TURNS[0] = [{ scene: { place: 'The harbour steps', kind: 'harbour', time: 'late evening', present: ['Elise'] } }, ...TURNS[0].slice(1, 3), { choice: 'Stay' }]
  const many = { people3: 3, people4: 4 }[at]
  if (many) {
    const names = ['Elise', 'Sable', 'Mira', 'Noor'].slice(0, many)
    TURNS[0] = [scene('The great hall', names), say('Sable', 'All of us at once. How cosy.', 'smug'), { choice: 'Agree' }]
  }
  const late = at === 'title', bare = at === 'card'   // bare: nothing painted, only the card's picture
  let turns = [{ you: '', beats: TURNS[0] }], failed = false, chapterNo = 1, began = true
  const now = { art: { queue: at === 'queue' ? { now: 'room', name: 'the harbour', waiting: 2, comfy: 'ok' } : undefined, scene: null, scenePending: !bare, rooms: bare ? {} : rooms, people: bare ? {} : { ...people, Mira: { neutral: `${art}mira_big.webp` }, Noor: { neutral: `${art}elise_big.webp` } }, comfy: bare ? 'closed' : 'ok', card: `${art}mira_big.webp` } }
  const listeners = {}
  const emit = (name, value) => listeners[name]?.forEach(fn => fn(value))
  const roomOnly = many || at === 'weather'   // no big picture: straight to the room
  if (roomOnly) now.art.scenePending = false
  if (!late && !bare && !roomOnly) setTimeout(() => emit('art', now.art = { ...now.art, scene: `${art}hall.webp`, scenePending: false }), at ? 30 : 4500)

  const play = (extra = {}) => structuredClone({
    storyId: 'x', saveId: 'y', title: 'House of Wax and Roses', player: 'Alex', name: 'Elise',
    chapter: { no: chapterNo, of: 8, title: chapterNo > 1 ? 'House rules' : 'The door left open', justBegan: began },
    setting: 'historical', canRewindTo: turns.map((t, i) => i).slice(1), recap: at === 'recap' ? { text: 'You came to the house an hour late. Elise let it pass, once. Sable wants to know how you got through a locked gate.', days: 3 } : null,
    statuses: [{ name: 'soaked', note: 'You came in from the rain.', good: false }, { name: 'curious', note: 'You notice more.', good: true }, { name: 'late', note: 'Elise counted.', good: null }],
    premise: 'A great house that takes in one guest a year, and two maids who disagree about whether this one should leave.',
    turns, writing: false, art: now.art, now: { day: 1, weekday: 'Friday', clock: '21:50', part: 'evening', place: 'The great hall', roll: null },
    odds: { 2: { stat: 'charm', chance: 55 } }, notices: [], canRewind: turns.length > 1,
    pages: [...['map', 'people', 'journal', 'calendar', 'jobs', 'shop', 'casino', 'stocks', 'phone', 'chess', 'make'].map(key => ({ key, data: { key }, badge: key === 'phone' ? 3 : 0 })),
      { key: 'weather', data: { now: { kind: params.get('kind') || 'rain', words: '' } } }], ...extra
  })
  const sleep = ms => new Promise(r => setTimeout(r, ms))

  if (at) setTimeout(async () => {
    const press = key => dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true }))
    const click = s => document.querySelector(s)?.click()
    const until = async (times) => { for (let k = 0; k < times; k++) { press('Enter'); await sleep(20) } }
    await sleep(100)
    if (at === 'title' || at === 'recap') return
    press('Enter')                         // leave the chapter page
    if (at === 'big') return until(1)
    if (at === 'room' || bare) return until(9)     // Sable and Elise both there, Sable talking
    if (at === 'voice') return until(9)
    if (at === 'think') return until(15)
    if (at === 'queue') return until(9)
    if (many || at === 'weather') return until(3)
    await until(30)
    if (at === 'help' || at === 'peek') { press('Escape'); await sleep(50); return [...document.querySelectorAll('.pl-menu button')].find(b => b.textContent.startsWith(at === 'help' ? 'How' : 'What'))?.click() }
    if (at === 'find') {
      click('button.pl-strip'); await sleep(500); await until(12); click('.pl-bar button:first-child')
      const input = document.querySelector('.pl-find input'); input.value = 'careless'; return input.dispatchEvent(new Event('input'))
    }
    if (at === 'chapter') {   // two turns, the second ends the chapter; the third opens the next one's page
      for (const k of [1, 1]) { click('button.pl-strip'); await sleep(500); await until(12) }
      await sleep(2500)
      return click('button.pl-strip')
    }
    if (at === 'voices') { press('Escape'); await sleep(50); [...document.querySelectorAll('.pl-menu button')].find(b => b.textContent.startsWith('Voices'))?.click() }
    if (at === 'log') click('.pl-bar button:first-child')
    if (at === 'menu') press('Escape')
    if (at === 'page') click('.pl-charms button:nth-child(7)')
    if (at === 'error') click('button.pl-strip')
    if (at === 'turn') { click('button.pl-strip:nth-child(2)'); await sleep(1200); await until(4) }
  }, 100)

  return {
    play: async () => play(),
    async turn(you) {
      if ((at === 'error' && !failed) || you === 'fail') { failed = true; return { error: 'The AI service did not answer. Your story is as you left it.' } }
      const beats = TURNS[Math.min(turns.length, TURNS.length - 1)]
      if (began && turns.length > 1) began = false
      for (const beat of beats) { await sleep(at ? 30 : 400); emit('beat', { beat }) }
      turns = [...turns, { you, beats }]
      if (beats.some(b => b.chapter)) { chapterNo++; began = true } else began = false
      const risky = TURNS[turns.length - 2]?.find(b => b.stat && b.choice === you)
      return play(risky ? { now: { place: 'The great hall', roll: { stat: risky.stat, chance: 55, rolled: 31, ok: true } }, notices: [{ id: `n${turns.length}`, kind: 'mood', text: 'Sable will remember that.' }] } : {})
    },
    stop: async () => play(),
    act: async () => ({ play: play(), notices: ['You put the cards down.'], turn: '' }),
    saveAs: async () => ({ saveId: 'q' }),
    rewind: async () => { turns = turns.slice(0, -1); return play() },
    rewindTo: async n => { turns = turns.slice(0, n); return play() },
    peek: async () => ({ sent: '[Scene: The great hall, late evening]\nShow her the letter', answer: '{"who":"Sable","say":"Was it."}' }),
    savePicture: async () => ({ path: 'Pictures/RealVN/hall.webp' }),
    leave: async () => ({}),
    library: async () => [{ id: 'x', runs: [{ saves: [{ id: 'y', chapter: 0, place: 'The great hall', at: new Date().toISOString(), auto: true }] }], art: {}, chapters: [], title: 'House of Wax and Roses', created: '' }],
    settings: async () => ({ player: 'Alex', plan: {}, write: {}, comfy: '', voice }),
    setSettings: async part => { if (part.voice) voice = part.voice; return {} },
    say: async line => { await sleep(at ? 30 : 700); return { url: `app://mock/${Math.max(at ? 30 : 1, line.text.length / 14).toFixed(1)}.wav`, by: 'qwen' } },
    hush: async () => ({}),
    voices: async () => structuredClone({ people: cast, speakers }),
    setVoice: async (name, speaker) => { cast.find(p => p.name === name).speaker = speaker; return {} },
    on: (name, fn) => { (listeners[name] ||= new Set()).add(fn); return () => listeners[name].delete(fn) }
  }
}

// Work: a board of jobs per place and story day, a wish for a career, and two ways to do a job. Only this code pays.
import { coin, earn } from './money.js'
import { chance } from '../../../extension/engine/dice.js'
import { STATS, LEVELS } from '../../../extension/engine/tag.js'
import { list, obj, clip, clamp, soundsUnderage } from '../../../extension/engine/text.js'

const TAKEN_MAX = 3
const MINOR = /\b(child|children|kids?|baby|babies|babysit\w*|nann(y|ies|ying)|toddlers?|infants?|teen\w*|minors?|pupils?|\w*school\w*|kindergarten|day-?care|nursery|orphan\w*|youngsters?|little (boy|girl)s?)\b/i
const minor = t => MINOR.test(t) || soundsUnderage(t)

// title, who, note, stat, level, hours, pay in days
const BOARDS = {
  modern: [['Cover a shift', 'the manager', 'Somebody called in sick. Smile and keep up.', 'charm', 'normal', 6, 1],
    ['Unload a delivery', 'a shop owner', 'Forty boxes, one narrow door.', 'strength', 'easy', 3, 0.6],
    ['Courier run', 'a busy office', 'Across town before the desk closes.', 'agility', 'normal', 2, 0.5],
    ['Find a lost keepsake', 'a worried neighbour', 'Last seen somewhere on the way home.', 'senses', 'hard', 4, 1.5]],
  fantasy: [['Cellar full of rats', 'the innkeeper', 'Big ones. Bring a stout stick.', 'agility', 'normal', 3, 0.8],
    ['Guard a wagon', 'a travelling merchant', 'The road has been unkind lately.', 'nerve', 'hard', 8, 2],
    ['Gather moon herbs', 'the apothecary', 'The silver-leaved ones only.', 'senses', 'normal', 4, 1],
    ['Haul ale barrels', 'the brewer', 'Up from the cart, down to the cellar.', 'strength', 'easy', 3, 0.5]],
  historical: [['Copy a ledger', 'a counting house', 'A clean hand and no blots.', 'wits', 'normal', 5, 1],
    ['Carry a sealed letter', 'a discreet gentleman', 'Ask nothing and be quick.', 'agility', 'normal', 3, 0.8],
    ['Work the market stall', 'a trader', 'Sell it all before the bell.', 'charm', 'easy', 6, 0.7],
    ['Night watch', 'the warehouse keeper', 'Stay awake. Somebody has been at the locks.', 'nerve', 'hard', 8, 1.6]],
  scifi: [['Patch a coolant line', 'a dock chief', 'It is leaking on somebody important.', 'wits', 'normal', 3, 1],
    ['Cargo shuffle', 'a freighter crew', 'The loader drone is broken again.', 'strength', 'easy', 4, 0.6],
    ['Data drop', 'a quiet client', 'Hand it over in person. No network.', 'nerve', 'hard', 2, 1.8],
    ['Calm an angry customer', 'a noodle counter', 'He wants a refund for soup he ate.', 'charm', 'normal', 1, 0.4]]
}
const RANKS = {
  modern: ['New face', 'Reliable', 'Trusted', 'In demand'], fantasy: ['Stranger', 'Known face', 'Trusted hand', 'Spoken of in taverns'],
  historical: ['Stranger', 'Journeyman', 'Trusted', 'Renowned'], scifi: ['Unrated', 'Rated', 'Preferred contractor', 'Legend of the docks']
}
const RANK_AT = [0, 3, 8, 15]

const setting = story => BOARDS[story.plan?.setting] ? story.plan.setting : 'modern'
const placeOf = save => clip(save.game.place || save.place, 60) || 'town'
const payOf = (story, n) => clamp(Math.round(n), Math.ceil(coin(story).day * 0.3), coin(story).day * 5)
const written = (ctx) => BOARDS[setting(ctx.story)].map(([title, from, note, stat, level, hours, days], i) =>
  ({ id: `w${ctx.day}.${i}.${placeOf(ctx.save)}`, title, from, note, stat, level, hours, pay: payOf(ctx.story, days * coin(ctx.story).day) }))

/** The AI's jobs, every field checked. Anything about a minor is dropped. */
function read(ctx, text, max) {
  let got = []
  try { got = list(JSON.parse(String(text).match(/\[[\s\S]*\]/)?.[0] ?? '[]')) } catch {}
  const s = ctx.save.world.jobs
  return got.map(obj).flatMap(j => {
    const title = clip(j.title, 50), from = clip(j.from, 40), note = clip(j.note, 140)
    const secret = clip(j.secret, 200)
    if (!title || minor(`${title}. ${from}. ${note}. ${secret}`)) return []
    return [{ id: `j${++s.n}`, title, from: from || 'a stranger', note, secret,
      stat: STATS.includes(j.stat) ? j.stat : 'wits', level: Object.hasOwn(LEVELS, j.level) ? j.level : 'normal',
      hours: clamp(Math.round(Number(j.hours)) || 4, 1, 72), pay: payOf(ctx.story, Number(j.pay) || coin(ctx.story).day) }]
  }).slice(0, max)
}

function ask(ctx, wanted) {
  const { story, save } = ctx, money = coin(story)
  return {
    system: 'You write paid jobs for a story game. Reply with a JSON array only. Every job and everyone in it is adult work for adults (18+). ' +
      'Each entry: {"title": short, "from": who pays, "note": one line as pinned on a board, "stat": one of ' + STATS.join('/') +
      ', "level": one of ' + Object.keys(LEVELS).join('/') + ', "hours": number, "pay": number, "secret": usually "", now and then one line the worker does not know yet}',
    prompt: `Setting: ${setting(story)}${story.plan?.genre ? ', ' + story.plan.genre : ''}. ${clip(story.plan?.premise, 300)}\n` +
      `Place: ${placeOf(save)}. An ordinary day's pay is ${money.day} ${money.name}; pay between ${Math.ceil(money.day * 0.3)} and ${money.day * 5}.\n` +
      (wanted ? `The player says: "I want to be ${wanted}". Give up to 3 different versions of that work which fit this world.`
        : 'Give 3 to 5 different jobs somebody would offer here.'),
    max: 700
  }
}

const shown = ({ secret, ...job }) => job
const rankNames = ctx => ctx.save.world.jobs.ranks || RANKS[setting(ctx.story)]

/** `offer: Mira: fix the roof: 80` from the hidden line. */
function offered(ctx, text) {
  const s = ctx.save.world.jobs
  const m = text.match(/^([^:]+):\s*([^:]+?)\s*(?::\s*\D?(\d+)[^:]*)?$/)
  if (!m) return []
  const from = clip(m[1], 40), title = clip(m[2], 50)
  if (!from || !title || minor(`${title}. ${from}`)) return []
  const job = { id: `o${++s.n}`, title, from, note: `${from} asked you in person.`, stat: 'wits', level: 'normal', hours: 4,
    pay: payOf(ctx.story, Number(m[3]) || coin(ctx.story).day), offered: true }
  s.offers = [job, ...(s.offers || []).filter(o => o.from !== from || o.title !== title)].slice(0, 3)
  return [`${from} offers work: ${title}, ${job.pay} ${coin(ctx.story).name}. It is on the board.`]
}

/** The board for here and today, made on first need so what was taken stays gone. */
function board(ctx) {
  const s = ctx.save.world.jobs
  if (s.day !== ctx.day) Object.assign(s, { day: ctx.day, boards: {} })
  return s.boards[placeOf(ctx.save)] ||= { asked: false, list: written(ctx) }
}

function finish(ctx, job, ok) {
  const s = ctx.save.world.jobs
  s.taken = s.taken.filter(j => j.id !== job.id)
  if (s.playing === job.id) s.playing = null
  if (ok) { s.done++; earn(ctx.save, job.pay, job.title) }
}

export default {
  key: 'jobs',
  start: () => ({ day: -1, boards: {}, wants: [], wish: '', taken: [], playing: null, done: 0, n: 0, last: '', offers: [], ranks: null }),

  view(ctx) {
    const s = ctx.save.world.jobs, here = s.day === ctx.day && s.boards[placeOf(ctx.save)]
    const at = RANK_AT.findLastIndex(n => s.done >= n)
    return { setting: setting(ctx.story), coin: coin(ctx.story).name, sign: coin(ctx.story).sign, place: placeOf(ctx.save), day: ctx.day,
      board: [...s.offers || [], ...here ? here.list : written(ctx)].map(shown), asked: !!here && here.asked, ranked: !!s.ranks, wants: s.wants.map(shown), wish: s.wish,
      taken: s.taken.map(j => ({ ...shown(j), playing: j.id === s.playing, chance: chance(ctx.save.game, j.stat, j.level) })),
      done: s.done, rank: rankNames(ctx)[at], next: (RANK_AT[at + 1] || s.done) - s.done, last: s.last }
  },

  act(ctx, a) {
    const s = ctx.save.world.jobs
    if (a.type === 'board') return board(ctx).asked ? {} : { ask: ask(ctx) }
    if (a.type === 'ranks') {
      return s.ranks ? {} : { ask: {
        system: 'Reply with a JSON array only: 4 short names for how well known a worker is, from nobody to the best, in the words of this world.',
        prompt: `Setting: ${setting(ctx.story)}. ${clip(ctx.story.plan?.premise, 300)}`, max: 80
      } }
    }
    if (a.type === 'want') {
      const wish = clip(a.text, 60)
      if (!wish) return { error: 'Say what you want to be.' }
      if (minor(wish)) return { error: 'No work like that here.' }
      return { ask: ask(ctx, wish) }
    }
    if (a.type === 'take') {
      const here = board(ctx), job = [...s.offers || [], ...here.list, ...s.wants].find(j => j.id === a.id)
      if (!job) return { error: 'That note is gone.' }
      if (s.taken.length >= TAKEN_MAX) return { error: `You already hold ${TAKEN_MAX} jobs.` }
      here.list = here.list.filter(j => j !== job)
      s.offers = (s.offers || []).filter(j => j !== job)
      s.wants = s.wants.filter(j => j !== job)
      s.taken = [...s.taken, job]
      return { notices: [`Taken: ${job.title}`] }
    }
    const job = s.taken.find(j => j.id === a.id)
    if (!job) return { error: 'You do not have that job.' }
    if (a.type === 'cancel') {
      finish(ctx, job, false)
      return { notices: [`Given up: ${job.title}`], happened: `The player gave up the job "${job.title}" for ${job.from}.` }
    }
    if (a.type === 'skip') {
      if (s.playing === job.id) return { error: 'You are in the middle of that one.' }
      const ok = 1 + Math.floor(ctx.rng() * 100) <= chance(ctx.save.game, job.stat, job.level)
      finish(ctx, job, ok)
      s.last = `${job.title}: ${ok ? `done well, ${job.pay} ${coin(ctx.story).name}` : 'it went badly, no pay'} (${job.hours} h)`
      return { minutes: job.hours * 60, notices: [s.last], happened: `The player already spent ${job.hours} hours on the job "${job.title}" for ${job.from} and it went ` +
        (ok ? `well; ${job.pay} ${coin(ctx.story).name} were paid.` : 'badly; nothing was paid.') }
    }
    if (a.type === 'play') {
      if (s.playing) return { error: 'Finish the job you are on first.' }
      s.playing = job.id
      return { turn: `I get started on the job "${job.title}" for ${job.from}.` }
    }
    return {}
  },

  answer(ctx, a, text) {
    const s = ctx.save.world.jobs
    if (a.type === 'ranks') {
      let got = []
      try { got = list(JSON.parse(String(text).match(/\[[\s\S]*\]/)?.[0] ?? '[]')).map(n => clip(n, 30)).filter(n => n && !minor(n)) } catch {}
      s.ranks = got.length === 4 ? got : RANKS[setting(ctx.story)]
      return {}
    }
    if (a.type === 'want') {
      const got = read(ctx, text, 3)
      if (!got.length) return { error: 'No work like that turned up. Try other words.' }
      Object.assign(s, { wants: got, wish: clip(a.text, 60) })
      return {}
    }
    const here = board(ctx), got = read(ctx, text, 5)
    // A thin or unreadable answer is filled up with the jobs written here.
    Object.assign(here, { asked: true, list: [...got, ...here.list.slice(0, Math.max(0, 3 - got.length))] })
    return {}
  },

  tell({ save }) {
    const s = save.world.jobs, job = s.taken.find(j => j.id === s.playing)
    if (!job) return 'When somebody offers the player paid work, add to the game line: offer: Mira: fix the roof: 80'
    const secret = job.secret ? ` Hidden from the player, let it come out during the job: ${job.secret}` : ''
    return `The player is doing a paid job now: "${job.title}" for ${job.from} (${job.note}). The game pays it, so add no money line for it.${secret}\n` +
      'Once it is clearly finished add to the game line: job: done, or job: failed if it can no longer be done.'
  },

  hear(ctx, entries) {
    const s = ctx.save.world.jobs
    const offers = entries.filter(e => e.key === 'offer').flatMap(e => offered(ctx, e.text))
    const end = entries.map(e => e.key === 'job' && e.text.match(/^(done|failed)\b/i)?.[1].toLowerCase()).find(Boolean)
    const job = s.taken.find(j => j.id === s.playing)
    if (!end || !job) return offers
    finish(ctx, job, end === 'done')
    s.last = `${job.title}: ${end === 'done' ? `done, ${job.pay} ${coin(ctx.story).name}` : 'failed, no pay'}`
    return [...offers, end === 'done' ? `Job done: ${job.title}, +${job.pay} ${coin(ctx.story).name}` : `Job failed: ${job.title}`]
  }
}

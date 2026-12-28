// Money: one purse for everything. Prices are set against `day`, an ordinary day's pay in this world.
const WORLDS = {
  modern: { name: 'dollars', sign: '$', day: 120 }, scifi: { name: 'credits', sign: '₢', day: 120 },
  fantasy: { name: 'crowns', sign: '♛', day: 12 }, historical: { name: 'coins', sign: '⛁', day: 12 }
}
const LOG_MAX = 60

export const coin = story => WORLDS[story.plan?.setting] || WORLDS.modern
export const have = save => save.world.money.have
export function earn(save, amount, why) {
  const m = save.world.money
  m.have += Math.round(amount)
  m.log = [...m.log, { mins: save.game.mins, amount: Math.round(amount), why }].slice(-LOG_MAX)
}
/** False, and nothing happens, when there is not enough. */
export function pay(save, amount, why) {
  if (!(amount >= 0) || Math.round(amount) > have(save)) return false
  earn(save, -amount, why)
  return true
}

export default {
  key: 'money',
  start: ({ story }) => ({ have: coin(story).day * 4, log: [] }),
  view: ({ story, save }) => ({ ...coin(story), have: have(save), log: save.world.money.log }),
  tell: ({ story, save }) => `The player carries ${have(save)} ${coin(story).name} (an ordinary day's pay is ${coin(story).day}). ` +
    'When money changes hands in your reply, add to the game line: money: -12 coffee, or money: +40 a favour paid back',
  hear({ story, save }, entries) {
    return entries.filter(e => e.key === 'money').flatMap(({ text }) => {
      const m = text.match(/^([+-])\s*\D?(\d+)\D*?\s+(.*)$/)
      if (!m) return []
      const why = m[3].slice(0, 80)
      const amount = m[1] === '+' ? Math.min(Number(m[2]), coin(story).day * 30) : -Math.min(Number(m[2]), have(save))
      if (!amount) return []
      earn(save, amount, why)
      return [`${amount > 0 ? '+' : '−'}${Math.abs(amount)} ${coin(story).name}: ${why}`]
    })
  }
}

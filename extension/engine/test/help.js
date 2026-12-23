import { newGame, step, note, view, readTag } from '../index.js'
export const game = (over = {}) => newGame({ seed: 7, main: 'Heather Vale', player: 'Sam', ...over })
export const reply = (s, tag = '', more = {}) =>
  step(s, { type: 'reply', facts: readTag(tag), present: ['Heather'], place: 'Harbour', user: 'hello', reply: 'She nods.', ...more })
export const run = (s, ...tags) => { for (const t of tags) s = reply(s, t).state; return s }
export const act = (s, a, more = {}) => step(s, { type: 'act', act: a, ...more })
export const set = (s, key, value) => act(s, 'setting', { key, value }).state
export const answer = (s, id, obj) => step(s, { type: 'answer', ask: id, text: typeof obj === 'string' ? obj : JSON.stringify(obj) })
export const heather = s => s.people['heather vale']
export const noteFor = (s, present = ['Heather'], last = '') => note(s, { present, last })
/** Heather with the given numbers and bond, set through the start answer. */
export function at(over, more = {}) {
  const s = reply(game(), '', more).state
  return answer(s, 'start', { nature: 'guarded and dry', jealousy: 'confronts', likes: 'the sea', secret: 'she sold the boat', ...over }).state
}
export { view, note, step, newGame, readTag }

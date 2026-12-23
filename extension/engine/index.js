// The story game rules. Pure: state is plain JSON and is never changed in place. No input throws.
import { newGame } from './state.js'
import { readTag } from './tag.js'
import { step as rawStep } from './step.js'
import { note as rawNote } from './note.js'
import { view as rawView } from './view.js'

export { SETTINGS } from './settings.js'
export { newGame, readTag }

// Last guard: a damaged saved state must not stop the chat.
export function step(state, event) {
  try { return rawStep(state, event) } catch { return { state: state ?? newGame(), notices: [], asks: [] } }
}
export function note(state, scene) {
  try { return rawNote(state, scene) } catch { return '' }
}
export function view(state) {
  try { return rawView(state) } catch { return rawView(newGame()) }
}

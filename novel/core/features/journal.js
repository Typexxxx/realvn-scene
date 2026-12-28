// The diary: what the story has told so far, and the player's own notes (never sent to the AI).
import { view as seen } from '../../../extension/engine/view.js'

const MAX = 100

export default {
  key: 'journal',
  start: () => ({ notes: [], n: 0 }),
  view({ story, save }) {
    const v = seen(save.game)
    const chapters = (story.plan?.chapters || []).slice(0, (save.chapter || 0) + 1).map(c => c.title)
    return { setting: story.plan?.setting || '', recap: v.recap || '', chapters, goals: v.goals || [], codex: v.codex || [], notes: save.world.journal.notes }
  },
  act({ save, day }, action) {
    const j = save.world.journal
    if (typeof action?.note === 'string' && action.note.trim()) {
      if (j.notes.length >= MAX) return { error: 'The journal is full. Tear out a note first.' }
      j.notes.push({ id: ++j.n, day: day + 1, text: action.note.trim().slice(0, 500) })
    } else if (j.notes.some(n => n.id === action?.removeNote)) j.notes = j.notes.filter(n => n.id !== action.removeNote)
    else return { error: 'There is nothing to write or tear out.' }
    return {}
  }
}

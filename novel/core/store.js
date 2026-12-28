// One folder per story: stories/<id>/story.json, card.png, saves/<id>.json.
import { mkdir, open, readFile, readdir, rename, rm } from 'node:fs/promises'
import { randomUUID } from 'node:crypto'
import { setTimeout as sleep } from 'node:timers/promises'
import { join } from 'node:path'

const BAD = '<>:"/\\\\|?*\\x00-\\x1f'
// Windows drops trailing dots and spaces, so ".. " would mean "..".
const SAFE_ID = new RegExp(`^[^${BAD}]*[^${BAD}. ]$`)

function safe(id) {
  if (typeof id !== 'string' || !SAFE_ID.test(id)) throw new Error('That is not a usable story or save name.')
  return id
}

function safeName(name) {
  const trim = (s) => s.replace(/^[ .]+|[ .]+$/g, '')
  const clean = trim(name.replace(new RegExp(`[${BAD}]`, 'g'), '_').replace(/ +/g, ' '))
  const short = trim([...clean].slice(0, 60).join('')) || 'story'
  return /^(CON|PRN|AUX|NUL|(COM|LPT)[1-9])$/i.test(short) ? `${short}_` : short
}

const missing = (error) => {
  if (error.code !== 'ENOENT') throw error
}

// Synced temp file first, then rename: a power cut leaves the old file or the new one.
async function writeAtomic(file, data) {
  const temp = `${file}.${randomUUID()}.tmp`
  const handle = await open(temp, 'w')
  try {
    await handle.writeFile(data)
    await handle.sync()
  } finally {
    await handle.close()
  }
  // Windows refuses the rename while someone reads the old file (the shelf, a virus scanner): wait and try again.
  for (let tries = 0; ; tries++) {
    try { return await rename(temp, file) } catch (error) {
      if (tries < 20 && ['EPERM', 'EACCES', 'EBUSY'].includes(error.code)) { await sleep(5 + tries * 5); continue }
      await rm(temp, { force: true })
      throw error
    }
  }
}

// One at a time per file, so that the app never reads what it is about to rename over.
const turns = new Map()
function inTurn(file, fn) {
  const done = (turns.get(file) || Promise.resolve()).then(fn)
  const tail = done.catch(() => {}).then(() => { if (turns.get(file) === tail) turns.delete(file) })
  turns.set(file, tail)
  return done
}

const writeJson = (file, value) => {
  const text = JSON.stringify(value, null, 2)  // as it is now, not as it is when its turn comes
  return inTurn(file, () => writeAtomic(file, text))
}

// null when there is no file, `broken` when it cannot be parsed.
async function readJson(file, broken) {
  const text = await inTurn(file, () => readFile(file, 'utf8')).catch(missing)
  if (text === undefined) return null
  try {
    const value = JSON.parse(text.replace(/^\ufeff/, ''))  // Notepad adds a mark
    return value && typeof value === 'object' ? value : broken
  } catch {
    return broken
  }
}

export function openStore(dir) {
  const root = join(dir, 'stories')
  const storyDir = (id) => join(root, safe(id))
  const savesDir = (storyId) => join(storyDir(storyId), 'saves')
  const saveFile = (storyId, id) => join(savesDir(storyId), `${safe(id)}.json`)
  const settingsFile = join(dir, 'settings.json')

  // Where a file lies says what it is (a copied folder keeps the old id inside), and one without its main part is damaged.
  const shaped = async (file, names, whole) => {
    const broken = { id: names.id, broken: true }
    const value = await readJson(file, broken)
    return value && value !== broken ? (whole(value) ? { ...value, ...names } : broken) : value
  }
  const story = async (id) => shaped(join(storyDir(id), 'story.json'), { id }, (v) => typeof v.card?.name === 'string')
  const save = async (storyId, id) => shaped(saveFile(storyId, id), { id, storyId }, (v) => Array.isArray(v.turns))
  const putStory = async (s) => writeJson(join(storyDir(s.id), 'story.json'), s)

  async function newFolder(name) {
    await mkdir(root, { recursive: true })
    const base = safeName(name)
    for (let n = 1; ; n++) {
      const id = n === 1 ? base : `${base} (${n})`
      try {
        await mkdir(join(root, id))
        return id
      } catch (error) {
        if (error.code !== 'EEXIST') throw error
      }
    }
  }

  return {
    story,
    save,
    putStory,
    async stories() {
      const entries = await readdir(root, { withFileTypes: true }).catch(missing)
      const all = await Promise.all((entries ?? []).filter((e) => e.isDirectory()).map((e) => story(e.name)))
      return all.filter(Boolean)
    },
    async addStory(card, source, artBytes) {
      const id = await newFolder(card.name)
      if (artBytes) await writeAtomic(join(root, id, 'card.png'), artBytes)
      const added = {
        id,
        title: card.name,
        created: new Date().toISOString(),
        source,
        card: { ...card, art: artBytes ? 'card.png' : null },
        settings: { length: 'season', invent: 'some', plan: null, write: null },
        plan: null,
      }
      await putStory(added) // last, so a half-made story is never listed
      return added
    },
    async saves(storyId) {
      const names = await readdir(savesDir(storyId)).catch(missing)
      const ids = (names ?? []).filter((n) => n.endsWith('.json')).map((n) => n.slice(0, -5))
      return Promise.all(ids.map((id) => save(storyId, id)))
    },
    async putSave(s) {
      const file = saveFile(s.storyId, s.id)
      await mkdir(savesDir(s.storyId), { recursive: true })
      await writeJson(file, s)
    },
    async removeSave(storyId, id) {
      const file = saveFile(storyId, id)
      const trash = join(dir, 'trash')
      await mkdir(trash, { recursive: true })
      await rename(file, join(trash, `${storyId}-${id}-${randomUUID()}.json`))
    },
    async settings() {
      const value = await readJson(settingsFile, undefined)
      if (value === undefined) throw new Error('The settings file is damaged.')
      return value ?? {}
    },
    async putSettings(value) {
      await mkdir(dir, { recursive: true })
      await writeJson(settingsFile, value)
    },
  }
}

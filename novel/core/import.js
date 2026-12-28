// Card and chat readers, ported from extension/story_import (cards.py, chats.py).
import { inflateSync } from 'node:zlib'

export class ImportError extends Error {
  name = 'ImportError'
}

const PNG = Buffer.from('\x89PNG\r\n\x1a\n', 'latin1')
const fail = (message) => { throw new ImportError(message) }
const utf8 = (bytes) => new TextDecoder('utf-8', { fatal: true }).decode(bytes) // also drops a BOM
const isObject = (v) => v !== null && typeof v === 'object' && !Array.isArray(v)
const str = (v) => (typeof v === 'string' ? v : '')
const list = (v) => (Array.isArray(v) ? v : [])

function parseObject(text, message) {
  let value
  try { value = JSON.parse(text) } catch { fail(message) }
  return isObject(value) ? value : fail(message)
}

// Returns [keyword, value] of one PNG text chunk.
function textChunk(type, body) {
  const cut = (buf) => {
    const at = buf.indexOf(0)
    if (at < 0) fail('This picture is damaged, so its card cannot be read.')
    return [buf.subarray(0, at), buf.subarray(at + 1)]
  }
  const [key, rest] = cut(body)
  let value
  if (type === 'tEXt') value = rest.toString('latin1')
  else if (type === 'zTXt') value = inflateSync(rest.subarray(1)).toString('latin1')
  else {
    const payload = cut(cut(rest.subarray(2))[1])[1]
    value = utf8(rest[0] === 1 ? inflateSync(payload) : payload)
  }
  return [key.toString('latin1'), value]
}

function pngCard(data) {
  const found = {}
  for (let pos = PNG.length; pos < data.length;) {
    const end = pos + 12 <= data.length ? pos + 12 + data.readUInt32BE(pos) : Infinity
    if (end > data.length) fail('This picture is cut off. Download the card again.')
    const type = data.toString('latin1', pos + 4, pos + 8)
    if (type === 'IEND') break
    if (['tEXt', 'zTXt', 'iTXt'].includes(type)) {
      try {
        const [key, value] = textChunk(type, data.subarray(pos + 8, end - 4))
        found[key] = value
      } catch {
        fail('This picture is damaged, so its card cannot be read.')
      }
    }
    pos = end
  }
  const value = found.ccv3 ?? found.chara
  return value === undefined ? fail('This picture has no character card in it.') : decodeValue(value)
}

// Normally base64 JSON; some tools write the JSON as it is.
function decodeValue(value) {
  const compact = value.replace(/\s+/g, '')
  const message = 'The card inside this picture cannot be read.'
  if (!/^[A-Za-z0-9+/]*={0,2}$/.test(compact)) return parseObject(value, message)
  let text
  try { text = utf8(Buffer.from(compact, 'base64')) } catch { fail(message) }
  return parseObject(text, message)
}

function cardData(raw) {
  const message = 'This is a kind of card the app does not know.'
  if ('spec' in raw && !['chara_card_v2', 'chara_card_v3'].includes(raw.spec)) fail(message)
  if (!('spec' in raw) && !('data' in raw)) return raw
  return isObject(raw.data) ? raw.data : fail(message)
}

// some tools number the entries instead of listing them
const lore = (book) => list(isObject(book?.entries) ? Object.values(book.entries) : book?.entries)
  .filter((e) => e?.enabled !== false && str(e?.content))
  .map((e) => ({ keys: list(e.keys), text: e.content }))

export function readCard(bytes, filename) {
  const data = Buffer.from(bytes)
  const message = `${filename} is not a character card.`
  let raw
  if (data.subarray(0, PNG.length).equals(PNG)) raw = pngCard(data)
  else {
    let text
    try { text = utf8(data) } catch { fail(message) }
    raw = parseObject(text, message)
  }
  const d = cardData(raw)
  if (!str(d.name).trim()) fail('This card has no character name.')
  return {
    name: d.name,
    description: str(d.description),
    personality: str(d.personality),
    scenario: str(d.scenario),
    firstMessage: str(d.first_mes),
    greetings: list(d.alternate_greetings),
    examples: str(d.mes_example),
    lore: lore(d.character_book),
    art: null,
  }
}

// What stands in a chat but not in the story: notes out of character, hidden game lines, comments, rulers, marks for bold.
const told = mes => mes.replace(/<!--[\s\S]*?-->|\[\[[a-z]+:[\s\S]*?\]\]/gi, '')
  .replace(/\(\(\s*OOC\b[\s\S]*?(?:\)\)|$)|\(OOC\b[^)]*\)|\[OOC\b[^\]]*\]/gi, '')
  .replace(/^\s*(?:-{3,}|\*{3,}|_{3,})\s*$/gm, '').replace(/\*+/g, '').replace(/\n{3,}/g, '\n\n').trim()

export function readChat(text) {
  const bad = 'This file is not a SillyTavern chat.'
  const lines = text.replace(/^\ufeff/, '').split('\n').filter((l) => l.trim())
  const objects = lines.map((l) => parseObject(l, bad))
  const header = objects.length && !('mes' in objects[0]) ? objects.shift() : {}
  if (objects.some((m) => typeof m.mes !== 'string')) fail(bad)
  const messages = objects.filter((m) => !m.is_system)
  if (!messages.length) fail('This chat has no messages.')
  const speaker = messages.find((m) => !m.is_user && str(m.name).trim())
  const name = str(header.character_name).trim() || str(speaker?.name).trim() || 'Imported chat'
  const turns = []
  for (const m of messages.map(m => ({ ...m, mes: told(m.mes) }))) {
    if (!m.mes) continue
    if (m.is_user || !turns.length) turns.push({ you: m.is_user ? m.mes : '', beats: [] })
    if (!m.is_user) turns.at(-1).beats.push({ text: m.mes })
  }
  return { name, card: null, turns }
}

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { deflateSync } from 'node:zlib'
import { readCard, readChat, ImportError } from '../import.js'

const data = {
  name: 'Mira', description: '{{char}} is a bard.', personality: 'warm', scenario: 'A tavern.',
  first_mes: 'Hello, {{user}}.', mes_example: '<START>', alternate_greetings: ['Hi again.'],
  character_book: { entries: [
    { keys: ['tavern'], content: 'The Rusty Mug.' },
    { keys: ['off'], content: 'hidden', enabled: false },
  ] },
}
const v2 = { spec: 'chara_card_v2', data }
const v3 = { spec: 'chara_card_v3', data: { ...data, name: 'Mira v3' } }
const v1 = { name: 'Old Tom', description: 'Sailor.', first_mes: 'Ahoy.' }
const expected = {
  name: 'Mira', description: '{{char}} is a bard.', personality: 'warm', scenario: 'A tavern.',
  firstMessage: 'Hello, {{user}}.', greetings: ['Hi again.'], examples: '<START>',
  lore: [{ keys: ['tavern'], text: 'The Rusty Mug.' }], art: null,
}

const bytes = (s) => Buffer.from(s, 'utf8')
const b64 = (o) => Buffer.from(JSON.stringify(o)).toString('base64')
// The reader skips CRCs, so these stay zero.
const chunk = (type, body) => {
  const length = Buffer.alloc(4)
  length.writeUInt32BE(body.length)
  return Buffer.concat([length, Buffer.from(type, 'latin1'), body, Buffer.alloc(4)])
}
const png = (...chunks) => Buffer.concat([
  Buffer.from('\x89PNG\r\n\x1a\n', 'latin1'), chunk('IHDR', Buffer.alloc(13)), ...chunks, chunk('IEND', Buffer.alloc(0)),
])
const tEXt = (key, value) => chunk('tEXt', bytes(`${key}\0${value}`))
const zTXt = (key, value) => chunk('zTXt', Buffer.concat([bytes(`${key}\0\0`), deflateSync(value)]))
const iTXt = (key, value, packed) => chunk('iTXt', Buffer.concat([
  bytes(`${key}\0`), Buffer.from([packed ? 1 : 0, 0, 0, 0]), packed ? deflateSync(value) : bytes(value),
]))

test('v2 PNG gives the card shape', () => {
  assert.deepEqual(readCard(png(tEXt('chara', b64(v2))), 'm.png'), expected)
})

test('v3 PNG: ccv3 wins over chara; plain Uint8Array works', () => {
  const file = new Uint8Array(png(tEXt('chara', b64(v2)), tEXt('ccv3', b64(v3))))
  assert.equal(readCard(file, 'm.png').name, 'Mira v3')
})

test('zTXt, iTXt, wrapped unpadded base64, plain JSON value, bytes after IEND', () => {
  const wrapped = b64(v2).replace(/=+$/, '').replace(/.{76}/g, '$&\n')
  for (const file of [
    png(zTXt('chara', b64(v2))), png(iTXt('chara', b64(v2), true)), png(iTXt('chara', b64(v2), false)),
    png(tEXt('chara', wrapped)), png(tEXt('chara', JSON.stringify(v2))),
    Buffer.concat([png(tEXt('chara', b64(v2))), bytes('junk')]),
  ]) assert.deepEqual(readCard(file, 'm.png'), expected)
})

test('v1 JSON, BOM, and a v2 without spec', () => {
  assert.deepEqual(readCard(bytes('\ufeff' + JSON.stringify(v1)), 't.json'), {
    name: 'Old Tom', description: 'Sailor.', personality: '', scenario: '', firstMessage: 'Ahoy.',
    greetings: [], examples: '', lore: [], art: null,
  })
  assert.deepEqual(readCard(bytes(JSON.stringify({ data })), 'm.json'), expected)
})

test('bad card files throw ImportError with a sentence', () => {
  const bad = {
    'random PNG': png(tEXt('Comment', 'hello')),
    'truncated PNG': png(tEXt('chara', b64(v2))).subarray(0, 60),
    'bad chunk value': png(tEXt('chara', '!!not a card!!')),
    'bad zTXt': png(chunk('zTXt', bytes('chara\0\0nope'))),
    empty: Buffer.alloc(0),
    garbage: bytes('\x00\x01garbage'),
    array: bytes('[1, 2]'),
    'no name': bytes(JSON.stringify({ description: 'x' })),
    'blank name': bytes(JSON.stringify({ ...v1, name: '   ' })),
    'unknown spec': bytes(JSON.stringify({ spec: 'other', data })),
    'data not object': bytes(JSON.stringify({ data: 5 })),
  }
  for (const [label, file] of Object.entries(bad)) {
    assert.throws(() => readCard(file, 'c'), (e) => e instanceof ImportError && /\.$/.test(e.message), label)
  }
})

const jsonl = (...o) => o.map((x) => JSON.stringify(x)).join('\n') + '\n'

test('JSONL chat becomes turns', () => {
  const text = '\ufeff' + jsonl(
    { user_name: 'Ash', character_name: ' Mira ' },
    { name: 'Mira', mes: 'Hello, {{user}}.' },
    { name: 'Ash', is_user: true, mes: 'Hi!' },
    { is_system: true, mes: 'note' },
    { name: 'Mira', mes: 'Welcome.' },
    { name: 'Mira', mes: 'Sit.' },
    { is_user: true, mes: 'Ok' },
  ) + '\n\n'
  assert.deepEqual(readChat(text), {
    name: 'Mira', card: null,
    turns: [
      { you: '', beats: [{ text: 'Hello, {{user}}.' }] },
      { you: 'Hi!', beats: [{ text: 'Welcome.' }, { text: 'Sit.' }] },
      { you: 'Ok', beats: [] },
    ],
  })
})

test('chat name falls back to first character message, then a default', () => {
  assert.equal(readChat(jsonl({ is_user: true, name: 'Ash', mes: 'hi' }, { name: ' Rin ', mes: 'yo' })).name, 'Rin')
  assert.equal(readChat(jsonl({ is_user: true, mes: 'hi' })).name, 'Imported chat')
})

test('bad chats throw ImportError', () => {
  for (const text of ['', '{oops\n', '[1]\n', 'null\n', jsonl({ user_name: 'A' }),
    jsonl({ user_name: 'A' }, { name: 'M' }), jsonl({ mes: 5 }), jsonl({ is_system: true, mes: 'x' })]) {
    assert.throws(() => readChat(text), ImportError, text)
  }
})
test('notes out of character, hidden lines and marks stay out of the story', () => {
  const mes = '*She smiles.* "**Sit**," she says.\n\n---\n\n((OOC: Status: **calm** (very)\nmore notes))'
  const { turns } = readChat([JSON.stringify({ name: 'Mia', is_user: false, mes }), JSON.stringify({ name: 'Al', is_user: true, mes: '((OOC: faster please))' }),
    JSON.stringify({ name: 'Mia', is_user: false, mes: 'Rain. (OOC: ok) [[game: hp -1]]' })].join('\n'))
  assert.deepEqual(turns, [{ you: '', beats: [{ text: 'She smiles. "Sit," she says.' }, { text: 'Rain.' }] }])
})

test('a lorebook whose entries are numbered keys, not a list, is kept', () => {
  const got = readCard(bytes(JSON.stringify({ name: 'A', character_book: { entries: { 0: { keys: ['sea'], content: 'Salt.' } } } })), 'a.json')
  assert.deepEqual(got.lore, [{ keys: ['sea'], text: 'Salt.' }])
})

// A readable 12-reply story. Run `node test/example.test.js` to see the note and the view.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { game, reply, act, answer, noteFor, view } from './help.js'

test('twelve replies', () => {
  let s = reply(game({ card: 'Heather runs a boat shop in the harbour.' })).state
  s = answer(s, 'start', { nature: 'Dry, guarded, loyal once she trusts you', jealousy: 'quiet', likes: 'the sea and honest people', secret: 'she owes money to the harbour master', warmth: 30, trust: 30, desire: 10, stats: { charm: 4, wits: 3 } }).state
  const tags = [
    'time +30m | feel Heather: trust up a little, because you helped her carry rope | goal new: repair the old boat',
    'feel Heather: warmth up, because you listened | fact Harbour Nine: the old smugglers\' dock',
    'feel Mira: warmth up, because you bought bread | place Bakery: warm, smells of rye',
    'promise Sam: bring new sails | status you: +tired 5h',
    'time +3h | feel Heather: trust up a lot, because you were honest',
    'feel Heather: warmth up a lot, desire up | bond Heather: friends',
    'saw Mira: Sam hid a letter from the harbour master',
    'time next morning | goal done: bring new sails',
    'feel Heather: desire up a lot, warmth up, because of the new sails',
    'feel Heather: desire up a lot | risk 1: charm normal | risk 2: wits hard',
    'status Heather: +happy 8h | feel Heather: trust up'
  ]
  for (const [i, tag] of tags.entries())
    s = reply(s, tag, { present: i === 2 ? ['Mira'] : ['Heather'], place: i === 2 ? 'Bakery' : 'Harbour' }).state
  s = act(s, 'pick', { n: 1, text: 'ask Heather to show you Harbour Nine' }).state
  const n = noteFor(s, ['Heather'], 'Show me Harbour Nine.')
  assert.ok(n.length <= 1200)
  assert.equal(view(s).people[0].stands, 'friend')
  if (process.argv[1]?.endsWith('example.test.js')) console.log(`\n--- note (${n.length}) ---\n${n}\n--- view ---\n${JSON.stringify(view(s), null, 1)}`)
})

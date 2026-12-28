import test from 'node:test'
import assert from 'node:assert/strict'
import { mkdtemp, mkdir, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { openVn } from '../../shell/library.js'

const temp = () => mkdtemp(join(tmpdir(), 'jf-'))
async function put(dir, id, name) {
  await mkdir(join(dir, id), { recursive: true })
  await writeFile(join(dir, id, 'card.json'), JSON.stringify({ name, description: 'A 30 year old baker.', first_mes: 'Hello.' }))
  await writeFile(join(dir, id, 'bundle.json'), JSON.stringify({ id, revision: 'r1', files: [{ kind: 'card', name: 'card.json' }] }))
}
async function setup(t, more = {}) {
  const usual = await temp(), chosen = await temp(), data = await temp()
  await put(usual, 'mia-1', 'Mia')
  await put(chosen, 'rosa-1', 'Rosa')
  const vn = openVn({ data, lock: {}, noPaint: true, janitor: usual, ...more })
  t.after(() => vn.close())
  const names = async () => (await vn.library()).map(b => b.name).sort().join()
  // the watcher looks every 4 seconds
  const until = async want => { for (let i = 0; i < 300 && await names() !== want; i++) await new Promise(r => setTimeout(r, 20)); assert.equal(await names(), want) }
  return { vn, chosen, usual, until }
}

test('the folder named in Settings is watched without a restart; empty goes back to the usual one', async t => {
  const { vn, chosen, usual, until } = await setup(t)
  await until('Mia')
  await vn.setSettings({ characters: ` ${chosen} ` })
  assert.equal((await vn.settings()).characters, chosen)
  await until('Mia,Rosa')
  await vn.setSettings({ characters: '' })
  await put(usual, 'ana-1', 'Ana')
  await until('Ana,Mia,Rosa')
})
test('VN_JANITOR wins over the setting', async t => {
  const fixed = await temp()
  await put(fixed, 'eve-1', 'Eve')
  const { vn, chosen, until } = await setup(t, { janitorFixed: fixed })
  await vn.setSettings({ characters: chosen })
  await until('Eve')
  await new Promise(r => setTimeout(r, 300))
  await until('Eve')
})

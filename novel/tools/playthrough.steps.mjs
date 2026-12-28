// The player's hands for tools/playthrough.mjs. PHASE 1: a new story to its end. PHASE 2: start again, load, carry on.
const CARD = {
  spec: 'chara_card_v2',
  data: {
    name: 'Ada Quill',
    description: 'A 34 year old lighthouse keeper in a yellow raincoat. She has a small brown dog called Biscuit.',
    personality: 'Calm, dry, worries quietly.',
    scenario: 'A storm is coming and the dog is missing.',
    first_mes: 'The lamp turns over the black water. "He is not in his basket," Ada says. "Will you help me look, {{user}}?"'
  }
}

export default async function ({ js, until, wait, shot, page }) {
  const errors = []
  page.on('console-message', e => { if (e.level === 'error') errors.push(e.message) })
  let n = Number(process.env.PHASE) === 2 ? 40 : 0
  const picture = async name => { await wait(700); await shot(`${String(++n).padStart(2, '0')}-${name}`) }
  const q = s => JSON.stringify(s)
  const has = s => js(`!!document.querySelector(${q(s)})`)
  const click = async s => { await until(`!!document.querySelector(${q(s)})`, 20000); await js(`document.querySelector(${q(s)}).click()`); await wait(250) }
  const press = async (s, word) => {   // the button that says this
    await until(`[...document.querySelectorAll(${q(s)})].some(b => b.textContent.startsWith(${q(word)}))`, 20000)
    await js(`[...document.querySelectorAll(${q(s)})].find(b => b.textContent.startsWith(${q(word)})).click()`)
    await wait(300)
  }
  const key = async k => { await js(`dispatchEvent(new KeyboardEvent('keydown', { key: ${q(k)}, bubbles: true }))`); await wait(250) }
  const noSlip = async where => {
    const said = await js(`document.querySelector('.pl-slip p, #over .slip p')?.textContent || ''`)
    if (said) throw new Error(`a message stands in the way ${where}: ${said}`)
  }
  /** Reads on, past the chapter page, until the player is asked to choose. */
  const read = async () => {
    for (let i = 0; i < 90; i++) {
      await noSlip('while reading')
      if (await has('.pl-asking .pl-choices button')) return
      if (await has('.pl-card button')) await click('.pl-card button')
      else if (await has('#play')) await js(`document.querySelector('#play .pl-stage').click()`)
      await wait(250)
    }
    throw new Error('never asked to choose')
  }
  const choose = async (k = 0) => { await read(); await js(`document.querySelectorAll('.pl-choices button.pl-strip')[${k}].click()`); await wait(600) }
  const say = async words => {
    await read()
    await js(`{ const i = document.querySelector('.pl-own input'); i.value = ${q(words)}; i.dispatchEvent(new Event('input')); document.querySelector('.pl-own').requestSubmit() }`)
    await wait(600)
  }
  const menu = async word => { await click('.pl-bar button:last-child'); await press('.pl-menu button', word) }
  const toShelf = async () => { await menu('Back to the shelf'); await until(`!document.querySelector('#play')`) }

  await until(`!!document.querySelector('#stage .case')`)
  // every note the player is shown is kept, to be checked at the end
  await js(`window.seen = []; new MutationObserver(all => all.forEach(m => m.addedNodes.forEach(n => n.matches?.('.pl-note') && seen.push(n.textContent)))).observe(document.body, { childList: true, subtree: true })`)

  if (process.env.PHASE === '2') {
    await picture('second-start-shelf')
    await js(`window.vn.setSettings({ voice: { engine: 'kokoro' } })`)
    await click('.menu [data-menu="continue"]')
    await until(`!!document.querySelector('#play .pl-text')?.textContent`)
    await picture('continued-after-restart')
    await read()
    await picture('picture-could-not-be-painted')
    await menu('Load')
    await until(`[...document.querySelectorAll('.pl-saves button')].some(b => b.textContent.includes('Before the chapel'))`)
    await picture('load-list')
    if (await js(`[...document.querySelectorAll('.pl-saves span')].some(s => s.textContent.includes('chapter 4'))`)) throw new Error('a save says chapter 4 of 3')
    await press('.pl-saves button', 'Before the chapel')
    await until(`!!document.querySelector('#play .pl-text')?.textContent`)
    await read()
    await picture('loaded-save')
    for (let i = 0; i < 6 && !await has('.pl-sound:not([hidden])'); i++) {   // on to a line somebody says
      await js(`document.querySelector('.pl-choices button.pl-strip').click()`); await wait(600)
      for (let k = 0; k < 6 && !await has('.pl-sound:not([hidden])') && !await has('.pl-asking .pl-choices button'); k++) { await js(`document.querySelector('#play .pl-stage').click()`); await wait(200) }
    }
    await until(`!!document.querySelector('.pl-sound.pl-playing, .pl-sound.pl-ended')`, 60000)
    console.log('a voice line was made and played (muted)')
    await menu('Voices')
    await until(`!!document.querySelector('.pl-voice')`)
    await picture('voices')
    await key('Escape')
    await read()
    await say('pull the plug')
    await until(`!!document.querySelector('.pl-slip')`)
    await picture('writer-unreachable')
    await press('.pl-slip button', 'Not now')
    await choose(0)
    await read()
    await toShelf()
    if (errors.length) throw new Error(`errors on screen: ${errors.join(' | ')}`)
    // closing the way a player does: the app has to leave by itself, or the time limit fails the run
    console.log('closing with Quit')
    await click('.menu [data-menu="quit"]')
    await new Promise(() => {})
  }

  await picture('shelf-empty')
  // a card dropped on the window, the way a player does it
  await js(`{ const drop = new DataTransfer(); drop.items.add(new File([${q(JSON.stringify(CARD))}], 'ada.json')); document.body.dispatchEvent(new DragEvent('drop', { dataTransfer: drop, bubbles: true, cancelable: true })) }`)
  await until(`!!document.querySelector('.wood [data-id]')`)
  await picture('shelf-with-story')
  await click('.wood [data-id]')
  await wait(900)
  await picture('book-profile')
  await press('.tabs button', 'Chapters')
  await picture('book-chapters')
  await press('.tabs button', 'Saves')
  await picture('book-saves-empty')
  await press('.tabs button', 'Profile')
  await click('[data-act="start"]')
  await until(`!!document.querySelector('.slip [data-begin]')`)
  await js(`document.querySelector('.slip .player').value = 'Ren'`)
  await press('.slip [data-pick="length"]', 'Short')
  await picture('before-the-first-page')
  await click('.slip [data-begin]')
  await until(`!!document.querySelector('#play .pl-card h1')`)
  await picture('chapter-page')
  await until(`!document.querySelector('.pl-carded') || !!document.querySelector('.pl-card button')`)
  if (await has('.pl-card button')) await click('.pl-card button')
  await until(`!document.querySelector('.pl-carded')`, 15000)
  await picture('first-lines')
  await read()
  await picture('first-choices')

  await choose(0)
  await read()
  await picture('turn-one')
  await say('whistle the two notes Biscuit knows')
  await read()
  await picture('own-words')
  await choose(1)   // the risky one: dice
  await read()
  await picture('after-a-risk')

  // every page along the top, and one press on each
  const titles = await js(`[...document.querySelectorAll('.pl-charms button span')].map(s => s.textContent)`)
  for (const title of titles) {
    await press('.pl-charms button', title)
    await until(`!!document.querySelector('.pl-sheet')?.children.length`)
    if (await has('.pl-missing')) throw new Error(`page cannot be opened: ${title}`)
    await picture(`page-${title.toLowerCase().replace(/\W+/g, '-')}`)
    const before = errors.length
    await js(`document.querySelector('.pl-sheet button:not([disabled])')?.click()`)
    await wait(700)
    if (errors.length > before) console.log(`page ${title}: ${errors.slice(before).join(' | ')}`)
    if (await has('.pl-over .pl-away')) await click('.pl-over .pl-away')
    if (await has('.pl-over > *')) await key('Escape')
    await wait(900)
    await noSlip(`after the ${title} page`)
  }

  await read()
  await press('.pl-bar button', 'Log')
  await picture('log')
  await key('Escape')
  await menu('Save')
  await js(`document.querySelector('.pl-small input').value = 'Before the chapel'`)
  await picture('save')
  await click('.pl-small button:not(.pl-quiet)')
  await click('.pl-bar button:last-child')
  await picture('menu')
  await press('.pl-menu button', 'Text and reading')
  await picture('text-settings')
  await key('Escape')
  await press('.pl-bar button', 'Back')
  await picture('one-step-back')
  await press('.pl-bar button', 'Hide')
  await picture('hidden-box')
  await key('h')

  // to the end of the story
  for (let i = 0; i < 8; i++) await choose(i % 3 === 1 ? 2 : 0)
  await read()
  await picture('story-at-its-end')
  if (!await js(`seen.some(t => t.includes('last chapter'))`)) throw new Error('nothing said that the story ended')
  await toShelf()
  await wait(900)
  await picture('shelf-finished')
  await click('.wood [data-id]')
  await wait(900)
  await picture('book-finished')
  await press('.tabs button', 'Chapters')
  await picture('chapters-read')
  await press('.tabs button', 'Saves')
  await picture('saves')
  await click('[data-back]')
  await click('.menu [data-menu="gallery"]')
  await picture('gallery')
  await click('.album [data-close]')
  await click('.menu [data-menu="settings"]')
  await until(`!!document.querySelector('.sheet')`)
  await picture('settings')
  if (!await js(`{ const b = document.querySelector('.sheet .go button'), r = b.getBoundingClientRect(); document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2) === b }`)) throw new Error('Keep these is not on screen')
  await click('.sheet button:not([type])')
  await until(`document.querySelector('.sheet .hint')?.textContent === 'Kept.'`)
  await click('.sheet [data-close]')
  await noSlip('at the end')
  if (errors.length) throw new Error(`errors on screen: ${errors.join(' | ')}`)
}

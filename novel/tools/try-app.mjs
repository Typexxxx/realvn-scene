// The real app, hidden, driven by a list of steps: electron tools/try-app.mjs <steps.mjs> <picture folder>. Set VN_DATA first.
import { app, BrowserWindow } from 'electron'
import { writeFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { pathToFileURL } from 'node:url'

for (const s of ['disable-renderer-backgrounding', 'disable-background-timer-throttling', 'disable-backgrounding-occluded-windows', 'mute-audio']) app.commandLine.appendSwitch(s)
BrowserWindow.prototype.show = () => {}
if (!process.env.VN_DATA) { console.log('set VN_DATA'); app.exit(1) }
const [steps, out] = process.argv.slice(-2)
setTimeout(() => { console.log('try: out of time'); app.exit(1) }, Number(process.env.VN_LIMIT || 240) * 1000)
import '../shell/main.js'
// Electron is not ready before this file has loaded, so nothing here may be awaited at the top level.
app.whenReady().then(async () => {
while (!BrowserWindow.getAllWindows()[0]) await new Promise(r => setTimeout(r, 100))
const page = BrowserWindow.getAllWindows()[0].webContents
page.on('console-message', e => { if (e.level === 'error' || e.level === 'warning') console.log(`page ${e.level}: ${e.message}`) })
while (page.isLoading() || !page.getURL().startsWith('app:')) await new Promise(r => setTimeout(r, 100))
const wait = ms => new Promise(r => setTimeout(r, ms))
const js = code => page.executeJavaScript(code, true)
const until = async (code, ms = 60000) => { for (const end = Date.now() + ms; Date.now() < end; await wait(200)) { const v = await js(code); if (v) return v } throw new Error(`never true: ${code}`) }
const key = async k => { for (const type of ['keyDown', 'keyUp']) page.sendInputEvent({ type, keyCode: k }); await wait(60) }
const shot = async (name, tries = 10) => {
  try {
    page.invalidate()   // a hidden window otherwise hands out an old frame
    await page.capturePage()
    await wait(900)     // fades that only start once a frame is asked for
    writeFileSync(join(resolve(out), `${name}.png`), (await page.capturePage()).toPNG())
  } catch (e) {   // no frame yet
    if (!tries) throw e
    await wait(300); await shot(name, tries - 1)
  }
}
try {
  await (await import(pathToFileURL(resolve(steps)).href)).default({ js, until, key, shot, wait, page })
  console.log('try: done'); app.exit(0)
} catch (error) { console.log('try: failed', error.message); await shot('failed').catch(() => {}); app.exit(1) }
})

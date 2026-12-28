// The app's window. VN_DATA replaces the data folder; VN_SMOKE=<file.png> starts hidden, saves a picture and quits.
import { app, BrowserWindow, Menu, dialog, ipcMain, net, protocol, safeStorage, screen, session } from 'electron'
import { readFileSync, writeFileSync, statSync } from 'node:fs'
import { readFile, readdir } from 'node:fs/promises'
import { join, basename, dirname } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { openVn, appFile } from './library.js'
import { openVoice } from './voice.js'
import { pickOf } from '../ui/folder.js'

const root = join(dirname(fileURLToPath(import.meta.url)), '..')
const smoke = process.env.VN_SMOKE
const ui = (smoke && process.env.VN_UI) || join(root, 'ui')

app.setName('RealVN')
if (process.env.VN_DATA) app.setPath('userData', process.env.VN_DATA)
app.setAppUserModelId('RealVN')
protocol.registerSchemesAsPrivileged([{ scheme: 'app', privileges: { standard: true, secure: true, supportFetchAPI: true } }])

const json = file => {
  try { return JSON.parse(readFileSync(file, 'utf8')) } catch { return {} }
}

let win = null

function createWindow(data) {
  const kept = join(data, 'window.json')
  const was = json(kept)
  // a place on a screen that is gone would leave the window out of reach
  const seen = was.x !== undefined && screen.getAllDisplays().some(({ workArea: a }) =>
    was.x < a.x + a.width - 100 && was.x + was.width > a.x + 100 && was.y >= a.y - 20 && was.y < a.y + a.height - 100)
  win = new BrowserWindow({
    width: was.width || 1600, height: was.height || 934, ...(seen && { x: was.x, y: was.y }),
    show: false, backgroundColor: '#14121f', title: 'RealVN', icon: join(root, 'shell', 'icon.ico'),
    webPreferences: { preload: join(root, 'shell', 'preload.cjs'), contextIsolation: true, sandbox: true, nodeIntegration: false }
  })
  if (!smoke) {
    if (was.maximized) win.maximize()
    win.show()
    win.on('close', () => {
      try { writeFileSync(kept, JSON.stringify({ ...win.getNormalBounds(), maximized: win.isMaximized() })) } catch {}
    })
  }
  win.webContents.on('before-input-event', (event, input) => {
    if (input.type === 'keyDown' && input.key === 'F11') {
      win.setFullScreen(!win.isFullScreen())
      event.preventDefault()
    }
  })
  // Safeguard: links open nowhere, and a dropped file does not replace the page.
  win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
  win.webContents.on('will-navigate', event => event.preventDefault())
  if (smoke) takePicture()
  win.loadURL('app://ui/index.html')
}

function takePicture() {
  const stop = (code, why) => {
    if (why) console.log(why)
    app.exit(code)
  }
  setTimeout(() => stop(1, 'smoke: timed out'), 30000)
  let errors = 0
  const bad = text => { errors++; console.log(text) }
  const page = win.webContents
  page.on('console-message', event => { if (event.level === 'error') bad(`console: ${event.message}`) })
  page.on('preload-error', (event, path, error) => bad(`preload: ${error.message}`))
  page.on('did-fail-load', (event, code, text, url) => stop(1, `smoke: could not load ${url} (${text})`))
  page.on('render-process-gone', () => stop(1, 'smoke: the page crashed'))
  page.once('did-finish-load', async () => {
    await new Promise(done => setTimeout(done, 2500))
    try {
      writeFileSync(smoke, (await page.capturePage()).toPNG())
      stop(0, `smoke: picture saved, ${errors} console errors`)
    } catch (error) {
      stop(1, `smoke: ${error.message}`)
    }
  })
}

function start() {
  const data = app.getPath('userData')
  const lock = {
    encrypt: text => safeStorage.encryptString(text).toString('base64'),
    decrypt: text => safeStorage.decryptString(Buffer.from(text, 'base64'))
  }
  const vn = openVn({
    data, lock,
    album: join(app.getPath('pictures'), 'RealVN'),
    config: json(join(root, '..', 'extension', 'janitor_proxy', 'config.json')), // read at run time, never copied
    noPaint: process.env.VN_NO_PAINT === '1',
    janitor: join(root, '..', 'extension', 'janitor_proxy', 'characters'),
    janitorFixed: process.env.VN_JANITOR,
    voice: {
      kokoro: openVoice({ files: join(root, 'voices'), dir: join(data, 'voices') }),
      python: join(root, '..', '..', 'python_embeded', 'python.exe'),
      script: join(root, 'voices', 'qwen_server.py'),
      home: join(app.getPath('home'), 'Desktop', 'Ai Workflows', 'Tools', 'qwen-voice', 'model')
    },
    emit: (name, value) => { if (win && !win.isDestroyed()) win.webContents.send(`vn:${name}`, value) }
  })

  protocol.handle('app', async request => {
    const file = appFile(request.url, ui, data)
    try {
      if (file && statSync(file).isFile()) return await net.fetch(pathToFileURL(file).href)
    } catch {}
    return new Response('', { status: 404 })
  })
  session.defaultSession.setPermissionRequestHandler((contents, permission, answer) => answer(permission === 'fullscreen'))

  const own = {
    quit: () => app.quit(),
    async importFile() {
      // Windows has no window that picks files and folders alike
      const { response } = await dialog.showMessageBox(win, {
        type: 'question', title: 'Import a story', message: 'What do you want to import?',
        detail: 'Characters you export on Janitor come onto the shelf by themselves.',
        buttons: ['A card or chat file', 'A whole folder', 'Cancel'], defaultId: 0, cancelId: 2, noLink: true
      })
      if (response === 2) return null
      const picked = await dialog.showOpenDialog(win, response === 1
        ? { title: 'Pick the folder of the character', properties: ['openDirectory'] }
        : { title: 'Import a character card or a chat', properties: ['openFile'], filters: [{ name: 'Cards and chats', extensions: ['png', 'json', 'jsonl'] }] })
      if (picked.canceled) return null
      try {
        const path = picked.filePaths[0], folder = response === 1 ? path : dirname(path), names = await readdir(folder)
        const { card, chat } = response === 1 ? pickOf(names) : { card: basename(path), chat: names.includes('bundle.json') && /\.png$/i.test(path) ? pickOf(names).chat : '' }
        if (!card) return { error: 'There is no character card or chat in that folder.' }
        return await vn.importBytes(card, await readFile(join(folder, card)), chat ? await readFile(join(folder, chat), 'utf8') : '')
      } catch {
        return { error: 'That could not be read.' }
      }
    }
  }
  ipcMain.handle('vn', (event, name, args) => {
    // Safeguard: only the app's own page may ask.
    if (!event.senderFrame?.url.startsWith('app://ui/')) return { error: 'Not allowed.' }
    const fn = Object.hasOwn(own, name) ? own[name] : Object.hasOwn(vn, name) && name !== 'close' ? vn[name] : null
    return fn ? fn(...args) : { error: 'The app does not know that.' }
  })

  Menu.setApplicationMenu(null)
  createWindow(data)
  app.on('window-all-closed', () => app.quit())
  // A turn still being written is stopped and saved before the app goes.
  let left = false
  app.on('before-quit', event => {
    if (left) return
    event.preventDefault()
    Promise.race([vn.leave(), new Promise(done => setTimeout(done, 3000))]).then(() => {
      left = true
      vn.close()
      app.quit()
    })
  })
}

// one copy at a time
if (!app.requestSingleInstanceLock()) app.quit()
else {
  app.on('second-instance', () => {
    if (!win) return
    if (win.isMinimized()) win.restore()
    win.focus()
  })
  app.whenReady().then(start).catch(error => {
    console.log(`RealVN could not start: ${error.message}`)
    app.exit(1)
  })
}

// A picture of a page without opening a window: node tools/shot.mjs "tools/try-page.html?page=casino" out.png [1600x900]
import { createServer } from 'node:http'
import { readFile } from 'node:fs/promises'
import { execFile } from 'node:child_process'
import { join, resolve, extname, sep } from 'node:path'
import { existsSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'

const [, , page, out, size = '1600x900'] = process.argv
const root = resolve(import.meta.dirname, '../..')   // RealVN: the pages also use the shared engine
const TYPES = { '.js': 'text/javascript', '.mjs': 'text/javascript', '.html': 'text/html', '.css': 'text/css', '.webp': 'image/webp', '.png': 'image/png' }
const server = createServer(async (req, res) => {
  const file = join(root, decodeURIComponent(new URL(req.url, 'http://x').pathname))
  try {
    if (!file.startsWith(root + sep)) throw 0
    const bytes = await readFile(file)
    res.writeHead(200, { 'content-type': TYPES[extname(file)] || 'application/octet-stream' }).end(bytes)
  } catch { res.writeHead(404).end() }
}).listen(0, '127.0.0.1', () => {
  const browser = ['C:/Program Files/Google/Chrome/Application/chrome.exe', 'C:/Program Files/BraveSoftware/Brave-Browser/Application/brave.exe',
    'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'].find(existsSync)
  execFile(browser, ['--headless=new', '--disable-gpu', '--hide-scrollbars', '--enable-logging=stderr', '--v=0', `--user-data-dir=${join(tmpdir(), 'realvn-shot-' + process.pid)}`,
    `--window-size=${size.replace('x', ',')}`, '--virtual-time-budget=6000', `--screenshot=${resolve(out)}`, `http://127.0.0.1:${server.address().port}/novel/${page}`],
  { timeout: 60000 }, (error, stdout, stderr) => {
    const said = stderr.split('\n').filter(l => /CONSOLE|Uncaught/.test(l))
    console.log(said.join('\n') || 'no console messages', existsSync(out) ? `\nsaved ${out}` : `\nNO PICTURE ${error?.message || ''}`)
    try { rmSync(join(tmpdir(), 'realvn-shot-' + process.pid), { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }) } catch {}
    server.close(); process.exit(existsSync(out) ? 0 : 1)
  })
})

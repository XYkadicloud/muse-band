// Screenshots the browser preview via Chromium DevTools Protocol.
// Container notes: Chromium only stays alive with --single-process --no-zygote;
// --screenshot hangs, so we drive CDP directly (Node 24 has global WebSocket/fetch).
// Usage: node band/preview/shoot.cjs [scene,...]
const http = require('http')
const fs = require('fs')
const path = require('path')
const os = require('os')
const { spawn } = require('child_process')

const root = path.resolve(__dirname, '../..')
const outDir = path.join(root, 'band/screenshots')
fs.mkdirSync(outDir, { recursive: true })
const MIME = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.png': 'image/png', '.json': 'application/json' }

function serve() {
  return new Promise((resolve) => {
    const server = http.createServer((req, res) => {
      let p = decodeURIComponent(req.url.split('?')[0])
      if (p === '/') p = '/band/preview/index.html'
      const file = path.join(root, p)
      if (!file.startsWith(root) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) {
        res.writeHead(404); res.end('not found'); return
      }
      res.writeHead(200, { 'Content-Type': MIME[path.extname(file)] || 'application/octet-stream', 'Cache-Control': 'no-store' })
      fs.createReadStream(file).pipe(res)
    })
    server.listen(0, '127.0.0.1', () => resolve(server))
  })
}

const scenes = [
  ['01-chat', { page: 'chat' }],
  ['02-chat-thinking', { page: 'chat', status: 'thinking' }],
  ['03-chat-replying', { page: 'chat', status: 'replying' }],
  ['04-chat-offline', { page: 'chat', online: false }],
  ['05-chat-keyboard', { page: 'chat', keyboard: true }],
  ['06-chat-modal', { page: 'chat', modal: true }],
  ['07-sidebar', { page: 'sidebar' }],
  ['08-sidechats', { page: 'sidechats' }],
  ['09-feed', { page: 'feed' }],
  ['10-feed-detail', { page: 'feed-detail', feed: 0 }],
  ['11-goals', { page: 'goals', goalsOpen: { g1: true } }],
  ['12-spaces', { page: 'spaces' }],
  ['13-space-view', { page: 'space-view', space: 0 }],
  ['14-space-view-status', { page: 'space-view', space: 1 }],
  ['15-library', { page: 'library' }],
  ['16-doc-reader', { page: 'doc-reader', doc: 0, chapter: 1 }],
  ['17-doc-toc', { page: 'doc-reader', doc: 0, chapter: 1, toc: true }],
  ['18-settings', { page: 'settings' }],
  ['19-diagnostics', { page: 'diagnostics' }],
  ['20-approval', { page: 'approval' }],
  ['21-code', { page: 'code', codeId: 'demo-code-1' }],
  ['22-image-waiting', { page: 'image', imageState: 'waiting', imageTitle: 'YUNO 海报' }],
  ['23-image-loaded', { page: 'image', imageState: 'loaded', imageTitle: 'YUNO 海报' }],
  ['24-chat-blue', { page: 'chat', theme: 'blue' }],
  ['25-chat-size-l', { page: 'chat', size: 'l' }],
  ['26-chat-side', { page: 'chat', conv: 'side-1' }]
]

function sleep(ms) { return new Promise(r => setTimeout(r, ms)) }

async function main() {
  const server = await serve()
  const port = server.address().port
  const cdpPort = 9300 + Math.floor(Math.random() * 500)
  const userDir = fs.mkdtempSync(path.join(os.tmpdir(), 'chrome-muse-'))
  const proc = spawn('chromium', [
    '--headless=new', '--no-sandbox', '--no-zygote', '--single-process',
    '--disable-gpu', '--disable-dev-shm-usage', '--hide-scrollbars',
    `--remote-debugging-port=${cdpPort}`, `--user-data-dir=${userDir}`,
    '--window-size=192,490', 'about:blank'
  ], { stdio: 'ignore' })

  const cleanup = () => { try { proc.kill('SIGKILL') } catch (e) {} try { server.close() } catch (e) {} }
  try {
    let version = null
    for (let i = 0; i < 80; i++) {
      try {
        const r = await fetch(`http://127.0.0.1:${cdpPort}/json/version`)
        if (r.ok) { version = await r.json(); break }
      } catch (e) {}
      await sleep(200)
    }
    if (!version) throw new Error('Chromium DevTools endpoint did not start')
    const r = await fetch(`http://127.0.0.1:${cdpPort}/json/new?${encodeURIComponent(`http://127.0.0.1:${port}/band/preview/index.html`)}`, { method: 'PUT' })
    const target = await r.json()
    const ws = new WebSocket(target.webSocketDebuggerUrl)
    const pending = new Map()
    let seq = 0
    ws.onmessage = (ev) => {
      const m = JSON.parse(ev.data)
      if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id) }
    }
    await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej })
    const send = (method, params = {}) => new Promise((res, rej) => {
      const id = ++seq
      pending.set(id, (m) => m.error ? rej(new Error(method + ': ' + JSON.stringify(m.error))) : res(m.result))
      ws.send(JSON.stringify({ id, method, params }))
    })
    await send('Page.enable')
    await send('Emulation.setDeviceMetricsOverride', { width: 192, height: 490, deviceScaleFactor: 1, mobile: false })
    await sleep(1200)

    const filter = process.argv[2] ? process.argv[2].split(',') : null
    const list = scenes.filter(([name]) => !filter || filter.some(f => name.includes(f)))
    let ok = 0
    for (const [name, opts] of list) {
      await send('Runtime.evaluate', { expression: `window.__band.resetScene(${JSON.stringify(opts)})` })
      await send('Runtime.evaluate', { expression: `new Promise(r => { const c = () => { if (Array.from(document.images).every(i => i.complete)) r(true); else setTimeout(c, 30) }; c(); setTimeout(() => r(false), 1500) })`, awaitPromise: true })
      await sleep(60)
      const shot = await send('Page.captureScreenshot', { format: 'png', clip: { x: 0, y: 0, width: 192, height: 490, scale: 1 } })
      fs.writeFileSync(path.join(outDir, name + '.png'), Buffer.from(shot.data, 'base64'))
      ok++
      console.log('ok', name)
    }
    ws.close()
    console.log(`done ${ok}/${list.length}`)
    cleanup()
    process.exit(ok === list.length ? 0 : 1)
  } catch (e) {
    cleanup()
    throw e
  }
}
main().catch(e => { console.error(e); process.exit(1) })

// Headless interaction regression for band/preview via Chromium CDP.
// Usage: node tools/test_preview.cjs
const http = require('http')
const fs = require('fs')
const path = require('path')
const os = require('os')
const { spawn } = require('child_process')

const root = path.resolve(__dirname, '..')
const MIME = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.png': 'image/png' }
const sleep = (ms) => new Promise(r => setTimeout(r, ms))

function serve() {
  return new Promise((resolve) => {
    const server = http.createServer((req, res) => {
      let p = decodeURIComponent(req.url.split('?')[0])
      if (p === '/') p = '/band/preview/index.html'
      const file = path.join(root, p)
      if (!file.startsWith(root) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) { res.writeHead(404); res.end(); return }
      res.writeHead(200, { 'Content-Type': MIME[path.extname(file)] || 'application/octet-stream', 'Cache-Control': 'no-store' })
      fs.createReadStream(file).pipe(res)
    })
    server.listen(0, '127.0.0.1', () => resolve(server))
  })
}

async function main() {
  const server = await serve()
  const port = server.address().port
  const cdpPort = 9800 + Math.floor(Math.random() * 100)
  const userDir = fs.mkdtempSync(path.join(os.tmpdir(), 'chrome-muse-test-'))
  const proc = spawn('chromium', ['--headless=new', '--no-sandbox', '--no-zygote', '--single-process', '--disable-gpu', '--disable-dev-shm-usage', `--remote-debugging-port=${cdpPort}`, `--user-data-dir=${userDir}`, '--window-size=192,490', 'about:blank'], { stdio: 'ignore' })
  const cleanup = () => { try { proc.kill('SIGKILL') } catch (e) {} try { server.close() } catch (e) {} }
  try {
    let ok = false
    for (let i = 0; i < 80; i++) { try { const r = await fetch(`http://127.0.0.1:${cdpPort}/json/version`); if (r.ok) { ok = true; break } } catch (e) {} await sleep(200) }
    if (!ok) throw new Error('chromium devtools not ready')
    const r = await fetch(`http://127.0.0.1:${cdpPort}/json/new?${encodeURIComponent(`http://127.0.0.1:${port}/band/preview/index.html`)}`, { method: 'PUT' })
    const target = await r.json()
    const ws = new WebSocket(target.webSocketDebuggerUrl)
    const pending = new Map(); let seq = 0
    ws.onmessage = (ev) => { const m = JSON.parse(ev.data); if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id) } }
    await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej })
    const send = (method, params = {}) => new Promise((res, rej) => { const id = ++seq; pending.set(id, (m) => m.error ? rej(new Error(JSON.stringify(m.error))) : res(m.result)); ws.send(JSON.stringify({ id, method, params })) })
    const ev = async (expression) => {
      const res = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true })
      if (res.exceptionDetails) throw new Error('eval error: ' + JSON.stringify(res.exceptionDetails.exception || res.exceptionDetails).slice(0, 400))
      return res.result.value
    }
    await send('Page.enable'); await send('Emulation.setDeviceMetricsOverride', { width: 192, height: 490, deviceScaleFactor: 1, mobile: false })
    await sleep(1200)
    let pass = 0, fail = 0
    const t = async (name, expr, expected) => {
      const got = await ev(expr)
      const good = expected === undefined ? !!got : JSON.stringify(got) === JSON.stringify(expected)
      if (good) { pass++; console.log('PASS', name) } else { fail++; console.log('FAIL', name, 'got=', JSON.stringify(got), 'want=', JSON.stringify(expected)) }
    }
    await t('initial chat', `window.__band.state.page`, 'chat')
    await t('open keyboard', `(()=>{document.querySelector('[data-action="open-kb"]').click(); return window.__band.state.chat.keyboard})()`, true)
    await t('type key a', `(()=>{document.querySelector('[data-key="a"]').click(); return window.__band.state.chat.draft})()`, 'a')
    await t('send via keyboard', `(()=>{const n=window.__band.state.data.conversations.main.messages.length; document.querySelector('[data-action="kb-send"]').click(); return [window.__band.state.chat.keyboard, window.__band.state.data.conversations.main.messages.length===n+1, window.__band.state.connection.status]})()`, [false, true, 'thinking'])
    await sleep(900)
    await t('assistant reply arrives', `window.__band.state.connection.status`, 'idle')
    await t('option click sends + disables', `(()=>{const b=document.querySelector('[data-opt]'); const n=window.__band.state.data.conversations.main.messages.length; b.click(); return [window.__band.state.data.conversations.main.messages.length===n+1, !!document.querySelector('.optbtn.disabled')]})()`, [true, true])
    await sleep(900)
    await t('card modal open/close', `(()=>{document.querySelector('[data-modal]').click(); const a=window.__band.state.chat.modal; document.querySelector('.modal-mask').click(); return [a, window.__band.state.chat.modal]})()`, [true, false])
    await t('sidebar -> settings -> theme/size', `(()=>{window.__band.go('sidebar'); document.querySelector('[data-go="settings"]').click(); document.querySelector('[data-size="l"]').click(); document.querySelector('[data-theme="blue"]').click(); return [window.__band.state.page, window.__band.state.settings.size, window.__band.state.settings.theme]})()`, ['settings', 'l', 'blue'])
    await t('diagnostics + reconnect', `(()=>{document.querySelector('[data-go="diagnostics"]').click(); const p=window.__band.state.page; document.querySelector('[data-action="reconnect"]').click(); return [p, window.__band.state.connection.online]})()`, ['diagnostics', true])
    await t('doc reader chapter/toc/bookmark', `(()=>{window.__band.go('doc-reader',{doc:0,chapter:0}); document.querySelector('[data-action="doc-next"]').click(); const c1=window.__band.state.docChapter; document.querySelector('[data-action="toggle-bookmark"]').click(); document.querySelector('[data-action="toggle-toc"]').click(); const toc=window.__band.state.docToc; document.querySelector('[data-toc="0"]').click(); return [c1, Object.values(window.__band.state.bookmarks).filter(Boolean).length, toc, window.__band.state.docChapter, window.__band.state.docToc]})()`, [1, 1, true, 0, false])
    await t('approval click resolves', `(()=>{window.__band.go('approval'); document.querySelector('[data-approve]').click(); return [window.__band.state.page, window.__band.state.approval]})()`, ['chat', null])
    await t('feed discuss sends to main', `(()=>{window.__band.go('feed'); document.querySelector('[data-discuss="0"]').click(); const m=window.__band.state.data.conversations.main.messages.slice(-1)[0]; return [window.__band.state.page, window.__band.state.activeConv, m.fragments[0].runs[0].s.startsWith('讨论动态')]})()`, ['chat', 'main', true])
    await t('goals toggle expands', `(()=>{window.__band.go('goals'); document.querySelector('[data-toggle-goal]').click(); return Object.values(window.__band.state.goalsOpen).some(Boolean)})()`, true)
    await t('new side chat creates + opens', `(()=>{window.__band.go('sidechats'); const n=window.__band.state.data.conversations.sides.length; document.querySelector('[data-action="new-side"]').click(); return [window.__band.state.data.conversations.sides.length===n+1, window.__band.state.page==='chat', window.__band.state.activeConv.startsWith('side-')]})()`, [true, true, true])
    await t('exit modal cancel', `(()=>{window.__band.go('sidebar'); document.querySelector('[data-go="exit"]').click(); const a=window.__band.state.exitModal; document.querySelector('[data-action="exit-no"]').click(); return [a, window.__band.state.exitModal]})()`, [true, false])
    await t('space action sets toast', `(()=>{window.__band.go('space-view',{space:0}); const el=document.querySelector('[data-space-action]'); if(!el) return 'no-action'; el.click(); return window.__band.state.toast.startsWith('已发送操作')})()`, true)
    await t('offline bar shown', `(()=>{window.__band.go('chat',{online:false}); return !!document.querySelector('.offline-bar')})()`, true)
    ws.close()
    console.log(`done pass=${pass} fail=${fail}`)
    cleanup()
    process.exit(fail ? 1 : 0)
  } catch (e) { cleanup(); throw e }
}
main().catch(e => { console.error(e); process.exit(1) })

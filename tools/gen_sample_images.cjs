// Generates small sample poster PNGs used by the demo library / image viewer.
const { chromium } = require('/root/pw/node_modules/playwright')
const fs = require('fs')
const path = require('path')
const root = path.resolve(__dirname, '..')
const outDir = path.join(root, 'band/src/common')

const posters = [
  { file: 'sample_poster.png', title: 'YUNO', sub: 'MUSE BAND', c1: '#ffb3c2', c2: '#ff6688', c3: '#7a2b3d' },
  { file: 'sample_poster2.png', title: '192×490', sub: 'BAND 9', c1: '#9fd8ff', c2: '#0a84ff', c3: '#123a6b' }
]

;(async () => {
  const browser = await chromium.launch({ args: ['--no-sandbox'] })
  const page = await browser.newPage({ viewport: { width: 96, height: 96 }, deviceScaleFactor: 2 })
  for (const p of posters) {
    const html = `<html><body style="margin:0;width:96px;height:96px;background:linear-gradient(135deg,${p.c1},${p.c2} 60%,${p.c3});display:flex;flex-direction:column;align-items:center;justify-content:center;font-family:sans-serif;color:#fff">
      <div style="font-size:20px;font-weight:800;letter-spacing:1px;text-shadow:0 1px 4px rgba(0,0,0,.35)">${p.title}</div>
      <div style="font-size:7px;letter-spacing:2px;margin-top:4px;opacity:.9">${p.sub}</div></body></html>`
    await page.setContent(html)
    await page.screenshot({ path: path.join(outDir, p.file), omitBackground: true })
  }
  await browser.close()
  console.log('posters written')
})().catch(e => { console.error(e); process.exit(1) })

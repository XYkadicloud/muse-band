// Shared view-model helper: turns message fragments into render blocks for the band
// (and the browser preview). No Vela/browser APIs here — pure functions.

export function runClass(t) {
  if (t === 'b') return 'run b'
  if (t === 'i') return 'run i'
  if (t === 'code') return 'run code'
  if (t === 'link') return 'run link'
  return 'run'
}

export function prepareRuns(runs) {
  return (runs || []).map(r => ({ s: r.s || '', cls: runClass(r.t) }))
}

export function prepareFragment(f) {
  if (!f) return null
  if (f.t === 'p' || f.t === 'quote' || f.t === 'li' || f.t === 'h') {
    return {
      t: f.t,
      cls: f.t === 'h' ? ('frag h h' + (f.level || 1)) : ('frag ' + f.t),
      runs: prepareRuns(f.runs),
      prefix: f.t === 'li' ? (f.ordered ? (f.n || 1) + '. ' : '• ') : ''
    }
  }
  if (f.t === 'hr') return { t: 'hr', cls: 'frag hr' }
  if (f.t === 'code') {
    return { t: 'code', id: f.id, icon: 'code', title: '代码 · ' + (f.lines || 0) + ' 行', sub: (f.lang || 'text') + ' · ' + (f.chars || 0) + ' 字' }
  }
  if (f.t === 'img') {
    return { t: 'img', id: f.id, icon: 'image', title: f.alt || '图片', sub: f.w && f.h ? (f.w + '×' + f.h) : '低清图' }
  }
  if (f.t === 'card') {
    return { t: 'card', id: f.id, icon: 'squares-four', title: f.title ? ('卡片 · ' + f.title) : '卡片', sub: '请在手机端查看' }
  }
  if (f.t === 'file') {
    return { t: 'file', id: f.id, icon: 'file-text', title: f.name || '文档', sub: f.md ? 'Markdown · 可查看' : '仅支持 Markdown', disabled: !f.md }
  }
  if (f.t === 'options') {
    return { t: 'options', id: f.id, items: (f.items || []).map(o => ({ id: o.id, label: o.label, disabled: !!o.disabled })) }
  }
  return { t: 'p', cls: 'frag p', runs: [{ s: '', cls: 'run' }], prefix: '' }
}

const TEXT_TYPES = { p: true, h: true, li: true, quote: true, hr: true }

// Group consecutive text fragments into one bubble; cards/options become standalone blocks.
export function prepareMessage(msg) {
  const blocks = []
  let bubble = null
  const flush = () => {
    if (bubble) { blocks.push(bubble); bubble = null }
  }
  for (const f of msg.fragments || []) {
    if (TEXT_TYPES[f.t]) {
      if (!bubble) bubble = { kind: 'bubble', role: msg.role, frags: [] }
      bubble.frags.push(prepareFragment(f))
    } else {
      flush()
      const p = prepareFragment(f)
      if (p) blocks.push(Object.assign({ kind: p.t, role: msg.role }, p))
    }
  }
  flush()
  return {
    id: msg.id,
    role: msg.role,
    ts: msg.ts,
    status: msg.status || '',
    blocks
  }
}

// Convert validated space body into flat render blocks (card children flattened with card title).
export function prepareSpace(space) {
  const items = []
  const pushComp = (c, cardTitle) => {
    if (!c) return
    const o = Object.assign({ cardTitle: cardTitle || '' }, c)
    if (c.t === 'card') {
      items.push({ t: 'cardHead', title: c.title || '', key: 'ch-' + items.length })
      for (const ch of c.children || []) pushComp(ch, c.title || '')
    } else {
      items.push(o)
    }
  }
  for (const c of space.body || []) pushComp(c, '')
  return items
}

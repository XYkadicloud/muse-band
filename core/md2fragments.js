// Phone-side Markdown preprocessor: Markdown -> render fragments (protocol v1).
// The band only renders these fragments; all heavy parsing happens here.
// Fragment types: p (runs), h, li, quote, hr, code, img, file, card, options.
// See docs/开发总文档.md §8 and protocol/PROTOCOL.md.

export const DEFAULT_MAX_SEGMENT_CHARS = 400
export const FRAGMENT_TYPES = ['p', 'h', 'li', 'quote', 'hr', 'code', 'img', 'file', 'card', 'options']

const EMOJI_RE = /(?:[\u{1F000}-\u{1FAFF}\u{1F1E6}-\u{1F1FF}\u{2600}-\u{26FF}\u{2700}-\u{27BF}\u{FE0F}\u{200D}\u{20E3}\u{2190}-\u{21FF}\u{2B00}-\u{2BFF}])/gu
// Note: arrows (\u2190-\u21FF) and misc symbols are stripped only if opts.stripSymbols is true;
// default strips emoji pictographs/VS16/ZWJ/keycap/regional indicators, keeps arrows/stars.
const EMOJI_PICT_RE = /(?:[\u{1F000}-\u{1FAFF}\u{1F1E6}-\u{1F1FF}\u{2600}-\u{26FF}\u{2700}-\u{27BF}\u{FE0F}\u{200D}\u{20E3}])/gu
// Symbols confirmed useful on the band UI / prototype: keep them even though they sit in symbol blocks.
const KEEP_SYMBOLS = { '★': true, '☆': true, '✓': true, '✔': true, '✕': true, '✖': true }

export function stripUnsupportedEmoji(s, opts) {
  if (typeof s !== 'string') return ''
  let out = s
  if (!opts || opts.stripEmoji !== false) {
    out = out.replace(EMOJI_PICT_RE, (ch) => KEEP_SYMBOLS[ch] ? ch : '')
    if (opts && opts.stripSymbols) out = out.replace(EMOJI_RE, (ch) => KEEP_SYMBOLS[ch] ? ch : '')
  }
  // control chars except newline/tab
  out = out.replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F]/g, '')
  return out
}

function stripHtml(s) {
  return s.replace(/<\/?[a-zA-Z][^>]*>/g, '')
}

function cleanText(s, opts) {
  return stripUnsupportedEmoji(stripHtml(s), opts)
}

function normalizeNewlines(s) {
  return String(s == null ? '' : s).replace(/\r\n?/g, '\n')
}

// Parse inline markdown into runs. Links keep text only (link run, no URL).
export function parseInline(text, opts) {
  const s = cleanText(text, opts)
  const runs = []
  let buf = ''
  const flush = () => { if (buf) { runs.push({ t: 'text', s: buf }); buf = '' } }
  let i = 0
  while (i < s.length) {
    const ch = s[i]
    if (ch === '\\' && i + 1 < s.length) {
      buf += s[i + 1]
      i += 2
      continue
    }
    if (ch === '`') {
      const end = s.indexOf('`', i + 1)
      if (end > i) {
        flush()
        const code = s.slice(i + 1, end)
        if (code) runs.push({ t: 'code', s: code })
        i = end + 1
        continue
      }
    }
    if (ch === '[') {
      // link [text](url) -> link run with text only
      const close = s.indexOf(']', i + 1)
      if (close > i && s[close + 1] === '(') {
        const endParen = s.indexOf(')', close + 2)
        if (endParen > close) {
          flush()
          const label = s.slice(i + 1, close)
          if (label) runs.push({ t: 'link', s: label })
          i = endParen + 1
          continue
        }
      }
    }
    if (ch === '*' || ch === '_') {
      const strong = s.slice(i, i + 2) === ch + ch
      const marker = strong ? ch + ch : ch
      const end = s.indexOf(marker, i + marker.length)
      if (end > i + marker.length - 1 && end > i) {
        const inner = s.slice(i + marker.length, end)
        if (inner && !/\s/.test(inner[0]) && !/\s/.test(inner[inner.length - 1])) {
          flush()
          // nested inline code not supported inside emphasis; keep simple
          runs.push({ t: strong ? 'b' : 'i', s: inner })
          i = end + marker.length
          continue
        }
      }
    }
    if (ch === '~' && s.slice(i, i + 2) === '~~') {
      const end = s.indexOf('~~', i + 2)
      if (end > i + 2) {
        flush()
        runs.push({ t: 'text', s: s.slice(i + 2, end) })
        i = end + 2
        continue
      }
    }
    buf += ch
    i++
  }
  flush()
  // collapse excessive spaces within text runs, trim edges
  const cleaned = runs.map(r => ({ t: r.t, s: r.s.replace(/[ \t]+/g, ' ') })).filter(r => r.s.length > 0)
  if (cleaned.length) {
    cleaned[0].s = cleaned[0].s.replace(/^ +/, '')
    cleaned[cleaned.length - 1].s = cleaned[cleaned.length - 1].s.replace(/ +$/, '')
  }
  return cleaned.filter(r => r.s.length > 0)
}

function runsLength(runs) {
  let n = 0
  for (const r of runs) n += r.s.length
  return n
}

const SENTENCE_END = new Set(['。', '！', '？', '；', '.', '!', '?', ';', '，', ',', ' ', '\n'])

// Split runs into pieces of <= maxChars, preferring sentence boundaries.
export function splitRuns(runs, maxChars) {
  const max = maxChars || DEFAULT_MAX_SEGMENT_CHARS
  const total = runsLength(runs)
  if (total <= max) return [runs]
  // flatten into per-character run items
  const chars = []
  for (const r of runs) {
    for (const ch of r.s) chars.push({ t: r.t, ch })
  }
  const pieces = []
  let start = 0
  while (start < chars.length) {
    let end = Math.min(chars.length, start + max)
    if (end < chars.length) {
      // search backwards within last 80 chars for a sentence boundary
      let cut = -1
      const minCut = Math.max(start + Math.floor(max * 0.5), end - 80)
      for (let j = end; j > minCut; j--) {
        if (SENTENCE_END.has(chars[j - 1].ch)) { cut = j; break }
      }
      if (cut > start) end = cut
    }
    const piece = []
    let cur = null
    for (let k = start; k < end; k++) {
      const c = chars[k]
      if (!cur || cur.t !== c.t) {
        if (cur) piece.push(cur)
        cur = { t: c.t, s: '' }
      }
      cur.s += c.ch
    }
    if (cur) piece.push(cur)
    // trim edge spaces
    if (piece.length) {
      piece[0].s = piece[0].s.replace(/^\s+/, '')
      piece[piece.length - 1].s = piece[piece.length - 1].s.replace(/\s+$/, '')
    }
    const filtered = piece.filter(r => r.s.length > 0)
    if (filtered.length) pieces.push(filtered)
    start = end
  }
  return pieces
}

function isTableLine(line) {
  return /^\s*\|.*\|\s*$/.test(line) || (/^\s*\|/.test(line) && line.split('|').length >= 2)
}

function isTableSeparator(line) {
  return /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$/.test(line) || /^\s*\|[\s:|-]+\|\s*$/.test(line) && /-/.test(line)
}

export function parseMarkdown(markdown, opts = {}) {
  const maxChars = opts.maxSegmentChars || DEFAULT_MAX_SEGMENT_CHARS
  const src = normalizeNewlines(markdown)
  const lines = src.split('\n')
  const fragments = []
  const codeBlocks = {}
  let codeSeq = 0
  let imgSeq = 0
  let fileSeq = 0
  let cardSeq = 0
  let optSeq = 0
  let tableNoticePending = false

  const pushP = (runs) => {
    for (const piece of splitRuns(runs, maxChars)) {
      if (piece.length) fragments.push({ t: 'p', runs: piece })
    }
  }

  let i = 0
  while (i < lines.length) {
    const line = lines[i]
    const trimmed = line.trim()

    if (!trimmed) { i++; continue }

    // fenced code block
    const fence = trimmed.match(/^```(\S*)/)
    if (fence) {
      const lang = cleanText(fence[1] || '', opts).trim()
      const body = []
      i++
      while (i < lines.length && !/^\s*```\s*$/.test(lines[i])) { body.push(lines[i]); i++ }
      if (i < lines.length) i++
      const content = body.join('\n')
      codeSeq++
      const id = (opts.idPrefix || 'code') + '-' + codeSeq
      codeBlocks[id] = content
      fragments.push({
        t: 'code',
        id,
        lang: lang || 'text',
        lines: content ? content.split('\n').length : 0,
        chars: content.length
      })
      continue
    }

    // card directive: :::card Title
    const cardM = trimmed.match(/^:::card\s+(.+)$/)
    if (cardM) {
      cardSeq++
      fragments.push({ t: 'card', id: (opts.idPrefix || 'm') + '-card-' + cardSeq, title: cleanText(cardM[1], opts).trim() })
      i++
      continue
    }

    // table: header line + separator
    if (isTableLine(line) && i + 1 < lines.length && isTableSeparator(lines[i + 1])) {
      i += 2
      while (i < lines.length && isTableLine(lines[i])) i++
      if (!tableNoticePending) {
        fragments.push({ t: 'p', runs: [{ t: 'text', s: '（表格已省略，请在手机端查看）' }] })
        tableNoticePending = true
      }
      continue
    }

    // hr
    if (/^\s*([-*_])\s*\1\s*\1[\s\-*_]*$/.test(line) && trimmed.replace(/[\s\-*_]/g, '') === '') {
      fragments.push({ t: 'hr' })
      i++
      continue
    }

    // heading
    const hM = trimmed.match(/^(#{1,6})\s+(.+?)\s*#*\s*$/)
    if (hM) {
      const level = Math.min(3, hM[1].length)
      const runs = parseInline(hM[2], opts)
      if (runsLength(runs) > maxChars) {
        for (const piece of splitRuns(runs, maxChars)) fragments.push({ t: 'h', level, runs: piece })
      } else if (runs.length) {
        fragments.push({ t: 'h', level, runs })
      }
      i++
      continue
    }

    // blockquote (consecutive > lines merged)
    if (/^\s*>\s?/.test(line)) {
      const buf = []
      while (i < lines.length && /^\s*>\s?/.test(lines[i])) {
        buf.push(lines[i].replace(/^\s*>\s?/, ''))
        i++
      }
      const runs = parseInline(buf.join('\n'), opts)
      if (runsLength(runs) > maxChars) {
        for (const piece of splitRuns(runs, maxChars)) fragments.push({ t: 'quote', runs: piece })
      } else if (runs.length) {
        fragments.push({ t: 'quote', runs })
      }
      continue
    }

    // list item
    const ulM = line.match(/^\s*[-*+]\s+(.*)$/)
    const olM = line.match(/^\s*(\d+)[.)]\s+(.*)$/)
    if (ulM || olM) {
      const ordered = !!olM
      const content = ordered ? olM[2] : ulM[1]
      // single-line image inside list -> image placeholder
      const imgOnly = content.trim().match(/^!\[([^\]]*)\]\(([^)]+)\)$/)
      if (imgOnly) {
        imgSeq++
        fragments.push({ t: 'img', id: (opts.idPrefix || 'm') + '-img-' + imgSeq, alt: cleanText(imgOnly[1], opts) || '图片', w: 0, h: 0 })
      } else {
        const runs = parseInline(content, opts)
        if (ordered) {
          const n = parseInt(olM[1], 10)
          for (const piece of splitRuns(runs, maxChars)) fragments.push({ t: 'li', ordered: true, n, runs: piece })
        } else {
          for (const piece of splitRuns(runs, maxChars)) fragments.push({ t: 'li', ordered: false, runs: piece })
        }
      }
      i++
      continue
    }

    // standalone image
    const imgM = trimmed.match(/^!\[([^\]]*)\]\(([^)]+)\)$/)
    if (imgM) {
      imgSeq++
      fragments.push({ t: 'img', id: (opts.idPrefix || 'm') + '-img-' + imgSeq, alt: cleanText(imgM[1], opts) || '图片', w: 0, h: 0 })
      i++
      continue
    }

    // paragraph: gather until blank / block start
    const paraLines = []
    while (i < lines.length) {
      const l = lines[i]
      const t = l.trim()
      if (!t) break
      if (/^```/.test(t) || /^#{1,6}\s/.test(t) || /^:::card\s/.test(t) || /^>\s?/.test(l)) break
      if (/^\s*([-*+]|\d+[.)])\s+/.test(l)) break
      if (/^\s*([-*_])\s*\1\s*\1/.test(l)) break
      if (isTableLine(l) && i + 1 < lines.length && isTableSeparator(lines[i + 1])) break
      paraLines.push(l)
      i++
    }
    if (paraLines.length) {
      // join with newline -> parseInline preserves newline chars in text; convert to spaces except CJK?
      const joined = paraLines.join('\n')
      const runs = parseInline(joined, opts)
      pushP(runs)
    }
  }

  // attachments (from SDK: images/files/cards/options)
  if (Array.isArray(opts.attachments)) {
    for (const att of opts.attachments) {
      if (!att) continue
      if (att.type === 'image' || att.t === 'img') {
        imgSeq++
        fragments.push({ t: 'img', id: att.id || (opts.idPrefix || 'm') + '-img-' + imgSeq, alt: cleanText(att.alt || '图片', opts), w: att.w || 0, h: att.h || 0 })
      } else if (att.type === 'file' || att.t === 'file') {
        fileSeq++
        const name = cleanText(att.name || '附件', opts)
        const isMd = /\.(md|markdown|txt)$/i.test(name) || att.md === true
        fragments.push({ t: 'file', id: att.id || (opts.idPrefix || 'm') + '-file-' + fileSeq, name, size: att.size || 0, md: !!isMd })
      } else if (att.type === 'card' || att.t === 'card') {
        cardSeq++
        fragments.push({ t: 'card', id: att.id || (opts.idPrefix || 'm') + '-card-' + cardSeq, title: cleanText(att.title || '卡片', opts) })
      }
    }
  }

  // options: opts.options = ['开服', '先不开'] or [{id,label}]
  if (Array.isArray(opts.options) && opts.options.length) {
    optSeq++
    const items = opts.options.map((o, idx) => {
      if (typeof o === 'string') return { id: 'o' + (idx + 1), label: cleanText(o, opts).trim() }
      return { id: String(o.id || 'o' + (idx + 1)), label: cleanText(o.label || '', opts).trim() }
    }).filter(o => o.label)
    if (items.length) fragments.push({ t: 'options', id: (opts.idPrefix || 'm') + '-opt-' + optSeq, items })
  }

  return { fragments, codeBlocks }
}

export function buildMessage(meta, opts = {}) {
  const id = meta.id || ('m-' + Date.now())
  const parseOpts = Object.assign({}, opts, { idPrefix: id })
  if (meta.options !== undefined) parseOpts.options = meta.options
  if (meta.attachments !== undefined) parseOpts.attachments = meta.attachments
  const parsed = parseMarkdown(meta.markdown || '', parseOpts)
  const message = {
    id,
    role: meta.role || 'assistant',
    ts: meta.ts || Date.now(),
    revision: meta.revision || 1,
    fragments: parsed.fragments
  }
  if (meta.sessionId) message.sessionId = meta.sessionId
  if (meta.clientMsgId) message.clientMsgId = meta.clientMsgId
  if (meta.status) message.status = meta.status
  return { message, codeBlocks: parsed.codeBlocks }
}

// Text length helper used by tests / validation (visible chars in fragments).
export function fragmentsCharCount(fragments) {
  let n = 0
  for (const f of fragments || []) {
    if (f.runs) for (const r of f.runs) n += (r.s || '').length
    else if (f.t === 'h' && f.text) n += f.text.length
    else if (f.t === 'code') n += (f.lang || '').length
    else if (f.t === 'options') for (const o of f.items || []) n += (o.label || '').length
  }
  return n
}

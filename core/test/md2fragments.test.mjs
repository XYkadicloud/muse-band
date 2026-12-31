import test from 'node:test'
import assert from 'node:assert/strict'
import { parseMarkdown, buildMessage, parseInline, stripUnsupportedEmoji, fragmentsCharCount, splitRuns } from '../md2fragments.js'

test('inline runs: bold/italic/code/link keeps text only', () => {
  const runs = parseInline('看 **重点** 和 *斜体* 与 `code`，详情在 [共同看板](https://example.com/secret) 里。')
  const types = runs.map(r => r.t)
  assert.ok(types.includes('b'))
  assert.ok(types.includes('i'))
  assert.ok(types.includes('code'))
  assert.ok(types.includes('link'))
  const link = runs.find(r => r.t === 'link')
  assert.equal(link.s, '共同看板')
  assert.ok(!JSON.stringify(runs).includes('https://'))
})

test('headings, lists, quote, hr', () => {
  const md = '# 标题\n\n段落一\n\n- 项目一\n- 项目二\n\n1. 第一\n2. 第二\n\n> 引用内容\n\n---\n\n结尾'
  const { fragments } = parseMarkdown(md)
  const ts = fragments.map(f => f.t)
  assert.ok(ts.includes('h'))
  assert.ok(ts.includes('li'))
  assert.ok(ts.includes('quote'))
  assert.ok(ts.includes('hr'))
  const h = fragments.find(f => f.t === 'h')
  assert.equal(h.level, 1)
  assert.equal(h.runs[0].s, '标题')
  const ordered = fragments.filter(f => f.t === 'li' && f.ordered)
  assert.deepEqual(ordered.map(f => f.n), [1, 2])
})

test('code block becomes metadata card and content stored separately', () => {
  const md = '前面\n\n```go\nfunc main() {\n  fmt.Println("hi")\n}\n```\n\n后面'
  const { fragments, codeBlocks } = parseMarkdown(md, { idPrefix: 'm1' })
  const code = fragments.find(f => f.t === 'code')
  assert.ok(code)
  assert.equal(code.lang, 'go')
  assert.equal(code.lines, 3)
  assert.ok(code.chars > 10)
  assert.ok(!JSON.stringify(fragments).includes('fmt.Println'))
  assert.ok(codeBlocks[code.id].includes('fmt.Println'))
})

test('table removed with one-line notice', () => {
  const md = '| a | b |\n|---|---|\n| 1 | 2 |\n| 3 | 4 |\n\n之后'
  const { fragments } = parseMarkdown(md)
  assert.equal(fragments.filter(f => f.t === 'li').length, 0)
  const notice = fragments.find(f => f.t === 'p' && f.runs[0].s.includes('表格'))
  assert.ok(notice)
  assert.ok(fragments.some(f => f.t === 'p' && f.runs[0].s.includes('之后')))
})

test('long paragraph splits into <=400 char pieces preferring sentence boundaries', () => {
  const sentence = '这是一句用于测试切段的中文句子，长度适中。'
  const md = sentence.repeat(40) // 20*40=800 chars
  const { fragments } = parseMarkdown(md)
  assert.ok(fragments.length >= 2)
  for (const f of fragments) {
    const len = fragmentsCharCount([f])
    assert.ok(len <= 400, 'segment len ' + len)
    // ends at sentence boundary when possible
    const last = f.runs[f.runs.length - 1].s
    assert.ok(/[。！？.!?]$/.test(last.trim()))
  }
})

test('splitRuns preserves run formatting across boundary', () => {
  const runs = [{ t: 'text', s: '甲'.repeat(250) }, { t: 'b', s: '乙'.repeat(250) }]
  const pieces = splitRuns(runs, 400)
  assert.equal(pieces.length, 2)
  assert.equal(pieces[0].reduce((a, r) => a + r.s.length, 0), 400)
  assert.equal(pieces[1].reduce((a, r) => a + r.s.length, 0), 100)
  assert.equal(pieces[1][0].t, 'b')
})

test('emoji stripped, arrows/stars kept', () => {
  assert.equal(stripUnsupportedEmoji('你好😀🎉★→世界'), '你好★→世界')
  assert.equal(stripUnsupportedEmoji('👨‍👩‍👧‍👦家庭'), '家庭')
  const { fragments } = parseMarkdown('测试😀文本 ✓')
  assert.ok(!JSON.stringify(fragments).includes('😀'))
})

test('images, file links via attachments, card directive, options', () => {
  const md = '看这张图：\n\n![海报](https://x/y.png)\n\n:::card 附件卡片\n\n[下载](file.md)'
  const { message } = buildMessage({
    id: 'm-9', role: 'assistant', ts: 123, markdown: md,
    options: ['开服', { id: 'b2', label: '先不开' }],
    attachments: [{ type: 'file', name: '开发总文档.md', size: 2048 }, { type: 'image', alt: '附件图' }]
  })
  assert.equal(message.id, 'm-9')
  assert.equal(message.role, 'assistant')
  assert.equal(message.revision, 1)
  const ts = message.fragments.map(f => f.t)
  assert.ok(ts.includes('img'))
  assert.ok(ts.includes('card'))
  assert.ok(ts.includes('file'))
  assert.ok(ts.includes('options'))
  const file = message.fragments.find(f => f.t === 'file')
  assert.equal(file.md, true)
  const opts = message.fragments.find(f => f.t === 'options')
  assert.equal(opts.items.length, 2)
  assert.equal(opts.items[1].label, '先不开')
})

test('link to .md inside attachments handled; long option labels clean', () => {
  const { fragments } = parseMarkdown('普通链接 [文档](https://a/b.md)')
  // inline markdown links are link runs (URL not sent); file fragments come from attachments
  assert.ok(fragments[0].runs.some(r => r.t === 'link' && r.s === '文档'))
  assert.ok(!JSON.stringify(fragments).includes('https://'))
})

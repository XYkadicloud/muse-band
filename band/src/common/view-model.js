// Pure view-model builders for the Vela band page. No Vela APIs here.
// All lists / strings / style strings are precomputed so the .ux template only uses
// simple property reads, ternaries and if/for.

export const THEME_LIST = [
  { key: 'pink', name: '樱粉', color: '#ff6688' },
  { key: 'blue', name: '晴蓝', color: '#0a84ff' },
  { key: 'green', name: '森绿', color: '#30d158' },
  { key: 'purple', name: '暮紫', color: '#bf5af2' },
  { key: 'orange', name: '暖橙', color: '#ff9f0a' }
]

export function clone(o) {
  return JSON.parse(JSON.stringify(o))
}

export function themeByKey(key) {
  for (let i = 0; i < THEME_LIST.length; i++) {
    if (THEME_LIST[i].key === key) return THEME_LIST[i]
  }
  return THEME_LIST[0]
}

function hexToRgb(hex) {
  var s = String(hex || '').replace('#', '')
  if (s.length === 3) s = s[0] + s[0] + s[1] + s[1] + s[2] + s[2]
  if (s.length !== 6) return null
  var n = parseInt(s, 16)
  if (isNaN(n)) return null
  return { r: (n >> 16) & 255, g: (n >> 8) & 255, b: n & 255 }
}

export function nearestThemeKey(hex) {
  var rgb = hexToRgb(hex)
  if (!rgb) return null
  var best = THEME_LIST[0].key
  var bestD = 1e9
  for (var i = 0; i < THEME_LIST.length; i++) {
    var c = hexToRgb(THEME_LIST[i].color)
    var d = (c.r - rgb.r) * (c.r - rgb.r) + (c.g - rgb.g) * (c.g - rgb.g) + (c.b - rgb.b) * (c.b - rgb.b)
    if (d < bestD) { bestD = d; best = THEME_LIST[i].key }
  }
  return best
}

export function icon(name, color, size) {
  return '/common/icons/' + color + '/' + name + '-' + (size || 32) + '.png'
}

export function sizeMetrics(size) {
  if (size === 's') return { msg: 13, msgLine: 20, small: 11, label: 12, doc: 12, docLine: 18 }
  if (size === 'l') return { msg: 17, msgLine: 26, small: 13, label: 14, doc: 15, docLine: 23 }
  return { msg: 15, msgLine: 23, small: 12, label: 13, doc: 13, docLine: 20 }
}

export function runClass(t) {
  if (t === 'b') return 'run-b'
  if (t === 'i') return 'run-i'
  if (t === 'code') return 'run-code'
  if (t === 'link') return 'run-link'
  return 'run'
}

export function prepareRuns(runs) {
  var out = []
  var list = runs || []
  for (var i = 0; i < list.length; i++) {
    var r = list[i]
    out.push({ s: r.s || '', cls: runClass(r.t) })
  }
  return out
}

function toneColor(tone, accent) {
  if (tone === 'ok') return '#30d158'
  if (tone === 'warn') return '#ffd60a'
  if (tone === 'bad') return '#ff453a'
  if (tone === 'accent') return accent
  if (tone === 'muted') return '#98989f'
  return '#ffffff'
}

function cardIconName(type) {
  if (type === 'code') return 'code'
  if (type === 'img') return 'image'
  if (type === 'file') return 'file-text'
  return 'squares-four'
}

function cardMeta(f, ctx) {
  if (f.t === 'code') {
    return {
      title: '代码 · ' + (f.lines || 0) + ' 行',
      sub: (f.lang || 'text') + ' · ' + (f.chars || 0) + ' 字',
      disabled: false
    }
  }
  if (f.t === 'img') {
    return {
      title: f.alt || '图片',
      sub: f.w && f.h ? (f.w + '×' + f.h) : '低清图',
      disabled: false
    }
  }
  if (f.t === 'card') {
    return {
      title: f.title ? ('卡片 · ' + f.title) : '卡片',
      sub: '请在手机端查看',
      disabled: false
    }
  }
  if (f.t === 'file') {
    return {
      title: f.name || '文档',
      sub: f.md ? 'Markdown · 可查看' : '仅支持 Markdown',
      disabled: !f.md
    }
  }
  return { title: '', sub: '', disabled: false }
}

function textFragStyle(f, ctx) {
  var m = ctx.metrics
  var base = ctx.mode === 'chat' ? m.msg : m.doc
  var line = ctx.mode === 'chat' ? m.msgLine : m.docLine
  var fs = base
  var lh = line
  var weight = ''
  if (f.t === 'h') {
    var lv = f.level || 1
    if (lv <= 1) { fs = Math.round(base * 1.15); lh = Math.round(base * 1.38) }
    else if (lv === 2) { fs = base + 1; lh = Math.round(base * 1.35) }
    else { fs = base; lh = line }
    weight = 'font-weight:bold;'
  }
  return 'font-size:' + fs + 'px;line-height:' + lh + 'px;' + weight + 'margin-bottom:4px;'
}

export function prepareFragment(f, ctx) {
  if (!f) return null
  if (f.t === 'hr') {
    return { kind: 'hr', style: 'height:1px;background-color:#333333;margin-top:6px;margin-bottom:6px;' }
  }
  if (f.t === 'p' || f.t === 'h' || f.t === 'li' || f.t === 'quote') {
    var runs = prepareRuns(f.runs)
    if (f.t === 'li') {
      var prefix = f.ordered ? ((f.n || 1) + '. ') : '• '
      runs = [{ s: prefix, cls: 'run' }].concat(runs)
    }
    var isQuote = f.t === 'quote'
    return {
      kind: 'text',
      t: f.t,
      style: textFragStyle(f, ctx) + (isQuote ? 'color:#d0d0d5;' : ''),
      quote: isQuote,
      quoteBarStyle: 'background-color:' + ctx.accent + ';',
      runs: runs
    }
  }
  if (f.t === 'options') {
    var picked = !!(ctx.selectedOptions && ctx.selectedOptions[f.id])
    var items = []
    var list = f.items || []
    for (var i = 0; i < list.length; i++) {
      var o = list[i]
      var dis = !!o.disabled || picked
      items.push({
        id: o.id,
        label: o.label,
        style: 'border-color:' + (dis ? '#555555' : ctx.accent) + ';opacity:' + (dis ? '0.4' : '1') + ';'
      })
    }
    return { kind: 'options', id: f.id || '', items: items }
  }
  // code / img / card / file
  var meta = cardMeta(f, ctx)
  return {
    kind: 'card',
    type: f.t,
    id: f.id || '',
    title: meta.title,
    sub: meta.sub,
    disabled: meta.disabled,
    icon: icon(cardIconName(f.t), ctx.theme, 32),
    cardClass: ctx.fullCard ? 'phcard-full' : 'phcard',
    cardStyle: meta.disabled ? 'opacity:0.5;' : ''
  }
}

var TEXT_TYPES = { p: true, h: true, li: true, quote: true, hr: true }

export function prepareMessageVM(msg, ctx) {
  var blocks = []
  var bubble = null
  var role = msg.role || 'assistant'
  var bubbleStyle = 'background-color:' + (role === 'user' ? ctx.accent : '#1c1c1e') + ';font-size:' + ctx.metrics.msg + 'px;line-height:' + ctx.metrics.msgLine + 'px;'
  function flush() {
    if (bubble) { blocks.push(bubble); bubble = null }
  }
  var frags = msg.fragments || []
  for (var i = 0; i < frags.length; i++) {
    var f = frags[i]
    if (TEXT_TYPES[f.t]) {
      if (!bubble) {
        bubble = { kind: 'bubble', roleClass: role === 'user' ? 'msg-user' : 'msg-ai', bubbleStyle: bubbleStyle, frags: [] }
      }
      var pf = prepareFragment(f, ctx)
      if (pf) bubble.frags.push(pf)
    } else {
      flush()
      var p = prepareFragment(f, ctx)
      if (!p) continue
      if (p.kind === 'card') {
        p.roleClass = role === 'user' ? 'msg-user' : 'msg-ai'
        blocks.push(p)
      } else if (p.kind === 'options') {
        blocks.push(p)
      }
    }
  }
  flush()
  return { id: msg.id, role: role, blocks: blocks }
}

export function prepareConversation(conv, ctx) {
  var messages = (conv && conv.messages) ? conv.messages : []
  var win = ctx.windowSize || 20
  var start = Math.max(0, messages.length - win)
  var out = []
  for (var i = start; i < messages.length; i++) {
    out.push(prepareMessageVM(messages[i], ctx))
  }
  return out
}

export function prepareFragments(fragments, ctx) {
  var out = []
  var list = fragments || []
  for (var i = 0; i < list.length; i++) {
    var p = prepareFragment(list[i], ctx)
    if (p) out.push(p)
  }
  return out
}

export function buildSidebar(themeKey) {
  return [
    { key: 'chat', label: '主聊天', icon: icon('chat-circle', themeKey, 32) },
    { key: 'sidechats', label: '旁聊', icon: icon('chats', themeKey, 32) },
    { key: 'feed', label: '动态', icon: icon('newspaper', themeKey, 32) },
    { key: 'goals', label: '目标 / 待办', icon: icon('target', themeKey, 32) },
    { key: 'spaces', label: '空间', icon: icon('squares-four', themeKey, 32) },
    { key: 'library', label: '资源库', icon: icon('images', themeKey, 32) },
    { key: 'settings', label: '设置', icon: icon('gear', themeKey, 32) },
    { key: 'exit', label: '退出', icon: icon('power', themeKey, 32) }
  ]
}

export function prepareSideChats(sides) {
  var out = []
  var list = sides || []
  for (var i = 0; i < list.length; i++) {
    var s = list[i]
    var msgs = s.messages || []
    var last = msgs.length ? msgs[msgs.length - 1] : null
    var preview = ''
    if (last && last.fragments && last.fragments.length) {
      var fr = last.fragments[0]
      if (fr.runs) {
        for (var j = 0; j < fr.runs.length; j++) preview += (fr.runs[j].s || '')
      } else if (fr.t === 'code') preview = '代码'
      else if (fr.t === 'img') preview = '图片'
      else if (fr.t === 'file') preview = fr.name || '文档'
      else if (fr.t === 'card') preview = '卡片'
      else if (fr.t === 'options') preview = '选项'
    }
    if (!preview) preview = '暂无消息'
    if (preview.length > 28) preview = preview.slice(0, 28)
    out.push({
      id: s.id,
      title: s.title || '旁聊',
      sub: preview + ' · ' + msgs.length + ' 条',
      icon: icon('caret-right', 'gray', 24)
    })
  }
  return out
}

export function prepareFeedList(feed) {
  var out = []
  var list = feed || []
  for (var i = 0; i < list.length; i++) {
    var f = list[i]
    out.push({ id: f.id, title: f.title || '', summary: f.summary || '', time: f.time || '' })
  }
  return out
}

export function prepareGoals(todayTasks, goals, goalsOpen) {
  function mapItems(list) {
    var out = []
    var arr = list || []
    for (var i = 0; i < arr.length; i++) {
      var g = arr[i]
      var open = !!(goalsOpen && goalsOpen[g.id])
      out.push({
        id: g.id,
        title: g.title || '',
        brief: g.brief || '',
        detail: g.detail || '',
        open: open,
        icon: icon(open ? 'caret-up' : 'caret-down', 'gray', 24)
      })
    }
    return out
  }
  return { today: mapItems(todayTasks), goals: mapItems(goals) }
}

function prepareSpaceComp(c, ctx) {
  if (!c) return null
  var accent = ctx.accent
  var actionState = ctx.actionState || {}
  var disabled = false
  var actionId = c.action ? c.action.id : ''
  if (actionId && actionState[actionId]) disabled = true
  if (c.t === 'heading') {
    return {
      type: 'heading',
      text: c.text || '',
      style: 'font-size:14px;font-weight:bold;color:#ffffff;margin-top:8px;margin-bottom:4px;'
    }
  }
  if (c.t === 'text') {
    var fs = c.size === 's' ? 11 : (c.size === 'l' ? 15 : 13)
    var lh = fs + 6
    var align = c.align === 'center' ? 'text-align:center;' : 'text-align:left;'
    var bold = c.bold ? 'font-weight:bold;' : ''
    return {
      type: 'text',
      text: c.text || '',
      style: 'font-size:' + fs + 'px;line-height:' + lh + 'px;color:' + toneColor(c.tone || 'default', accent) + ';' + align + bold + 'margin-top:5px;margin-bottom:5px;'
    }
  }
  if (c.t === 'big') {
    var vcol = toneColor(c.tone || 'default', accent)
    return {
      type: 'big',
      value: c.value || '',
      label: c.label || '',
      valueStyle: 'font-size:38px;line-height:44px;font-weight:bold;color:' + vcol + ';text-align:center;',
      labelStyle: 'font-size:12px;line-height:17px;color:#98989f;text-align:center;margin-top:2px;'
    }
  }
  if (c.t === 'kv') {
    return {
      type: 'kv',
      k: c.k || '',
      v: c.v || '',
      vStyle: 'color:' + toneColor(c.tone || 'default', accent) + ';'
    }
  }
  if (c.t === 'row') {
    return {
      type: 'row',
      title: c.title || '',
      sub: c.sub || '',
      value: c.value || '',
      actionId: actionId,
      kind: c.action ? c.action.kind : '',
      payload: c.action && c.action.payload ? c.action.payload : '',
      disabled: disabled,
      style: disabled ? 'opacity:0.5;' : '',
      icon: icon('caret-right', 'gray', 24)
    }
  }
  if (c.t === 'progress') {
    var pct = Math.max(0, Math.min(100, Math.round(c.percent || 0)))
    var pcol = toneColor(c.tone === 'default' || !c.tone ? 'accent' : c.tone, accent)
    return {
      type: 'progress',
      label: c.label || '',
      valueText: c.valueText || (pct + '%'),
      percent: pct,
      barStyle: 'stroke-width:8px;color:' + pcol + ';layer-color:#2c2c2e;'
    }
  }
  if (c.t === 'bars') {
    var rows = []
    var items = c.items || []
    for (var i = 0; i < items.length && i < 8; i++) {
      var it = items[i]
      var max = it.max || 100
      var p2 = Math.max(0, Math.min(100, Math.round((it.value || 0) / max * 100)))
      rows.push({
        label: it.label || '',
        valueText: (it.value === undefined || it.value === null ? 0 : it.value) + (c.unit || ''),
        percent: p2,
        barStyle: 'stroke-width:8px;color:' + accent + ';layer-color:#2c2c2e;'
      })
    }
    return { type: 'bars', rows: rows }
  }
  if (c.t === 'card') {
    var children = []
    var chs = c.children || []
    for (var k = 0; k < chs.length; k++) {
      if (chs[k] && chs[k].t === 'card') continue
      var pc = prepareSpaceComp(chs[k], ctx)
      if (pc) children.push(pc)
    }
    return { type: 'card', title: c.title || '', children: children }
  }
  if (c.t === 'divider') {
    return { type: 'divider', style: 'height:1px;background-color:#2a2a2c;margin-top:8px;margin-bottom:8px;' }
  }
  if (c.t === 'button') {
    var style = c.style || 'ghost'
    var bg = '#1c1c1e'
    var col = '#eeeeee'
    if (style === 'primary') { bg = accent; col = '#ffffff' }
    else if (style === 'danger') { bg = '#33120f'; col = '#ff6961' }
    return {
      type: 'button',
      label: c.label || '',
      actionId: actionId,
      kind: c.action ? c.action.kind : '',
      payload: c.action && c.action.payload ? c.action.payload : '',
      disabled: disabled,
      style: 'background-color:' + bg + ';color:' + col + ';' + (disabled ? 'opacity:0.5;' : '')
    }
  }
  if (c.t === 'toggle') {
    var checked = !!c.checked
    return {
      type: 'toggle',
      label: c.label || '',
      checked: checked,
      actionId: actionId,
      kind: c.action ? c.action.kind : '',
      payload: c.action && c.action.payload ? c.action.payload : '',
      disabled: disabled,
      style: disabled ? 'opacity:0.5;' : '',
      trackStyle: 'background-color:' + (checked ? accent : '#3a3a3c') + ';',
      knobStyle: 'left:' + (checked ? '16px' : '2px') + ';'
    }
  }
  return {
    type: 'text',
    text: '不支持的组件，请在手机查看',
    style: 'font-size:11px;line-height:16px;color:#98989f;margin-top:5px;margin-bottom:5px;'
  }
}

export function prepareSpaceVM(space, actionState, ctx) {
  var items = []
  var body = space && space.body ? space.body : []
  var localCtx = { accent: ctx.accent, actionState: actionState || {} }
  for (var i = 0; i < body.length; i++) {
    var pc = prepareSpaceComp(body[i], localCtx)
    if (pc) items.push(pc)
  }
  return items
}

export function prepareSpaceList(spaces) {
  var out = []
  var list = spaces || []
  for (var i = 0; i < list.length; i++) {
    var sp = list[i]
    out.push({
      id: sp.id,
      title: sp.title || '',
      summary: sp.summary || '',
      meta: 'rev ' + (sp.rev || 0) + ' · ' + formatShort(sp.updatedAt),
      icon: icon('caret-right', 'gray', 24)
    })
  }
  return out
}

export function formatShort(iso) {
  var s = String(iso || '')
  if (s.indexOf('T') > 0) {
    var d = s.slice(5, 16).replace('T', ' ')
    return d
  }
  return s
}

export function prepareLibrary(lib, themeKey) {
  var images = (lib && lib.images) ? lib.images : []
  var rows = []
  for (var i = 0; i < images.length; i += 2) {
    var row = []
    for (var j = i; j < i + 2 && j < images.length; j++) {
      row.push({ index: j, title: images[j].title || '', size: images[j].size || '', src: images[j].src || '' })
    }
    rows.push(row)
  }
  var docs = []
  var list = (lib && lib.docs) ? lib.docs : []
  for (var k = 0; k < list.length; k++) {
    var d = list[k]
    var chs = d.chapters ? d.chapters.length : 0
    docs.push({
      index: k,
      title: d.title || '',
      sub: 'Markdown · ' + chs + ' 章 · 可离线',
      icon: icon('file-text', themeKey, 32),
      chevron: icon('caret-right', 'gray', 24)
    })
  }
  return { imageRows: rows, docs: docs }
}

export function prepareDocVM(doc, chapterIndex, bookmarks, ctx) {
  var chapters = (doc && doc.chapters) ? doc.chapters : []
  var idx = Math.max(0, Math.min(chapters.length - 1, chapterIndex || 0))
  var ch = chapters[idx] || { title: '', fragments: [] }
  var docCtx = {
    accent: ctx.accent,
    theme: ctx.theme,
    metrics: ctx.metrics,
    mode: 'doc',
    fullCard: true,
    selectedOptions: ctx.selectedOptions
  }
  var frags = prepareFragments(ch.fragments, docCtx)
  var toc = []
  for (var i = 0; i < chapters.length; i++) {
    toc.push({
      index: i,
      title: (i + 1) + '. ' + (chapters[i].title || ''),
      style: i === idx ? 'background-color:#2c2c2e;color:' + ctx.accent + ';' : 'color:#e6e6ea;'
    })
  }
  var key = (doc ? doc.id : '') + ':' + idx
  var bm = !!(bookmarks && bookmarks[key])
  return {
    title: doc ? (doc.title || '文档') : '文档',
    chapterTitle: ch.title || '',
    meta: '第 ' + (idx + 1) + ' / ' + (chapters.length || 1) + ' 章 · ' + (ch.title || ''),
    frags: frags,
    chapters: toc,
    bookmarkIcon: icon('bookmark', bm ? ctx.theme : 'gray', 24),
    prevStyle: idx > 0 ? '' : 'opacity:0.4;',
    nextStyle: idx < chapters.length - 1 ? '' : 'opacity:0.4;',
    chapterIndex: idx,
    totalChapters: chapters.length
  }
}

export function prepareSettingsVM(settings, connection, deviceInfo) {
  var sizes = [
    { key: 's', label: '小' },
    { key: 'm', label: '中' },
    { key: 'l', label: '大' }
  ]
  var sizeItems = []
  for (var i = 0; i < sizes.length; i++) {
    var on = settings.size === sizes[i].key
    sizeItems.push({ key: sizes[i].key, label: sizes[i].label, style: on ? 'background-color:#3a3a3c;color:#ffffff;' : 'color:#98989f;' })
  }
  var vibs = [
    { key: 'light', label: '轻震' },
    { key: 'heavy', label: '重震' }
  ]
  var vibItems = []
  for (var j = 0; j < vibs.length; j++) {
    var on2 = settings.vib === vibs[j].key
    vibItems.push({ key: vibs[j].key, label: vibs[j].label, style: on2 ? 'background-color:#3a3a3c;color:#ffffff;' : 'color:#98989f;' })
  }
  var dots = []
  for (var k = 0; k < THEME_LIST.length; k++) {
    var t = THEME_LIST[k]
    var sel = settings.theme === t.key
    dots.push({
      key: t.key,
      name: t.name,
      ringStyle: sel ? 'border-width:2px;border-style:solid;border-color:#ffffff;' : 'border-width:2px;border-style:solid;border-color:transparent;',
      dotStyle: 'background-color:' + t.color + ';'
    })
  }
  var dev = deviceInfo || {}
  var model = dev.model ? String(dev.model) : '小米手环 9'
  return {
    sizeItems: sizeItems,
    vibItems: vibItems,
    dots: dots,
    diagSub: connection.online ? '手机已连接 · 约 20KB/s' : '未连接 · 查看缓存与原因',
    diagIcon: icon('cpu', settings.theme, 32),
    about: 'Muse 手环端 v1.0.0 · 协议 v1\n' + model + ' · 192×490'
  }
}

export function prepareDiagnosticsVM(connection, deviceInfo) {
  var c = connection
  var items = []
  var events = c.events || []
  for (var i = 0; i < events.length; i++) {
    var e = events[i]
    items.push({
      dirIcon: icon(e.dir === '↑' ? 'arrow-up' : 'arrow-down', 'gray', 24),
      type: e.type || '',
      bytes: (e.bytes || 0) + 'B',
      latency: (e.latency || 0) + 'ms'
    })
  }
  var st = c.stats || {}
  var statusText = c.online ? '已连接 · 手机同步器' : (c.phase === 'connecting' ? '连接中…' : '未连接')
  var detail = ''
  if (c.online) {
    detail = '通道 system.interconnect · 心跳 15s（临时值）· 约 20KB/s（预算，待真机复测）'
  } else {
    detail = '原因：' + (c.notice || c.reasonText || '尚未完成握手（手机同步器未运行 / 蓝牙断开 / 运动健康被系统停止，待真机区分）')
  }
  var statsText = '发送 ' + (st.txFrames || 0) + ' 帧/' + (st.txBytes || 0) + 'B · 接收 ' + (st.rxFrames || 0) + ' 帧/' + (st.rxBytes || 0) + 'B · 重试 ' + (st.retries || 0)
  return {
    statusDotStyle: 'background-color:' + (c.online ? '#30d158' : (c.phase === 'connecting' ? '#ffd60a' : '#ff453a')) + ';',
    statusText: statusText,
    detail: detail,
    statsText: statsText,
    items: items,
    emptyText: '暂无活动记录',
    reconnectStyle: 'background-color:' + (c.accent || '#ff6688') + ';color:#ffffff;'
  }
}

export function prepareApprovalVM(ap, remaining, accent) {
  var opts = ap.options || []
  var out = []
  for (var i = 0; i < opts.length; i++) {
    var o = opts[i]
    var style = o.style || 'ghost'
    var bg = '#000000'
    var col = '#ffffff'
    var border = 'border-width:1px;border-style:solid;border-color:' + accent + ';'
    if (style === 'primary') { bg = accent; col = '#ffffff'; border = 'border-width:1px;border-style:solid;border-color:' + accent + ';' }
    else if (style === 'danger') { bg = '#33120f'; col = '#ff6961'; border = 'border-width:1px;border-style:solid;border-color:#33120f;' }
    out.push({
      id: o.id,
      label: o.label || '',
      decision: approvalDecision(o),
      style: 'background-color:' + bg + ';color:' + col + ';' + border
    })
  }
  return {
    id: ap.id,
    title: ap.title || '需要批准',
    target: ap.target || '',
    detail: ap.detail || '',
    timerText: (remaining > 0 ? remaining : 0) + ' 秒后超时默认拒绝',
    options: out,
    warningIcon: icon('warning', 'white', 24)
  }
}

export function approvalDecision(o) {
  if (o && o.decision) return o.decision
  var id = String((o && o.id) || '').toLowerCase()
  if (id === 'allow' || id === 'always' || id === 'once' || id === 'deny') return id
  var label = String((o && o.label) || '')
  if (label.indexOf('拒绝') >= 0) return 'deny'
  if (label.indexOf('始终') >= 0) return 'always'
  if (label.indexOf('仅这次') >= 0 || label.indexOf('这次') >= 0) return 'once'
  if (label.indexOf('允许') >= 0) return 'allow'
  return id || 'deny'
}

export function prepareCodeVM(codeId, text, loading, accent) {
  var lines = []
  var src = String(text || '')
  var raw = src.split('\n')
  for (var i = 0; i < raw.length; i++) {
    var line = raw[i]
    lines.push({ text: line.length ? line : ' ' })
  }
  return {
    meta: raw.length + ' 行 · 字号 13 · 分段渲染',
    lines: lines,
    empty: !src,
    emptyText: loading ? '正在向手机请求代码内容…' : '代码内容未缓存，连接手机后可拉取',
    accent: accent
  }
}

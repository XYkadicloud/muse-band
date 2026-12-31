import { MOCK } from '../src/common/mock-data.js'
import { prepareMessage, prepareFragment, prepareRuns, prepareSpace } from '../src/common/render-model.js'

const clone = (o) => JSON.parse(JSON.stringify(o))
const freshState = () => ({
  data: clone(MOCK),
  settings: { theme: 'pink', size: 'm', vib: 'heavy' },
  connection: { online: true, status: 'idle', statusText: '', latency: 14 },
  activeConv: 'main',
  page: 'chat',
  chat: { keyboard: false, draft: '', modal: false, selectedOptions: {}, scrollBottom: false },
  feedDetail: 0,
  spaceIndex: 0,
  docIndex: 0,
  docChapter: 0,
  docToc: false,
  bookmarks: {},
  approval: null,
  imageState: 'waiting',
  imageTitle: '',
  codeId: 'demo-code-1',
  goalsOpen: {},
  exitModal: false,
  toast: ''
})
const S = freshState()

const el = (id) => document.getElementById(id)
const esc = (s) => String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')

function asset(p) { return String(p || '').startsWith('/common/') ? '/band/src/common/' + String(p).slice(8) : p }
function icon(name, color, size) {
  const c = color || S.settings.theme
  const sz = size || 32
  return `/band/src/common/icons/${c}/${name}-${sz}.png`
}
function img(name, color, size, cls) {
  return `<img class="${cls || 'icon'}" src="${icon(name, color, size)}" alt="">`
}

function themeAccent() {
  const t = S.data.themes.find(t => t.key === S.settings.theme)
  return t ? t.color : '#ff6688'
}

function runsHtml(runs) {
  return (runs || []).map(r => `<span class="${r.cls}">${esc(r.s)}</span>`).join('')
}

function fragHtml(f) {
  if (f.t === 'hr') return `<div class="${f.cls}"></div>`
  if (f.t === 'li') return `<div class="${f.cls}"><span class="run">${esc(f.prefix)}</span>${runsHtml(f.runs)}</div>`
  return `<div class="${f.cls}">${runsHtml(f.runs)}</div>`
}

function conversation(id) {
  if (id === 'main') return S.data.conversations.main
  return S.data.conversations.sides.find(s => s.id === id)
}

function statusInfo() {
  if (!S.connection.online) return { text: '未连接', cls: 'off', dot: 'off' }
  const st = S.connection.status
  if (st === 'thinking') return { text: '思考中', cls: 'st', dot: 'busy' }
  if (st === 'replying') return { text: '回复中', cls: 'st', dot: 'busy' }
  if (st === 'searching') return { text: '搜索中', cls: 'st', dot: 'busy' }
  return { text: S.data.assistant.name, cls: '', dot: '' }
}

function renderMessage(msg) {
  const pm = prepareMessage(msg)
  let html = `<div class="msg ${pm.role}">`
  for (const b of pm.blocks) {
    if (b.kind === 'bubble') {
      html += `<div class="bubble">${b.frags.map(fragHtml).join('')}</div>`
    } else if (b.kind === 'code' || b.kind === 'img' || b.kind === 'card' || b.kind === 'file') {
      const action = b.kind === 'code' ? `data-go="code" data-id="${esc(b.id)}"` :
        b.kind === 'img' ? `data-go="image" data-id="${esc(b.id)}" data-title="${esc(b.title)}"` :
          b.kind === 'card' ? `data-modal="请在手机端查看"` : `data-go="doc" data-id="${esc(b.id)}"`
      html += `<div class="phcard ${b.disabled ? 'disabled' : ''}" ${action}>
        ${img(b.icon, S.settings.theme, 32, 'icon sm')}
        <div class="phcol"><div class="phtitle">${esc(b.title)}</div>${b.sub ? `<div class="phsub">${esc(b.sub)}</div>` : ''}</div>
        <div class="chev">${img('caret-right', 'gray', 24, 'icon xs')}</div></div>`
    } else if (b.kind === 'options') {
      const key = b.id
      const picked = S.chat.selectedOptions[key]
      html += `<div class="opts">${b.items.map(o => `<div class="optbtn ${picked ? 'disabled' : ''}" data-opt="${esc(key)}|${esc(o.id)}|${esc(o.label)}">${esc(o.label)}</div>`).join('')}</div>`
    }
  }
  html += `</div>`
  return html
}

function renderChat() {
  const conv = conversation(S.activeConv) || S.data.conversations.main
  const si = statusInfo()
  const keyboard = S.chat.keyboard
  let html = `<div class="screen on" data-page="chat">
    <div class="head">
      <div class="ava-wrap">
        <img class="ava" src="${asset(S.data.assistant.avatar)}" alt="">
        <div class="dot ${si.dot}"></div>
        <div class="headtag-wrap"><span class="headtag ${si.cls}">${esc(si.text)}</span></div>
      </div>
    </div>
    <div class="msgs" id="msgs">${conv.messages.map(renderMessage).join('')}</div>`
  if (!S.connection.online) {
    html += `<div class="offline-bar">${img('wifi-slash', 'gray', 24, 'icon sm')}<span>未连接 · 发送将排队</span></div>`
  }
  if (!keyboard) {
    html += `<div class="inputbar ${S.connection.online ? '' : 'off'}" data-action="open-kb">
      <div class="placeholder">${S.connection.online ? '发消息…' : '未连接 · 发送将排队'}</div>
      <div class="send">${img('arrow-up', 'white', 32, '')}</div>
    </div>`
  } else {
    const rows = ['qwertyuiop', 'asdfghjkl', 'zxcvbnm']
    html += `<div class="kb">
      <div class="kb-top">
        <div class="kb-text">${esc(S.chat.draft || '发消息…')}<span class="cursor">|</span></div>
        <div class="kb-send" data-action="kb-send">${img('arrow-up', 'white', 32, '')}</div>
      </div>
      <div class="kb-cand"><b>你好</b><span>拟好</span><span>尼号</span></div>
      ${rows.map(r => `<div class="krow">${[...r].map(k => `<div class="key" data-key="${k}">${k}</div>`).join('')}</div>`).join('')}
      <div class="krow">
        <div class="key fn" data-key="del">${img('backspace', 'gray', 24, 'icon sm')}</div>
        <div class="key wide" data-key=" ">空格</div>
        <div class="key acc" data-action="kb-send">发送</div>
      </div>
    </div>`
  }
  if (S.chat.modal) {
    html += `<div class="modal-mask on" data-action="close-modal"><div class="modal">
      <div class="mtitle">请在手机端查看</div>
      <div class="mtext">卡片内容需要在手机上的 Muse 客户端查看。</div>
      <div class="mbtn" data-action="close-modal">知道了</div>
    </div></div>`
  }
  html += `</div>`
  return html
}

function renderSidebar() {
  const items = [
    ['chat-circle', '主聊天', 'chat'],
    ['chats', '旁聊', 'sidechats'],
    ['newspaper', '动态', 'feed'],
    ['target', '目标 / 待办', 'goals'],
    ['squares-four', '空间', 'spaces'],
    ['images', '资源库', 'library'],
    ['gear', '设置', 'settings'],
    ['power', '退出', 'exit']
  ]
  return `<div class="screen sub on" data-page="sidebar">
    <div class="side-head">${esc(S.data.assistant.name)}</div>
    <div class="scroll">${items.map(([ic, label, go]) => `<div class="side-item ${go === 'exit' ? 'quit' : ''}" data-go="${go}">
      ${img(ic, S.settings.theme, 32)}<span>${label}</span></div>`).join('')}</div>
  </div>`
}

function titleBar(title, backGo) {
  return `<div class="ptitle"><div class="back" data-go="${backGo || 'sidebar'}">${img('caret-left', 'white', 32, 'icon sm')}</div>${esc(title)}</div>`
}

function renderFeed() {
  return `<div class="screen sub on" data-page="feed">
    ${titleBar('动态', 'sidebar')}
    <div class="scroll">${S.data.feed.map((f, i) => `<div class="feed-card">
      <div data-go="feed-detail" data-idx="${i}"><div class="ftitle">${esc(f.title)}</div><div class="fsum">${esc(f.summary)}</div><div class="ftime">${esc(f.time)}</div></div>
      <div class="btn pri sm" data-discuss="${i}">讨论</div>
    </div>`).join('')}</div>
  </div>`
}

function renderFeedDetail() {
  const f = S.data.feed[S.feedDetail] || S.data.feed[0]
  return `<div class="screen sub on" data-page="feed-detail">
    ${titleBar('动态', 'feed')}
    <div class="scroll">
      <div class="feed-card"><div class="ftitle">${esc(f.title)}</div><div class="ftime">${esc(f.time)}</div></div>
      <div style="padding:2px 2px 6px">${f.fragments.map(fr => fragHtml(prepareFragment(fr))).join('')}</div>
      <div class="btn pri" data-discuss="${S.feedDetail}">讨论</div>
      <div style="height:8px"></div>
    </div>
  </div>`
}

function renderGoals() {
  const goalHtml = S.data.goals.map(g => `<div class="item ${S.goalsOpen[g.id] ? 'open' : ''}" data-toggle-goal="${g.id}">
    <div class="itop"><div class="ititle">${esc(g.title)}</div><div class="chev">${img(S.goalsOpen[g.id] ? 'caret-up' : 'caret-down', 'gray', 24, 'icon xs')}</div></div>
    <div class="isub">${esc(g.brief)}</div>
    <div class="idetail">${esc(g.detail)}</div>
  </div>`).join('')
  const today = S.data.todayTasks.map(t => `<div class="item ${S.goalsOpen[t.id] ? 'open' : ''}" data-toggle-goal="${t.id}">
    <div class="itop"><div class="ititle">${esc(t.title)}</div><div class="chev">${img(S.goalsOpen[t.id] ? 'caret-up' : 'caret-down', 'gray', 24, 'icon xs')}</div></div>
    <div class="isub">${esc(t.brief)}</div>
    <div class="idetail">${esc(t.detail)}</div>
  </div>`).join('')
  return `<div class="screen sub on" data-page="goals">
    ${titleBar('目标 / 待办', 'sidebar')}
    <div class="scroll">
      <div class="section-label">今日任务</div>${today}
      <div class="section-label">目标</div>${goalHtml}
      <div class="about">只读查看 · 不在手环上修改</div>
    </div>
  </div>`
}

function renderSpaceComponent(c) {
  const tone = (c.tone && c.tone !== 'default') ? c.tone : ''
  if (c.t === 'heading') return `<div class="sp-text bold ${tone}" style="font-size:14px;margin-top:8px">${esc(c.text)}</div>`
  if (c.t === 'text') return `<div class="sp-text ${c.size || 'm'} ${c.align === 'center' ? 'center' : ''} ${c.bold ? 'bold' : ''} ${tone}">${esc(c.text)}</div>`
  if (c.t === 'big') return `<div class="bigval"><div class="v ${tone}">${esc(c.value)}</div>${c.label ? `<div class="l">${esc(c.label)}</div>` : ''}</div>`
  if (c.t === 'kv') return `<div class="sp-kv"><div class="k">${esc(c.k)}</div><div class="v">${esc(c.v)}</div></div>`
  if (c.t === 'row') return `<div class="sp-row" data-space-action="${esc(c.action ? c.action.id : '')}"><div class="rt"><div class="t">${esc(c.title)}</div>${c.sub ? `<div class="s">${esc(c.sub)}</div>` : ''}</div>${c.value ? `<div class="rv">${esc(c.value)} ${img('caret-right', 'gray', 24, 'icon xs')}</div>` : ''}</div>`
  if (c.t === 'progress') {
    const pct = Math.max(0, Math.min(100, c.percent || 0))
    const col = c.tone === 'ok' ? 'var(--green)' : c.tone === 'warn' ? 'var(--yellow)' : c.tone === 'bad' ? 'var(--red)' : 'var(--acc)'
    return `<div class="sp-progress"><div class="pl"><span class="lbl">${esc(c.label || '')}</span><span class="val">${esc(c.valueText || (pct + '%'))}</span></div><div class="bar"><i style="width:${pct}%;background:${col}"></i></div></div>`
  }
  if (c.t === 'bars') {
    return c.items.map(it => {
      const max = it.max || 100
      const pct = Math.max(0, Math.min(100, Math.round(it.value / max * 100)))
      return `<div class="sp-progress"><div class="pl"><span class="lbl">${esc(it.label)}</span><span class="val">${esc(it.value)}${esc(c.unit || '')}</span></div><div class="bar"><i style="width:${pct}%"></i></div></div>`
    }).join('')
  }
  if (c.t === 'card') {
    return `<div class="sp-card">${c.title ? `<div class="ct">${esc(c.title)}</div>` : ''}${(c.children || []).map(renderSpaceComponent).join('')}</div>`
  }
  if (c.t === 'divider') return `<div class="sp-divider"></div>`
  if (c.t === 'button') return `<div class="sp-btn ${c.style || 'ghost'}" data-space-action="${esc(c.action ? c.action.id : '')}">${esc(c.label)}</div>`
  if (c.t === 'toggle') return `<div class="sp-toggle" data-space-action="${esc(c.action ? c.action.id : '')}"><span>${esc(c.label)}</span><div class="track ${c.checked ? 'on' : ''}"><i></i></div></div>`
  return ''
}

function renderSpaces() {
  return `<div class="screen sub on" data-page="spaces">
    ${titleBar('空间', 'sidebar')}
    <div class="scroll">${S.data.spaces.map((sp, i) => `<div class="item" data-go="space-view" data-idx="${i}">
      <div class="itop"><div class="ititle">${esc(sp.title)}</div><div class="chev">${img('caret-right', 'gray', 24, 'icon xs')}</div></div>
      <div class="isub">${esc(sp.summary)}</div>
      <div class="isub" style="color:#636366;margin-top:4px">rev ${sp.rev} · ${esc(sp.updatedAt.slice(0, 16).replace('T', ' '))}</div>
    </div>`).join('')}</div>
  </div>`
}

function renderSpaceView() {
  const sp = S.data.spaces[S.spaceIndex] || S.data.spaces[0]
  return `<div class="screen sub on" data-page="space-view">
    <div class="space-head"><div class="back" data-go="spaces">${img('caret-left', 'white', 32, 'icon sm')}</div><div class="stitle">${esc(sp.title)}</div></div>
    <div class="space-meta"><span>更新于 ${esc(sp.updatedAt.slice(5, 16).replace('T', ' '))}</span><span>· rev ${sp.rev}</span></div>
    <div class="scroll">${sp.body.map(renderSpaceComponent).join('')}<div style="height:8px"></div></div>
  </div>`
}

function renderLibrary() {
  const lib = S.data.library
  return `<div class="screen sub on" data-page="library">
    ${titleBar('资源库', 'sidebar')}
    <div class="scroll">
      <div class="lib-grid">${lib.images.map((im, i) => `<div class="lib-thumb" data-go="image" data-idx="${i}" data-title="${esc(im.title)}">
        <div class="ph"><img class="lib-img" src="${asset(im.src)}" alt=""></div>
        <div class="tt">${esc(im.title)}</div><div class="ss">${esc(im.size)}</div>
      </div>`).join('')}</div>
      <div class="section-label">文档</div>
      ${lib.docs.map((d, i) => `<div class="doc-card" data-go="doc" data-idx="${i}">
        ${img('file-text', S.settings.theme, 32, 'icon sm')}
        <div class="dc"><div class="dt">${esc(d.title)}</div><div class="ds">Markdown · ${Math.ceil(d.chapters.length)} 章 · 可离线</div></div>
        <div class="chev">${img('caret-right', 'gray', 24, 'icon xs')}</div>
      </div>`).join('')}
    </div>
  </div>`
}

function renderDocFrag(fr) {
  const f = prepareFragment(fr)
  if (!f) return ''
  if (f.t === 'code') {
    return `<div class="phcard" style="width:100%;margin:4px 0 8px" data-go="code" data-id="${esc(f.id)}">${img('code', S.settings.theme, 32, 'icon sm')}<div class="phcol"><div class="phtitle">${esc(f.title)}</div><div class="phsub">${esc(f.sub)}</div></div></div>`
  }
  if (f.t === 'img') {
    return `<div class="phcard" style="width:100%;margin:4px 0 8px">${img('image', S.settings.theme, 32, 'icon sm')}<div class="phcol"><div class="phtitle">${esc(f.title)}</div></div></div>`
  }
  if (f.t === 'hr') return `<div class="doc-frag hr"></div>`
  const cls = 'doc-frag ' + (f.t === 'h' ? ('h' + (fr.level || 1)) : f.t)
  return `<div class="${cls}">${f.t === 'li' ? `<span class="run">${esc(f.prefix)}</span>` : ''}${runsHtml(f.runs)}</div>`
}

function renderDocReader() {
  const doc = S.data.library.docs[S.docIndex] || S.data.library.docs[0]
  const ch = doc.chapters[S.docChapter] || doc.chapters[0]
  const bm = !!S.bookmarks[doc.id + ':' + S.docChapter]
  let html = `<div class="screen sub on" data-page="doc-reader">
    <div class="doc-head">
      <div class="hb" data-go="library">${img('caret-left', 'white', 32, 'icon sm')}</div>
      <div class="dt">${esc(doc.title)}</div>
      <div class="hb" data-action="toggle-toc">${img('list', 'white', 32, 'icon sm')}</div>
    </div>
    <div class="doc-meta"><span>第 ${S.docChapter + 1} / ${doc.chapters.length} 章 · ${esc(ch.title)}</span><span data-action="toggle-bookmark">${img('bookmark', bm ? S.settings.theme : 'gray', 24, 'icon sm')}</span></div>
    <div class="doc-content" id="doc-content">${ch.fragments.map(renderDocFrag).join('')}</div>
    <div class="doc-nav">
      <div class="btn sec" data-action="doc-prev">上一章</div>
      <div class="btn sec" data-action="doc-next">下一章</div>
    </div>`
  if (S.docToc) {
    html += `<div class="toc-mask on"><div class="toc-panel"><div class="tt">目录 · ${esc(doc.title)}</div>
      <div class="toc-scroll">${doc.chapters.map((c, i) => `<div class="toc-item ${i === S.docChapter ? 'on' : ''}" data-toc="${i}">${i + 1}. ${esc(c.title)}</div>`).join('')}</div>
      <div class="btn sec sm" data-action="toggle-toc">关闭</div>
    </div></div>`
  }
  html += `</div>`
  return html
}

function renderSettings() {
  const th = S.data.themes
  const online = S.connection.online
  return `<div class="screen sub on" data-page="settings">
    ${titleBar('设置', 'sidebar')}
    <div class="scroll">
      <div class="lbl">字号</div>
      <div class="seg">${[['s', '小'], ['m', '中'], ['l', '大']].map(([k, l]) => `<div class="s ${S.settings.size === k ? 'on' : ''}" data-size="${k}">${l}</div>`).join('')}</div>
      <div class="lbl">批准震动</div>
      <div class="seg">${[['light', '轻震'], ['heavy', '重震']].map(([k, l]) => `<div class="s ${S.settings.vib === k ? 'on' : ''}" data-vib="${k}">${l}</div>`).join('')}</div>
      <div class="lbl">主题色</div>
      <div class="dots">${th.map(t => `<div class="d ${S.settings.theme === t.key ? 'on' : ''}" style="background:${t.color}" data-theme="${t.key}"></div>`).join('')}</div>
      <div class="set-row" data-go="diagnostics">
        ${img('cpu', S.settings.theme, 32, 'icon sm')}
        <div><div class="t">连接诊断</div><div class="s">${online ? '手机已连接 · 约 20KB/s' : '未连接 · 查看缓存与原因'}</div></div>
        <div class="chev">${img('caret-right', 'gray', 24, 'icon xs')}</div>
      </div>
      <div class="about">Muse 手环端 v1.0.0 · 协议 v1<br>小米手环 9 · 192×490</div>
    </div>
  </div>`
}

function renderDiagnostics() {
  const online = S.connection.online
  return `<div class="screen sub on" data-page="diagnostics">
    ${titleBar('连接诊断', 'settings')}
    <div class="diag-status">
      <div class="row1"><span class="dot2 ${online ? '' : 'off'}"></span>${online ? '已连接 · 手机同步器' : '未连接'}</div>
      <div class="row2">${online ? '通道 system.interconnect · 心跳 14ms · 约 20KB/s（预算，待真机复测）' : '原因：手机同步服务未运行 / 蓝牙断开 / 运动健康被系统停止（待真机区分）'}</div>
    </div>
    <div class="section-label">最近活动（内容脱敏）</div>
    <div class="scroll"><div class="diag-list">${S.data.diagnostics.map(d => `<div class="diag-item">
      <span class="dir">${d.dir === '↑' ? img('arrow-up', 'gray', 24, 'icon xs') : img('arrow-down', 'gray', 24, 'icon xs')}</span><span class="ty">${esc(d.type)}</span><span class="by">${d.bytes}B</span><span class="lt">${d.latency}ms</span>
    </div>`).join('')}</div></div>
    <div class="btn pri" data-action="reconnect">重新连接</div>
  </div>`
}

function renderApproval() {
  const ap = S.approval || S.data.approval
  return `<div class="screen sub on" data-page="approval" style="padding-top:44px">
    <div class="ap-top">${img('warning', 'yellow', 24, 'icon sm')}<span>需要批准</span></div>
    <div class="ap-title">${esc(ap.title)}</div>
    <div class="ap-card"><div class="t">${esc(ap.target)}</div><div class="s">${esc(ap.detail)}</div></div>
    <div class="ap-note">批准到达时强震，普通消息不震。任一端处理后其他端同步消失，超时默认拒绝。</div>
    <div class="ap-timer" id="ap-timer">${ap.timeoutSec || 60} 秒后超时默认拒绝</div>
    <div class="ap-actions">${(ap.options || []).map(o => `<div class="btn ${o.style || 'ghost'}" data-approve="${esc(o.id)}|${esc(o.label)}">${esc(o.label)}</div>`).join('')}</div>
  </div>`
}

function renderCode() {
  const code = S.data.codeBlocks[S.codeId] || Object.values(S.data.codeBlocks)[0] || ''
  return `<div class="screen sub on code-page" data-page="code">
    <div class="code-head"><div class="close" data-go="chat">${img('x', 'white', 32, 'icon sm')}</div>代码</div>
    <div class="code-meta">${code.split('\n').length} 行 · 字号 13 · 分段渲染</div>
    <pre class="code">${esc(code)}</pre>
  </div>`
}

function renderImage() {
  const st = S.imageState
  const title = S.imageTitle || '图片'
  let body = ''
  if (st === 'waiting') {
    body = `<div class="img-wait">${img('image', S.settings.theme, 32)}</div><div class="img-cap">等待手机传输</div><div class="img-sub">低清图 · 约 20KB/s 链路</div>`
  } else if (st === 'loaded') {
    body = `<img class="preview" src="${asset('/band/src/common/sample_poster.png')}" alt=""><div class="img-cap">${esc(title)}</div><div class="img-sub">低清 96×96 · 来自手机压缩传输</div>`
  } else {
    body = `<div class="img-wait">${img('warning', 'yellow', 32)}</div><div class="img-cap">图片加载失败</div><div class="img-sub">请确认手机同步器在线后重试</div><div class="btn ghost sm" style="width:96px" data-action="img-retry">重试</div>`
  }
  return `<div class="screen sub on" data-page="image">
    <div class="code-head"><div class="close" data-go="library">${img('x', 'white', 32, 'icon sm')}</div>图片</div>
    <div class="img-body">${body}</div>
  </div>`
}

function renderSidechats() {
  const sides = S.data.conversations.sides
  return `<div class="screen sub on" data-page="sidechats">
    ${titleBar('旁聊', 'sidebar')}
    <div class="scroll">
      ${sides.map(s => {
        const last = s.messages[s.messages.length - 1]
        const preview = last && last.fragments && last.fragments[0] && last.fragments[0].runs ? last.fragments[0].runs.map(r => r.s).join('') : ''
        return `<div class="item" data-open-conv="${esc(s.id)}">
          <div class="itop"><div class="ititle">${esc(s.title)}</div><div class="chev">${img('caret-right', 'gray', 24, 'icon xs')}</div></div>
          <div class="isub">${esc(preview.slice(0, 28))} · ${s.messages.length} 条</div>
        </div>`
      }).join('')}
      <div class="btn pri" data-action="new-side">新建旁聊</div>
      <div style="height:8px"></div>
    </div>
  </div>`
}

function renderExitModal() {
  if (!S.exitModal) return ''
  return `<div class="modal-mask on"><div class="modal">
    <div class="mtitle">退出应用？</div>
    <div class="mtext">退出后手环端停止运行，新回复将通过手机通知提醒。</div>
    <div class="mbtn" data-action="exit-yes" style="margin-bottom:7px">退出</div>
    <div class="mbtn" data-action="exit-no" style="background:#2c2c2e">取消</div>
  </div></div>`
}

function render() {
  const pages = {
    chat: renderChat, sidebar: renderSidebar, feed: renderFeed, 'feed-detail': renderFeedDetail,
    goals: renderGoals, spaces: renderSpaces, 'space-view': renderSpaceView, library: renderLibrary,
    'doc-reader': renderDocReader, settings: renderSettings, diagnostics: renderDiagnostics,
    approval: renderApproval, code: renderCode, image: renderImage, sidechats: renderSidechats
  }
  const fn = pages[S.page] || renderChat
  const watch = el('watch')
  watch.dataset.theme = S.settings.theme
  watch.dataset.size = S.settings.size
  watch.style.setProperty('--acc', themeAccent())
  watch.innerHTML = fn() + renderExitModal()
  if (S.page === 'chat') {
    const msgs = el('msgs')
    if (msgs) msgs.scrollTop = msgs.scrollHeight
  }
  if (S.page === 'doc-reader') {
    const dc = el('doc-content')
    if (dc) dc.scrollTop = 0
  }
  document.title = `Muse · ${S.page}`
}

// ---- interactions ----
document.addEventListener('click', (e) => {
  const t = e.target.closest('[data-action],[data-go],[data-opt],[data-toggle-goal],[data-size],[data-vib],[data-theme],[data-discuss],[data-space-action],[data-approve],[data-toc],[data-open-conv],[data-modal],[data-key],[data-idx]')
  if (!t) return
  const d = t.dataset
  if (d.key !== undefined) {
    if (d.key === 'del') S.chat.draft = S.chat.draft.slice(0, -1)
    else S.chat.draft += d.key
    render(); return
  }
  if (d.action === 'open-kb') { S.chat.keyboard = true; render(); return }
  if (d.action === 'kb-send') {
    const text = S.chat.draft.trim() || '你好'
    S.chat.draft = ''
    sendChat(text)
    return
  }
  if (d.action === 'close-modal') { S.chat.modal = false; render(); return }
  if (d.modal) { S.chat.modal = true; render(); return }
  if (d.opt) {
    const [mid, oid, label] = d.opt.split('|')
    if (!S.chat.selectedOptions[mid]) {
      S.chat.selectedOptions[mid] = true
      sendChat(label)
    }
    return
  }
  if (d.go) {
    const go = d.go
    if (go === 'exit') { S.exitModal = true; render(); return }
    if (go === 'chat') { S.page = 'chat'; S.chat.keyboard = false; render(); return }
    if (go === 'image') {
      S.page = 'image'; S.imageState = d.idx !== undefined ? 'loaded' : 'waiting'; S.imageTitle = d.title || '图片'; render(); return
    }
    if (go === 'code') {
      S.page = 'code'; if (d.id) S.codeId = d.id; render(); return
    }
    if (go === 'doc') {
      if (d.id) { const idx = S.data.library.docs.findIndex(x => x.id === d.id); if (idx >= 0) S.docIndex = idx }
      else if (d.idx !== undefined) S.docIndex = Number(d.idx)
      S.page = 'doc-reader'; S.docChapter = 0; S.docToc = false; render(); return
    }
    if (go === 'feed-detail') { S.feedDetail = Number(d.idx || 0); S.page = 'feed-detail'; render(); return }
    if (go === 'space-view') { S.spaceIndex = Number(d.idx || 0); S.page = 'space-view'; render(); return }
    S.page = go; render(); return
  }
  if (d.toggleGoal) {
    S.goalsOpen[d.toggleGoal] = !S.goalsOpen[d.toggleGoal]; render(); return
  }
  if (d.size) { S.settings.size = d.size; render(); return }
  if (d.vib) { S.settings.vib = d.vib; render(); return }
  if (d.theme) { S.settings.theme = d.theme; render(); return }
  if (d.discuss !== undefined) {
    const f = S.data.feed[Number(d.discuss)]
    S.activeConv = 'main'
    sendChat(`讨论动态：${f.title}`)
    S.page = 'chat'
    return
  }
  if (d.spaceAction) {
    S.toast = '已发送操作：' + d.spaceAction
    render(); return
  }
  if (d.approve) {
    const label = d.approve.split('|')[1]
    S.toast = '已处理：' + label
    S.approval = null
    S.page = 'chat'
    render(); return
  }
  if (d.action === 'toggle-toc') { S.docToc = !S.docToc; render(); return }
  if (d.action === 'toggle-bookmark') {
    const key = (S.data.library.docs[S.docIndex] || {}).id + ':' + S.docChapter
    S.bookmarks[key] = !S.bookmarks[key]; render(); return
  }
  if (d.action === 'doc-prev') {
    if (S.docChapter > 0) S.docChapter--
    render(); return
  }
  if (d.action === 'doc-next') {
    const doc = S.data.library.docs[S.docIndex]
    if (S.docChapter < doc.chapters.length - 1) S.docChapter++
    render(); return
  }
  if (d.toc !== undefined) { S.docChapter = Number(d.toc); S.docToc = false; render(); return }
  if (d.action === 'reconnect') {
    S.connection.online = true
    S.toast = '正在重连…'
    render(); return
  }
  if (d.action === 'new-side') {
    const id = 'side-' + (S.data.conversations.sides.length + 1)
    S.data.conversations.sides.push({ id, title: '旁聊 ' + S.data.conversations.sides.length, ts: Date.now(), messages: [] })
    S.activeConv = id; S.page = 'chat'; render(); return
  }
  if (d.openConv) { S.activeConv = d.openConv; S.page = 'chat'; render(); return }
  if (d.action === 'exit-no') { S.exitModal = false; render(); return }
  if (d.action === 'exit-yes') { S.exitModal = false; S.page = 'chat'; S.toast = '已退出（演示）'; render(); return }
})

function sendChat(text) {
  const conv = conversation(S.activeConv) || S.data.conversations.main
  conv.messages.push({
    id: 'u-' + Date.now(), role: 'user', ts: Date.now(), revision: 1,
    fragments: [{ t: 'p', runs: [{ t: 'text', s: text }] }]
  })
  S.chat.keyboard = false
  S.connection.status = S.connection.online ? 'thinking' : 'idle'
  render()
  if (S.connection.online) {
    setTimeout(() => {
      S.connection.status = 'replying'
      conv.messages.push({
        id: 'a-' + Date.now(), role: 'assistant', ts: Date.now(), revision: 1,
        fragments: [{ t: 'p', runs: [{ t: 'text', s: '收到：' }, { t: 'b', s: text }, { t: 'text', s: '。这是本地演示回复，连接手机后由 Muse 真实返回。' }] }]
      })
      S.connection.status = 'idle'
      render()
    }, 700)
  }
}

window.__band = {
  state: S,
  resetScene(opts = {}) {
    Object.assign(S, freshState())
    const page = opts.page || 'chat'
    const o = Object.assign({}, opts)
    delete o.page
    this.go(page, o)
  },
  go(page, opts = {}) {
    S.page = page
    if (opts.conv) S.activeConv = opts.conv
    if (opts.theme) S.settings.theme = opts.theme
    if (opts.size) S.settings.size = opts.size
    if (opts.online !== undefined) S.connection.online = opts.online
    if (opts.status !== undefined) S.connection.status = opts.status
    if (opts.keyboard !== undefined) S.chat.keyboard = opts.keyboard
    if (opts.modal !== undefined) S.chat.modal = opts.modal
    if (opts.feed !== undefined) S.feedDetail = opts.feed
    if (opts.space !== undefined) S.spaceIndex = opts.space
    if (opts.doc !== undefined) S.docIndex = opts.doc
    if (opts.chapter !== undefined) S.docChapter = opts.chapter
    if (opts.toc !== undefined) S.docToc = opts.toc
    if (opts.imageState !== undefined) S.imageState = opts.imageState
    if (opts.imageTitle !== undefined) S.imageTitle = opts.imageTitle
    if (opts.codeId !== undefined) S.codeId = opts.codeId
    if (opts.goalsOpen !== undefined) S.goalsOpen = opts.goalsOpen
    if (opts.approval !== undefined) S.approval = opts.approval
    render()
  },
  render
}
function applyHash() {
  const h = location.hash || ''
  if (!h.startsWith('#s=')) { render(); return }
  try {
    const o = JSON.parse(decodeURIComponent(h.slice(3)))
    const page = o.page || 'chat'
    delete o.page
    window.__band.go(page, o)
  } catch (e) {
    console.warn('bad scene hash', e)
    render()
  }
}
window.addEventListener('hashchange', applyHash)
applyHash()

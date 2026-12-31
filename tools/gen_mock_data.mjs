// Generates band/src/common/mock-data.js from real docs + spec examples.
// Run: node tools/gen_mock_data.mjs
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { parseMarkdown } from '../core/md2fragments.js'
import { validateSpace } from '../core/space_validate.js'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')

function chapterize(md, maxChapters = 6, maxChars = 1100) {
  const lines = md.split('\n')
  const chapters = []
  let cur = { title: '开始', lines: [] }
  for (const line of lines) {
    const m = line.match(/^##\s+(.+)$/)
    if (m) {
      if (cur.lines.join('\n').trim()) chapters.push(cur)
      cur = { title: m[1].trim(), lines: [] }
    } else {
      cur.lines.push(line)
    }
  }
  if (cur.lines.join('\n').trim()) chapters.push(cur)
  return chapters.filter(c => c.title !== '开始' || c.lines.join('').trim()).slice(0, maxChapters).map((c, i) => {
    let body = c.lines.join('\n').trim()
    if (body.length > maxChars) body = body.slice(0, maxChars) + '\n\n…（本章节示例截断，完整内容由手机端分章下发）'
    const parsed = parseMarkdown(body, { idPrefix: 'doc' + (i + 1), maxSegmentChars: 400 })
    return { id: 'ch-' + (i + 1), title: c.title.slice(0, 24), fragments: parsed.fragments }
  })
}

const devDoc = fs.readFileSync(path.join(root, 'docs/开发总文档.md'), 'utf8')
const spaceDoc = fs.readFileSync(path.join(root, 'docs/空间JS格式规范.md'), 'utf8')

const codeLines = [
  'func main() {', '  srv := NewServer()', '  srv.Handle("/chat", chat)', '  srv.Handle("/approve", ok)',
  '  srv.Handle("/sync", syncHandler)', '  srv.Handle("/health", health)', '  srv.Use(authMiddleware)', '  srv.Use(logMiddleware)',
  '  cfg := LoadConfig()', '  if cfg.Debug {', '    srv.EnableDebug()', '  }', '  db, err := OpenDB(cfg.DBPath)',
  '  if err != nil {', '    log.Fatal(err)', '  }', '  defer db.Close()', '  srv.DB = db', '  go srv.WatchSignals()',
  '  log.Printf("listening on :%d", cfg.Port)', '  if err := srv.Listen(cfg.Addr); err != nil {', '    log.Fatal(err)',
  '  }', '}'
]

const codeBlocks = {
  'demo-code-1': codeLines.join('\n'),
  'demo-code-2': ['// 片段渲染示例', 'for (const f of message.fragments) {', '  render(f)', '}'].join('\n')
}

const mcSpaceRaw = {
  schema: 'muse-space/1',
  id: 'minecraft-server-board',
  rev: 12,
  title: 'Minecraft 服务器共同看板',
  updatedAt: '2026-12-27T12:30:00+08:00',
  ttlSec: 3600,
  summary: '服务器运行中。岁夏已开服，进程在跑、19132 已监听；未改设置、未回档。',
  body: [
    { t: 'big', label: '服务器当前状态', value: '运行中', tone: 'ok' },
    { t: 'text', text: '2026-12-27 中午用户要求重开，岁夏已开服，服务端进程在跑、游戏端口已监听；没改设置、没回档，游玩时不要擅自停服。', size: 'm' },
    { t: 'card', title: '核实信息', children: [
      { t: 'kv', k: '最后核实', v: '2026-12-27 12:30' },
      { t: 'kv', k: '核实人', v: '岁夏' },
      { t: 'kv', k: '端口', v: '19132 已监听' }
    ] },
    { t: 'card', title: '备份状态', children: [
      { t: 'text', text: '本地保留 8 份、每 10 分钟自动备份、其余上传 Drive。', size: 'm' }
    ] },
    { t: 'card', title: '待处理问题', children: [
      { t: 'text', text: '机器人不重装、不安排进服；恢复分区/WinRE 已移除，系统损坏需 U 盘重装。', size: 'm', tone: 'warn' }
    ] },
    { t: 'button', label: '更新状态', style: 'primary', action: { id: 'refresh-status', kind: 'message', payload: '请核实 Minecraft 服务器当前状态并更新共同看板空间。' } },
    { t: 'text', text: '数据来自共同看板，过期请点更新状态。', size: 's', tone: 'muted' }
  ]
}
const mcSpace = validateSpace(mcSpaceRaw).space

const statusSpaceRaw = {
  schema: 'muse-space/1',
  id: 'phone-band-status',
  rev: 3,
  title: '手机与手环状态',
  updatedAt: '2026-12-31T14:20:00+08:00',
  ttlSec: 600,
  summary: '手机电量 63%，手环电量 84%，磁盘剩余 97%。',
  body: [
    { t: 'big', label: '连接状态', value: '已连接', tone: 'ok' },
    { t: 'bars', unit: '%', items: [
      { label: '手机电量', value: 63 },
      { label: '手环电量', value: 84 },
      { label: '磁盘', value: 97 }
    ] },
    { t: 'card', title: '同步', children: [
      { t: 'kv', k: '链路', v: 'interconnect' },
      { t: 'kv', k: '协议', v: 'v1 · 分片 512B' },
      { t: 'progress', percent: 72, label: '本轮缓存', valueText: '72%' }
    ] },
    { t: 'row', title: '刷新数据', sub: '请手机重新拉取状态', value: '刷新', action: { id: 'refresh', kind: 'refresh', payload: '' } },
    { t: 'button', label: '回到主聊天', style: 'ghost', action: { id: 'open-chat', kind: 'openChat', payload: '' } }
  ]
}
const statusSpace = validateSpace(statusSpaceRaw).space

const feedBodies = [
  parseMarkdown('## 现状\n开发板本身不带麦克风，需要补 **INMP441** 与 **MAX98357A**，再加一个 4Ω 3W 小喇叭。\n\n- INMP441 I2S 数字麦克风\n- MAX98357A I2S 功放\n- 喇叭与杜邦线\n\n> 到货前可以先在桌面验证 I2S 接线。\n\n详情见 [零件清单](https://example.com/list)。', { idPrefix: 'f1' }).fragments,
  parseMarkdown('## 三条线\n1. 文档包：开发总文档、约束、资料清单、空间规范\n2. 空间规范：muse-space/1 声明式组件与上限\n3. 开发环境：Node 24、aiot-toolkit、Vela 文档副本\n\n---\n\n下一步按阶段 0 逐项实测。', { idPrefix: 'f2' }).fragments,
  parseMarkdown('## 同机配对\n已用内嵌 Python 核心的验证 App 完成同机配对握手，并保存 `node_id`。\n\n```bash\nadb install gadget-verify-debug.apk\n```\n\n手环端互联留到下一阶段真机验证。', { idPrefix: 'f3' }).fragments
]

const mainMsg2 = parseMarkdown('活着。N3060 在线，19132 正常监听。详情在 [共同看板](https://example.com/space) 里。', { idPrefix: 'm2' })

const sideMsgs = [
  { id: 's1', role: 'user', ts: 1000, revision: 1, fragments: parseMarkdown('给我一份阶段计划要点', { idPrefix: 's1' }).fragments },
  { id: 's2', role: 'assistant', ts: 2000, revision: 1, fragments: [
    ...parseMarkdown('## 阶段 1 核心\n\n- 对话闭环：打字发送 → **思考中** → 完整回复一次显示\n- 侧边栏、设置骨架、诊断页\n- 输入：同页三行键盘，点发送直接发\n\n> 不做流式、不做搜索、不做快捷短语。\n\n---\n\n细节见 [开发总文档](https://example.com/doc)，`client_msg_id` 用于对账。', { idPrefix: 's2' }).fragments,
    { t: 'code', id: 'demo-code-2', lang: 'js', lines: 4, chars: 60 }
  ] }
]

const docs = [
  { id: 'doc-1', title: '开发总文档.md', size: devDoc.length, chapters: chapterize(devDoc, 6, 900) },
  { id: 'doc-2', title: '空间JS格式规范.md', size: spaceDoc.length, chapters: chapterize(spaceDoc, 5, 900) }
]

const data = {
  themes: [
    { key: 'pink', name: '樱粉', color: '#ff6688' },
    { key: 'blue', name: '晴蓝', color: '#0a84ff' },
    { key: 'green', name: '森绿', color: '#30d158' },
    { key: 'purple', name: '暮紫', color: '#bf5af2' },
    { key: 'orange', name: '暖橙', color: '#ff9f0a' }
  ],
  assistant: { name: '千石ユノ', avatar: '/common/avatar_default.png', avatarRev: 1, dot: '#30d158' },
  conversations: {
    main: {
      id: 'main', title: '主聊天', ts: 1735620000000,
      messages: [
        { id: 'm1', role: 'user', ts: 1735619900000, revision: 1, fragments: parseMarkdown('帮我看看 MC 服务器还活着吗', { idPrefix: 'm1' }).fragments },
        { id: 'm2', role: 'assistant', ts: 1735619910000, revision: 1, fragments: [
          ...mainMsg2.fragments,
          { t: 'code', id: 'demo-code-1', lang: 'go', lines: 24, chars: 520 },
          { t: 'img', id: 'demo-img-1', alt: '服务器状态图', w: 480, h: 270 },
          { t: 'card', id: 'demo-card-1', title: '服务器状态卡' },
          { t: 'options', id: 'demo-opt-1', items: [{ id: 'o1', label: '开服' }, { id: 'o2', label: '先不开' }] }
        ] }
      ]
    },
    sides: [
      { id: 'side-1', title: '阶段计划', ts: 1735600000000, messages: sideMsgs }
    ]
  },
  feed: [
    { id: 'f1', title: 'ESP32 语音板零件清单', summary: '开发板不带麦克风，还差 INMP441、MAX98357A 和喇叭。', time: '今天 09:20', fragments: feedBodies[0] },
    { id: 'f2', title: '手环客户端规划齐了', summary: '文档包、空间规范、开发环境三条线完成。', time: '昨天 22:10', fragments: feedBodies[1] },
    { id: 'f3', title: 'Muse 社群设备接入记录', summary: '同机配对验证通过，下一步接入手环互联。', time: '12-30', fragments: feedBodies[2] }
  ],
  goals: [
    { id: 'g1', title: '小米手环 Muse', brief: '阶段 0 基础验证待开始', today: true, detail: '阶段 0：SDK 配对与文字往返、Chaquopy 最小 APK、interconnect 最小双端、字体与渲染事实、新协议 v1。验收：真实消息往返成功 + 协议合成测试全绿。' },
    { id: 'g2', title: '每日签到', brief: 'HoYoLAB 三款 + 九站', today: true, detail: '每天完成 HoYoLAB 三款游戏与九个站点的签到；手环上只读查看状态，不改写。' },
    { id: 'g3', title: 'MC 服务器', brief: '回档后背包待确认', today: false, detail: '回档后需要确认玩家背包与箱子物品；停服前先在看板里点更新状态。' }
  ],
  todayTasks: [
    { id: 't1', title: '真机复验手环 9 圆角与键盘', brief: '今日 · 待真机', detail: '容器内只能验证布局与逻辑；圆角裁切、键盘手感、震动与 interconnect 需要真机复验。' },
    { id: 't2', title: '核对开发总文档与协议实现', brief: '今日 · 本地可测', detail: '逐条对照第 8/9/10 节，协议合成测试与预处理测试全绿。' }
  ],
  spaces: [mcSpace, statusSpace],
  library: {
    images: [
      { id: 'lib-img-1', title: 'YUNO 海报', size: '低清图 96×96', src: '/common/sample_poster.png' },
      { id: 'lib-img-2', title: '手环原型图', size: '低清图 96×96', src: '/common/sample_poster2.png' }
    ],
    docs
  },
  approval: {
    id: 'ap-demo-1', kind: 'run', title: '运行命令', target: 'ssh 手机服务器', detail: '重启 dsh 服务',
    options: [
      { id: 'once', label: '仅这次允许', style: 'primary' },
      { id: 'always', label: '始终允许', style: 'ghost' },
      { id: 'deny', label: '拒绝', style: 'danger' }
    ],
    timeoutSec: 60
  },
  diagnostics: [
    { dir: '↑', type: 'hello', bytes: 186, latency: 12, time: '14:02:01' },
    { dir: '↓', type: 'hello_ack', bytes: 204, latency: 14, time: '14:02:01' },
    { dir: '↑', type: 'send', bytes: 168, latency: 21, time: '14:02:05' },
    { dir: '↓', type: 'status', bytes: 92, latency: 18, time: '14:02:06' },
    { dir: '↓', type: 'reply', bytes: 2841, latency: 342, time: '14:02:09' },
    { dir: '↑', type: 'ack', bytes: 74, latency: 15, time: '14:02:09' },
    { dir: '↑', type: 'ping', bytes: 76, latency: 11, time: '14:02:15' },
    { dir: '↓', type: 'pong', bytes: 78, latency: 13, time: '14:02:15' }
  ],
  codeBlocks
}

const out = `// AUTO-GENERATED by tools/gen_mock_data.mjs — do not edit by hand.\n// Demo/offline data for the band UI preview and first-run demo mode.\nexport const MOCK = ${JSON.stringify(data, null, 2)}\n`
fs.writeFileSync(path.join(root, 'band/src/common/mock-data.js'), out)
console.log('wrote band/src/common/mock-data.js', out.length, 'bytes')

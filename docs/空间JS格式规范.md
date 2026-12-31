# 小米手环 Muse 客户端 · 空间 JS 格式规范（草案 v1）

> 2026-12-31 起草。依据：辰星已定方向（空间除 HTML 外用 JS 方式下发手环渲染；
> 组件集由助手决定；绝对不带图片，文字化图形基本渲染；页面不能太复杂太大，
> 防手环爆内存；Muse 按 agent.md + skill 规范下发，手机校验后转发，
> 手环解释渲染，事件回传）与 `讨论原话存档.md`、`项目全面规划草案.md`、
> `手环后台与系统应用调研.md`。
> 本文件是格式规范草案，不写产品代码；上限数字为阶段 0/1 真机校准前的保守值。

## 0. 一句话定义

「空间 JS」下发到手环的不是可执行 JS 代码，而是**声明式 JSON 组件树**
（schema 名 `muse-space/1`）。Muse 在 VM/手机侧可以用 JS 生成它，
但手环端只解释渲染白名单组件，**禁止任意代码执行**（无 eval、无脚本字符串、
无外链、无图片）。这样高扩展（新空间不用改手环底层）与安全、内存可预测兼得。

## 1. 硬约束（设计前提）

| 约束 | 数值/事实 | 来源 |
|---|---|---|
| 屏幕 | 手环 9 跑道屏 192×490，先只适配它 | 辰星定 |
| 同时渲染字数 | 约 400 字一段（300 最稳、500 上限） | 辰星实测 |
| 链路速度 | interconnect 约 20KB/s | 辰星实测 |
| 后台 | 快应用前台才运行；纯快应用 + 系统通知拉起，不做模块 | 辰星定 + 后台调研 |
| 视觉 | 纯黑底 OLED 省电、深灰卡片、白字、主题色只作强调；小米官方 UI 规范 | 辰星定 |
| 图片 | 空间内绝对不带图片 | 辰星定 |

推论：空间页是**可滚动的纵向单列**，手环只渲染可见窗口（虚拟列表），
总内容可以比一屏长，但组件数、总字数、总字节都有硬上限（见第 5 节）。

## 2. Vela 官方能力核查（手环端能画什么）

官方组件清单（iot.mi.com Vela JS 应用文档）：

- 基础组件：text、span、a、image、image-animator、progress、marquee、
  chart、qrcode、barcode。
- 容器组件：div、list、list-item、scroll、stack、swiper。
- 表单组件：input（button/checkbox/radio）、picker、switch、slider。
- 布局只支持 flex（div/list-item 为 flex 容器）；text 仅支持 span 子组件，
  font-weight 实际只有 normal/bold 两档；list 只接受 list-item，
  同 type 的 list-item 必须 DOM 结构一致（复用优化），宜显式给宽高。
- progress 支持 horizontal 与 arc 两种，percent 0–100，颜色/轨道色可设。
- chart 支持 line/bar，datasets 为数字数组，axisTick 1–20；
  官方注明轻量设备整型运算有误差。
- **官方组件清单里没有 canvas**（2025 大会报道的 Canvas/Markdown 新组件
  面向手表等新设备，手环 9 快应用文档未见，不能假设可用）。

来源（官方文档，2026-12-31 查）：
- 基础组件总览 https://iot.mi.com/vela/quickapp/en/components/basic/
- text https://iot.mi.com/vela/quickapp/zh/components/basic/text.html
- progress https://iot.mi.com/vela/quickapp/en/components/basic/progress.html
- chart https://iot.mi.com/vela/quickapp/zh/components/basic/chart.html
- 容器组件 https://iot.mi.com/vela/quickapp/zh/components/container/
- list https://iot.mi.com/vela/quickapp/zh/components/container/list.html
- list-item https://iot.mi.com/vela/quickapp/zh/components/container/list-item.html
- 表单组件 https://iot.mi.com/vela/quickapp/zh/components/form/
- input https://iot.mi.com/vela/quickapp/zh/components/form/input.html
- switch https://iot.mi.com/vela/quickapp/zh/components/form/switch.html
- slider https://iot.mi.com/vela/quickapp/zh/components/form/slider.html
- 通用样式 https://iot.mi.com/vela/quickapp/zh/components/general/style.html

各原生组件代价判断（阶段 0 真机校准）：

| 原生组件 | 代价 | 本规范用法 |
|---|---|---|
| text/span | 最低，字数是主要成本 | 主力；单段限长 |
| div（flex） | 低，嵌套深了布局计算涨 | 卡片/行布局，限深度 |
| list/list-item | 中，但有复用回收，长页反而省 | 空间页滚动容器 |
| input button | 低 | button 组件 |
| switch | 低 | toggle 组件 |
| progress | 低 | progress/bars 的条 |
| chart | 中高：datasets 解析+整型绘制，点多更贵 | v1 不开放，用 bars 替代 |
| image/qrcode/marquee/swiper/picker/slider | 图片解码贵；其余与空间定位不合 | v1 全部不开放 |

## 3. 顶层结构

```json
{
  "schema": "muse-space/1",
  "id": "minecraft-server-board",
  "rev": 12,
  "title": "Minecraft 服务器共同看板",
  "updatedAt": "2026-12-27T12:30:00+08:00",
  "ttlSec": 3600,
  "summary": "一句话摘要，降级与通知用",
  "body": [ /* 组件数组，纵向单列 */ ]
}
```

| 字段 | 类型 | 必填 | 规则 |
|---|---|---|---|
| schema | string | 是 | `muse-space/<主版本>`；主版本不认识整页拒绝 |
| id | string | 是 | `^[a-z0-9][a-z0-9-]{0,63}$`，空间唯一标识 |
| rev | int | 是 | 单调递增；手环只接受 rev 更大的快照（全量替换，无增量 diff） |
| title | string | 是 | ≤24 字，侧边栏与页头显示 |
| updatedAt | string | 是 | ISO 8601 带时区；手环显示「更新于」 |
| ttlSec | int | 否 | 60–86400，默认 3600；过期显示「数据可能过期」角标，不自动删 |
| summary | string | 是 | ≤120 字纯文本；旧版手环/校验失败/通知时的降级文案 |
| body | array | 是 | 组件数组，见第 4 节 |

更新模型：**全量快照替换**。空间通常只有 1–4KB，全量下发比 diff 简单可靠；
手环缓存最后一份好快照，断线可看（与离线看缓存的决定一致），
新快照校验通过才替换，失败保留旧的并提示。

## 4. 组件集（v1，共 11 种）

通用约定：
- 每组件是对象，`t` 为类型名；未知属性一律忽略（向前兼容），未知 `t` 见降级。
- `tone` 枚举：`default|muted|accent|ok|warn|bad`，不许任意色值
  （accent 跟随用户主题色，其余为语义色，保证纯黑底可读与一致性）。
- `size` 枚举：`s|m|l`（正文三档，映射 px 由手环按字号设置缩放，阶段 1 定值）。
- 文本一律纯文本：不解析 HTML/Markdown，不带链接跳转；
  手机校验时剔除手环字体不支持的 emoji/符号（与消息渲染决定一致）。

| # | t | 用途 | 属性（必填*） | 上限 | Vela 映射 |
|---|---|---|---|---|---|
| 1 | heading | 分节标题 | text*、tone | ≤24 字 | text bold |
| 2 | text | 段落 | text*、size、tone、bold、align(left/center) | ≤240 字 | text/span |
| 3 | big | 状态大字 | value*、label、tone | value ≤12 字、label ≤16 字 | div+text 大字号 |
| 4 | kv | 键值行 | k*、v*、tone | k ≤12 字、v ≤40 字 | div row + 2×text |
| 5 | row | 列表行（可点） | title*、sub、value、action | title ≤24、sub ≤48、value ≤16 字 | list-item |
| 6 | progress | 进度条 | percent*、label、valueText、tone | percent 0–100 整数 | progress horizontal |
| 7 | bars | 文字化小柱图 | items*[{label,value,max?}]、unit | ≤8 行，label ≤8 字 | 多行 div+progress |
| 8 | card | 分组卡片 | title、children* | 子组件 ≤12，不可嵌套 card | div 深灰底 |
| 9 | divider | 分隔线 | 无 | — | div 细线 |
| 10 | button | 按钮 | label*、style(primary/ghost/danger)、action* | label ≤12 字 | input button |
| 11 | toggle | 开关行 | label*、checked*、action* | label ≤24 字 | div+switch |

设计取舍说明：
- 不设图片、图标、头像组件（辰星定不带图片）；状态用 big+tone 表达。
- 不设自由布局（无 x/y、无任意宽高、无任意颜色）：单列流式排版，
  192px 宽跑道屏上自由布局只会爆内存和错位。
- bars 是「文字化图形」的主力：用 progress 条拼小柱图，
  代替 chart/canvas；趋势线 v1 不做，需要时用 bars 或 kv 数字表达。
- row 与 button 分工：row 是「点进去/触发一条」，button 是明确动作；
  两者都走同一 action 事件（第 6 节）。

## 5. 上限与预算（硬上限，手机校验拦截）

| 项 | 上限 | 依据 |
|---|---|---|
| 整页 JSON（紧凑序列化） | ≤8192 字节，推荐 ≤4096 | 20KB/s 下 8KB 约 0.4 秒纯传输，分片/握手开销另计；再大就该拆页或精简 |
| 组件总数（含 card 子组件） | ≤40 | 同时渲染窗口约 400 字，40 个小组件已远超一屏，靠 list 复用滚动 |
| 顶层组件 | ≤24 | 同上 |
| 嵌套深度 | ≤2（card>子组件，card 不套 card） | flex 布局计算与 DOM 深度 |
| card 子组件 | ≤12 | 同上 |
| row 行数（全页） | ≤20 | list 复用但数据常驻内存 |
| bars 行数 | ≤8 | 每行一个 progress，8 行约占半屏 |
| button / toggle（全页） | 各 ≤6 | 误触与事件面控制 |
| 全页可见文字总量 | ≤1200 字 | 约 3 个渲染窗口；超了说明该拆空间或写摘要 |
| 单 text | ≤240 字 | 一段不超过一个渲染窗口大半 |
| action.payload | ≤200 字 | 回传走同一链路 |

渲染窗口纪律（手环实现要求，写进验收）：空间页用 list 容器，
只实例化可见区 ±1 屏的 list-item；离开页面释放整页组件树；
同一时刻只保留当前空间一份快照数据（其余空间只存 id/title/rev 索引，
点开再向手机要全量，手机有缓存则秒回）。

## 6. 事件与 action

可交互组件（row/button/toggle）带 `action` 对象，事件回传手机再转 Muse：

```json
"action": {"id": "refresh-status", "kind": "message", "payload": "请核实……并更新看板。"}
```

| 字段 | 规则 |
|---|---|
| id | `^[a-z0-9][a-z0-9-]{0,47}$`，页内唯一，Muse 靠它识别是哪个按钮 |
| kind | 枚举：`message`（作为用户消息发给 Muse）/ `command`（预定义设备命令名）/ `refresh`（请手机/Muse 重新下发本空间）/ `openChat`（跳回主聊天，可带 payload 预填） |
| payload | ≤200 字纯文本；kind=command 时为命令名，必须在手机白名单内 |
| confirm | 可选 bool；true 时手环先弹确认（危险动作，如停服），文案用 label |

回传事件格式（手环→手机）：
`{"spaceId":"...","rev":12,"actionId":"refresh-status","kind":"message","value":true}`
toggle 带 value（新状态），其余 value 省略。手环点击后按钮进入
「已发送」禁用态防连点，直到新快照到达或 10 秒超时恢复；
离线点击直接提示未连接，不排队（有副作用的动作不盲目重发，与协议原则一致）。

禁止：action 里放 URL、代码、文件路径、任意命令字符串；
kind=command 的命令集由手机同步器维护白名单，空间作者不能自创。

## 7. 手机端校验规则（转发前，白名单）

1. JSON 可解析、schema 主版本可识别、必填字段齐全、类型正确。
2. 组件 t 在 11 种白名单内；属性只保留白名单字段，其余剥离。
3. 数量/深度/字数/字节上限（第 5 节）逐项检查；超限**整页拒绝**并回告 Muse
   具体哪项超（让 Muse 改小重发），不静默截断内容（截断会改义）。
   例外：单个字符串超长可截断加省略号并记日志（标题类）。
4. tone/size/style/kind 枚举外的值降为默认值并记日志。
5. percent 钳制 0–100；checked 必须 bool。
6. 文本清洗：去 HTML 标签、去手环不支持的 emoji/符号、去控制字符；
   连续空白折叠。清洗后为空的 text 组件直接删除。
7. action.id 格式与页内唯一；kind=command 查命令白名单；
   payload 长度与纯文本检查。
8. rev 必须大于手机已缓存的同 id rev，否则视为旧包丢弃。
9. 校验通过后紧凑序列化（去空白）再分片下发；手环端做第二道同样的
   上限检查（防手机 bug 直达手环），超限显示 summary 降级页。

## 8. 降级策略

| 情形 | 行为 |
|---|---|
| schema 主版本太新 | 手环显示 summary +「请更新应用后查看」，不渲染 body |
| 未知组件 t（同主版本） | 该位置显示一行 muted 占位「不支持的组件，请在手机查看」，其余照常 |
| 校验失败/超限 | 手机拒绝下发，手环保留上一份好快照；无旧快照则显示 summary |
| 数据过期（超 ttlSec） | 照常显示 + 顶部「数据可能过期」角标 + 刷新按钮（若作者没放，系统自动补一个 refresh） |
| 断线 | 显示缓存快照 + 未连接状态；按钮点击提示未连接 |
| 空 body | 显示 empty 文案「这个空间还没有内容」 |

## 9. 完整示例：Minecraft 服务器共同看板

把现有共同看板空间（状态大字、核实信息、备份、待处理、更新按钮）
改写为本格式：

```json
{
  "schema": "muse-space/1",
  "id": "minecraft-server-board",
  "rev": 12,
  "title": "Minecraft 服务器共同看板",
  "updatedAt": "2026-12-27T12:30:00+08:00",
  "ttlSec": 3600,
  "summary": "服务器运行中。岁夏已开服，进程在跑、19132 已监听；未改设置、未回档。",
  "body": [
    {"t": "big", "label": "服务器当前状态", "value": "运行中", "tone": "ok"},
    {"t": "text", "text": "2026-12-27 中午用户要求重开，岁夏已开服，服务端进程在跑、游戏端口已监听；没改设置、没回档，游玩时不要擅自停服。", "size": "m"},
    {"t": "card", "title": "核实信息", "children": [
      {"t": "kv", "k": "最后核实", "v": "2026-12-27 12:30"},
      {"t": "kv", "k": "核实人", "v": "岁夏"},
      {"t": "kv", "k": "端口", "v": "19132 已监听"}
    ]},
    {"t": "card", "title": "备份状态", "children": [
      {"t": "text", "text": "本地保留 8 份、每 10 分钟自动备份、其余上传 Drive。", "size": "m"}
    ]},
    {"t": "card", "title": "待处理问题", "children": [
      {"t": "text", "text": "机器人不重装、不安排进服；恢复分区/WinRE 已移除，系统损坏需 U 盘重装。", "size": "m", "tone": "warn"}
    ]},
    {"t": "button", "label": "更新状态", "style": "primary",
     "action": {"id": "refresh-status", "kind": "message", "payload": "请核实 Minecraft 服务器当前状态并更新共同看板空间。"}},
    {"t": "text", "text": "数据来自共同看板，过期请点更新状态。", "size": "s", "tone": "muted"}
  ]
}
```

预算测算（实测本示例）：
- 紧凑序列化 **1386 字节**（带缩进 1586 字节，下发用紧凑版）。
- 传输：20KB/s 约 **0.07 秒**纯传输；即使链路打对折 10KB/s 也约 0.14 秒。
  真实耗时主要在分片确认与握手，阶段 0 实测 interconnect 单条上限后定片大小。
- 组件 12 个（含 card 子组件），顶层 7 个，深度 2，全在上限内且有余量。
- 可见文字约 371 字，约一个渲染窗口（400 字），滚动一屏内看完，
  不触发多窗口回收压力。典型空间控制在这个量级最舒服。

再给一个 bars 小例（电量/用量类空间）：

```json
{"t": "bars", "unit": "%", "items": [
  {"label": "手机电量", "value": 63},
  {"label": "手环电量", "value": 84},
  {"label": "磁盘", "value": 97}
]}
```
value 默认按 0–100 画条；非百分比数据给每行加 `max` 归一化。

## 10. 版本演进

- 主版本变更（不兼容）：schema 升 `muse-space/2`，旧手环走 summary 降级。
- 次级扩展（新增组件/属性）：不升主版本，靠未知组件占位 + 未知属性忽略兼容；
  新组件上线前先在规范里登记并定上限。
- 候选 v2：chart（限 1 个/页、≤24 点、单数据集）、arc 进度（仪表盘类）、
  stepper（加减数值）。是否开放看阶段 3 真机内存实测，不预先承诺。

## 附录 A：agent.md 片段草案（给 Muse 本体）

```markdown
## 手环空间（Spaces）下发规范
- 手环空间用声明式 JSON（schema muse-space/1），不是 HTML，不带图片，
  不写可执行代码。完整规范见空间JS格式规范.md。
- 写空间前先想：这是状态看板吗？一屏能说清吗？目标 ≤4KB、≤40 组件、
  可见文字 ≤1200 字，典型 1–2KB 最佳。
- 组件只用：heading/text/big/kv/row/progress/bars/card/divider/button/toggle。
  状态用 big+tone，数字对用 kv，趋势/占比用 bars，动作只用 button/toggle/row 的 action。
- 每份快照必须带 id、递增 rev、title、updatedAt、summary（≤120 字）。
- 按钮 payload 写清要 Muse 做什么；危险动作加 confirm:true。
- 数据过期宁可标 ttlSec 短一点，不要把旧数据装新。
- 超限会被手机校验整页拒绝并回告原因，改小重发，不要绕。
```

## 附录 B：skill 草案要点（空间编写 skill，阶段 3 建）

- 触发：用户要求新建/更新空间、或 Muse 判断某状态适合做成手环看板时。
- 流程：读规范 → 选组件（决策表）→ 生成 JSON → 本地自检
  （字节/组件/字数/上限脚本）→ 下发 → 等手机校验回执 → 失败按回告修正。
- 自检脚本与手机校验共用同一套规则（同一事实一个来源），避免两边口径漂移。
- 示例库：MC 看板（状态型）、电量/磁盘（bars 型）、待办清单（row+toggle 型）、
  签到状态（kv+progress 型）各一份，作为 few-shot。
- 禁止事项清单：图片、HTML、任意颜色/布局、超长文本、把聊天报告整段塞进空间。

## 未核实项（阶段 0/1 真机验证）

1. interconnect 单条消息上限与分片开销（决定 8KB 上限是否要下调）。
2. list 复用在 40 组件、混合 type 下的真实内存与滚动帧率（list-item 同 type
   同 DOM 结构的要求对混合组件树的实现方式：可能需按 t 分 type 并预置模板）。
3. progress/bars 多行同屏的绘制成本；switch 在跑道屏上的可点面积。
4. 手环字体对符号（·、—、％、℃ 等）的覆盖表，决定清洗规则细节。
5. chart 在手环 9 上的实际可用性与成本（v2 是否开放的前提）。
6. 字号三档（s/m/l）与用户字号设置的映射 px 值。

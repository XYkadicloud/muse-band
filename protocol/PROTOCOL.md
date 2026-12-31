# 小米手环 Muse 客户端 · 互联协议 v1

> 状态：v1 设计定稿（本地合成测试通过；所有标「临时值/待真机复测」的数值尚未在真机 interconnect 上验证）。
> 适用范围：手环 Vela 快应用（band）与手机同步器 App（phone）之间的 `system.interconnect` 链路。
> 参考实现：`protocol/js/{frame,chunk,session,sha256,base64}.js`（Node 测试全绿）与
> `android/app/src/main/python/muse_sync/protocol.py`（语义等价，Python 单测通过）。
> 本文档与参考实现冲突时以参考实现为准，并回改本文档。
> 本协议从零设计，未参考或复刻任何旧项目握手/通信报文。

## 0. 设计原则与边界

1. **角色对等**：协议状态机与角色无关，band / phone 共用同一套帧、分片、确认、重连逻辑；
   仅业务帧方向不同（见 §4）。
2. **一行一帧**：一条 interconnect 消息 = 一个 UTF-8 JSON 对象，无换行符、无长度前缀。
3. **大载荷分片**：超过直发预算的帧先整体 JSON 序列化，再按字节切片、base64 编码逐片发送，
   逐片确认，收齐后校验总字节数与 SHA-256，再按普通帧处理。
4. **批准优先**：握手、心跳、错误、分片确认与批准帧走优先通道，可插队到普通大消息的分片之间。
5. **断线先核实再重发**：有副作用的请求（发送聊天、批准结果、选项点选）带 `clientMsgId` / `approvalId`，
   断线重连后先 `sync` 对账，不盲目重发。
6. **单位明确**：字节（byte，UTF-8）、字符（char，JSON 字符串长度）、段（segment）、条（message/frame）
   不混用，字段名或说明中逐项标注。
7. **未实测数值**：单条上限、吞吐、心跳与重传参数均为**临时值**，阶段 0/真机实测后只改数值不改帧结构。

## 1. 链路与帧封装

### 1.1 传输假设

- 唯一通道：`system.interconnect`（手环 9 无网络/BLE 直连能力）。
- 吞吐预算：约 20KB/s（辰星实测口径；阶段 0 复测）。单帧设计目标传输时间 ≤ 约 0.5 秒。
- 单条消息上限：**未核实**（阶段 0 实测）。参考实现暂以 `maxDirectBytes = 900`（字节）作为直发阈值，
  **临时值/待真机复测**。
- 两端包名与签名必须一致（小米要求），不一致时 interconnect 静默失败，协议层收不到任何帧。

### 1.2 帧结构

```json
{"v":1,"id":"b-3","type":"send","payload":{"clientMsgId":"c-1","sessionId":"main","text":"你好","ts":1735620000000}}
```

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| v | int | 是 | 协议主版本，当前恒为 `1`。不等于 1 时接收方返回 `err.version_incompatible` |
| id | string | 是 | 帧 ID，长度 1–64；发送方单调递增（band 前缀 `b-`，phone 前缀 `p-`），用于 ack/去重/分片 ref |
| type | string | 是 | 帧类型，必须在 §3 白名单内，否则 `bad_frame` |
| payload | object | 是 | 载荷对象（缺省/`null` 视为 `{}`，数组或标量非法） |

编码规则（`protocol/js/frame.js` `encodeFrame`）：

- 固定键序 `v, id, type, payload`，JSON 紧凑无空格（`JSON.stringify` 语义），便于测试向量确定性。
- `payload` 缺省写为 `{}`。
- 一帧一个 JSON 文本，不包含换行；接收方按整条 interconnect 消息处理（若宿主按行读取，去掉行尾换行）。
- 解码校验（`decodeFrame`）：
  1. 非字符串 → `bad_frame`；
  2. 原始字符串长度 > 65536 字符（JS `raw.length`，含分片帧自身）→ `payload_too_large`；
  3. 非法 JSON / 非对象 / 数组 → `bad_frame`；
  4. `v !== 1` → `version_incompatible`（错误对象附带原 `frame` 供上层判断升级方向）；
  5. `id` 非字符串或长度 0 或 >64 → `bad_frame`；
  6. `type` 不在白名单 → `bad_frame`；
  7. `payload` 非对象或为数组 → `bad_frame`。

> 实现细节：JS 的 `raw.length` 是 UTF-16 码元数，Python 参考实现按字符数（码点）检查；
> 两者对 BMP 内字符一致，含增补平面字符时分片前已按 UTF-8 字节校验 `maxMessageBytes`，实际不会触界。

## 2. 状态机与生命周期

状态：`idle → hello_sent → ready → offline → (reconnect) hello_sent → ready`，`destroy()` 后为 `closed`。

### 2.1 hello 握手

1. 任一端调用 `start()`：若当前不是 `ready`/`hello_sent`，清空定时器，进入 `hello_sent`，
   发送 `hello` 帧并启动 `helloTimeoutMs` 定时器。
2. `hello` / `hello_ack` 载荷：

```json
{
  "version": 1,
  "role": "phone",
  "appVersion": "1.0.0",
  "deviceId": "phone-device",
  "caps": {"fragments": true, "maxSegChars": 400, "fragmentTypes": ["p","h","li","quote","hr","code","img","file","card","options"]}
}
```

| 字段 | 说明 |
|---|---|
| version | 协议主版本，必须等于本端 `version` |
| role | `band` / `phone` |
| appVersion | 应用版本字符串（展示/诊断用） |
| deviceId | 设备标识（非敏感，不含账号/token） |
| caps | 能力集：`fragments` 是否支持片段渲染；`maxSegChars` 单段字符上限；可选 `fragmentTypes`、`chunkBytes`、`img`（图片规格） |

3. 收到 `hello`：
   - `payload.version !== 本端 version`：emit `incompatible(payload)`，回 `err`：
     `{"code":"version_incompatible","got":<对方version>,"want":<本端version>,"ref":<对方帧id>}`，不进入 `ready`。
   - 版本一致：**每次都回** `hello_ack`（携带本端 hello 信息），emit `peer_hello`；
     若尚未 `ready` 则 `_becomeReady(payload)`，否则 emit `peer_hello_update`。
4. 收到 `hello_ack`：版本校验同上；版本一致 emit `peer_hello`，未 `ready` 则 `_becomeReady(payload)`。
5. `_becomeReady`：记录 `peerHello`，状态置 `ready`，清零心跳丢失计数，清除 hello 定时器，
   emit `ready(peerHello)`，**先 flush outbox**，再启动心跳。
6. hello 重试：每次 `helloTimeoutMs` 未 ready 则重试；重试次数达到 `maxHelloRetries`（3）后
   `_setOffline('hello_timeout')`。
7. 版本不兼容腕端文案（上层按本端/对端版本选择）：
   - 对端 `version` 高于本端（对端更新）→「请更新手环端」或「请更新手机端」（按本端角色取另一侧）；
   - 对端 `version` 低于本端（本端更新）→「请更新手机端」或「请更新手环端」（按本端角色取对侧）；
   - 无法判断/解析失败 →「协议版本不兼容，请更新应用」。
   - 不静默失败：手环端必须在聊天页/诊断页给出上述文案与 `err` 错误码。

### 2.2 心跳与断线

- 心跳由 `ready` 后启动：每 `pingIntervalMs` 发送 `ping {seq, t}`，并等待 `pong`。
- 发送 `ping` 时若已有未决 `pong` 定时器则重置；`pongTimeoutMs` 内未收到 `pong`：
  `missedPongs++`，若达到 `maxMissedPongs`（2）→ `_setOffline('heartbeat_timeout')`；
  否则 emit `heartbeat_missed(missedPongs)` 并继续下一轮。
- 收到 `ping`：立即回 `pong {seq: ping.seq, t: now}`，emit `ping(payload)`。
- 收到 `pong`：`missedPongs = 0`，清除 pong 定时器，emit `pong(payload)`。
- `_setOffline(reason)`：若已 `closed` 直接返回；状态置 `offline`；停心跳；
  正在发送的分片任务放回分片队列头部（`seq=0, retries=0`，重连后从头重传）；
  所有待确认帧清除并逐个 emit `ack_timeout(frame)`（**不自动重发应用帧**，由上层用 `clientMsgId` 对账）；
  emit `offline(reason)`。
- 协议层断线原因（`reason`）：`hello_timeout`、`heartbeat_timeout`、`transport_close`。
- `onTransportClose(code, data)`：`_setOffline('transport_close')` 并 emit `close({code, data})`。
- `reconnect()`：状态置 `hello_sent`，重试与丢失计数清零，重发 `hello`，emit `reconnecting`。
  ready 后由上层发送 `sync` 对账。
- **四种真实断线表现的区分**（协议层统一先标 `offline`，腕端状态位一律红色「未连接」，
  诊断页显示细分原因；由宿主/桥接层上报，不靠协议层猜测）：
  | 诊断原因 `diag` | 场景 | 证据/说明 |
  |---|---|---|
  | `screen_off` | 手环锁屏/息屏，快应用挂起 | 恢复亮屏后 `onShow` 重建连接；待真机确认 |
  | `health_killed` | 小米运动健康进程被杀 | interconnect 断开 `onclose`/超时；待真机确认 |
  | `bt_disconnected` | 蓝牙断开 | interconnect `onclose`/`onerror`；待真机确认 |
  | `phone_service_stopped` | 手机同步器前台服务未运行/被停 | `diagnose`/握手超时；待真机确认 |
  宿主调用 `on_band_disconnected(reason)` 时把 `diag` 透传到诊断日志与腕端文案；
  协议层 `offline` 事件仍只带上述三种协议原因。

### 2.3 重连与离线队列

- 未 `ready` 时发送的应用帧进入 outbox（FIFO；priority 帧插到队头），上限 `maxOutbox = 64`，
  满则 emit `error {code:'rejected', id, msg:'outbox full'}` 且不发送。
- 系统类型（`hello/hello_ack/ping/pong/ack/err/chunk/chunk_ack/cancel`）以及 priority 帧在
  `ready` 时直接发送；未 ready 时 priority 帧也进 outbox 队头（`hello` 除外，握手由状态机直接发）。
- `ready` 时 flush outbox：按原顺序重新编码并发送（保留 priority 标记）。
- 重连对账：两端 ready 后发送 `sync`（priority）。手环携带本地待确认 `clientMsgId` 列表、
  最后消息 ID、已知数据 revision、当前批准 ID 等；手机回 `sync_ack` 说明哪些 `clientMsgId` 已送达、
  待批准列表、各板块 revision。有副作用请求规则：
  - 若 `sync_ack` 标明已送达 → 手环只更新本地状态，不重发；
  - 未送达 → 由手环重新排队发送（新帧、同 `clientMsgId`，手机按 `clientMsgId` 幂等去重）；
  - 状态未知 → 先保持「待确认」提示，不自动重发，等下一轮对账或用户手动重试；
  - 批准结果：`approval_res` 重连后若该 `approvalId` 已处理/已过期，手机回 `approval_done`；
    手环据此关闭批准页，不重复提交。

### 2.4 取消

- `cancel {ref}`：取消正在接收的 `ref` 分片流。接收方 `reassembler.cancel(ref)` 删除未完成条目并记墓碑
  （最多 `maxCancelled = 32`，FIFO 淘汰），之后迟到的该 `ref` 分片返回 `cancelled` 错误并回 `err`。
- 若本端正在发送 `ref` 的分片任务（`inflight.frame.id === ref`），停其定时器并清空 `inflight`，
  继续发下一个分片任务；emit `cancel(payload)`。

## 3. 帧类型与 payload

共 26 种（`protocol/js/frame.js` `FRAME_TYPES`）。优先级帧（`PRIORITY_TYPES`）：
`hello, hello_ack, ping, pong, err, approval_req, approval_res, approval_done, chunk_ack, ack`。
系统类型（不需要应用层 `ack`）：`hello, hello_ack, ping, pong, ack, err, chunk, chunk_ack, cancel`。

### 3.1 系统帧

| type | 方向 | payload | 说明 |
|---|---|---|---|
| hello | 双向 | 见 §2.1 | 握手 |
| hello_ack | 双向 | 见 §2.1 | 握手应答 |
| ping | 双向 | `{seq:int, t:ms}` | 心跳 |
| pong | 双向 | `{seq:int, t:ms}` | 心跳应答 |
| ack | 双向 | `{ref:frameId}` | 确认一条**应用帧**（直发或分片重组完成后） |
| err | 双向 | `{code, msg?, ref?, seq?, got?, want?}` | 错误；见 §7 |
| chunk | 双向 | 见 §5 | 分片数据 |
| chunk_ack | 双向 | `{ref, seq}` | 逐片确认 |
| cancel | 双向 | `{ref}` | 取消分片流 |

### 3.2 业务帧（手机 ↔ 手环）

所有业务帧均为应用帧：接收方**无论是否重复都先回 `ack {ref: frame.id}`**，再按 `frame.id`
做去重（`maxSeenIds = 256` 的 FIFO 窗口）；重复帧只 emit `duplicate(frame)`，不重复触发业务处理。
业务帧若超过直发预算，走分片；完整重组后的内层帧同样回 `ack`。

#### 聊天

| type | 方向 | payload 字段 |
|---|---|---|
| send | band→phone | `clientMsgId` (string, 幂等键), `sessionId` (默认 `"main"`), `text` (string), `ts` (ms) |
| reply | phone→band | `messageId`, `role` (`"assistant"` 默认 / `"user"`), `sessionId` (默认 `"main"`), `ts`, `revision` (int, 默认 1), `fragments` (数组，见 §6), `clientMsgId?` (回复对应请求), `status?` |
| status | phone→band | `state`: `thinking`(思考中) / `replying`(回复中) / `searching`(搜索中) / `idle`; `sessionId?`; `text?` |
| history_req | band→phone | `sessionId?` (默认 `"main"`), `limit?` (默认 20，最大 20), `beforeTs?` |
| history | phone→band | `sessionId`, `messages` (按时间升序，最近 N 条), `hasOlder` (bool), `revision?` |
| code_req | band→phone | `codeId`, `messageId?`, `offset?` (字符偏移，默认 0), `limit?` (字符数，默认 400) |
| code | phone→band | `codeId`, `messageId?`, `lang`, `offset`, `chars`, `totalChars`, `text`, `eof` (bool) |
| img_req | band→phone | `imageId`, `messageId?` |
| img | phone→band | `imageId`, `mime`, `width`, `height`, `bytes` (解码后字节数), `data` (base64), `revision?` |

- `reply` 为**完整回复一次下发**，不做流式；`status` 只是状态文字。
- 手环发送 `send` 后本地先显示用户气泡并进入「思考中」；手机收到后去重、入 store、调 SDK `send_chat`；
  SDK 完整回复到达后 preprocess 成片段，发 `status replying`（可选）再发 `reply`（大帧自动分片），
  最后 `status idle`。手环一次显示完整片段。
- 串话防护：`send` 带 `clientMsgId`，手机按 `clientMsgId` 幂等；回复带 `sessionId` 与
  `clientMsgId`（SDK 能绑定时）；无法绑定的主聊天回复按会话流顺序下发，不猜对应关系。
- `code`：代码块正文不下发在 `reply` 中，只发 `{t:'code', id, lang, lines, chars}` 元数据；
  点开代码卡时用 `code_req` 按 400 字符段拉取（同一消息内 `codeId` 对应 `codeBlocks` 映射）。

#### 同步

| type | 方向 | payload 字段 |
|---|---|---|
| sync | 双向 | `ts`, `pending?`: `[clientMsgId...]`, `lastMessageId?`, `dataRevs?`: `{feed,goals,today,spaces,docs}`, `approvals?`: `[approvalId...]`, `themeRev?`, `avatarRev?` |
| sync_ack | 双向 | `ts`, `delivered?`: `[clientMsgId...]`, `unknown?`: `[clientMsgId...]`, `pendingApprovals?`: `[approvalId...]`, `dataRevs?`, `themeRev?`, `avatarRev?`, `serverTs` |

- `sync` 为 priority 帧。手机收到 `sync` 后：对 `pending` 中已处理的 `clientMsgId` 回 `delivered`，
  未处理的回 `unknown`（手环据此决定是否重发）；若手机存在未同步的板块/主题增量，按需下发 `data`/`theme`；
  然后回 `sync_ack`。手环收到 `sync_ack` 更新待确认列表与缓存版本。
- `pending` 中同一 `clientMsgId` 重复提交由手机幂等处理（见 §8）。

#### 批准

| type | 方向 | payload 字段 |
|---|---|---|
| approval_req | phone→band | `approvalId` (全局唯一), `kind` (string，如 `run`/`network`), `title`, `target?`, `detail?`, `options`: `[{id, label, style?}]`, `timeoutSec` (默认 60), `ts`, `sessionId?` |
| approval_res | band→phone | `approvalId`, `decision` (`allow`/`always`/`once`/`deny`), `by` (`band`/`phone`), `ts` |
| approval_done | phone→band | `approvalId`, `decision`, `by`, `ts`, `reason?` (`resolved`/`timeout`/`expired`) |

- 批准帧全部为 priority，插队发送；`options` 按 SDK 返回类型组合（允许/始终允许/仅这次/拒绝），
  手环端按 `id` 映射按钮语义；若 SDK 不下发批准事件，退路由 Muse 经 `band.ask` 设备命令触发，
  手机转换成本帧下发（形态不变）。
- 幂等：`approvalId` 全局唯一；手机对已处理的 `approvalId` 再次收到 `approval_res` 只重发
  `approval_done`，不重复执行副作用。任一端处理完成后手机广播 `approval_done` 给手环（及手机 UI），
  其他端据此关闭批准页/撤通知。超时（`timeoutSec`）默认拒绝：手机生成 `decision:'deny', by:'phone',
  reason:'timeout'` 的 `approval_done`，并视为已处理。
- 只有批准震动（强震，强度可选），普通消息不震；手环端收到 `approval_req` 时震动。
- 批准不记录历史；离线不可处理批准（手环离线时点击提示未连接，不排队）。

#### 数据板块、主题与空间动作

| type | 方向 | payload 字段 |
|---|---|---|
| data | phone→band | `board`: `feed`/`goals`/`today`/`spaces`/`docs`, `mode`: `full`/`delta`, `revision` (int), `updatedAt` (ISO 8601 字符串或 ms), `items`: 数组（全量或增量），`removedIds?`: `[id...]` |
| theme | phone→band | `themeColor` (`#rrggbb`), `assistantName?`, `avatar?`: `{mime, width, height, bytes, data(base64), rev}`, `avatarRev?`, `revision`, `updatedAt` |
| action | band→phone | `spaceId`, `rev`, `actionId`, `kind` (`message`/`command`/`refresh`/`openChat`), `payload?`, `value?`, `ts` |

- `data` 板块模型（手机 store 缓存，离线可读）：
  - `feed`: `[{id, title, summary, time, updatedAt?, fragments}]`（`fragments` 为预处理后片段）
  - `goals`: `[{id, title, brief, today:bool, detail}]`
  - `today`: `[{id, title, brief, detail}]`
  - `spaces`: 校验后的 `muse-space/1` 对象数组（`docs/空间JS格式规范.md`）
  - `docs`: `[{id, title, size, updatedAt?, chapters:[{id, title, fragments}]}]`（仅 Markdown）
- 每板块带 `revision` 与 `updatedAt`；`mode:'delta'` 时 `items` 只含变更项、`removedIds` 列出删除项；
  手环按 `revision` 判断是否应用（旧 revision 丢弃）。手环打开对应板块或 `sync` 时上报已知 revision，
  手机只补增量（revision 不同且可算增量时发 delta，否则发 full）。
- `theme`：主题色数值由手机下发（SDK 不提供账号主题色时由同步器填写）；头像约 50×50 压缩小图
  base64（**临时值/待真机复测**，单张建议 ≤ 4KB base64，压缩后实际字节数记在 `bytes`），带版本号；
  手环缓存一份，断线用缓存。名字随 `theme` 下发。
- `action`：空间内 row/button/toggle 事件回传。手机按 `kind` 处理：
  `message` → 作为用户消息发给主聊天；`command` → 仅允许白名单 `band.notify`/`band.show`/`band.ask`；
  `refresh` → 重新校验并下发该空间快照；`openChat` → 切回聊天页（可预填 payload）。
  离线点击不排队（有副作用），手环直接提示未连接。

## 4. 方向速查

| 方向 | 帧类型 |
|---|---|
| band→phone | `send`, `history_req`, `code_req`, `img_req`, `approval_res`, `action`, `sync`, `sync_ack`, 系统帧 |
| phone→band | `reply`, `status`, `history`, `code`, `img`, `approval_req`, `approval_done`, `data`, `theme`, `sync`, `sync_ack`, 系统帧 |
| 双向 | `hello`, `hello_ack`, `ping`, `pong`, `ack`, `err`, `chunk`, `chunk_ack`, `cancel` |

## 5. 分片与重组

### 5.1 发送

1. 应用帧 `encodeFrame(frame)` 得到 UTF-8 字节串；若字节数 `> maxDirectBytes`（默认 900，**临时值**），
   进入分片流程；若字节数 `> maxMessageBytes`（65536）→ emit `error {code:'payload_too_large'}` 且不发送。
2. `splitPayload(encoded, {chunkBytes})`（默认 512 字节，**临时值**）：
   - `size` = 内层帧 UTF-8 总字节数；
   - `total` = `max(1, ceil(size / chunkBytes))`；
   - `sha` = 完整字节串 SHA-256 小写十六进制；
   - `parts[seq]` = 第 seq 片（`seq*chunkBytes .. min(size,(seq+1)*chunkBytes)`）的 base64。
3. 分片帧 `chunk` payload：`{ref: 内层帧 id, seq, total, size, sha, data}`。
4. 同一时刻只有一个 `inflight` 分片任务；普通任务 FIFO 排队，priority 任务插到队头。
   每片发出后启动 `chunkAckTimeoutMs`（默认 2500，**临时值**）定时器；
   超时重发当前片，`retries++`；`retries > maxChunkRetries`（默认 4，**临时值**）时放弃该任务，
   emit `error {code:'timeout', id:内层帧id, msg:'chunk ack timeout'}`，继续下一个任务。
5. 收到 `chunk_ack {ref, seq}`：必须匹配当前 `inflight.frame.id` 且 `seq === task.seq`；
   清定时器、`retries=0`、`seq++`；若 `seq >= total` 则任务完成，清除 `inflight`；
   若内层帧是应用帧则注册并启动帧 ack 定时器（`frameAckTimeoutMs`，默认 4000，**临时值**），
   继续下一个任务；否则发下一片。
6. 分片完成后若帧 ack 超时：从第 0 片整体重传，最多 `maxFrameRetries`（默认 2）次；
   仍超时 emit `ack_timeout(frame)`。直发应用帧同理：帧 ack 超时重发整帧，最多 2 次后 `ack_timeout`。
7. 非优先的分片任务在 `ready` 后按队列顺序发送；priority 分片任务插队到队头；
   已发出的当前片不会被打断，但下一片之前优先任务先发（批准直发帧可立即插到当前片之间）。

### 5.2 接收

`Reassembler` 参数：`maxMessageBytes = 65536`、`maxRefs = 8`（超过时淘汰最旧未完成条目）、
`maxCancelled = 32`。`addChunk(ref, payload)` 返回：

| status | 触发 | 附带 |
|---|---|---|
| `partial` | 收到合法新片且未收齐 | `seq` |
| `duplicate` | 该 `ref` 的该 `seq` 已收到 | `seq`；**只回 `chunk_ack`，不重复追加** |
| `complete` | 收齐且长度与 SHA-256 校验通过 | `frameStr`, `size` |
| `error` | 见下 | `code`, `msg` |

错误码：
- `bad_chunk`：缺少 `ref`、`seq/total` 非整数或越界（`total<1`、`seq<0`、`seq>=total`）、缺少 `sha/data`、
  同一 `ref` 元数据（`total/size/sha`）不一致（此时删除该条目）、base64 解码失败；
- `cancelled`：该 `ref` 已被 `cancel`（墓碑期内）；
- `payload_too_large`：`size` 非整数或 `> maxMessageBytes`；
- `checksum_mismatch`：收齐后总字节数不符或 SHA-256 不符（条目已删除）。

处理流程（`_handleChunk`）：
1. 若 `status !== 'error'`，回 `chunk_ack {ref, seq}`（**重复片也确认**）。
2. `complete`：`decodeFrame(frameStr)`，失败 emit `error`；成功则把内层帧交给普通接收路径
   （`handleRaw(frameStr)`，会累计接收统计、回应用层 `ack`、去重并 emit）。
3. `error`：emit `error {code, msg, ref, seq}` 并回 `err {code, ref, seq}`。

分片统计：`chunksSent`、`chunksRecv`、`retries` 记入 `stats()`。

## 6. 消息片段模型（`reply.fragments`）

手机把 Markdown 预处理为片段（`core/md2fragments.js` / `muse_sync/preprocess.py`），手环只渲染片段。
片段类型白名单：`p, h, li, quote, hr, code, img, file, card, options`。

| t | 字段 | 说明 |
|---|---|---|
| p | `runs:[{t,s}]` | 段落；runs 类型 `text`/`b`/`i`/`code`/`link` |
| h | `level:1..3`, `runs` | 标题（`#` 数量 >3 截为 3） |
| li | `ordered:bool`, `n?`, `runs` | 列表项；有序项带序号 `n` |
| quote | `runs` | 引用 |
| hr | 无 | 分隔线 |
| code | `id, lang, lines, chars` | 代码卡元数据；正文不下发，`code_req` 拉取 |
| img | `id, alt, w, h` | 图片占位；点击 `img_req` 拉取低清图 |
| file | `id, name, size, md` | 文档占位；仅 `.md/.markdown/.txt` 或 `md:true` 可点开 |
| card | `id, title` | 卡片占位，点击提示「请在手机端查看」 |
| options | `id, items:[{id,label}]` | 选项按钮组；点选作为用户消息发送并置灰 |

预处理规则摘要（细节以 `core/md2fragments.js` 为准）：
- 行内：`**粗**`→`b`，`*斜*`/`_斜_`→`i`，`` `code` ``→`code`，`[文字](url)`→`link`（只保留文字，不下发 URL），
  `~~删除~~`→普通文本；反斜杠转义保留后一字符；行内空白折叠、首尾去空白。
- 块级：围栏代码块（```lang）→`code` 元数据并保存正文到 `codeBlocks[id]`；`:::card 标题`→`card`；
  表格（表头+分隔行）整表剔除，仅保留一次提示段「（表格已省略，请在手机端查看）」；`---`/`***`→`hr`；
  `#` 标题→`h`（level 1–3）；连续 `>` 合并为一条 `quote`；`-/*/+` 与 `1.`/`1)` 列表→`li`；
  单独一行图片 `![alt](url)`→`img`；其余连续非空行为段落。
- 切段：默认 `maxSegmentChars = 400`（**临时值/待真机复测**，300 最稳、500 上限）；
  文本总量超过上限时按字符切分，优先在最后 80 字符内寻找句读/空白边界
  （`。！？；.!?;,，` 空格、换行），且切点不早于 `start + floor(max*0.5)`；
  切分保持 run 样式，切后去首尾空白；`p/h/li/quote` 超长均切段。
- 清洗：去 HTML 标签；剔除 emoji 象形/变体选择符/ZWJ/keycap/区域指示符；
  保留 `★☆✓✔✕✖`；`stripSymbols:true` 时额外剔除箭头与杂项符号（默认保留）；去控制字符（保留 `\n`、`\t`）。
- 附件（`attachments`）：`type:'image'`→`img`，`type:'file'`→`file`（扩展名 `.md/.markdown/.txt` 或 `md:true` 时 `md:true`），
  `type:'card'`→`card`。
- 选项（`options`）：字符串数组或 `{id,label}` 数组→`options` 片段，空 label 丢弃。
- `buildMessage` 产出消息对象 `{id, role, ts, revision, fragments, sessionId?, clientMsgId?, status?}`，
  并返回 `codeBlocks`（`codeId -> 正文`）。

## 7. 错误码与腕端文案

`ERR`（`protocol/js/frame.js`）：

| 错误码 | 触发场景 | 腕端文案（建议，可随 UI 调整） |
|---|---|---|
| `version_incompatible` | 帧 `v` 不符 / hello 版本不符 | 见 §2.1（请更新手机端/手环端） |
| `payload_too_large` | 原始帧 > 65536 字符 / 内层帧 > 65536 字节 / 分片声明 size 超限 | 内容过大，无法发送 |
| `timeout` | 分片 ack 超时重试用尽 | 超时，请重试 |
| `offline` | transport.send 抛错/不可用 | 未连接 |
| `rejected` | outbox 满 / 对端 `err` 默认码 | 服务端拒绝 |
| `stale` | 旧 revision / 过期数据 | 数据已过期，请刷新 |
| `bad_frame` | 非法 JSON、未知 type、坏 id、payload 非对象 | 通信数据异常 |
| `checksum_mismatch` | 重组后长度或 SHA-256 不符 | 数据校验失败，请重试 |
| `unsupported` | 不支持的能力/命令 | 当前版本不支持 |

分片内部错误码：`bad_chunk`（分片参数/元数据/base64 错误）、`cancelled`（已取消流的迟到片）。
对端 `err` 帧到达时：emit `error({code:'rejected', ...payload})`（payload 可覆盖 code）与 `peer_error(payload)`。

## 8. 幂等、去重与批准流程

- **帧级去重**：应用帧按 `frame.id` 在最近 256 个内去重；重复帧仍回 `ack`，只 emit `duplicate`。
- **发送幂等**：`send.clientMsgId` 由手环生成（建议 `c-<ts>-<seq>`，全局唯一）；手机维护已处理
  `clientMsgId` 集合（至少覆盖最近 256 条/会话），重复 `send` 不再调用 SDK，只补发对应状态/回复或忽略。
- **批准流程**：
  1. 手机收到 SDK 批准事件（若 SDK 提供）或设备命令 `band.ask` → 生成全局唯一 `approvalId`，
     记录待批准项与截止时间，发 `approval_req`（priority）。
  2. 手环收到后震动并进全屏批准页；用户点选 → 发 `approval_res`（priority，带 `approvalId/decision/by/ts`）。
  3. 手机收到 `approval_res`：若该 `approvalId` 未处理，则执行/回传 SDK（若 SDK 提供回传接口；否则
     退路经主聊天回传结果），标记已处理，广播 `approval_done`；若已处理则只重发 `approval_done`（幂等）。
  4. 任一端（手机 UI 或手环）处理完，其他端收到 `approval_done` 立即关闭批准页/撤通知。
  5. 超时（`timeoutSec`，默认 60s，**临时值/待真机复测**）：手机自动按 `decision:'deny'` 处理，
     发 `approval_done {reason:'timeout', by:'phone'}`；手环页面关闭并提示已超时拒绝。
  6. 无批准历史记录；离线手环不排队批准结果，点击提示未连接。

## 9. 配置参数（全部临时值，待阶段 0/真机复测）

| 参数 | 默认值 | 说明 |
|---|---|---|
| version | 1 | 协议主版本 |
| maxDirectBytes | 900 | 超过则分片（字节，UTF-8） |
| chunkBytes | 512 | 每片原始字节数（base64 后约 684 字节） |
| maxMessageBytes | 65536 | 单帧（重组后）最大字节数 |
| chunkAckTimeoutMs | 2500 | 单片 ack 超时 |
| maxChunkRetries | 4 | 单片重传次数上限（超过即 error.timeout） |
| frameAckTimeoutMs | 4000 | 应用帧 ack 超时 |
| maxFrameRetries | 2 | 帧 ack 超时后整帧/整分片重传次数 |
| helloTimeoutMs | 3000 | hello 应答超时 |
| maxHelloRetries | 3 | hello 重试次数上限 |
| pingIntervalMs | 15000 | 心跳间隔 |
| pongTimeoutMs | 8000 | pong 超时 |
| maxMissedPongs | 2 | 连续丢失 pong 次数上限 → offline |
| maxSeenIds | 256 | 去重窗口 |
| maxOutbox | 64 | 离线队列帧数上限 |
| maxRefs | 8 | 同时未完成分片流上限 |
| maxCancelled | 32 | 取消墓碑上限 |

其它业务数值：历史每页 20 条、缓存软上限 60 / 硬上限 70（`core/message_store.js`）；
代码段 400 字符；空间单页 ≤ 8192 字节（`docs/空间JS格式规范.md`）；头像约 50×50 低清小图（待真机复测）。

## 10. 诊断与统计

- `stats()`：`{txFrames, txBytes, rxFrames, rxBytes, retries, chunksSent, chunksRecv, state}`。
  - `txFrames/txBytes` 含所有 `_rawSend` 发出的帧（含系统帧、分片帧、重传）；
  - `rxFrames/rxBytes` 只统计通过 `decodeFrame` 的帧（分片内层帧在重组后再次 `handleRaw` 时也计入）；
  - `retries` 统计分片重传与帧 ack 重传次数。
- 诊断日志只记方向/类型/帧 id/阶段/字节数/时延，**内容脱敏**（不记聊天正文、批准详情、token、头像 base64）。
  手机活动日志与手环诊断页共用同一套计数口径（帧类型、字节、时延）。
- 手机侧 `PhoneSyncServer.diagnostics()` 额外返回：连接状态、各消息发送统计、分片数、离线队列长度、
  最近 N 条脱敏事件。

## 11. 测试向量

`protocol/vectors/` 由 `node protocol/vectors/generate.mjs` 从 JS 参考实现生成并提交：

- `frames.json`：各类业务/系统帧的 `encodeFrame` 输出与 `decodeFrame` 结果（含非法帧错误码）；
- `chunks.json`：大消息（reply 含 200 段中文）分片结果（`size/total/sha/parts`），
  乱序、重复片、篡改片校验失败、取消后迟到片的重组结果；
- `scenarios.json`：hello 握手与版本不兼容、小消息往返 ack/去重、大消息分片端到端、
  丢片重传、批准插队顺序、心跳超时离线 + 重连 + 排队 flush 的事件与关键统计。

`protocol/test/vectors.test.mjs` 读取向量并与 JS 实现逐项比对，保证文档、向量、实现三者一致。
Python 侧 `android/app/src/main/python/tests/` 使用同一批帧与分片参数验证语义等价。

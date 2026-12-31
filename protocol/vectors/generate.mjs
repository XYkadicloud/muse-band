// Generates deterministic synthetic protocol v1 vectors from the JS reference
// implementation. Run: node protocol/vectors/generate.mjs
// The generated JSON files are committed; protocol/test/vectors.test.mjs checks
// that the JS implementation still matches them exactly.

import { writeFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, join } from 'node:path'
import {
  PROTO_VERSION, FRAME_TYPES, PRIORITY_TYPES, ERR,
  makeFrame, encodeFrame, decodeFrame
} from '../js/frame.js'
import { splitPayload, Reassembler } from '../js/chunk.js'
import { ProtocolSession } from '../js/session.js'

const here = dirname(fileURLToPath(import.meta.url))
const T = 1735620000000

class FakeClock {
  constructor() { this.nowMs = 0; this.seq = 1; this.timers = new Map() }
  now = () => this.nowMs
  setTimeout = (fn, ms) => { const id = this.seq++; this.timers.set(id, { fn, at: this.nowMs + (ms || 0) }); return id }
  clearTimeout = (id) => { this.timers.delete(id) }
  advance(ms) {
    const target = this.nowMs + ms
    let guard = 0
    while (guard++ < 100000) {
      let nextId = null
      let nextAt = Infinity
      for (const [id, t] of this.timers) {
        if (t.at <= target && t.at < nextAt) { nextAt = t.at; nextId = id }
      }
      if (nextId === null) break
      const t = this.timers.get(nextId)
      this.timers.delete(nextId)
      this.nowMs = t.at
      t.fn()
    }
    this.nowMs = target
  }
}

// ---------- frames.json ----------
const validFrames = [
  ['hello_phone', 'p-1', 'hello', { version: 1, role: 'phone', appVersion: '1.0.0', deviceId: 'phone-device', caps: { fragments: true, maxSegChars: 400 } }],
  ['hello_ack_band', 'b-1', 'hello_ack', { version: 1, role: 'band', appVersion: '1.0.0', deviceId: 'band-device', caps: { fragments: true, maxSegChars: 400 } }],
  ['ping', 'b-2', 'ping', { seq: 1, t: T }],
  ['pong', 'p-2', 'pong', { seq: 1, t: T + 12 }],
  ['send_small', 'b-3', 'send', { clientMsgId: 'c-1', sessionId: 'main', text: '帮我看看 MC 服务器还活着吗', ts: T }],
  ['reply_small', 'p-3', 'reply', { messageId: 'm-1', role: 'assistant', sessionId: 'main', ts: T + 500, revision: 1, fragments: [{ t: 'p', runs: [{ t: 'text', s: '活着。' }] }], clientMsgId: 'c-1' }],
  ['status_thinking', 'p-4', 'status', { state: 'thinking', sessionId: 'main' }],
  ['status_replying', 'p-5', 'status', { state: 'replying', sessionId: 'main' }],
  ['status_searching', 'p-6', 'status', { state: 'searching', sessionId: 'main' }],
  ['history_req', 'b-4', 'history_req', { sessionId: 'main', limit: 20 }],
  ['history', 'p-7', 'history', { sessionId: 'main', messages: [{ id: 'm-1', role: 'assistant', ts: T + 500, revision: 1, fragments: [{ t: 'p', runs: [{ t: 'text', s: '活着。' }] }] }], hasOlder: false, revision: 1 }],
  ['code_req', 'b-5', 'code_req', { codeId: 'm-1-code-1', messageId: 'm-1', offset: 0, limit: 400 }],
  ['code', 'p-8', 'code', { codeId: 'm-1-code-1', messageId: 'm-1', lang: 'go', offset: 0, chars: 12, totalChars: 12, text: 'func main() {}', eof: true }],
  ['img_req', 'b-6', 'img_req', { imageId: 'm-1-img-1', messageId: 'm-1' }],
  ['img', 'p-9', 'img', { imageId: 'm-1-img-1', mime: 'image/png', width: 50, height: 50, bytes: 4, data: 'iVBORw==', revision: 1 }],
  ['approval_req', 'p-10', 'approval_req', { approvalId: 'ap-1', kind: 'run', title: '运行命令', target: 'ssh 手机服务器', detail: '重启 dsh 服务', options: [{ id: 'once', label: '仅这次允许', style: 'primary' }, { id: 'always', label: '始终允许', style: 'ghost' }, { id: 'deny', label: '拒绝', style: 'danger' }], timeoutSec: 60, ts: T, sessionId: 'main' }],
  ['approval_res', 'b-7', 'approval_res', { approvalId: 'ap-1', decision: 'once', by: 'band', ts: T + 2000 }],
  ['approval_done', 'p-11', 'approval_done', { approvalId: 'ap-1', decision: 'once', by: 'band', ts: T + 2100, reason: 'resolved' }],
  ['sync_band', 'b-8', 'sync', { ts: T + 3000, pending: ['c-2'], lastMessageId: 'm-1', dataRevs: { feed: 3, goals: 1, today: 1, spaces: 2, docs: 1 }, approvals: ['ap-1'], themeRev: 2, avatarRev: 1 }],
  ['sync_ack_phone', 'p-12', 'sync_ack', { ts: T + 3100, delivered: [], unknown: ['c-2'], pendingApprovals: [], dataRevs: { feed: 3, goals: 1, today: 1, spaces: 2, docs: 1 }, themeRev: 2, avatarRev: 1, serverTs: T + 3100 }],
  ['data_feed_delta', 'p-13', 'data', { board: 'feed', mode: 'delta', revision: 4, updatedAt: '2026-12-31T12:00:00+08:00', items: [{ id: 'f1', title: '新动态', summary: '摘要', time: '今天 09:20', fragments: [{ t: 'p', runs: [{ t: 'text', s: '正文' }] }] }], removedIds: [] }],
  ['theme', 'p-14', 'theme', { themeColor: '#ff6688', assistantName: '千石ユノ', avatar: { mime: 'image/png', width: 50, height: 50, bytes: 4, data: 'iVBORw==', rev: 1 }, avatarRev: 1, revision: 2, updatedAt: '2026-12-31T12:00:00+08:00' }],
  ['action', 'b-9', 'action', { spaceId: 'minecraft-server-board', rev: 12, actionId: 'refresh-status', kind: 'message', payload: '请核实服务器状态', ts: T + 4000 }],
  ['cancel', 'p-15', 'cancel', { ref: 'p-42' }],
  ['ack', 'p-16', 'ack', { ref: 'b-3' }],
  ['chunk_ack', 'p-17', 'chunk_ack', { ref: 'p-42', seq: 0 }],
  ['err', 'p-18', 'err', { code: 'version_incompatible', got: 99, want: 1, ref: 'b-99' }],
  ['chunk_single', 'p-19', 'chunk', { ref: 'p-42', seq: 0, total: 1, size: 5, sha: '2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824', data: 'aGVsbG8=' }]
]

const frames = validFrames.map(([name, id, type, payload]) => {
  const frame = makeFrame(id, type, payload)
  const encoded = encodeFrame(frame)
  const decoded = decodeFrame(encoded)
  if (!decoded.ok) throw new Error('generated invalid frame: ' + name)
  return { name, frame, encoded, decodeOk: true }
})

const invalidFrames = [
  { name: 'not_json', raw: 'not json', errorCode: ERR.BAD_FRAME },
  { name: 'json_array', raw: '[]', errorCode: ERR.BAD_FRAME },
  { name: 'version_mismatch', raw: '{"v":9,"id":"a","type":"send","payload":{}}', errorCode: ERR.VERSION_INCOMPATIBLE },
  { name: 'empty_id', raw: '{"v":1,"id":"","type":"send","payload":{}}', errorCode: ERR.BAD_FRAME },
  { name: 'long_id', raw: '{"v":1,"id":"' + 'a'.repeat(65) + '","type":"send","payload":{}}', errorCode: ERR.BAD_FRAME },
  { name: 'unknown_type', raw: '{"v":1,"id":"a","type":"bogus","payload":{}}', errorCode: ERR.BAD_FRAME },
  { name: 'payload_array', raw: '{"v":1,"id":"a","type":"send","payload":[]}', errorCode: ERR.BAD_FRAME },
  { name: 'oversized_raw', rawLength: 65537, fill: 'x', errorCode: ERR.PAYLOAD_TOO_LARGE }
].map((x) => {
  const raw = x.rawLength ? x.fill.repeat(x.rawLength) : x.raw
  const res = decodeFrame(raw)
  if (res.ok || res.error.code !== x.errorCode) throw new Error('unexpected invalid frame result: ' + x.name)
  const out = { name: x.name, errorCode: res.error.code, msg: res.error.msg }
  if (x.rawLength) { out.rawLength = x.rawLength; out.fill = x.fill } else out.raw = x.raw
  return out
})

writeFileSync(join(here, 'frames.json'), JSON.stringify({
  protoVersion: PROTO_VERSION,
  frameTypes: FRAME_TYPES,
  priorityTypes: PRIORITY_TYPES,
  err: ERR,
  frames,
  invalidFrames
}, null, 2) + '\n')

// ---------- chunks.json ----------
const bigFrame = makeFrame('p-42', 'reply', {
  messageId: 'm-1', role: 'assistant', sessionId: 'main', ts: T + 500, revision: 1,
  fragments: [{ t: 'p', runs: [{ t: 'text', s: '完整回复内容。'.repeat(200) }] }]
})
const bigEncoded = encodeFrame(bigFrame)
const chunkBytes = 512
const split = splitPayload(bigEncoded, { chunkBytes })
const meta = { ref: bigFrame.id, total: split.total, size: split.size, sha: split.sha }

// reassembly: out of order (reverse)
const rOrder = new Reassembler({})
const reversedStatuses = []
let lastReversed = null
for (let i = split.total - 1; i >= 0; i--) {
  lastReversed = rOrder.addChunk(bigFrame.id, { seq: i, total: split.total, size: split.size, sha: split.sha, data: split.parts[i] })
  reversedStatuses.push(lastReversed.status)
}

// duplicate seq 0 then remaining in order
const rDup = new Reassembler({})
const dupStatuses = []
dupStatuses.push(rDup.addChunk('dup', { seq: 0, total: split.total, size: split.size, sha: split.sha, data: split.parts[0] }).status)
dupStatuses.push(rDup.addChunk('dup', { seq: 0, total: split.total, size: split.size, sha: split.sha, data: split.parts[0] }).status)
let dupLast = null
for (let i = 1; i < split.total; i++) {
  dupLast = rDup.addChunk('dup', { seq: i, total: split.total, size: split.size, sha: split.sha, data: split.parts[i] })
  dupStatuses.push(dupLast.status)
}

// tampered part 1
const tampered = Buffer.from(split.parts[1], 'base64')
tampered[0] ^= 0xff
const tamperedPart = tampered.toString('base64')
const rTamper = new Reassembler({})
let tamperLast = null
for (let i = 0; i < split.total; i++) {
  tamperLast = rTamper.addChunk('tamper', {
    seq: i, total: split.total, size: split.size, sha: split.sha,
    data: i === 1 ? tamperedPart : split.parts[i]
  })
}

// cancel + late chunk
const rCancel = new Reassembler({})
const cancelFirst = rCancel.addChunk('cancel', { seq: 0, total: split.total, size: split.size, sha: split.sha, data: split.parts[0] })
rCancel.cancel('cancel')
const cancelLate = rCancel.addChunk('cancel', { seq: 1, total: split.total, size: split.size, sha: split.sha, data: split.parts[1] })

// oversized declared size
const rBig = new Reassembler({ maxMessageBytes: 100 })
const oversized = rBig.addChunk('big', { seq: 0, total: 1, size: 1000, sha: 'x', data: 'AAAA' })

writeFileSync(join(here, 'chunks.json'), JSON.stringify({
  chunkBytes,
  frame: bigFrame,
  encoded: bigEncoded,
  split: { size: split.size, total: split.total, sha: split.sha, parts: split.parts },
  reassembly: {
    reversed: { statuses: reversedStatuses, lastStatus: lastReversed.status, frameStr: lastReversed.frameStr },
    duplicate: { statuses: dupStatuses, lastStatus: dupLast.status, frameStr: dupLast.frameStr },
    tampered: { tamperedPartIndex: 1, tamperedPart, lastStatus: tamperLast.status, code: tamperLast.code },
    cancelLate: { first: cancelFirst.status, lateStatus: cancelLate.status, lateCode: cancelLate.code },
    oversized: { status: oversized.status, code: oversized.code }
  }
}, null, 2) + '\n')

// ---------- scenarios.json ----------
function makePair(opts = {}) {
  const clock = new FakeClock()
  const link = { down: false, drop: 0, hold: false, held: [], log: [], delay: null }
  const timer = {
    setTimeout: (fn, ms) => clock.setTimeout(fn, ms),
    clearTimeout: (id) => clock.clearTimeout(id),
    now: () => clock.now()
  }
  let band, phone
  const makeTransport = (side) => ({
    send: (raw) => {
      if (link.down) return
      if (link.drop > 0) { link.drop--; return }
      const deliver = () => {
        link.log.push({ from: side, raw })
        const target = side === 'band' ? phone : band
        if (target) target.handleRaw(raw)
      }
      if (link.hold) link.held.push(deliver)
      else deliver()
    }
  })
  band = new ProtocolSession({ role: 'band', transport: makeTransport('band'), timer, config: opts.bandConfig || {}, hello: opts.bandHello })
  phone = new ProtocolSession({ role: 'phone', transport: makeTransport('phone'), timer, config: opts.phoneConfig || {}, hello: opts.phoneHello })
  return { band, phone, link, clock, flushHeld() { const h = link.held; link.held = []; for (const f of h) f() } }
}

const scenarios = {}

{
  const { band, phone } = makePair()
  const events = []
  band.on('ready', () => events.push('band-ready'))
  phone.on('ready', () => events.push('phone-ready'))
  band.start(); phone.start()
  const { band: b2, phone: p2, link: l2 } = makePair()
  let inc = null
  const errs = []
  b2.on('incompatible', (p) => { inc = p })
  b2.on('error', (e) => errs.push(e.code))
  l2.log.length = 0
  b2.handleRaw(encodeFrame(makeFrame('p-9', 'hello', { version: 99, role: 'phone', deviceId: 'x' })))
  scenarios.hello = {
    readyEvents: events.slice().sort(),
    bandState: band.state, phoneState: phone.state,
    bandPeerRole: band.peerHello.role, phonePeerRole: phone.peerHello.role,
    incompatibleVersion: inc && inc.version,
    incompatibleErrCodes: errs,
    replyErrFrames: l2.log.filter(x => x.from === 'band').map(x => JSON.parse(x.raw)).filter(f => f.type === 'err')
  }
}

{
  const { band, phone } = makePair()
  band.start(); phone.start()
  const received = []
  phone.on('send', (p) => received.push(p))
  const acked = []
  band.on('ack', (f) => acked.push(f.type))
  const id = band.sendChat({ text: '帮我看看 MC 服务器还活着吗', clientMsgId: 'c-1' })
  const raw = encodeFrame(makeFrame('b-999', 'send', { clientMsgId: 'c-2', sessionId: 'main', text: 'dup', ts: 1 }))
  phone.handleRaw(raw); phone.handleRaw(raw)
  scenarios.smallChat = {
    sentFrameId: id,
    firstPayload: received[0],
    receivedCount: received.length,
    ackedTypes: acked,
    dupReceivedClientMsgIds: received.slice(1).map(p => p.clientMsgId)
  }
}

{
  const { band, phone } = makePair()
  band.start(); phone.start()
  const replies = []
  band.on('reply', (p) => replies.push(p))
  const acked = []
  phone.on('ack', (f) => acked.push(f.id))
  const text = '完整回复内容。'.repeat(200)
  const id = phone.sendFrame('reply', { messageId: 'm-1', fragments: [{ t: 'p', runs: [{ t: 'text', s: text }] }] })
  scenarios.largeReply = {
    frameId: id,
    replyCount: replies.length,
    textMatches: replies[0] && replies[0].fragments[0].runs[0].s === text,
    chunksSent: phone.stats().chunksSent,
    ackedIds: acked,
    phoneStats: phone.stats()
  }
}

{
  const { band, phone, link, clock } = makePair()
  band.start(); phone.start()
  const replies = []
  band.on('reply', (p) => replies.push(p))
  link.drop = 1
  phone.sendFrame('reply', { messageId: 'm-2', body: 'x'.repeat(2500) })
  const before = replies.length
  clock.advance(2600)
  scenarios.droppedChunk = {
    repliesBeforeAdvance: before,
    repliesAfterAdvance: replies.length,
    retries: phone.stats().retries,
    chunksSent: phone.stats().chunksSent
  }
}

{
  const { band, phone, link, flushHeld } = makePair()
  band.start(); phone.start()
  const order = []
  band.on('reply', () => order.push('reply'))
  band.on('approval_req', () => order.push('approval'))
  link.hold = true
  phone.sendFrame('reply', { body: 'z'.repeat(2500) })
  phone.sendFrame('approval_req', { approvalId: 'ap-1', kind: 'run', title: '运行命令', detail: 'ssh 手机服务器' }, { priority: true })
  flushHeld()
  const orderAfterFirstFlush = order.slice()
  let guard = 0
  while (link.held.length && guard++ < 100) flushHeld()
  scenarios.approvalPriority = {
    orderAfterFirstFlush,
    finalOrder: order,
    flushRounds: guard
  }
}

{
  const { band, phone, link, clock } = makePair()
  band.start(); phone.start()
  let offlineReason = null
  band.on('offline', (r) => { offlineReason = r })
  link.down = true
  clock.advance(50000)
  const stateOffline = band.state
  const received = []
  phone.on('send', (p) => received.push(p))
  const syncs = []
  phone.on('sync', (p) => syncs.push(p))
  band.sendChat({ text: '离线排队消息', clientMsgId: 'q-1' })
  const receivedWhileOffline = received.length
  link.down = false
  band.reconnect()
  clock.advance(10)
  const stateAfterReconnect = band.state
  band.sendSync({ pending: ['q-1'], lastMessageId: 'm-9' })
  scenarios.heartbeatOfflineReconnect = {
    offlineReason, stateOffline, receivedWhileOffline,
    stateAfterReconnect,
    receivedText: received[0] && received[0].text,
    receivedClientMsgId: received[0] && received[0].clientMsgId,
    syncs
  }
}

{
  const { band, phone, link } = makePair()
  band.start(); phone.start()
  let closeEvent = null
  band.on('close', (e) => { closeEvent = e })
  band.onTransportClose(1006, 'peer gone')
  scenarios.transportClose = {
    state: band.state,
    closeEvent
  }
}

{
  const { band, phone, link, clock } = makePair()
  band.start(); phone.start()
  const acks = []
  band.on('ack_timeout', (f) => acks.push(f.id))
  link.drop = 9999
  band.sendFrame('approval_res', { approvalId: 'a1', decision: 'allow', by: 'band' }, { priority: true })
  clock.advance(4000 * 3 + 10)
  scenarios.ackTimeout = { ackTimeoutIds: acks }
}

{
  const { band, phone } = makePair()
  band.start(); phone.start()
  const errs = []
  phone.on('error', (e) => errs.push(e.code))
  band.handleRaw(encodeFrame(makeFrame('p-77', 'chunk', {
    ref: 'p-88', seq: 0, total: 1, size: 5, sha: 'deadbeef', data: Buffer.from('hello').toString('base64')
  })))
  scenarios.checksumError = { errorCodes: errs }
}

{
  const { band, phone } = makePair()
  band.start(); phone.start()
  const errs = []
  phone.on('error', (e) => errs.push(e.code))
  band.handleRaw(encodeFrame(makeFrame('p-1', 'cancel', { ref: 'r-1' })))
  band.handleRaw(encodeFrame(makeFrame('p-2', 'chunk', { ref: 'r-1', seq: 0, total: 2, size: 10, sha: 'aa', data: 'aGVsbG8=' })))
  scenarios.cancelLateChunk = { errorCodes: errs }
}

writeFileSync(join(here, 'scenarios.json'), JSON.stringify({ timestamp: T, scenarios }, null, 2) + '\n')
console.log('wrote frames.json, chunks.json, scenarios.json')

// Checks that the JS reference implementation still matches the committed
// deterministic vectors in protocol/vectors/{frames,chunks,scenarios}.json.
import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, join } from 'node:path'
import {
  PROTO_VERSION, FRAME_TYPES, PRIORITY_TYPES, ERR,
  makeFrame, encodeFrame, decodeFrame, isPriorityType
} from '../js/frame.js'
import { splitPayload, Reassembler } from '../js/chunk.js'
import { ProtocolSession } from '../js/session.js'

const here = dirname(fileURLToPath(import.meta.url))
const load = (name) => JSON.parse(readFileSync(join(here, '..', 'vectors', name), 'utf8'))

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

function makePair(opts = {}) {
  const clock = new FakeClock()
  const link = { down: false, drop: 0, hold: false, held: [], log: [] }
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

test('frames.json matches JS reference', () => {
  const v = load('frames.json')
  assert.equal(PROTO_VERSION, v.protoVersion)
  assert.deepEqual(FRAME_TYPES, v.frameTypes)
  assert.deepEqual(PRIORITY_TYPES, v.priorityTypes)
  assert.deepEqual(ERR, v.err)
  for (const type of v.priorityTypes) assert.equal(isPriorityType(type), true)
  for (const item of v.frames) {
    const f = makeFrame(item.frame.id, item.frame.type, item.frame.payload)
    assert.deepEqual(f, item.frame, item.name)
    assert.equal(encodeFrame(f), item.encoded, item.name)
    const d = decodeFrame(item.encoded)
    assert.equal(d.ok, item.decodeOk, item.name)
    assert.deepEqual(d.frame, item.frame, item.name)
  }
  for (const bad of v.invalidFrames) {
    const raw = bad.rawLength ? bad.fill.repeat(bad.rawLength) : bad.raw
    const d = decodeFrame(raw)
    assert.equal(d.ok, false, bad.name)
    assert.equal(d.error.code, bad.errorCode, bad.name)
    assert.equal(d.error.msg, bad.msg, bad.name)
  }
})

test('chunks.json matches JS split/reassembly', () => {
  const v = load('chunks.json')
  const f = makeFrame(v.frame.id, v.frame.type, v.frame.payload)
  assert.equal(encodeFrame(f), v.encoded)
  const split = splitPayload(v.encoded, { chunkBytes: v.chunkBytes })
  assert.equal(split.size, v.split.size)
  assert.equal(split.total, v.split.total)
  assert.equal(split.sha, v.split.sha)
  assert.deepEqual(split.parts, v.split.parts)

  const meta = { total: split.total, size: split.size, sha: split.sha }
  const rOrder = new Reassembler({})
  const reversedStatuses = []
  let lastReversed = null
  for (let i = split.total - 1; i >= 0; i--) {
    lastReversed = rOrder.addChunk(v.frame.id, { seq: i, ...meta, data: split.parts[i] })
    reversedStatuses.push(lastReversed.status)
  }
  assert.deepEqual(reversedStatuses, v.reassembly.reversed.statuses)
  assert.equal(lastReversed.status, v.reassembly.reversed.lastStatus)
  assert.equal(lastReversed.frameStr, v.reassembly.reversed.frameStr)

  const rDup = new Reassembler({})
  const dupStatuses = []
  dupStatuses.push(rDup.addChunk('dup', { seq: 0, ...meta, data: split.parts[0] }).status)
  dupStatuses.push(rDup.addChunk('dup', { seq: 0, ...meta, data: split.parts[0] }).status)
  let dupLast = null
  for (let i = 1; i < split.total; i++) {
    dupLast = rDup.addChunk('dup', { seq: i, ...meta, data: split.parts[i] })
    dupStatuses.push(dupLast.status)
  }
  assert.deepEqual(dupStatuses, v.reassembly.duplicate.statuses)
  assert.equal(dupLast.status, v.reassembly.duplicate.lastStatus)
  assert.equal(dupLast.frameStr, v.reassembly.duplicate.frameStr)

  const rTamper = new Reassembler({})
  let tamperLast = null
  for (let i = 0; i < split.total; i++) {
    tamperLast = rTamper.addChunk('tamper', {
      seq: i, ...meta,
      data: i === v.reassembly.tampered.tamperedPartIndex ? v.reassembly.tampered.tamperedPart : split.parts[i]
    })
  }
  assert.equal(tamperLast.status, v.reassembly.tampered.lastStatus)
  assert.equal(tamperLast.code, v.reassembly.tampered.code)

  const rCancel = new Reassembler({})
  const first = rCancel.addChunk('cancel', { seq: 0, ...meta, data: split.parts[0] })
  rCancel.cancel('cancel')
  const late = rCancel.addChunk('cancel', { seq: 1, ...meta, data: split.parts[1] })
  assert.equal(first.status, v.reassembly.cancelLate.first)
  assert.equal(late.status, v.reassembly.cancelLate.lateStatus)
  assert.equal(late.code, v.reassembly.cancelLate.lateCode)

  const rBig = new Reassembler({ maxMessageBytes: 100 })
  const oversized = rBig.addChunk('big', { seq: 0, total: 1, size: 1000, sha: 'x', data: 'AAAA' })
  assert.equal(oversized.status, v.reassembly.oversized.status)
  assert.equal(oversized.code, v.reassembly.oversized.code)
})

test('scenarios.json matches JS session behaviour', () => {
  const v = load('scenarios.json')
  const out = {}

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
    out.hello = {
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
    out.smallChat = {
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
    out.largeReply = {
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
    out.droppedChunk = {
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
    out.approvalPriority = { orderAfterFirstFlush, finalOrder: order, flushRounds: guard }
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
    out.heartbeatOfflineReconnect = {
      offlineReason, stateOffline, receivedWhileOffline,
      stateAfterReconnect,
      receivedText: received[0] && received[0].text,
      receivedClientMsgId: received[0] && received[0].clientMsgId,
      syncs
    }
  }
  {
    const { band, phone } = makePair()
    band.start(); phone.start()
    let closeEvent = null
    band.on('close', (e) => { closeEvent = e })
    band.onTransportClose(1006, 'peer gone')
    out.transportClose = { state: band.state, closeEvent }
  }
  {
    const { band, phone, link, clock } = makePair()
    band.start(); phone.start()
    const acks = []
    band.on('ack_timeout', (f) => acks.push(f.id))
    link.drop = 9999
    band.sendFrame('approval_res', { approvalId: 'a1', decision: 'allow', by: 'band' }, { priority: true })
    clock.advance(4000 * 3 + 10)
    out.ackTimeout = { ackTimeoutIds: acks }
  }
  {
    const { band, phone } = makePair()
    band.start(); phone.start()
    const errs = []
    phone.on('error', (e) => errs.push(e.code))
    band.handleRaw(encodeFrame(makeFrame('p-77', 'chunk', {
      ref: 'p-88', seq: 0, total: 1, size: 5, sha: 'deadbeef', data: Buffer.from('hello').toString('base64')
    })))
    out.checksumError = { errorCodes: errs }
  }
  {
    const { band, phone } = makePair()
    band.start(); phone.start()
    const errs = []
    phone.on('error', (e) => errs.push(e.code))
    band.handleRaw(encodeFrame(makeFrame('p-1', 'cancel', { ref: 'r-1' })))
    band.handleRaw(encodeFrame(makeFrame('p-2', 'chunk', { ref: 'r-1', seq: 0, total: 2, size: 10, sha: 'aa', data: 'aGVsbG8=' })))
    out.cancelLateChunk = { errorCodes: errs }
  }

  assert.deepEqual(out, v.scenarios)
})

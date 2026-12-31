import test from 'node:test'
import assert from 'node:assert/strict'
import { ProtocolSession } from '../js/session.js'
import { makeFrame, encodeFrame, decodeFrame } from '../js/frame.js'
import { FakeClock } from './helpers.mjs'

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

test('hello handshake makes both sides ready; version mismatch rejected', () => {
  const { band, phone, clock } = makePair()
  const events = []
  band.on('ready', () => events.push('band-ready'))
  phone.on('ready', () => events.push('phone-ready'))
  band.start()
  phone.start()
  assert.deepEqual(events.sort(), ['band-ready', 'phone-ready'])
  assert.equal(band.state, 'ready')
  assert.equal(phone.state, 'ready')
  assert.equal(band.peerHello.role, 'phone')
  assert.equal(phone.peerHello.role, 'band')

  // Version mismatch in hello payload -> incompatible event + err frame
  const { band: b2, phone: p2, clock: c2 } = makePair()
  let inc = null
  b2.on('incompatible', (p) => { inc = p })
  const raw = encodeFrame(makeFrame('p-9', 'hello', { version: 99, role: 'phone', deviceId: 'x' }))
  b2.handleRaw(raw)
  assert.ok(inc && inc.version === 99)
})

test('small chat message round trip with ack and dedupe', () => {
  const { band, phone, clock } = makePair()
  band.start(); phone.start()
  const received = []
  phone.on('send', (p) => received.push(p))
  const acked = []
  band.on('ack', (f) => acked.push(f.type))
  const id = band.sendChat({ text: '帮我看看 MC 服务器还活着吗', clientMsgId: 'c-1' })
  assert.equal(received.length, 1)
  assert.equal(received[0].text, '帮我看看 MC 服务器还活着吗')
  assert.equal(received[0].clientMsgId, 'c-1')
  assert.equal(received[0].sessionId, 'main')
  assert.deepEqual(acked, ['send'])
  // duplicate raw frame is acked but not re-emitted
  const raw = encodeFrame(makeFrame('b-999', 'send', { clientMsgId: 'c-2', sessionId: 'main', text: 'dup', ts: 1 }))
  phone.handleRaw(raw)
  phone.handleRaw(raw)
  assert.equal(received.length, 2)
})

test('large reply is chunked, reassembled and acknowledged', () => {
  const { band, phone, clock } = makePair()
  band.start(); phone.start()
  const replies = []
  band.on('reply', (p) => replies.push(p))
  const text = '完整回复内容。'.repeat(200) // ~4200 bytes UTF-8
  const acked = []
  phone.on('ack', (f) => acked.push(f.id))
  const id = phone.sendFrame('reply', { messageId: 'm-1', fragments: [{ t: 'p', runs: [{ t: 'text', s: text }] }] })
  assert.equal(replies.length, 1)
  assert.equal(replies[0].fragments[0].runs[0].s, text)
  assert.ok(phone.stats().chunksSent > 5)
  assert.deepEqual(acked, [id])
})

test('dropped chunk is retransmitted after timeout; max retries surfaces error', () => {
  const { band, phone, link, clock } = makePair()
  band.start(); phone.start()
  const replies = []
  band.on('reply', (p) => replies.push(p))
  link.drop = 1
  phone.sendFrame('reply', { messageId: 'm-2', body: 'x'.repeat(2500) })
  assert.equal(replies.length, 0)
  clock.advance(2600)
  assert.equal(replies.length, 1)
  assert.ok(phone.stats().retries >= 1)

  // Now drop every message: chunk retries exhaust -> error timeout
  const { band: b2, phone: p2, link: l2, clock: c2 } = makePair()
  b2.start(); p2.start()
  const errs = []
  p2.on('error', (e) => errs.push(e.code))
  l2.drop = 9999
  p2.sendFrame('reply', { body: 'y'.repeat(3000) })
  c2.advance(2600 * 6)
  assert.ok(errs.includes('timeout'))
})

test('approval frame jumps ahead of an in-flight chunked transfer', () => {
  const { band, phone, link, flushHeld } = makePair()
  band.start(); phone.start()
  const order = []
  band.on('reply', () => order.push('reply'))
  band.on('approval_req', () => order.push('approval'))
  link.hold = true
  phone.sendFrame('reply', { body: 'z'.repeat(2500) }) // chunk 0 + waits
  phone.sendFrame('approval_req', { approvalId: 'ap-1', kind: 'run', title: '运行命令', detail: 'ssh 手机服务器' }, { priority: true })
  flushHeld()
  // Chunk 0 delivered, its ack is held; approval delivered immediately -> comes first
  assert.deepEqual(order, ['approval'])
  let guard = 0
  while (link.held.length && guard++ < 100) flushHeld()
  assert.deepEqual(order, ['approval', 'reply'])
})

test('heartbeat timeout marks offline; reconnect + sync works; queued message flushes', () => {
  const { band, phone, link, clock } = makePair()
  band.start(); phone.start()
  let offlineReason = null
  band.on('offline', (r) => { offlineReason = r })
  link.down = true
  clock.advance(50000)
  assert.equal(band.state, 'offline')
  assert.equal(offlineReason, 'heartbeat_timeout')

  // Queue a chat while offline
  const received = []
  phone.on('send', (p) => received.push(p))
  const syncs = []
  phone.on('sync', (p) => syncs.push(p))
  band.sendChat({ text: '离线排队消息', clientMsgId: 'q-1' })
  assert.equal(received.length, 0)

  link.down = false
  band.reconnect()
  clock.advance(10)
  assert.equal(band.state, 'ready')
  band.sendSync({ pending: ['q-1'], lastMessageId: 'm-9' })
  assert.equal(received.length, 1)
  assert.equal(received[0].text, '离线排队消息')
  assert.equal(syncs.length, 1)
  assert.deepEqual(syncs[0].pending, ['q-1'])
})

test('transport close -> offline -> reconnect resets handshake', () => {
  const { band, phone, link, clock } = makePair()
  band.start(); phone.start()
  let closeEvent = null
  band.on('close', (e) => { closeEvent = e })
  band.onTransportClose(1006, 'peer gone')
  assert.equal(band.state, 'offline')
  assert.ok(closeEvent && closeEvent.code === 1006)
  let ready = 0
  band.on('ready', () => ready++)
  band.reconnect()
  clock.advance(10)
  assert.equal(ready, 1)
  assert.equal(band.state, 'ready')
})

test('ack timeout on direct frame reports ack_timeout and retries once', () => {
  const { band, phone, link, clock } = makePair()
  band.start(); phone.start()
  // drop all outgoing from band after handshake so no ack comes back
  const acks = []
  band.on('ack_timeout', (f) => acks.push(f.id))
  link.drop = 9999
  band.sendFrame('approval_res', { approvalId: 'a1', decision: 'allow', by: 'band' }, { priority: true })
  clock.advance(4000 * 3 + 10)
  assert.equal(acks.length, 1)
})

test('chunk reassembly rejects bad checksum and sends err', () => {
  const { band, phone } = makePair()
  band.start(); phone.start()
  const errs = []
  phone.on('error', (e) => errs.push(e))
  // Manually feed a bogus single chunk with wrong sha
  band.handleRaw(encodeFrame(makeFrame('p-77', 'chunk', {
    ref: 'p-88', seq: 0, total: 1, size: 5, sha: 'deadbeef', data: Buffer.from('hello').toString('base64')
  })))
  assert.ok(errs.some(e => e.code === 'checksum_mismatch'))
})

test('late chunk after cancel is ignored', () => {
  const { band, phone } = makePair()
  band.start(); phone.start()
  const errs = []
  phone.on('error', (e) => errs.push(e))
  band.handleRaw(encodeFrame(makeFrame('p-1', 'cancel', { ref: 'r-1' })))
  band.handleRaw(encodeFrame(makeFrame('p-2', 'chunk', {
    ref: 'r-1', seq: 0, total: 2, size: 10, sha: 'aa', data: 'aGVsbG8='
  })))
  assert.ok(errs.some(e => e.code === 'cancelled'))
})

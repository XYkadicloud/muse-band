// Protocol v1 session state machine (role-agnostic: band or phone).
// Responsibilities: hello handshake + version check, heartbeat, chunked transfer with
// per-chunk ack/retransmit, frame ack/dedupe, priority queue (approvals), reconnect sync.
// Pure logic; transport and timers are injected so the same code is testable in Node.

import { PROTO_VERSION, ERR, makeFrame, encodeFrame, decodeFrame, isPriorityType } from './frame.js'
import { splitPayload, Reassembler } from './chunk.js'
import { utf8Encode } from './base64.js'

export const DEFAULT_CONFIG = {
  version: PROTO_VERSION,
  maxDirectBytes: 900,       // provisional: real interconnect single-message limit unverified
  chunkBytes: 512,           // provisional: ~20KB/s budget, keep frame < ~1KB
  maxMessageBytes: 65536,
  chunkAckTimeoutMs: 2500,
  maxChunkRetries: 4,
  frameAckTimeoutMs: 4000,
  maxFrameRetries: 2,
  helloTimeoutMs: 3000,
  maxHelloRetries: 3,
  pingIntervalMs: 15000,
  pongTimeoutMs: 8000,
  maxMissedPongs: 2,
  maxSeenIds: 256,
  maxOutbox: 64
}

const SYSTEM_TYPES = ['hello', 'hello_ack', 'ping', 'pong', 'ack', 'err', 'chunk', 'chunk_ack', 'cancel']

const realTimer = {
  setTimeout: (fn, ms) => setTimeout(fn, ms),
  clearTimeout: (id) => clearTimeout(id),
  now: () => Date.now()
}

export class ProtocolSession {
  constructor(opts) {
    if (!opts || !opts.transport || typeof opts.transport.send !== 'function') {
      throw new Error('ProtocolSession requires transport.send(raw)')
    }
    this.role = opts.role || 'band'
    this.transport = opts.transport
    this.timer = opts.timer || realTimer
    this.cfg = Object.assign({}, DEFAULT_CONFIG, opts.config || {})
    this.reassembler = new Reassembler({ maxMessageBytes: this.cfg.maxMessageBytes })
    this._idSeq = 0
    this._idPrefix = this.role === 'band' ? 'b' : 'p'
    this.state = 'idle' // idle | hello_sent | ready | offline | closed
    this.peerHello = null
    this.helloInfo = opts.hello || { role: this.role, appVersion: '1.0.0', caps: { fragments: true, maxSegChars: 400 } }
    this._handlers = {}
    this._seen = {}
    this._seenOrder = []
    this._outbox = []
    this._inflight = null       // active chunked frame task
    this._chunkQueue = []       // pending chunked frame tasks
    this._pendingAcks = {}      // frame id -> {frame, timer, retries, priority}
    this._timers = {}
    this._missedPongs = 0
    this._stats = { txFrames: 0, txBytes: 0, rxFrames: 0, rxBytes: 0, retries: 0, chunksSent: 0, chunksRecv: 0 }
  }

  on(type, fn) {
    if (!this._handlers[type]) this._handlers[type] = []
    this._handlers[type].push(fn)
    return this
  }

  off(type, fn) {
    const list = this._handlers[type]
    if (!list) return this
    this._handlers[type] = list.filter(f => f !== fn)
    return this
  }

  emit(type, ...args) {
    const list = this._handlers[type]
    if (list) {
      for (const fn of list.slice()) {
        try { fn(...args) } catch (e) { /* handler errors must not break protocol */ }
      }
    }
    const any = this._handlers['*']
    if (any) {
      for (const fn of any.slice()) {
        try { fn(type, ...args) } catch (e) {}
      }
    }
  }

  nextId() {
    this._idSeq++
    return this._idPrefix + '-' + this._idSeq
  }

  stats() {
    return Object.assign({}, this._stats, { state: this.state })
  }

  // ---- lifecycle ----

  start() {
    if (this.state === 'ready' || this.state === 'hello_sent') return this
    this._clearAllTimers()
    this.state = 'hello_sent'
    this._helloRetries = 0
    this._sendHello()
    return this
  }

  _sendHello() {
    const frame = makeFrame(this.nextId(), 'hello', {
      version: this.cfg.version,
      role: this.role,
      appVersion: this.helloInfo.appVersion || '1.0.0',
      deviceId: this.helloInfo.deviceId || this.role + '-device',
      caps: this.helloInfo.caps || {}
    })
    this._rawSend(frame)
    this._timers.hello = this.timer.setTimeout(() => {
      if (this.state !== 'ready') {
        this._helloRetries++
        if (this._helloRetries >= this.cfg.maxHelloRetries) {
          this._setOffline('hello_timeout')
        } else {
          this._sendHello()
        }
      }
    }, this.cfg.helloTimeoutMs)
  }

  _becomeReady(peerHello) {
    if (this.state === 'ready') return
    this.peerHello = peerHello
    this.state = 'ready'
    this._missedPongs = 0
    if (this._timers.hello) {
      this.timer.clearTimeout(this._timers.hello)
      delete this._timers.hello
    }
    this.emit('ready', peerHello)
    this._flushOutbox()
    this._startHeartbeat()
  }

  _startHeartbeat() {
    if (this._timers.ping) return
    const tick = () => {
      if (this.state !== 'ready') return
      const seq = (this._pingSeq = (this._pingSeq || 0) + 1)
      const frame = makeFrame(this.nextId(), 'ping', { seq, t: this.timer.now() })
      if (this._timers.pong) this.timer.clearTimeout(this._timers.pong)
      this._timers.pong = this.timer.setTimeout(() => {
        this._missedPongs++
        if (this._missedPongs >= this.cfg.maxMissedPongs) {
          this._setOffline('heartbeat_timeout')
        } else {
          this.emit('heartbeat_missed', this._missedPongs)
        }
      }, this.cfg.pongTimeoutMs)
      this._timers.ping = this.timer.setTimeout(tick, this.cfg.pingIntervalMs)
      this._rawSend(frame)
    }
    this._timers.ping = this.timer.setTimeout(tick, this.cfg.pingIntervalMs)
  }

  _setOffline(reason) {
    if (this.state === 'closed') return
    this.state = 'offline'
    this._clearHeartbeat()
    // Fail in-flight chunk task -> requeue at front for next ready.
    if (this._inflight) {
      const task = this._inflight
      this._inflight = null
      if (task.timer) this.timer.clearTimeout(task.timer)
      task.seq = 0
      task.retries = 0
      this._chunkQueue.unshift(task)
    }
    // Pending acks are reported, not auto-retried (app reconciles with client_msg_id).
    for (const id of Object.keys(this._pendingAcks)) {
      const p = this._pendingAcks[id]
      if (p.timer) this.timer.clearTimeout(p.timer)
      delete this._pendingAcks[id]
      this.emit('ack_timeout', p.frame)
    }
    this.emit('offline', reason)
  }

  _clearHeartbeat() {
    if (this._timers.ping) { this.timer.clearTimeout(this._timers.ping); delete this._timers.ping }
    if (this._timers.pong) { this.timer.clearTimeout(this._timers.pong); delete this._timers.pong }
  }

  _clearAllTimers() {
    this._clearHeartbeat()
    for (const k of Object.keys(this._timers)) {
      this.timer.clearTimeout(this._timers[k])
      delete this._timers[k]
    }
    for (const id of Object.keys(this._pendingAcks)) {
      const p = this._pendingAcks[id]
      if (p.timer) this.timer.clearTimeout(p.timer)
    }
    this._pendingAcks = {}
    if (this._inflight && this._inflight.timer) {
      this.timer.clearTimeout(this._inflight.timer)
      this._inflight = null
    }
  }

  onTransportClose(code, data) {
    this._setOffline('transport_close')
    this.emit('close', { code, data })
  }

  // Transport reopened (e.g. interconnect onopen isReconnected): restart handshake and
  // send a sync frame after ready so both sides reconcile.
  reconnect() {
    this.state = 'hello_sent'
    this._helloRetries = 0
    this._missedPongs = 0
    this._sendHello()
    this.emit('reconnecting')
    return this
  }

  destroy() {
    this._clearAllTimers()
    this.state = 'closed'
    this._handlers = {}
  }

  // ---- sending ----

  sendFrame(type, payload, opts) {
    const frame = makeFrame(this.nextId(), type, payload)
    const priority = (opts && opts.priority) !== undefined ? opts.priority : isPriorityType(type)
    this._enqueue(frame, { priority })
    return frame.id
  }

  sendChat(opts) {
    return this.sendFrame('send', {
      clientMsgId: opts.clientMsgId || this.nextId(),
      sessionId: opts.sessionId || 'main',
      text: String(opts.text || ''),
      ts: opts.ts || this.timer.now()
    })
  }

  sendApprovalResult(approvalId, decision) {
    return this.sendFrame('approval_res', {
      approvalId,
      decision, // allow | always | once | deny
      by: this.role,
      ts: this.timer.now()
    }, { priority: true })
  }

  sendSync(info) {
    return this.sendFrame('sync', Object.assign({ ts: this.timer.now() }, info || {}), { priority: true })
  }

  _enqueue(frame, opts) {
    const encoded = encodeFrame(frame)
    const byteLen = utf8Encode(encoded).length
    if (byteLen > this.cfg.maxMessageBytes) {
      this.emit('error', { code: ERR.PAYLOAD_TOO_LARGE, id: frame.id, msg: 'frame exceeds maxMessageBytes' })
      return false
    }
    const priority = !!opts.priority
    if (priority && (this.state === 'ready' || SYSTEM_TYPES.indexOf(frame.type) !== -1)) {
      this._transmit(frame, encoded, byteLen, true)
      return true
    }
    if (this.state !== 'ready') {
      if (this._outbox.length >= this.cfg.maxOutbox) {
        this.emit('error', { code: ERR.REJECTED, id: frame.id, msg: 'outbox full' })
        return false
      }
      if (priority) this._outbox.unshift({ frame, priority: true })
      else this._outbox.push({ frame, priority: false })
      return true
    }
    this._transmit(frame, encoded, byteLen, priority)
    return true
  }

  _flushOutbox() {
    if (this.state !== 'ready') return
    const pending = this._outbox
    this._outbox = []
    for (const item of pending) {
      const encoded = encodeFrame(item.frame)
      const byteLen = utf8Encode(encoded).length
      this._transmit(item.frame, encoded, byteLen, item.priority)
    }
  }

  _rawSend(frame) {
    const raw = encodeFrame(frame)
    this._stats.txFrames++
    this._stats.txBytes += utf8Encode(raw).length
    try {
      this.transport.send(raw)
    } catch (e) {
      this.emit('error', { code: ERR.OFFLINE, id: frame.id, msg: 'transport send failed' })
    }
    return raw
  }

  _transmit(frame, encoded, byteLen, priority) {
    const needsAck = SYSTEM_TYPES.indexOf(frame.type) === -1
    if (byteLen > this.cfg.maxDirectBytes) {
      const task = {
        frame,
        encoded,
        priority,
        split: splitPayload(encoded, { chunkBytes: this.cfg.chunkBytes }),
        seq: 0,
        retries: 0,
        timer: null,
        started: false
      }
      if (needsAck) {
        this._registerAck(frame, () => {
          // Retransmit whole frame from chunk 0.
          task.seq = 0
          task.retries = 0
          task.split = splitPayload(task.encoded, { chunkBytes: this.cfg.chunkBytes })
          if (task.priority) this._chunkQueue.unshift(task)
          else this._chunkQueue.push(task)
          this._pumpChunks()
        })
      }
      if (priority) this._chunkQueue.unshift(task)
      else this._chunkQueue.push(task)
      this._pumpChunks()
      return
    }
    if (needsAck) {
      this._registerAck(frame, () => { this._rawSend(frame) })
      this._armAck(frame.id)
    }
    this._rawSend(frame)
  }

  _pumpChunks() {
    if (this._inflight || this.state !== 'ready') return
    const task = this._chunkQueue.shift()
    if (!task) return
    this._inflight = task
    this._sendCurrentChunk(task)
  }

  _sendCurrentChunk(task) {
    const seq = task.seq
    const chunkFrame = makeFrame(this.nextId(), 'chunk', {
      ref: task.frame.id,
      seq,
      total: task.split.total,
      size: task.split.size,
      sha: task.split.sha,
      data: task.split.parts[seq]
    })
    this._stats.chunksSent++
    task.timer = this.timer.setTimeout(() => {
      if (this._inflight !== task) return
      task.retries++
      this._stats.retries++
      if (task.retries > this.cfg.maxChunkRetries) {
        this._inflight = null
        this.emit('error', { code: ERR.TIMEOUT, id: task.frame.id, msg: 'chunk ack timeout' })
        this._pumpChunks()
      } else {
        this._sendCurrentChunk(task)
      }
    }, this.cfg.chunkAckTimeoutMs)
    this._rawSend(chunkFrame)
  }

  _onChunkAck(payload) {
    const task = this._inflight
    if (!task || payload.ref !== task.frame.id) return
    if (payload.seq !== task.seq) return
    if (task.timer) this.timer.clearTimeout(task.timer)
    task.timer = null
    task.retries = 0
    task.seq++
    if (task.seq >= task.split.total) {
      this._inflight = null
      const needsAck = SYSTEM_TYPES.indexOf(task.frame.type) === -1
      if (needsAck) this._armAck(task.frame.id)
      this._pumpChunks()
    } else {
      this._sendCurrentChunk(task)
    }
  }

  _registerAck(frame, retransmit) {
    this._pendingAcks[frame.id] = { frame, retries: 0, timer: null, retransmit }
  }

  _armAck(frameId) {
    const entry = this._pendingAcks[frameId]
    if (!entry || entry.timer) return
    const arm = () => {
      entry.timer = this.timer.setTimeout(() => {
        if (!this._pendingAcks[frameId]) return
        entry.timer = null
        if (entry.retries >= this.cfg.maxFrameRetries) {
          delete this._pendingAcks[frameId]
          this.emit('ack_timeout', entry.frame)
          return
        }
        entry.retries++
        this._stats.retries++
        entry.retransmit()
        arm()
      }, this.cfg.frameAckTimeoutMs)
    }
    arm()
  }

  _resolveAck(ref) {
    const p = this._pendingAcks[ref]
    if (!p) return
    if (p.timer) this.timer.clearTimeout(p.timer)
    delete this._pendingAcks[ref]
    this.emit('ack', p.frame)
  }

  // ---- receiving ----

  handleRaw(raw) {
    const decoded = decodeFrame(raw)
    if (!decoded.ok) {
      this.emit('error', decoded.error)
      if (decoded.error.code === ERR.VERSION_INCOMPATIBLE) {
        this.emit('incompatible', decoded.frame || null)
      }
      return
    }
    const frame = decoded.frame
    this._stats.rxFrames++
    this._stats.rxBytes += utf8Encode(raw).length

    if (frame.type === 'chunk') {
      this._stats.chunksRecv++
      this._handleChunk(frame)
      return
    }
    if (frame.type === 'chunk_ack') {
      this._onChunkAck(frame.payload)
      return
    }
    if (frame.type === 'hello' || frame.type === 'hello_ack') {
      this._handleHello(frame)
      return
    }
    if (frame.type === 'ping') {
      const pong = makeFrame(this.nextId(), 'pong', { seq: frame.payload.seq, t: this.timer.now() })
      this._rawSend(pong)
      this.emit('ping', frame.payload)
      return
    }
    if (frame.type === 'pong') {
      this._missedPongs = 0
      if (this._timers.pong) {
        this.timer.clearTimeout(this._timers.pong)
        delete this._timers.pong
      }
      this.emit('pong', frame.payload)
      return
    }
    if (frame.type === 'ack') {
      this._resolveAck(frame.payload.ref)
      return
    }
    if (frame.type === 'cancel') {
      const ref = frame.payload.ref
      this.reassembler.cancel(ref)
      if (this._inflight && this._inflight.frame.id === ref) {
        if (this._inflight.timer) this.timer.clearTimeout(this._inflight.timer)
        this._inflight = null
        this._pumpChunks()
      }
      this.emit('cancel', frame.payload)
      return
    }
    if (frame.type === 'err') {
      this.emit('error', Object.assign({ code: ERR.REJECTED }, frame.payload))
      this.emit('peer_error', frame.payload)
      return
    }

    // Application frame: ack always (even duplicates), dedupe emission by id.
    this._rawSend(makeFrame(this.nextId(), 'ack', { ref: frame.id }))
    if (this._seen[frame.id]) {
      this.emit('duplicate', frame)
      return
    }
    this._rememberSeen(frame.id)
    this.emit(frame.type, frame.payload, frame)
    this.emit('frame', frame)
  }

  _rememberSeen(id) {
    this._seen[id] = true
    this._seenOrder.push(id)
    while (this._seenOrder.length > this.cfg.maxSeenIds) {
      const old = this._seenOrder.shift()
      delete this._seen[old]
    }
  }

  _handleHello(frame) {
    if (frame.payload.version !== this.cfg.version) {
      this.emit('incompatible', frame.payload)
      this._rawSend(makeFrame(this.nextId(), 'err', {
        code: ERR.VERSION_INCOMPATIBLE,
        got: frame.payload.version,
        want: this.cfg.version,
        ref: frame.id
      }))
      return
    }
    if (frame.type === 'hello') {
      // Reply hello_ack once per handshake; idempotent if peer retries.
      if (!this._helloAckedFor || this._helloAckedFor !== frame.payload.deviceId) {
        this._helloAckedFor = frame.payload.deviceId
      }
      this._rawSend(makeFrame(this.nextId(), 'hello_ack', {
        version: this.cfg.version,
        role: this.role,
        appVersion: this.helloInfo.appVersion || '1.0.0',
        deviceId: this.helloInfo.deviceId || this.role + '-device',
        caps: this.helloInfo.caps || {}
      }))
      this.emit('peer_hello', frame.payload)
      if (this.state !== 'ready') this._becomeReady(frame.payload)
      else this.emit('peer_hello_update', frame.payload)
    } else {
      this.emit('peer_hello', frame.payload)
      if (this.state !== 'ready') this._becomeReady(frame.payload)
    }
  }

  _handleChunk(frame) {
    const p = frame.payload
    const res = this.reassembler.addChunk(p.ref, p)
    // Ack every chunk that belongs to a known/valid stream (including duplicates).
    if (res.status !== 'error') {
      this._rawSend(makeFrame(this.nextId(), 'chunk_ack', { ref: p.ref, seq: p.seq }))
    }
    if (res.status === 'complete') {
      const decoded = decodeFrame(res.frameStr)
      if (!decoded.ok) {
        this.emit('error', decoded.error)
        return
      }
      // Feed the reassembled inner frame through the normal receive path.
      this.handleRaw(res.frameStr)
    } else if (res.status === 'error') {
      this.emit('error', { code: res.code, msg: res.msg, ref: p.ref, seq: p.seq })
      this._rawSend(makeFrame(this.nextId(), 'err', { code: res.code, ref: p.ref, seq: p.seq }))
    }
  }
}

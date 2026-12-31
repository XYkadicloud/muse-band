// Shared test utilities: FakeClock for deterministic timers, TestLink for loopback.
export class FakeClock {
  constructor() { this.nowMs = 0; this.seq = 1; this.timers = new Map() }
  now = () => this.nowMs
  setTimeout = (fn, ms) => {
    const id = this.seq++
    this.timers.set(id, { fn, at: this.nowMs + (ms || 0) })
    return id
  }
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

export class TestLink {
  constructor() {
    this.a = null
    this.b = null
    this.down = false
    this.log = []
    this.dropNext = 0
    this.held = []
  }
  attach(a, b) { this.a = a; this.b = b }
  transportFor(side) {
    return {
      send: (raw) => {
        if (this.down) return
        if (this.dropNext > 0) { this.dropNext--; return }
        this.log.push({ from: side, raw })
        const target = side === 'a' ? this.b : this.a
        const targetSession = side === 'a' ? this.bSession : this.aSession
        if (targetSession) targetSession.handleRaw(raw)
      }
    }
  }
  dropNextMessages(n) { this.dropNext = n }
}

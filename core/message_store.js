// Message cache model shared by phone sync core and band-side state tests.
// Recent 20 loaded first, ~60 kept in memory, hard cap 70, idle silent reclaim.
export const DEFAULT_LIMITS = { softLimit: 60, hardLimit: 70, pageSize: 20 }

export class MessageStore {
  constructor(opts = {}) {
    this.softLimit = opts.softLimit || DEFAULT_LIMITS.softLimit
    this.hardLimit = opts.hardLimit || DEFAULT_LIMITS.hardLimit
    this.pageSize = opts.pageSize || DEFAULT_LIMITS.pageSize
    this.messages = [] // oldest -> newest
    this.loadedCount = 0 // how many newest messages are currently loaded/rendered window
    this.dirtySinceReclaim = 0
  }

  get length() { return this.messages.length }
  get newest() { return this.messages[this.messages.length - 1] || null }

  findIndex(id) {
    for (let i = 0; i < this.messages.length; i++) if (this.messages[i].id === id) return i
    return -1
  }

  addMessage(msg) {
    if (!msg || !msg.id) throw new Error('message needs id')
    const idx = this.findIndex(msg.id)
    if (idx !== -1) {
      const cur = this.messages[idx]
      if ((msg.revision || 1) >= (cur.revision || 1)) this.messages[idx] = msg
      return { added: false, updated: true }
    }
    this.messages.push(msg)
    // keep ordering by ts when provided (stable)
    if (typeof msg.ts === 'number') {
      for (let i = this.messages.length - 1; i > 0; i--) {
        if ((this.messages[i - 1].ts || 0) > (this.messages[i].ts || 0)) {
          const t = this.messages[i - 1]; this.messages[i - 1] = this.messages[i]; this.messages[i] = t
        } else break
      }
    }
    this.dirtySinceReclaim++
    if (this.messages.length > this.hardLimit) this.reclaim()
    return { added: true, updated: false }
  }

  // Returns newest `limit` messages (oldest->newest within page), and marks them loaded.
  initialPage(limit) {
    const n = limit || this.pageSize
    this.loadedCount = Math.min(n, this.messages.length)
    return this.messages.slice(this.messages.length - this.loadedCount)
  }

  // Load older messages before the currently loaded window; returns newly loaded slice.
  loadOlder(limit) {
    const n = limit || this.pageSize
    const end = this.messages.length - this.loadedCount
    if (end <= 0) return []
    const start = Math.max(0, end - n)
    const slice = this.messages.slice(start, end)
    this.loadedCount += slice.length
    return slice
  }

  hasOlder() { return this.messages.length > this.loadedCount }

  // Idle silent reclaim: trim oldest to softLimit only when over softLimit.
  reclaim() {
    if (this.messages.length > this.softLimit) {
      const drop = this.messages.length - this.softLimit
      this.messages.splice(0, drop)
      this.loadedCount = Math.max(0, this.loadedCount - drop)
    }
    this.dirtySinceReclaim = 0
    return this.messages.length
  }

  updateRevision(id, revision, patch) {
    const idx = this.findIndex(id)
    if (idx === -1) return false
    if (revision < (this.messages[idx].revision || 1)) return false
    this.messages[idx] = Object.assign({}, this.messages[idx], patch || {}, { revision })
    return true
  }

  clear() {
    this.messages = []
    this.loadedCount = 0
    this.dirtySinceReclaim = 0
  }
}

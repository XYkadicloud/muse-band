// Chunking + reassembly for payloads larger than the direct-frame budget.
// A large inner frame JSON string is UTF-8 encoded, split into chunkBytes slices,
// each slice base64-encoded. Receiver acknowledges every chunk (including duplicates),
// reassembles, verifies total byte size + sha256, then parses the inner frame.

import { utf8Encode, utf8Decode, base64Encode, base64Decode } from './base64.js'
import { sha256HexBytes } from './sha256.js'

export const DEFAULT_CHUNK_BYTES = 512
export const DEFAULT_MAX_MESSAGE_BYTES = 65536

export function splitPayload(frameStr, opts) {
  const chunkBytes = (opts && opts.chunkBytes) || DEFAULT_CHUNK_BYTES
  const bytes = utf8Encode(frameStr)
  const total = Math.max(1, Math.ceil(bytes.length / chunkBytes))
  const parts = []
  for (let seq = 0; seq < total; seq++) {
    const slice = bytes.slice(seq * chunkBytes, Math.min(bytes.length, (seq + 1) * chunkBytes))
    parts.push(base64Encode(slice))
  }
  return { size: bytes.length, total, sha: sha256HexBytes(bytes), parts }
}

export class Reassembler {
  constructor(opts) {
    this.maxMessageBytes = (opts && opts.maxMessageBytes) || DEFAULT_MAX_MESSAGE_BYTES
    this.entries = {} // ref -> {total, size, sha, received:{}, parts:[], receivedCount, createdAt}
    this.maxRefs = (opts && opts.maxRefs) || 8
    this.cancelled = {} // tombstones so late chunks after cancel are ignored
    this.maxCancelled = 32
  }

  // Returns {status:'partial'|'duplicate'|'complete'|'error', code?, msg?, frame?}
  addChunk(ref, payload) {
    const seq = payload.seq
    const total = payload.total
    const size = payload.size
    const sha = payload.sha
    const data = payload.data
    if (typeof ref !== 'string' || !ref) return { status: 'error', code: 'bad_chunk', msg: 'missing ref' }
    if (this.cancelled[ref]) return { status: 'error', code: 'cancelled', msg: 'stream cancelled' }
    if (!Number.isInteger(seq) || !Number.isInteger(total) || total < 1 || seq < 0 || seq >= total) {
      return { status: 'error', code: 'bad_chunk', msg: 'bad seq/total' }
    }
    if (!Number.isInteger(size) || size < 0 || size > this.maxMessageBytes) {
      return { status: 'error', code: 'payload_too_large', msg: 'chunked payload too large' }
    }
    if (typeof sha !== 'string' || typeof data !== 'string') {
      return { status: 'error', code: 'bad_chunk', msg: 'missing sha/data' }
    }
    let entry = this.entries[ref]
    if (!entry) {
      const keys = Object.keys(this.entries)
      if (keys.length >= this.maxRefs) {
        // Drop the oldest incomplete entry to bound memory.
        delete this.entries[keys[0]]
      }
      entry = { total, size, sha, received: {}, parts: new Array(total), receivedCount: 0, createdAt: Date.now() }
      this.entries[ref] = entry
    }
    if (entry.total !== total || entry.size !== size || entry.sha !== sha) {
      delete this.entries[ref]
      return { status: 'error', code: 'bad_chunk', msg: 'inconsistent chunk metadata' }
    }
    if (entry.received[seq]) {
      // Duplicate chunk: acknowledge only, never append twice.
      return { status: 'duplicate', seq }
    }
    let bytes
    try {
      bytes = base64Decode(data)
    } catch (e) {
      return { status: 'error', code: 'bad_chunk', msg: 'bad base64' }
    }
    entry.received[seq] = true
    entry.parts[seq] = bytes
    entry.receivedCount++
    if (entry.receivedCount < entry.total) return { status: 'partial', seq }

    // Complete: concat in order, verify length + sha.
    const all = []
    for (let i = 0; i < entry.total; i++) {
      const p = entry.parts[i]
      for (let j = 0; j < p.length; j++) all.push(p[j])
    }
    delete this.entries[ref]
    if (all.length !== entry.size) {
      return { status: 'error', code: 'checksum_mismatch', msg: 'byte length mismatch' }
    }
    const actual = sha256HexBytes(all)
    if (actual !== entry.sha) {
      return { status: 'error', code: 'checksum_mismatch', msg: 'sha256 mismatch' }
    }
    return { status: 'complete', frameStr: utf8Decode(all), size: entry.size }
  }

  cancel(ref) {
    delete this.entries[ref]
    this.cancelled[ref] = true
    const keys = Object.keys(this.cancelled)
    while (keys.length > this.maxCancelled) delete this.cancelled[keys.shift()]
  }

  pendingRefs() {
    return Object.keys(this.entries)
  }
}

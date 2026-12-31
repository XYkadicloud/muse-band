// Protocol v1 frame envelope. One frame = one UTF-8 JSON line sent over interconnect.
// Frame shape: {"v":1,"id":"b-3","type":"send","payload":{...}}
// See protocol/PROTOCOL.md. This module is shared by the Node tests and the band client.

export const PROTO_VERSION = 1

export const FRAME_TYPES = [
  'hello', 'hello_ack',
  'ping', 'pong',
  'chunk', 'chunk_ack',
  'ack', 'err',
  'send', 'reply', 'status',
  'sync', 'sync_ack',
  'approval_req', 'approval_res', 'approval_done',
  'data', 'theme', 'action', 'history_req', 'history', 'code_req', 'code', 'img_req', 'img',
  'cancel'
]

// Types that jump the queue ahead of normal traffic (approvals, handshake, liveness).
export const PRIORITY_TYPES = ['hello', 'hello_ack', 'ping', 'pong', 'err', 'approval_req', 'approval_res', 'approval_done', 'chunk_ack', 'ack']

export const ERR = {
  VERSION_INCOMPATIBLE: 'version_incompatible',
  PAYLOAD_TOO_LARGE: 'payload_too_large',
  TIMEOUT: 'timeout',
  OFFLINE: 'offline',
  REJECTED: 'rejected',
  STALE: 'stale',
  BAD_FRAME: 'bad_frame',
  CHECKSUM: 'checksum_mismatch',
  UNSUPPORTED: 'unsupported'
}

export function makeFrame(id, type, payload) {
  return { v: PROTO_VERSION, id: String(id), type: String(type), payload: payload === undefined ? {} : payload }
}

export function encodeFrame(frame) {
  // Stable key order keeps frames deterministic for tests/vectors.
  return JSON.stringify({ v: frame.v, id: frame.id, type: frame.type, payload: frame.payload || {} })
}

export function decodeFrame(raw) {
  if (typeof raw !== 'string') {
    return { ok: false, error: { code: ERR.BAD_FRAME, msg: 'frame is not a string' } }
  }
  if (raw.length > 65536) {
    return { ok: false, error: { code: ERR.PAYLOAD_TOO_LARGE, msg: 'raw frame too large' } }
  }
  let obj
  try {
    obj = JSON.parse(raw)
  } catch (e) {
    return { ok: false, error: { code: ERR.BAD_FRAME, msg: 'invalid json' } }
  }
  if (!obj || typeof obj !== 'object' || Array.isArray(obj)) {
    return { ok: false, error: { code: ERR.BAD_FRAME, msg: 'frame must be an object' } }
  }
  if (obj.v !== PROTO_VERSION) {
    return { ok: false, error: { code: ERR.VERSION_INCOMPATIBLE, msg: 'unsupported protocol version ' + obj.v }, frame: obj }
  }
  if (typeof obj.id !== 'string' || obj.id.length === 0 || obj.id.length > 64) {
    return { ok: false, error: { code: ERR.BAD_FRAME, msg: 'bad frame id' } }
  }
  if (typeof obj.type !== 'string' || FRAME_TYPES.indexOf(obj.type) === -1) {
    return { ok: false, error: { code: ERR.BAD_FRAME, msg: 'unknown frame type ' + obj.type } }
  }
  if (obj.payload === undefined || obj.payload === null) obj.payload = {}
  if (typeof obj.payload !== 'object' || Array.isArray(obj.payload)) {
    return { ok: false, error: { code: ERR.BAD_FRAME, msg: 'payload must be an object' } }
  }
  return { ok: true, frame: obj }
}

export function isPriorityType(type) {
  return PRIORITY_TYPES.indexOf(type) !== -1
}

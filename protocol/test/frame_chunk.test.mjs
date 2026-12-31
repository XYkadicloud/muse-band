import test from 'node:test'
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { sha256Hex, sha256HexBytes } from '../js/sha256.js'
import { utf8Encode, utf8Decode, base64Encode, base64Decode } from '../js/base64.js'
import { splitPayload, Reassembler } from '../js/chunk.js'
import { makeFrame, encodeFrame, decodeFrame, ERR } from '../js/frame.js'

test('sha256 matches node crypto', () => {
  for (const s of ['', 'abc', '小米手环 Muse 客户端', 'a'.repeat(10000), 'emoji 😀 ok']) {
    assert.equal(sha256Hex(s), createHash('sha256').update(s, 'utf8').digest('hex'))
  }
})

test('utf8/base64 roundtrip handles CJK and emoji', () => {
  for (const s of ['', 'hello', '你好，世界！', '日本語テスト', '😀🎉', 'mixed 中文 abc 123']) {
    const bytes = utf8Encode(s)
    assert.deepEqual(bytes, Array.from(Buffer.from(s, 'utf8')))
    assert.equal(utf8Decode(bytes), s)
    const b64 = base64Encode(bytes)
    assert.equal(b64, Buffer.from(s, 'utf8').toString('base64'))
    assert.equal(utf8Decode(base64Decode(b64)), s)
  }
})

test('splitPayload + Reassembler: out-of-order, duplicate, sha verify', () => {
  const text = '中文内容'.repeat(400)
  const split = splitPayload(text, { chunkBytes: 256 })
  assert.ok(split.total > 5)
  const r = new Reassembler({})
  // out of order
  const order = split.parts.map((_, i) => i).reverse()
  let last = null
  for (const i of order) {
    last = r.addChunk('p-1', { seq: i, total: split.total, size: split.size, sha: split.sha, data: split.parts[i] })
  }
  // first one was seq total-1 (partial), last is seq 0 -> complete
  assert.equal(last.status, 'complete')
  assert.equal(last.frameStr, text)
})

test('duplicate chunk is acknowledged but not appended twice', () => {
  const split = splitPayload('hello world'.repeat(100), { chunkBytes: 100 })
  const r = new Reassembler({})
  const p = { seq: 0, total: split.total, size: split.size, sha: split.sha, data: split.parts[0] }
  assert.equal(r.addChunk('x', p).status, 'partial')
  assert.equal(r.addChunk('x', p).status, 'duplicate')
  for (let i = 1; i < split.total; i++) {
    const res = r.addChunk('x', { seq: i, total: split.total, size: split.size, sha: split.sha, data: split.parts[i] })
    if (i === split.total - 1) {
      assert.equal(res.status, 'complete')
      assert.equal(res.frameStr, 'hello world'.repeat(100))
    }
  }
})

test('tampered chunk fails checksum', () => {
  const split = splitPayload('{"v":1,"id":"a","type":"reply","payload":{"text":"' + 'x'.repeat(800) + '"}}', { chunkBytes: 300 })
  const r = new Reassembler({})
  let last
  for (let i = 0; i < split.total; i++) {
    let data = split.parts[i]
    if (i === 1) {
      const b = Buffer.from(data, 'base64'); b[0] ^= 0xff; data = b.toString('base64')
    }
    last = r.addChunk('z', { seq: i, total: split.total, size: split.size, sha: split.sha, data })
  }
  assert.equal(last.status, 'error')
  assert.equal(last.code, 'checksum_mismatch')
})

test('cancelled stream ignores late chunks', () => {
  const split = splitPayload('x'.repeat(1000), { chunkBytes: 200 })
  const r = new Reassembler({})
  r.addChunk('c1', { seq: 0, total: split.total, size: split.size, sha: split.sha, data: split.parts[0] })
  r.cancel('c1')
  const late = r.addChunk('c1', { seq: 1, total: split.total, size: split.size, sha: split.sha, data: split.parts[1] })
  assert.equal(late.status, 'error')
  assert.equal(late.code, 'cancelled')
})

test('oversized payload rejected', () => {
  const r = new Reassembler({ maxMessageBytes: 100 })
  const res = r.addChunk('big', { seq: 0, total: 1, size: 1000, sha: 'x', data: 'AAAA' })
  assert.equal(res.status, 'error')
  assert.equal(res.code, 'payload_too_large')
})

test('frame encode/decode and errors', () => {
  const f = makeFrame('b-1', 'send', { text: 'hi' })
  const raw = encodeFrame(f)
  assert.equal(raw, '{"v":1,"id":"b-1","type":"send","payload":{"text":"hi"}}')
  const ok = decodeFrame(raw)
  assert.equal(ok.ok, true)
  assert.equal(ok.frame.type, 'send')
  assert.equal(decodeFrame('not json').ok, false)
  assert.equal(decodeFrame('not json').error.code, ERR.BAD_FRAME)
  assert.equal(decodeFrame('{"v":9,"id":"a","type":"send","payload":{}}').error.code, ERR.VERSION_INCOMPATIBLE)
  assert.equal(decodeFrame('{"v":1,"id":"a","type":"bogus","payload":{}}').error.code, ERR.BAD_FRAME)
  assert.equal(decodeFrame('{"v":1,"id":"a","type":"send","payload":[]}').error.code, ERR.BAD_FRAME)
})

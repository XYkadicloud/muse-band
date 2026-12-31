import test from 'node:test'
import assert from 'node:assert/strict'
import { MessageStore } from '../message_store.js'

function mk(i) { return { id: 'm-' + i, role: i % 2 ? 'user' : 'assistant', ts: i * 1000, revision: 1, fragments: [] } }

test('initial page = latest 20, loadOlder returns previous 20', () => {
  const s = new MessageStore()
  for (let i = 1; i <= 45; i++) s.addMessage(mk(i))
  const page1 = s.initialPage()
  assert.equal(page1.length, 20)
  assert.equal(page1[0].id, 'm-26')
  assert.equal(page1[19].id, 'm-45')
  assert.equal(s.hasOlder(), true)
  const older = s.loadOlder()
  assert.equal(older.length, 20)
  assert.equal(older[0].id, 'm-6')
  assert.equal(older[19].id, 'm-25')
  assert.equal(s.hasOlder(), true)
  const oldest = s.loadOlder()
  assert.equal(oldest.length, 5)
  assert.equal(oldest[0].id, 'm-1')
  assert.equal(s.hasOlder(), false)
})

test('soft 60 / hard 70: reclaim trims to 60, hard cap enforced on add', () => {
  const s = new MessageStore()
  for (let i = 1; i <= 65; i++) s.addMessage(mk(i))
  assert.equal(s.length, 65)
  assert.equal(s.reclaim(), 60)
  assert.equal(s.messages[0].id, 'm-6')
  assert.equal(s.messages[59].id, 'm-65')
  for (let i = 66; i <= 75; i++) s.addMessage(mk(i))
  assert.ok(s.length <= 70)
  assert.equal(s.messages[s.length - 1].id, 'm-75')
})

test('duplicate id updates only with newer revision', () => {
  const s = new MessageStore()
  s.addMessage({ id: 'a', role: 'assistant', ts: 1, revision: 1, fragments: [] })
  assert.equal(s.addMessage({ id: 'a', role: 'assistant', ts: 1, revision: 1, fragments: [] }).updated, true)
  s.updateRevision('a', 2, { fragments: [{ t: 'p', runs: [{ t: 'text', s: 'new' }] }] })
  assert.equal(s.messages[0].revision, 2)
  assert.equal(s.updateRevision('a', 1, { fragments: [] }), false)
  assert.equal(s.messages[0].revision, 2)
})

test('out-of-order ts insertion keeps chronological order', () => {
  const s = new MessageStore()
  s.addMessage(mk(3)); s.addMessage(mk(1)); s.addMessage(mk(2))
  assert.deepEqual(s.messages.map(m => m.id), ['m-1', 'm-2', 'm-3'])
})

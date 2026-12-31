import test from 'node:test'
import assert from 'node:assert/strict'
import { validateSpace, LIMITS_EXPORT } from '../space_validate.js'

const example = {
  schema: 'muse-space/1',
  id: 'minecraft-server-board',
  rev: 12,
  title: 'Minecraft 服务器共同看板',
  updatedAt: '2026-12-27T12:30:00+08:00',
  ttlSec: 3600,
  summary: '服务器运行中。岁夏已开服，进程在跑、19132 已监听；未改设置、未回档。',
  body: [
    { t: 'big', label: '服务器当前状态', value: '运行中', tone: 'ok' },
    { t: 'text', text: '2026-12-27 中午用户要求重开，岁夏已开服，服务端进程在跑、游戏端口已监听；没改设置、没回档，游玩时不要擅自停服。', size: 'm' },
    { t: 'card', title: '核实信息', children: [
      { t: 'kv', k: '最后核实', v: '2026-12-27 12:30' },
      { t: 'kv', k: '核实人', v: '岁夏' },
      { t: 'kv', k: '端口', v: '19132 已监听' }
    ] },
    { t: 'card', title: '备份状态', children: [
      { t: 'text', text: '本地保留 8 份、每 10 分钟自动备份、其余上传 Drive。', size: 'm' }
    ] },
    { t: 'card', title: '待处理问题', children: [
      { t: 'text', text: '机器人不重装、不安排进服；恢复分区/WinRE 已移除，系统损坏需 U 盘重装。', size: 'm', tone: 'warn' }
    ] },
    { t: 'button', label: '更新状态', style: 'primary',
      action: { id: 'refresh-status', kind: 'message', payload: '请核实 Minecraft 服务器当前状态并更新共同看板空间。' } },
    { t: 'text', text: '数据来自共同看板，过期请点更新状态。', size: 's', tone: 'muted' }
  ]
}

test('spec example validates and is within budget', () => {
  const res = validateSpace(example)
  assert.equal(res.ok, true, JSON.stringify(res.errors))
  assert.ok(res.bytes < 4096)
  assert.equal(res.space.body.length, 7)
  assert.equal(res.space.body[2].children.length, 3)
})

test('stale rev rejected when prevRev given', () => {
  const res = validateSpace(example, { prevRev: 12 })
  assert.equal(res.ok, false)
  assert.ok(res.errors.some(e => e.code === 'stale_rev'))
  const ok = validateSpace(example, { prevRev: 11 })
  assert.equal(ok.ok, true)
})

test('unknown schema / bad id / bad fields rejected', () => {
  assert.equal(validateSpace({ ...example, schema: 'muse-space/2' }).errors[0].code, 'schema_unsupported')
  assert.ok(validateSpace({ ...example, id: 'Bad_ID' }).errors.some(e => e.code === 'bad_id'))
  assert.ok(validateSpace({ ...example, rev: -1 }).errors.some(e => e.code === 'bad_rev'))
  assert.ok(validateSpace({ ...example, updatedAt: '2026-12-27 12:30' }).errors.some(e => e.code === 'bad_updatedAt'))
  assert.ok(validateSpace({ ...example, ttlSec: 10 }).errors.some(e => e.code === 'bad_ttl'))
})

test('too many components / top-level / card children rejected', () => {
  const many = { ...example, body: Array.from({ length: 25 }, (_, i) => ({ t: 'text', text: '第' + i + '行' })) }
  const r1 = validateSpace(many)
  assert.equal(r1.ok, false)
  assert.ok(r1.errors.some(e => e.code === 'too_many_top_components'))
  const card = { ...example, body: [{ t: 'card', title: 'x', children: Array.from({ length: 13 }, () => ({ t: 'kv', k: 'a', v: 'b' })) }] }
  assert.ok(validateSpace(card).errors.some(e => e.code === 'card_too_many_children'))
  const nested = { ...example, body: [{ t: 'card', title: 'x', children: [{ t: 'card', title: 'y', children: [{ t: 'kv', k: 'a', v: 'b' }] }] }] }
  assert.ok(validateSpace(nested).errors.some(e => e.code === 'nested_card'))
})

test('text >240 chars rejected; long title truncated with warning', () => {
  const longText = { ...example, body: [{ t: 'text', text: '字'.repeat(241) }] }
  const r = validateSpace(longText)
  assert.equal(r.ok, false)
  assert.ok(r.errors.some(e => e.code === 'text_too_long'))
  const longTitle = validateSpace({ ...example, title: '标'.repeat(30) })
  assert.equal(longTitle.ok, true)
  assert.equal(longTitle.space.title.length, 24)
  assert.ok(longTitle.space.title.endsWith('…'))
  assert.ok(longTitle.warnings.some(w => w.code === 'truncated'))
})

test('actions validated: id regex, unique, command whitelist, payload length', () => {
  const dup = { ...example, body: [
    { t: 'button', label: 'A', action: { id: 'same', kind: 'message', payload: 'x' } },
    { t: 'button', label: 'B', action: { id: 'same', kind: 'message', payload: 'y' } }
  ] }
  assert.ok(validateSpace(dup).errors.some(e => e.code === 'duplicate_action_id'))
  const badCmd = { ...example, body: [
    { t: 'button', label: '停服', action: { id: 'stop', kind: 'command', payload: 'rm -rf /' } }
  ] }
  assert.ok(validateSpace(badCmd).errors.some(e => e.code === 'command_not_allowed'))
  const okCmd = { ...example, body: [
    { t: 'button', label: '通知', action: { id: 'notify', kind: 'command', payload: 'band.notify' } }
  ] }
  assert.equal(validateSpace(okCmd).ok, true)
  const longPayload = { ...example, body: [
    { t: 'button', label: '长', action: { id: 'long', kind: 'message', payload: 'x'.repeat(201) } }
  ] }
  assert.ok(validateSpace(longPayload).errors.some(e => e.code === 'bad_action_payload'))
})

test('enums normalized, percent clamped, unknown component downgraded, empty text dropped', () => {
  const input = { ...example, body: [
    { t: 'progress', percent: 150, label: 'CPU', tone: 'weird' },
    { t: 'mystery', foo: 1 },
    { t: 'text', text: '   ' },
    { t: 'toggle', label: '开关', checked: true, action: { id: 'tg', kind: 'message', payload: '切换' }, extra: 1 }
  ] }
  const res = validateSpace(input)
  assert.equal(res.ok, true, JSON.stringify(res.errors))
  assert.equal(res.space.body[0].percent, 100)
  assert.equal(res.space.body[0].tone, 'default')
  assert.equal(res.space.body[1].t, 'text')
  assert.ok(res.space.body[1].text.includes('不支持'))
  assert.equal(res.space.body.length, 3)
  assert.equal(res.space.body[2].extra, undefined)
  assert.ok(res.warnings.some(w => w.code === 'unknown_component'))
})

test('too many buttons / chars / bytes rejected', () => {
  const buttons = { ...example, body: Array.from({ length: 7 }, (_, i) => ({ t: 'button', label: '按钮' + i, action: { id: 'b' + i, kind: 'message', payload: 'x' } })) }
  assert.ok(validateSpace(buttons).errors.some(e => e.code === 'too_many_buttons'))
  const chars = { ...example, body: Array.from({ length: 6 }, (_, i) => ({ t: 'text', text: ('字'.repeat(230) + i) })) }
  assert.ok(validateSpace(chars).errors.some(e => e.code === 'too_many_chars'))
  const big = { ...example, summary: '简'.repeat(120), body: Array.from({ length: 20 }, (_, i) => ({ t: 'row', title: '行标题'.repeat(6), sub: '说明'.repeat(24), value: '值'.repeat(8), action: { id: 'r' + i, kind: 'message', payload: '说明'.repeat(90) } })) }
  const rb = validateSpace(big)
  assert.equal(rb.ok, false)
  assert.ok(rb.errors.some(e => e.code === 'too_large' || e.code === 'too_many_rows' || e.code === 'bad_action_payload' || e.code === 'too_many_chars'))
})

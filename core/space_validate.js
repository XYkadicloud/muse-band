// Phone-side (and band second-pass) validator for "muse-space/1" declarative space JSON.
// Spec: docs/空间JS格式规范.md. Rules shared by phone & band; one source of truth.
// Returns { ok, errors, warnings, space, bytes }.

import { stripUnsupportedEmoji } from './md2fragments.js'

export const SPACE_SCHEMA = 'muse-space/1'
export const TONES = ['default', 'muted', 'accent', 'ok', 'warn', 'bad']
export const SIZES = ['s', 'm', 'l']
export const BUTTON_STYLES = ['primary', 'ghost', 'danger']
export const ACTION_KINDS = ['message', 'command', 'refresh', 'openChat']
export const DEFAULT_COMMAND_WHITELIST = ['band.notify', 'band.show', 'band.ask']

const LIMITS = {
  maxBytes: 8192,
  warnBytes: 4096,
  maxComponents: 40,
  maxTop: 24,
  maxDepth: 2,
  maxCardChildren: 12,
  maxRows: 20,
  maxBars: 8,
  maxButtons: 6,
  maxToggles: 6,
  maxTotalChars: 1200,
  maxTextChars: 240,
  maxActionPayload: 200,
  minTtl: 60,
  maxTtl: 86400,
  defaultTtl: 3600
}

export const LIMITS_EXPORT = LIMITS

const RE_SPACE_ID = /^[a-z0-9][a-z0-9-]{0,63}$/
const RE_ACTION_ID = /^[a-z0-9][a-z0-9-]{0,47}$/
const RE_ISO = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$/

function cleanStr(s, maxLen) {
  let out = String(s == null ? '' : s)
  out = out.replace(/<\/?[a-zA-Z][^>]*>/g, '')
  out = stripUnsupportedEmoji(out)
  out = out.replace(/[\u0000-\u001f\u007f]/g, ' ')
  out = out.replace(/\s+/g, ' ').trim()
  if (maxLen && out.length > maxLen) {
    out = out.slice(0, maxLen - 1) + '…'
    return { value: out, truncated: true }
  }
  return { value: out, truncated: false }
}

function charLen(s) { return (s || '').length }

export function validateSpace(input, opts = {}) {
  const errors = []
  const warnings = []
  const whitelist = opts.commandWhitelist || DEFAULT_COMMAND_WHITELIST
  const err = (code, msg) => errors.push({ code, msg })
  const warn = (code, msg) => warnings.push({ code, msg })

  if (!input || typeof input !== 'object' || Array.isArray(input)) {
    err('bad_json', 'space must be a JSON object')
    return { ok: false, errors, warnings, space: null, bytes: 0 }
  }
  if (typeof input.schema !== 'string' || !/^muse-space\/\d+$/.test(input.schema)) {
    err('bad_schema', 'schema must be muse-space/<major>')
  } else if (input.schema !== SPACE_SCHEMA) {
    err('schema_unsupported', 'unsupported schema major: ' + input.schema)
  }
  if (typeof input.id !== 'string' || !RE_SPACE_ID.test(input.id)) err('bad_id', 'invalid space id')
  if (!Number.isInteger(input.rev) || input.rev < 0) err('bad_rev', 'rev must be a non-negative integer')
  if (opts.prevRev !== undefined && Number.isInteger(input.rev) && input.rev <= opts.prevRev) {
    err('stale_rev', 'rev must be greater than previous rev ' + opts.prevRev)
  }
  if (typeof input.updatedAt !== 'string' || !RE_ISO.test(input.updatedAt)) err('bad_updatedAt', 'updatedAt must be ISO 8601 with timezone')
  if (typeof input.summary !== 'string' || !input.summary.trim()) err('bad_summary', 'summary is required')
  if (input.ttlSec !== undefined) {
    if (!Number.isInteger(input.ttlSec) || input.ttlSec < LIMITS.minTtl || input.ttlSec > LIMITS.maxTtl) {
      err('bad_ttl', 'ttlSec must be an integer in 60..86400')
    }
  }
  if (!Array.isArray(input.body)) err('bad_body', 'body must be an array')

  let title = cleanStr(input.title, 24)
  if (!title.value) err('bad_title', 'title is required')
  if (title.truncated) warn('truncated', 'title truncated to 24 chars')
  let summary = cleanStr(input.summary, 120)
  if (summary.truncated) warn('truncated', 'summary truncated to 120 chars')
  if (!summary.value && !errors.some(e => e.code === 'bad_summary')) err('bad_summary', 'summary is empty after cleaning')

  if (errors.length) return { ok: false, errors, warnings, space: null, bytes: 0 }

  let totalComponents = 0
  let topCount = 0
  let rowCount = 0
  let buttonCount = 0
  let toggleCount = 0
  let totalChars = 0
  const actionIds = {}
  let actionCount = 0

  const text = (val, maxLen, fieldName) => {
    const r = cleanStr(val, maxLen)
    if (r.truncated) warn('truncated', fieldName + ' truncated to ' + maxLen + ' chars')
    return r.value
  }
  const enumVal = (val, allowed, def, fieldName) => {
    if (allowed.indexOf(val) === -1) {
      if (val !== undefined) warn('enum_default', fieldName + ' invalid value, defaulted to ' + def)
      return def
    }
    return val
  }
  const countChars = (s) => { totalChars += charLen(s) }

  const normAction = (a, ctx) => {
    if (!a || typeof a !== 'object' || Array.isArray(a)) {
      err('bad_action', ctx + ': action is required')
      return null
    }
    actionCount++
    if (typeof a.id !== 'string' || !RE_ACTION_ID.test(a.id)) {
      err('bad_action_id', ctx + ': action.id invalid')
      return null
    }
    if (actionIds[a.id]) err('duplicate_action_id', ctx + ': duplicate action.id ' + a.id)
    actionIds[a.id] = true
    const kind = enumVal(a.kind, ACTION_KINDS, 'message', ctx + '.action.kind')
    if (a.kind === undefined) err('bad_action_kind', ctx + ': action.kind required')
    if (typeof a.payload !== 'string' || a.payload.length > LIMITS.maxActionPayload) {
      err('bad_action_payload', ctx + ': action.payload must be string <= 200 chars')
      return null
    }
    const payload = cleanStr(a.payload).value
    if (payload.length > LIMITS.maxActionPayload) {
      err('bad_action_payload', ctx + ': action.payload too long after cleaning')
    }
    if (kind === 'command' && whitelist.indexOf(payload) === -1) {
      err('command_not_allowed', ctx + ': command not in whitelist: ' + payload)
    }
    if (kind !== 'command' && /(https?:\/\/|javascript:|<script)/i.test(payload)) {
      err('bad_action_payload', ctx + ': payload must not contain URL/code')
    }
    const out = { id: a.id, kind, payload }
    if (a.confirm !== undefined) {
      if (typeof a.confirm !== 'boolean') err('bad_confirm', ctx + ': confirm must be boolean')
      else if (a.confirm) out.confirm = true
    }
    return out
  }

  const normComponent = (c, depth, ctx) => {
    if (!c || typeof c !== 'object' || Array.isArray(c)) {
      err('bad_component', ctx + ': component must be an object')
      return null
    }
    totalComponents++
    const t = c.t
    const allowed = {
      heading: ['t', 'text', 'tone'],
      text: ['t', 'text', 'size', 'tone', 'bold', 'align'],
      big: ['t', 'value', 'label', 'tone'],
      kv: ['t', 'k', 'v', 'tone'],
      row: ['t', 'title', 'sub', 'value', 'action', 'tone'],
      progress: ['t', 'percent', 'label', 'valueText', 'tone'],
      bars: ['t', 'items', 'unit'],
      card: ['t', 'title', 'children'],
      divider: ['t'],
      button: ['t', 'label', 'style', 'action'],
      toggle: ['t', 'label', 'checked', 'action']
    }
    if (!allowed[t]) {
      warn('unknown_component', ctx + ': unknown component type ' + t + ', replaced with placeholder')
      return { t: 'text', text: '不支持的组件，请在手机查看', size: 's', tone: 'muted' }
    }
    for (const k of Object.keys(c)) {
      if (allowed[t].indexOf(k) === -1) warn('unknown_prop', ctx + '.' + t + ': unknown prop ' + k + ' dropped')
    }
    const out = { t }
    if (t === 'heading') {
      const v = text(c.text, 24, ctx + '.heading.text')
      if (!v) { err('missing_field', ctx + ': heading.text required'); return null }
      out.text = v; countChars(v)
      out.tone = enumVal(c.tone, TONES, 'default', ctx + '.tone')
    } else if (t === 'text') {
      const v = text(c.text, null, ctx + '.text.text')
      if (!v) { warn('empty_text_dropped', ctx + ': empty text component removed'); totalComponents--; return null }
      if (v.length > LIMITS.maxTextChars) {
        err('text_too_long', ctx + ': text exceeds 240 chars (' + v.length + ')')
        return null
      }
      out.text = v; countChars(v)
      out.size = enumVal(c.size, SIZES, 'm', ctx + '.size')
      out.tone = enumVal(c.tone, TONES, 'default', ctx + '.tone')
      out.bold = !!c.bold
      out.align = enumVal(c.align, ['left', 'center'], 'left', ctx + '.align')
    } else if (t === 'big') {
      const val = text(c.value, 12, ctx + '.big.value')
      if (!val) { err('missing_field', ctx + ': big.value required'); return null }
      out.value = val; countChars(val)
      if (c.label !== undefined) { out.label = text(c.label, 16, ctx + '.big.label'); countChars(out.label) }
      out.tone = enumVal(c.tone, TONES, 'default', ctx + '.tone')
    } else if (t === 'kv') {
      const k = text(c.k, 12, ctx + '.kv.k')
      const v = text(c.v, 40, ctx + '.kv.v')
      if (!k || !v) { err('missing_field', ctx + ': kv.k/v required'); return null }
      out.k = k; out.v = v; countChars(k); countChars(v)
      out.tone = enumVal(c.tone, TONES, 'default', ctx + '.tone')
    } else if (t === 'row') {
      rowCount++
      const title = text(c.title, 24, ctx + '.row.title')
      if (!title) { err('missing_field', ctx + ': row.title required'); return null }
      out.title = title; countChars(title)
      if (c.sub !== undefined) { out.sub = text(c.sub, 48, ctx + '.row.sub'); countChars(out.sub) }
      if (c.value !== undefined) { out.value = text(c.value, 16, ctx + '.row.value'); countChars(out.value) }
      if (c.action !== undefined) out.action = normAction(c.action, ctx + '.row')
      out.tone = enumVal(c.tone, TONES, 'default', ctx + '.tone')
    } else if (t === 'progress') {
      let pct = Number(c.percent)
      if (!Number.isFinite(pct)) { err('bad_percent', ctx + ': progress.percent must be number'); pct = 0 }
      pct = Math.max(0, Math.min(100, Math.round(pct)))
      out.percent = pct
      if (c.label !== undefined) { out.label = text(c.label, 24, ctx + '.progress.label'); countChars(out.label) }
      if (c.valueText !== undefined) { out.valueText = text(c.valueText, 16, ctx + '.progress.valueText'); countChars(out.valueText) }
      out.tone = enumVal(c.tone, TONES, 'default', ctx + '.tone')
    } else if (t === 'bars') {
      if (!Array.isArray(c.items) || c.items.length === 0) { err('bad_bars', ctx + ': bars.items must be non-empty array'); return null }
      if (c.items.length > LIMITS.maxBars) { err('bars_too_many', ctx + ': bars exceeds 8 rows'); return null }
      out.items = []
      for (const it of c.items) {
        if (!it || typeof it !== 'object') { err('bad_bars_item', ctx + ': bars item must be object'); return null }
        const label = text(it.label, 8, ctx + '.bars.label')
        const value = Number(it.value)
        if (!label || !Number.isFinite(value)) { err('bad_bars_item', ctx + ': bars item needs label and numeric value'); return null }
        const item = { label, value }; countChars(label)
        if (it.max !== undefined) {
          const mx = Number(it.max)
          if (!Number.isFinite(mx) || mx <= 0) { err('bad_bars_item', ctx + ': bars max must be > 0'); return null }
          item.max = mx
        }
        out.items.push(item)
      }
      if (c.unit !== undefined) out.unit = text(c.unit, 8, ctx + '.bars.unit')
    } else if (t === 'card') {
      if (depth >= 1) { err('nested_card', ctx + ': card cannot be nested'); return null }
      if (c.title !== undefined) { out.title = text(c.title, 24, ctx + '.card.title'); countChars(out.title) }
      if (!Array.isArray(c.children) || c.children.length === 0) { err('bad_card', ctx + ': card.children required'); return null }
      if (c.children.length > LIMITS.maxCardChildren) { err('card_too_many_children', ctx + ': card children exceeds 12'); return null }
      out.children = []
      for (let i = 0; i < c.children.length; i++) {
        const child = c.children[i]
        if (child && child.t === 'card') { err('nested_card', ctx + ': card cannot contain card'); continue }
        const n = normComponent(child, depth + 1, ctx + '.card[' + i + ']')
        if (n) out.children.push(n)
      }
    } else if (t === 'divider') {
      // no fields
    } else if (t === 'button') {
      buttonCount++
      const label = text(c.label, 12, ctx + '.button.label')
      if (!label) { err('missing_field', ctx + ': button.label required'); return null }
      out.label = label; countChars(label)
      out.style = enumVal(c.style, BUTTON_STYLES, 'ghost', ctx + '.button.style')
      out.action = normAction(c.action, ctx + '.button')
      if (!out.action) return null
    } else if (t === 'toggle') {
      toggleCount++
      const label = text(c.label, 24, ctx + '.toggle.label')
      if (!label) { err('missing_field', ctx + ': toggle.label required'); return null }
      if (typeof c.checked !== 'boolean') { err('bad_checked', ctx + ': toggle.checked must be boolean'); return null }
      out.label = label; countChars(label)
      out.checked = c.checked
      out.action = normAction(c.action, ctx + '.toggle')
      if (!out.action) return null
    }
    return out
  }

  const body = []
  topCount = input.body.length
  if (topCount > LIMITS.maxTop) err('too_many_top_components', 'top-level components exceed 24 (' + topCount + ')')
  for (let i = 0; i < input.body.length; i++) {
    const n = normComponent(input.body[i], 0, 'body[' + i + ']')
    if (n) body.push(n)
  }

  if (totalComponents > LIMITS.maxComponents) err('too_many_components', 'total components exceed 40 (' + totalComponents + ')')
  if (rowCount > LIMITS.maxRows) err('too_many_rows', 'row count exceeds 20 (' + rowCount + ')')
  if (buttonCount > LIMITS.maxButtons) err('too_many_buttons', 'button count exceeds 6 (' + buttonCount + ')')
  if (toggleCount > LIMITS.maxToggles) err('too_many_toggles', 'toggle count exceeds 6 (' + toggleCount + ')')
  if (totalChars > LIMITS.maxTotalChars) err('too_many_chars', 'visible text exceeds 1200 chars (' + totalChars + ')')

  const space = {
    schema: SPACE_SCHEMA,
    id: input.id,
    rev: input.rev,
    title: title.value,
    updatedAt: input.updatedAt,
    ttlSec: input.ttlSec === undefined ? LIMITS.defaultTtl : input.ttlSec,
    summary: summary.value,
    body
  }
  const bytes = JSON.stringify(space).length
  if (bytes > LIMITS.maxBytes) err('too_large', 'compact JSON exceeds 8192 bytes (' + bytes + ')')
  else if (bytes > LIMITS.warnBytes) warn('large', 'compact JSON exceeds recommended 4096 bytes (' + bytes + ')')

  return { ok: errors.length === 0, errors, warnings, space: errors.length ? null : space, bytes }
}

export function compactSpace(space) {
  return JSON.stringify(space)
}

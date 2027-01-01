# -*- coding: utf-8 -*-
"""Validator for "muse-space/1" declarative space JSON (mirror of core/space_validate.js)."""

from __future__ import annotations

import json
import math
import re

from .preprocess import stripUnsupportedEmoji

SPACE_SCHEMA = 'muse-space/1'
TONES = ['default', 'muted', 'accent', 'ok', 'warn', 'bad']
SIZES = ['s', 'm', 'l']
BUTTON_STYLES = ['primary', 'ghost', 'danger']
ACTION_KINDS = ['message', 'command', 'refresh', 'openChat']
DEFAULT_COMMAND_WHITELIST = ['band.notify', 'band.show', 'band.ask']

LIMITS = {
    'maxBytes': 8192,
    'warnBytes': 4096,
    'maxComponents': 40,
    'maxTop': 24,
    'maxDepth': 2,
    'maxCardChildren': 12,
    'maxRows': 20,
    'maxBars': 8,
    'maxButtons': 6,
    'maxToggles': 6,
    'maxTotalChars': 1200,
    'maxTextChars': 240,
    'maxActionPayload': 200,
    'minTtl': 60,
    'maxTtl': 86400,
    'defaultTtl': 3600,
}
LIMITS_EXPORT = LIMITS

_RE_SPACE_ID = re.compile(r'^[a-z0-9][a-z0-9-]{0,63}$')
_RE_ACTION_ID = re.compile(r'^[a-z0-9][a-z0-9-]{0,47}$')
_RE_ISO = re.compile(r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$')
_RE_HTML = re.compile(r'</?[a-zA-Z][^>]*>')
_RE_CONTROL = re.compile(r'[\u0000-\u001f\u007f]')
_RE_SPACE = re.compile(r'\s+')
_RE_URL = re.compile(r'(https?:\/\/|javascript:|<script)', re.I)

_MISSING = object()


def _is_integer(v):
    if isinstance(v, bool):
        return False
    if isinstance(v, int):
        return True
    if isinstance(v, float):
        return math.isfinite(v) and v.is_integer()
    return False


def _js_str(s):
    if s is None:
        return ''
    if s is True:
        return 'true'
    if s is False:
        return 'false'
    return str(s)


def _js_number(v):
    if v is _MISSING:
        return float('nan')
    if v is None:
        return 0
    if isinstance(v, bool):
        return 1 if v else 0
    if isinstance(v, (int, float)):
        f = float(v)
        if math.isfinite(f) and f.is_integer():
            return int(f)
        return v
    if isinstance(v, str):
        s = v.strip()
        if s == '':
            return 0
        try:
            f = float(s)
        except ValueError:
            return float('nan')
        if math.isfinite(f) and f.is_integer():
            return int(f)
        return f
    return float('nan')


def cleanStr(s, maxLen=None):
    out = _js_str(s)
    out = _RE_HTML.sub('', out)
    out = stripUnsupportedEmoji(out)
    out = _RE_CONTROL.sub(' ', out)
    out = _RE_SPACE.sub(' ', out).strip()
    if maxLen and len(out) > maxLen:
        out = out[:maxLen - 1] + '…'
        return {'value': out, 'truncated': True}
    return {'value': out, 'truncated': False}


def _char_len(s):
    return len(s or '')


def validateSpace(input, opts=None):
    opts = opts or {}
    errors = []
    warnings = []
    whitelist = opts.get('commandWhitelist') or DEFAULT_COMMAND_WHITELIST

    def err(code, msg):
        errors.append({'code': code, 'msg': msg})

    def warn(code, msg):
        warnings.append({'code': code, 'msg': msg})

    if not isinstance(input, dict):
        err('bad_json', 'space must be a JSON object')
        return {'ok': False, 'errors': errors, 'warnings': warnings, 'space': None, 'bytes': 0}
    schema = input.get('schema')
    if not isinstance(schema, str) or not re.match(r'^muse-space/\d+$', schema):
        err('bad_schema', 'schema must be muse-space/<major>')
    elif schema != SPACE_SCHEMA:
        err('schema_unsupported', 'unsupported schema major: ' + schema)
    space_id = input.get('id')
    if not isinstance(space_id, str) or not _RE_SPACE_ID.fullmatch(space_id):
        err('bad_id', 'invalid space id')
    rev = input.get('rev')
    if not _is_integer(rev) or rev < 0:
        err('bad_rev', 'rev must be a non-negative integer')
    if opts.get('prevRev') is not None and _is_integer(rev) and rev <= opts['prevRev']:
        err('stale_rev', 'rev must be greater than previous rev ' + str(opts['prevRev']))
    updated_at = input.get('updatedAt')
    if not isinstance(updated_at, str) or not _RE_ISO.match(updated_at):
        err('bad_updatedAt', 'updatedAt must be ISO 8601 with timezone')
    summary_raw = input.get('summary')
    if not isinstance(summary_raw, str) or not summary_raw.strip():
        err('bad_summary', 'summary is required')
    if 'ttlSec' in input:
        ttl = input['ttlSec']
        if not _is_integer(ttl) or ttl < LIMITS['minTtl'] or ttl > LIMITS['maxTtl']:
            err('bad_ttl', 'ttlSec must be an integer in 60..86400')
    body_raw = input.get('body')
    if not isinstance(body_raw, list):
        err('bad_body', 'body must be an array')

    title = cleanStr(input.get('title'), 24)
    if not title['value']:
        err('bad_title', 'title is required')
    if title['truncated']:
        warn('truncated', 'title truncated to 24 chars')
    summary = cleanStr(input.get('summary'), 120)
    if summary['truncated']:
        warn('truncated', 'summary truncated to 120 chars')
    if not summary['value'] and not any(e['code'] == 'bad_summary' for e in errors):
        err('bad_summary', 'summary is empty after cleaning')

    if errors:
        return {'ok': False, 'errors': errors, 'warnings': warnings, 'space': None, 'bytes': 0}

    state = {
        'totalComponents': 0,
        'topCount': 0,
        'rowCount': 0,
        'buttonCount': 0,
        'toggleCount': 0,
        'totalChars': 0,
        'actionIds': {},
        'actionCount': 0,
    }

    def text(val, max_len, field_name):
        r = cleanStr(val, max_len)
        if r['truncated']:
            warn('truncated', field_name + ' truncated to ' + str(max_len) + ' chars')
        return r['value']

    def enum_val(val, allowed, default, field_name):
        if val not in allowed:
            if val is not _MISSING:
                warn('enum_default', field_name + ' invalid value, defaulted to ' + str(default))
            return default
        return val

    def count_chars(s):
        state['totalChars'] += _char_len(s)

    def norm_action(a, ctx):
        if not isinstance(a, dict):
            err('bad_action', ctx + ': action is required')
            return None
        state['actionCount'] += 1
        aid = a.get('id')
        if not isinstance(aid, str) or not _RE_ACTION_ID.fullmatch(aid):
            err('bad_action_id', ctx + ': action.id invalid')
            return None
        if state['actionIds'].get(aid):
            err('duplicate_action_id', ctx + ': duplicate action.id ' + aid)
        state['actionIds'][aid] = True
        kind = enum_val(a.get('kind', _MISSING), ACTION_KINDS, 'message', ctx + '.action.kind')
        if a.get('kind', _MISSING) is _MISSING:
            err('bad_action_kind', ctx + ': action.kind required')
        payload_raw = a.get('payload')
        if not isinstance(payload_raw, str) or len(payload_raw) > LIMITS['maxActionPayload']:
            err('bad_action_payload', ctx + ': action.payload must be string <= 200 chars')
            return None
        payload = cleanStr(payload_raw)['value']
        if len(payload) > LIMITS['maxActionPayload']:
            err('bad_action_payload', ctx + ': action.payload too long after cleaning')
        if kind == 'command' and payload not in whitelist:
            err('command_not_allowed', ctx + ': command not in whitelist: ' + payload)
        if kind != 'command' and _RE_URL.search(payload):
            err('bad_action_payload', ctx + ': payload must not contain URL/code')
        out = {'id': aid, 'kind': kind, 'payload': payload}
        if 'confirm' in a:
            confirm = a['confirm']
            if not isinstance(confirm, bool):
                err('bad_confirm', ctx + ': confirm must be boolean')
            elif confirm:
                out['confirm'] = True
        return out

    allowed_props = {
        'heading': ['t', 'text', 'tone'],
        'text': ['t', 'text', 'size', 'tone', 'bold', 'align'],
        'big': ['t', 'value', 'label', 'tone'],
        'kv': ['t', 'k', 'v', 'tone'],
        'row': ['t', 'title', 'sub', 'value', 'action', 'tone'],
        'progress': ['t', 'percent', 'label', 'valueText', 'tone'],
        'bars': ['t', 'items', 'unit'],
        'card': ['t', 'title', 'children'],
        'divider': ['t'],
        'button': ['t', 'label', 'style', 'action'],
        'toggle': ['t', 'label', 'checked', 'action'],
    }

    def norm_component(c, depth, ctx):
        if not isinstance(c, dict):
            err('bad_component', ctx + ': component must be an object')
            return None
        state['totalComponents'] += 1
        t = c.get('t')
        if not isinstance(t, str) or t not in allowed_props:
            warn('unknown_component', ctx + ': unknown component type ' + _js_str(t) + ', replaced with placeholder')
            return {'t': 'text', 'text': '不支持的组件，请在手机查看', 'size': 's', 'tone': 'muted'}
        for k in c.keys():
            if k not in allowed_props[t]:
                warn('unknown_prop', ctx + '.' + t + ': unknown prop ' + str(k) + ' dropped')
        out = {'t': t}
        if t == 'heading':
            v = text(c.get('text'), 24, ctx + '.heading.text')
            if not v:
                err('missing_field', ctx + ': heading.text required')
                return None
            out['text'] = v
            count_chars(v)
            out['tone'] = enum_val(c.get('tone', _MISSING), TONES, 'default', ctx + '.tone')
        elif t == 'text':
            v = text(c.get('text'), None, ctx + '.text.text')
            if not v:
                warn('empty_text_dropped', ctx + ': empty text component removed')
                state['totalComponents'] -= 1
                return None
            if len(v) > LIMITS['maxTextChars']:
                err('text_too_long', ctx + ': text exceeds 240 chars (' + str(len(v)) + ')')
                return None
            out['text'] = v
            count_chars(v)
            out['size'] = enum_val(c.get('size', _MISSING), SIZES, 'm', ctx + '.size')
            out['tone'] = enum_val(c.get('tone', _MISSING), TONES, 'default', ctx + '.tone')
            out['bold'] = bool(c.get('bold'))
            out['align'] = enum_val(c.get('align', _MISSING), ['left', 'center'], 'left', ctx + '.align')
        elif t == 'big':
            val = text(c.get('value'), 12, ctx + '.big.value')
            if not val:
                err('missing_field', ctx + ': big.value required')
                return None
            out['value'] = val
            count_chars(val)
            if 'label' in c:
                out['label'] = text(c.get('label'), 16, ctx + '.big.label')
                count_chars(out['label'])
            out['tone'] = enum_val(c.get('tone', _MISSING), TONES, 'default', ctx + '.tone')
        elif t == 'kv':
            k = text(c.get('k'), 12, ctx + '.kv.k')
            v = text(c.get('v'), 40, ctx + '.kv.v')
            if not k or not v:
                err('missing_field', ctx + ': kv.k/v required')
                return None
            out['k'] = k
            out['v'] = v
            count_chars(k)
            count_chars(v)
            out['tone'] = enum_val(c.get('tone', _MISSING), TONES, 'default', ctx + '.tone')
        elif t == 'row':
            state['rowCount'] += 1
            title_v = text(c.get('title'), 24, ctx + '.row.title')
            if not title_v:
                err('missing_field', ctx + ': row.title required')
                return None
            out['title'] = title_v
            count_chars(title_v)
            if 'sub' in c:
                out['sub'] = text(c.get('sub'), 48, ctx + '.row.sub')
                count_chars(out['sub'])
            if 'value' in c:
                out['value'] = text(c.get('value'), 16, ctx + '.row.value')
                count_chars(out['value'])
            if 'action' in c:
                out['action'] = norm_action(c.get('action'), ctx + '.row')
            out['tone'] = enum_val(c.get('tone', _MISSING), TONES, 'default', ctx + '.tone')
        elif t == 'progress':
            pct = _js_number(c.get('percent', _MISSING))
            if not (isinstance(pct, (int, float)) and math.isfinite(pct)):
                err('bad_percent', ctx + ': progress.percent must be number')
                pct = 0
            pct = max(0, min(100, int(math.floor(pct + 0.5))))
            out['percent'] = pct
            if 'label' in c:
                out['label'] = text(c.get('label'), 24, ctx + '.progress.label')
                count_chars(out['label'])
            if 'valueText' in c:
                out['valueText'] = text(c.get('valueText'), 16, ctx + '.progress.valueText')
                count_chars(out['valueText'])
            out['tone'] = enum_val(c.get('tone', _MISSING), TONES, 'default', ctx + '.tone')
        elif t == 'bars':
            items_raw = c.get('items')
            if not isinstance(items_raw, list) or len(items_raw) == 0:
                err('bad_bars', ctx + ': bars.items must be non-empty array')
                return None
            if len(items_raw) > LIMITS['maxBars']:
                err('bars_too_many', ctx + ': bars exceeds 8 rows')
                return None
            out['items'] = []
            for it in items_raw:
                if not isinstance(it, dict):
                    err('bad_bars_item', ctx + ': bars item must be object')
                    return None
                label = text(it.get('label'), 8, ctx + '.bars.label')
                value = _js_number(it.get('value', _MISSING))
                if not label or not (isinstance(value, (int, float)) and math.isfinite(value)):
                    err('bad_bars_item', ctx + ': bars item needs label and numeric value')
                    return None
                item = {'label': label, 'value': value}
                count_chars(label)
                if 'max' in it:
                    mx = _js_number(it.get('max'))
                    if not (isinstance(mx, (int, float)) and math.isfinite(mx)) or mx <= 0:
                        err('bad_bars_item', ctx + ': bars max must be > 0')
                        return None
                    item['max'] = mx
                out['items'].append(item)
            if 'unit' in c:
                out['unit'] = text(c.get('unit'), 8, ctx + '.bars.unit')
        elif t == 'card':
            if depth >= 1:
                err('nested_card', ctx + ': card cannot be nested')
                return None
            if 'title' in c:
                out['title'] = text(c.get('title'), 24, ctx + '.card.title')
                count_chars(out['title'])
            children = c.get('children')
            if not isinstance(children, list) or len(children) == 0:
                err('bad_card', ctx + ': card.children required')
                return None
            if len(children) > LIMITS['maxCardChildren']:
                err('card_too_many_children', ctx + ': card children exceeds 12')
                return None
            out['children'] = []
            for i, child in enumerate(children):
                if isinstance(child, dict) and child.get('t') == 'card':
                    err('nested_card', ctx + ': card cannot contain card')
                    continue
                n = norm_component(child, depth + 1, ctx + '.card[' + str(i) + ']')
                if n:
                    out['children'].append(n)
        elif t == 'divider':
            pass
        elif t == 'button':
            state['buttonCount'] += 1
            label = text(c.get('label'), 12, ctx + '.button.label')
            if not label:
                err('missing_field', ctx + ': button.label required')
                return None
            out['label'] = label
            count_chars(label)
            out['style'] = enum_val(c.get('style', _MISSING), BUTTON_STYLES, 'ghost', ctx + '.button.style')
            out['action'] = norm_action(c.get('action'), ctx + '.button')
            if not out['action']:
                return None
        elif t == 'toggle':
            state['toggleCount'] += 1
            label = text(c.get('label'), 24, ctx + '.toggle.label')
            if not label:
                err('missing_field', ctx + ': toggle.label required')
                return None
            if not isinstance(c.get('checked'), bool):
                err('bad_checked', ctx + ': toggle.checked must be boolean')
                return None
            out['label'] = label
            count_chars(label)
            out['checked'] = c['checked']
            out['action'] = norm_action(c.get('action'), ctx + '.toggle')
            if not out['action']:
                return None
        return out

    body = []
    state['topCount'] = len(body_raw)
    if state['topCount'] > LIMITS['maxTop']:
        err('too_many_top_components', 'top-level components exceed 24 (' + str(state['topCount']) + ')')
    for i, item in enumerate(body_raw):
        n = norm_component(item, 0, 'body[' + str(i) + ']')
        if n:
            body.append(n)

    if state['totalComponents'] > LIMITS['maxComponents']:
        err('too_many_components', 'total components exceed 40 (' + str(state['totalComponents']) + ')')
    if state['rowCount'] > LIMITS['maxRows']:
        err('too_many_rows', 'row count exceeds 20 (' + str(state['rowCount']) + ')')
    if state['buttonCount'] > LIMITS['maxButtons']:
        err('too_many_buttons', 'button count exceeds 6 (' + str(state['buttonCount']) + ')')
    if state['toggleCount'] > LIMITS['maxToggles']:
        err('too_many_toggles', 'toggle count exceeds 6 (' + str(state['toggleCount']) + ')')
    if state['totalChars'] > LIMITS['maxTotalChars']:
        err('too_many_chars', 'visible text exceeds 1200 chars (' + str(state['totalChars']) + ')')

    space = {
        'schema': SPACE_SCHEMA,
        'id': input.get('id'),
        'rev': input.get('rev'),
        'title': title['value'],
        'updatedAt': input.get('updatedAt'),
        'ttlSec': input['ttlSec'] if 'ttlSec' in input else LIMITS['defaultTtl'],
        'summary': summary['value'],
        'body': body,
    }
    compact = compactSpace(space)
    nbytes = len(compact)
    if nbytes > LIMITS['maxBytes']:
        err('too_large', 'compact JSON exceeds 8192 bytes (' + str(nbytes) + ')')
    elif nbytes > LIMITS['warnBytes']:
        warn('large', 'compact JSON exceeds recommended 4096 bytes (' + str(nbytes) + ')')

    return {
        'ok': len(errors) == 0,
        'errors': errors,
        'warnings': warnings,
        'space': None if errors else space,
        'bytes': nbytes,
    }


def compactSpace(space):
    return json.dumps(space, ensure_ascii=False, separators=(',', ':'))


validate_space = validateSpace

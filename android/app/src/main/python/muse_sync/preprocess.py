# -*- coding: utf-8 -*-
"""Phone-side Markdown preprocessor: Markdown -> render fragments (protocol v1).

Semantics mirror core/md2fragments.js. The band only renders these fragments;
all heavy parsing happens on the phone.
"""

from __future__ import annotations

import math
import re
import time

DEFAULT_MAX_SEGMENT_CHARS = 400
FRAGMENT_TYPES = ['p', 'h', 'li', 'quote', 'hr', 'code', 'img', 'file', 'card', 'options']

_EMOJI_PICT_RE = re.compile(
    '[\U0001F000-\U0001FAFF\U0001F1E6-\U0001F1FF\u2600-\u26FF\u2700-\u27BF\uFE0F\u200D\u20E3]'
)
_EMOJI_RE = re.compile(
    '[\U0001F000-\U0001FAFF\U0001F1E6-\U0001F1FF\u2600-\u26FF\u2700-\u27BF'
    '\uFE0F\u200D\u20E3\u2190-\u21FF\u2B00-\u2BFF]'
)
_KEEP_SYMBOLS = {'\u2605', '\u2606', '\u2713', '\u2714', '\u2715', '\u2716'}
_CONTROL_RE = re.compile('[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F]')
_HTML_RE = re.compile(r'</?[a-zA-Z][^>]*>')


def stripUnsupportedEmoji(s, opts=None):
    if not isinstance(s, str):
        return ''
    out = s
    if opts is None or opts.get('stripEmoji') is not False:
        out = _EMOJI_PICT_RE.sub(lambda m: m.group(0) if m.group(0) in _KEEP_SYMBOLS else '', out)
        if opts and opts.get('stripSymbols'):
            out = _EMOJI_RE.sub(lambda m: m.group(0) if m.group(0) in _KEEP_SYMBOLS else '', out)
    out = _CONTROL_RE.sub('', out)
    return out


def _stripHtml(s):
    return _HTML_RE.sub('', s)


def _cleanText(s, opts=None):
    return stripUnsupportedEmoji(_stripHtml(s), opts)


def _normalizeNewlines(s):
    if s is None:
        s = ''
    s = str(s)
    return s.replace('\r\n', '\n').replace('\r', '\n')


def parseInline(text, opts=None):
    s = _cleanText(text, opts)
    runs = []
    buf = []

    def flush():
        if buf:
            runs.append({'t': 'text', 's': ''.join(buf)})
            del buf[:]

    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == '\\' and i + 1 < n:
            buf.append(s[i + 1])
            i += 2
            continue
        if ch == '`':
            end = s.find('`', i + 1)
            if end > i:
                flush()
                code = s[i + 1:end]
                if code:
                    runs.append({'t': 'code', 's': code})
                i = end + 1
                continue
        if ch == '[':
            close = s.find(']', i + 1)
            if close > i and close + 1 < n and s[close + 1] == '(':
                end_paren = s.find(')', close + 2)
                if end_paren > close:
                    flush()
                    label = s[i + 1:close]
                    if label:
                        runs.append({'t': 'link', 's': label})
                    i = end_paren + 1
                    continue
        if ch == '*' or ch == '_':
            strong = s[i:i + 2] == ch + ch
            marker = ch + ch if strong else ch
            end = s.find(marker, i + len(marker))
            if end > i + len(marker) - 1 and end > i:
                inner = s[i + len(marker):end]
                if inner and not re.match(r'\s', inner[0]) and not re.match(r'\s', inner[-1]):
                    flush()
                    runs.append({'t': 'b' if strong else 'i', 's': inner})
                    i = end + len(marker)
                    continue
        if ch == '~' and s[i:i + 2] == '~~':
            end = s.find('~~', i + 2)
            if end > i + 2:
                flush()
                runs.append({'t': 'text', 's': s[i + 2:end]})
                i = end + 2
                continue
        buf.append(ch)
        i += 1
    flush()
    cleaned = []
    for r in runs:
        cleaned.append({'t': r['t'], 's': re.sub(r'[ \t]+', ' ', r['s'])})
    cleaned = [r for r in cleaned if len(r['s']) > 0]
    if cleaned:
        cleaned[0]['s'] = re.sub(r'^ +', '', cleaned[0]['s'])
        cleaned[-1]['s'] = re.sub(r' +$', '', cleaned[-1]['s'])
    return [r for r in cleaned if len(r['s']) > 0]


def runsLength(runs):
    n = 0
    for r in runs:
        n += len(r.get('s') or '')
    return n


_SENTENCE_END = set(['。', '！', '？', '；', '.', '!', '?', ';', '，', ',', ' ', '\n'])


def splitRuns(runs, maxChars=None):
    max_chars = maxChars or DEFAULT_MAX_SEGMENT_CHARS
    total = runsLength(runs)
    if total <= max_chars:
        return [runs]
    chars = []
    for r in runs:
        for ch in r.get('s') or '':
            chars.append({'t': r['t'], 'ch': ch})
    pieces = []
    start = 0
    while start < len(chars):
        end = min(len(chars), start + max_chars)
        if end < len(chars):
            cut = -1
            min_cut = max(start + int(math.floor(max_chars * 0.5)), end - 80)
            for j in range(end, min_cut, -1):
                if chars[j - 1]['ch'] in _SENTENCE_END:
                    cut = j
                    break
            if cut > start:
                end = cut
        piece = []
        cur = None
        for k in range(start, end):
            c = chars[k]
            if cur is None or cur['t'] != c['t']:
                if cur is not None:
                    piece.append(cur)
                cur = {'t': c['t'], 's': ''}
            cur['s'] += c['ch']
        if cur is not None:
            piece.append(cur)
        if piece:
            piece[0]['s'] = re.sub(r'^\s+', '', piece[0]['s'])
            piece[-1]['s'] = re.sub(r'\s+$', '', piece[-1]['s'])
        filtered = [r for r in piece if len(r['s']) > 0]
        if filtered:
            pieces.append(filtered)
        start = end
    return pieces


def _isTableLine(line):
    return bool(re.match(r'^\s*\|.*\|\s*$', line)) or (
        bool(re.match(r'^\s*\|', line)) and len(line.split('|')) >= 2
    )


def _isTableSeparator(line):
    return bool(re.match(r'^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$', line)) or (
        bool(re.match(r'^\s*\|[\s:|-]+\|\s*$', line)) and ('-' in line)
    )


def parseMarkdown(markdown, opts=None):
    opts = opts or {}
    max_chars = opts.get('maxSegmentChars') or DEFAULT_MAX_SEGMENT_CHARS
    src = _normalizeNewlines(markdown)
    lines = src.split('\n')
    fragments = []
    code_blocks = {}
    code_seq = 0
    img_seq = 0
    file_seq = 0
    card_seq = 0
    opt_seq = 0
    table_notice_pending = False

    def prefix_or(default):
        return opts.get('idPrefix') or default

    def push_p(runs):
        for piece in splitRuns(runs, max_chars):
            if piece:
                fragments.append({'t': 'p', 'runs': piece})

    i = 0
    while i < len(lines):
        line = lines[i]
        trimmed = line.strip()
        if not trimmed:
            i += 1
            continue

        fence = re.match(r'^```(\S*)', trimmed)
        if fence:
            lang = _cleanText(fence.group(1) or '', opts).strip()
            body = []
            i += 1
            while i < len(lines) and not re.match(r'^\s*```\s*$', lines[i]):
                body.append(lines[i])
                i += 1
            if i < len(lines):
                i += 1
            content = '\n'.join(body)
            code_seq += 1
            cid = prefix_or('code') + '-' + str(code_seq)
            code_blocks[cid] = content
            fragments.append({
                't': 'code',
                'id': cid,
                'lang': lang or 'text',
                'lines': len(content.split('\n')) if content else 0,
                'chars': len(content),
            })
            continue

        card_m = re.match(r'^:::card\s+(.+)$', trimmed)
        if card_m:
            card_seq += 1
            fragments.append({
                't': 'card',
                'id': prefix_or('m') + '-card-' + str(card_seq),
                'title': _cleanText(card_m.group(1), opts).strip(),
            })
            i += 1
            continue

        if _isTableLine(line) and i + 1 < len(lines) and _isTableSeparator(lines[i + 1]):
            i += 2
            while i < len(lines) and _isTableLine(lines[i]):
                i += 1
            if not table_notice_pending:
                fragments.append({'t': 'p', 'runs': [{'t': 'text', 's': '（表格已省略，请在手机端查看）'}]})
                table_notice_pending = True
            continue

        if re.match(r'^\s*([-*_])\s*\1\s*\1[\s\-*_]*$', line) and re.sub(r'[\s\-*_]', '', trimmed) == '':
            fragments.append({'t': 'hr'})
            i += 1
            continue

        h_m = re.match(r'^(#{1,6})\s+(.+?)\s*#*\s*$', trimmed)
        if h_m:
            level = min(3, len(h_m.group(1)))
            runs = parseInline(h_m.group(2), opts)
            if runsLength(runs) > max_chars:
                for piece in splitRuns(runs, max_chars):
                    fragments.append({'t': 'h', 'level': level, 'runs': piece})
            elif runs:
                fragments.append({'t': 'h', 'level': level, 'runs': runs})
            i += 1
            continue

        if re.match(r'^\s*>\s?', line):
            buf = []
            while i < len(lines) and re.match(r'^\s*>\s?', lines[i]):
                buf.append(re.sub(r'^\s*>\s?', '', lines[i], count=1))
                i += 1
            runs = parseInline('\n'.join(buf), opts)
            if runsLength(runs) > max_chars:
                for piece in splitRuns(runs, max_chars):
                    fragments.append({'t': 'quote', 'runs': piece})
            elif runs:
                fragments.append({'t': 'quote', 'runs': runs})
            continue

        ul_m = re.match(r'^\s*[-*+]\s+(.*)$', line)
        ol_m = re.match(r'^\s*(\d+)[.)]\s+(.*)$', line)
        if ul_m or ol_m:
            ordered = bool(ol_m)
            content = ol_m.group(2) if ordered else ul_m.group(1)
            img_only = re.match(r'^!\[([^\]]*)\]\(([^)]+)\)$', content.strip())
            if img_only:
                img_seq += 1
                fragments.append({
                    't': 'img',
                    'id': prefix_or('m') + '-img-' + str(img_seq),
                    'alt': _cleanText(img_only.group(1), opts) or '图片',
                    'w': 0,
                    'h': 0,
                })
            else:
                runs = parseInline(content, opts)
                if ordered:
                    num = int(ol_m.group(1))
                    for piece in splitRuns(runs, max_chars):
                        fragments.append({'t': 'li', 'ordered': True, 'n': num, 'runs': piece})
                else:
                    for piece in splitRuns(runs, max_chars):
                        fragments.append({'t': 'li', 'ordered': False, 'runs': piece})
            i += 1
            continue

        img_m = re.match(r'^!\[([^\]]*)\]\(([^)]+)\)$', trimmed)
        if img_m:
            img_seq += 1
            fragments.append({
                't': 'img',
                'id': prefix_or('m') + '-img-' + str(img_seq),
                'alt': _cleanText(img_m.group(1), opts) or '图片',
                'w': 0,
                'h': 0,
            })
            i += 1
            continue

        para_lines = []
        while i < len(lines):
            l = lines[i]
            t = l.strip()
            if not t:
                break
            if re.match(r'^```', t) or re.match(r'^#{1,6}\s', t) or re.match(r'^:::card\s', t) or re.match(r'^>\s?', l):
                break
            if re.match(r'^\s*([-*+]|\d+[.)])\s+', l):
                break
            if re.match(r'^\s*([-*_])\s*\1\s*\1', l):
                break
            if _isTableLine(l) and i + 1 < len(lines) and _isTableSeparator(lines[i + 1]):
                break
            para_lines.append(l)
            i += 1
        if para_lines:
            joined = '\n'.join(para_lines)
            runs = parseInline(joined, opts)
            push_p(runs)

    attachments = opts.get('attachments')
    if isinstance(attachments, list):
        for att in attachments:
            if att is None or att is False:
                continue
            if not isinstance(att, dict):
                continue
            if att.get('type') == 'image' or att.get('t') == 'img':
                img_seq += 1
                fragments.append({
                    't': 'img',
                    'id': att.get('id') or (prefix_or('m') + '-img-' + str(img_seq)),
                    'alt': _cleanText(att.get('alt') or '图片', opts),
                    'w': att.get('w') or 0,
                    'h': att.get('h') or 0,
                })
            elif att.get('type') == 'file' or att.get('t') == 'file':
                file_seq += 1
                name = _cleanText(att.get('name') or '附件', opts)
                is_md = bool(re.search(r'\.(md|markdown|txt)$', name, re.I)) or att.get('md') is True
                fragments.append({
                    't': 'file',
                    'id': att.get('id') or (prefix_or('m') + '-file-' + str(file_seq)),
                    'name': name,
                    'size': att.get('size') or 0,
                    'md': bool(is_md),
                })
            elif att.get('type') == 'card' or att.get('t') == 'card':
                card_seq += 1
                fragments.append({
                    't': 'card',
                    'id': att.get('id') or (prefix_or('m') + '-card-' + str(card_seq)),
                    'title': _cleanText(att.get('title') or '卡片', opts),
                })

    options = opts.get('options')
    if isinstance(options, list) and options:
        opt_seq += 1
        items = []
        for idx, o in enumerate(options):
            if isinstance(o, str):
                item = {'id': 'o' + str(idx + 1), 'label': _cleanText(o, opts).strip()}
            elif isinstance(o, dict):
                item = {
                    'id': str(o.get('id') or ('o' + str(idx + 1))),
                    'label': _cleanText(o.get('label') or '', opts).strip(),
                }
            else:
                item = {'id': 'o' + str(idx + 1), 'label': _cleanText(o, opts).strip()}
            if item['label']:
                items.append(item)
        if items:
            fragments.append({
                't': 'options',
                'id': prefix_or('m') + '-opt-' + str(opt_seq),
                'items': items,
            })

    return {'fragments': fragments, 'codeBlocks': code_blocks}


def buildMessage(meta, opts=None):
    meta = meta or {}
    opts = opts or {}
    mid = meta.get('id') or ('m-' + str(int(time.time() * 1000)))
    parse_opts = dict(opts)
    parse_opts['idPrefix'] = mid
    if 'options' in meta:
        parse_opts['options'] = meta['options']
    if 'attachments' in meta:
        parse_opts['attachments'] = meta['attachments']
    parsed = parseMarkdown(meta.get('markdown') or '', parse_opts)
    message = {
        'id': mid,
        'role': meta.get('role') or 'assistant',
        'ts': meta.get('ts') or int(time.time() * 1000),
        'revision': meta.get('revision') or 1,
        'fragments': parsed['fragments'],
    }
    if meta.get('sessionId'):
        message['sessionId'] = meta['sessionId']
    if meta.get('clientMsgId'):
        message['clientMsgId'] = meta['clientMsgId']
    if meta.get('status'):
        message['status'] = meta['status']
    return {'message': message, 'codeBlocks': parsed['codeBlocks']}


def fragmentsCharCount(fragments):
    n = 0
    for f in fragments or []:
        if f.get('runs') is not None:
            for r in f['runs']:
                n += len(r.get('s') or '')
        elif f.get('t') == 'h' and f.get('text'):
            n += len(f['text'])
        elif f.get('t') == 'code':
            n += len(f.get('lang') or '')
        elif f.get('t') == 'options':
            for o in f.get('items') or []:
                n += len(o.get('label') or '')
    return n

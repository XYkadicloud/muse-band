# -*- coding: utf-8 -*-
"""Protocol v1 reference implementation in Python (semantics match protocol/js/*).

Pure standard library. Used by the phone sync core and tests. The band client
(protocol/js) is the shared reference; this module is kept byte-for-byte
compatible on encoding, chunking, reassembly and session behaviour.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import math
import threading
import time

PROTO_VERSION = 1

FRAME_TYPES = [
    'hello', 'hello_ack',
    'ping', 'pong',
    'chunk', 'chunk_ack',
    'ack', 'err',
    'send', 'reply', 'status',
    'sync', 'sync_ack',
    'approval_req', 'approval_res', 'approval_done',
    'data', 'theme', 'action', 'history_req', 'history', 'code_req', 'code', 'img_req', 'img',
    'cancel',
]

PRIORITY_TYPES = [
    'hello', 'hello_ack', 'ping', 'pong', 'err',
    'approval_req', 'approval_res', 'approval_done', 'chunk_ack', 'ack',
]

ERR = {
    'VERSION_INCOMPATIBLE': 'version_incompatible',
    'PAYLOAD_TOO_LARGE': 'payload_too_large',
    'TIMEOUT': 'timeout',
    'OFFLINE': 'offline',
    'REJECTED': 'rejected',
    'STALE': 'stale',
    'BAD_FRAME': 'bad_frame',
    'CHECKSUM': 'checksum_mismatch',
    'UNSUPPORTED': 'unsupported',
}

SYSTEM_TYPES = ['hello', 'hello_ack', 'ping', 'pong', 'ack', 'err', 'chunk', 'chunk_ack', 'cancel']

DEFAULT_CHUNK_BYTES = 512
DEFAULT_MAX_MESSAGE_BYTES = 65536
MAX_RAW_CHARS = 65536
MAX_FRAME_ID = 64

DEFAULT_CONFIG = {
    'version': PROTO_VERSION,
    'maxDirectBytes': 900,
    'chunkBytes': 512,
    'maxMessageBytes': 65536,
    'chunkAckTimeoutMs': 2500,
    'maxChunkRetries': 4,
    'frameAckTimeoutMs': 4000,
    'maxFrameRetries': 2,
    'helloTimeoutMs': 3000,
    'maxHelloRetries': 3,
    'pingIntervalMs': 15000,
    'pongTimeoutMs': 8000,
    'maxMissedPongs': 2,
    'maxSeenIds': 256,
    'maxOutbox': 64,
}


# ---- UTF-8 / base64 / sha256 ----

def utf8_encode(s):
    if not isinstance(s, str):
        s = str(s)
    return s.encode('utf-8', errors='surrogatepass')


def utf8_decode(b):
    return bytes(b).decode('utf-8', errors='replace')


def base64_encode(data):
    return base64.b64encode(bytes(data)).decode('ascii')


def base64_decode(s):
    if not isinstance(s, str):
        raise ValueError('bad base64')
    try:
        return base64.b64decode(s.encode('ascii'), validate=True)
    except (binascii.Error, ValueError, UnicodeError):
        raise ValueError('bad base64')


def sha256_hex_bytes(data):
    return hashlib.sha256(bytes(data)).hexdigest()


def sha256_hex(s):
    return sha256_hex_bytes(utf8_encode(s))


def bytes_to_hex(data):
    return ''.join('%02x' % (b & 255) for b in bytes(data))


# ---- frame envelope ----

def _is_integer(v):
    if isinstance(v, bool):
        return False
    if isinstance(v, int):
        return True
    if isinstance(v, float):
        return math.isfinite(v) and v.is_integer()
    return False


def make_frame(frame_id, frame_type, payload=None):
    return {
        'v': PROTO_VERSION,
        'id': str(frame_id),
        'type': str(frame_type),
        'payload': {} if payload is None else payload,
    }


def encode_frame(frame):
    payload = frame.get('payload')
    if payload is None:
        payload = {}
    obj = {
        'v': frame.get('v'),
        'id': frame.get('id'),
        'type': frame.get('type'),
        'payload': payload,
    }
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':'))


def _js_str(v):
    if v is None:
        return 'null'
    if v is True:
        return 'true'
    if v is False:
        return 'false'
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def decode_frame(raw):
    if not isinstance(raw, str):
        return {'ok': False, 'error': {'code': ERR['BAD_FRAME'], 'msg': 'frame is not a string'}}
    if len(raw) > MAX_RAW_CHARS:
        return {'ok': False, 'error': {'code': ERR['PAYLOAD_TOO_LARGE'], 'msg': 'raw frame too large'}}
    try:
        obj = json.loads(raw)
    except (ValueError, RecursionError):
        return {'ok': False, 'error': {'code': ERR['BAD_FRAME'], 'msg': 'invalid json'}}
    if not isinstance(obj, dict):
        return {'ok': False, 'error': {'code': ERR['BAD_FRAME'], 'msg': 'frame must be an object'}}
    v = obj.get('v')
    if isinstance(v, bool) or v != PROTO_VERSION:
        return {
            'ok': False,
            'error': {'code': ERR['VERSION_INCOMPATIBLE'], 'msg': 'unsupported protocol version ' + _js_str(v)},
            'frame': obj,
        }
    fid = obj.get('id')
    if not isinstance(fid, str) or len(fid) == 0 or len(fid) > MAX_FRAME_ID:
        return {'ok': False, 'error': {'code': ERR['BAD_FRAME'], 'msg': 'bad frame id'}}
    ftype = obj.get('type')
    if not isinstance(ftype, str) or ftype not in FRAME_TYPES:
        return {'ok': False, 'error': {'code': ERR['BAD_FRAME'], 'msg': 'unknown frame type ' + _js_str(ftype)}}
    if obj.get('payload') is None:
        obj['payload'] = {}
    if not isinstance(obj['payload'], dict):
        return {'ok': False, 'error': {'code': ERR['BAD_FRAME'], 'msg': 'payload must be an object'}}
    return {'ok': True, 'frame': obj}


def is_priority_type(frame_type):
    return frame_type in PRIORITY_TYPES


# ---- chunking + reassembly ----

def split_payload(frame_str, chunk_bytes=None):
    chunk_bytes = chunk_bytes or DEFAULT_CHUNK_BYTES
    data = utf8_encode(frame_str)
    total = max(1, int(math.ceil(len(data) / float(chunk_bytes))))
    parts = []
    for seq in range(total):
        part = data[seq * chunk_bytes:min(len(data), (seq + 1) * chunk_bytes)]
        parts.append(base64_encode(part))
    return {
        'size': len(data),
        'total': total,
        'sha': sha256_hex_bytes(data),
        'parts': parts,
    }


class Reassembler(object):
    def __init__(self, max_message_bytes=None, max_refs=None, max_cancelled=None):
        self.max_message_bytes = max_message_bytes or DEFAULT_MAX_MESSAGE_BYTES
        self.entries = {}  # ref -> dict(total, size, sha, received set, parts list, received_count, created_at)
        self.max_refs = max_refs or 8
        self.cancelled = {}
        self.max_cancelled = max_cancelled if max_cancelled is not None else 32

    def add_chunk(self, ref, payload):
        if not isinstance(payload, dict):
            payload = {}
        seq = payload.get('seq')
        total = payload.get('total')
        size = payload.get('size')
        sha = payload.get('sha')
        data = payload.get('data')
        if not isinstance(ref, str) or not ref:
            return {'status': 'error', 'code': 'bad_chunk', 'msg': 'missing ref'}
        if ref in self.cancelled:
            return {'status': 'error', 'code': 'cancelled', 'msg': 'stream cancelled'}
        if not _is_integer(seq) or not _is_integer(total):
            return {'status': 'error', 'code': 'bad_chunk', 'msg': 'bad seq/total'}
        seq = int(seq)
        total = int(total)
        if total < 1 or seq < 0 or seq >= total:
            return {'status': 'error', 'code': 'bad_chunk', 'msg': 'bad seq/total'}
        if not _is_integer(size):
            return {'status': 'error', 'code': 'payload_too_large', 'msg': 'chunked payload too large'}
        size = int(size)
        if size < 0 or size > self.max_message_bytes:
            return {'status': 'error', 'code': 'payload_too_large', 'msg': 'chunked payload too large'}
        if not isinstance(sha, str) or not isinstance(data, str):
            return {'status': 'error', 'code': 'bad_chunk', 'msg': 'missing sha/data'}
        entry = self.entries.get(ref)
        if entry is None:
            if len(self.entries) >= self.max_refs:
                oldest = next(iter(self.entries))
                del self.entries[oldest]
            entry = {
                'total': total,
                'size': size,
                'sha': sha,
                'received': set(),
                'parts': [None] * total,
                'received_count': 0,
                'created_at': now_ms(),
            }
            self.entries[ref] = entry
        if entry['total'] != total or entry['size'] != size or entry['sha'] != sha:
            del self.entries[ref]
            return {'status': 'error', 'code': 'bad_chunk', 'msg': 'inconsistent chunk metadata'}
        if seq in entry['received']:
            return {'status': 'duplicate', 'seq': seq}
        try:
            chunk = base64_decode(data)
        except ValueError:
            return {'status': 'error', 'code': 'bad_chunk', 'msg': 'bad base64'}
        entry['received'].add(seq)
        entry['parts'][seq] = chunk
        entry['received_count'] += 1
        if entry['received_count'] < entry['total']:
            return {'status': 'partial', 'seq': seq}
        all_bytes = b''.join(p if p is not None else b'' for p in entry['parts'])
        del self.entries[ref]
        if len(all_bytes) != entry['size']:
            return {'status': 'error', 'code': 'checksum_mismatch', 'msg': 'byte length mismatch'}
        if sha256_hex_bytes(all_bytes) != entry['sha']:
            return {'status': 'error', 'code': 'checksum_mismatch', 'msg': 'sha256 mismatch'}
        return {'status': 'complete', 'frameStr': utf8_decode(all_bytes), 'size': entry['size']}

    def cancel(self, ref):
        self.entries.pop(ref, None)
        self.cancelled[ref] = True
        while len(self.cancelled) > self.max_cancelled:
            oldest = next(iter(self.cancelled))
            del self.cancelled[oldest]

    def pending_refs(self):
        return list(self.entries.keys())


def now_ms():
    return int(time.time() * 1000)


class _RealTimer(object):
    """Default timer: real wall clock + daemon threading.Timer."""

    def setTimeout(self, fn, ms):
        t = threading.Timer(max(0.0, ms / 1000.0), fn)
        t.daemon = True
        t.start()
        return t

    def clearTimeout(self, handle):
        if handle is not None:
            try:
                handle.cancel()
            except Exception:
                pass

    def now(self):
        return now_ms()


def _adapt_timer(timer):
    if timer is None:
        return _RealTimer()
    if hasattr(timer, 'setTimeout') and hasattr(timer, 'clearTimeout') and hasattr(timer, 'now'):
        return timer
    if hasattr(timer, 'set_timeout') and hasattr(timer, 'clear_timeout') and hasattr(timer, 'now'):
        class _SnakeTimer(object):
            def setTimeout(self, fn, ms):
                return timer.set_timeout(fn, ms)

            def clearTimeout(self, handle):
                return timer.clear_timeout(handle)

            def now(self):
                return timer.now()
        return _SnakeTimer()
    raise TypeError('timer must provide setTimeout/clearTimeout/now')


def _adapt_transport(transport):
    if transport is None:
        raise ValueError('ProtocolSession requires transport.send(raw)')
    if hasattr(transport, 'send') and callable(transport.send):
        return transport
    if callable(transport):
        class _FnTransport(object):
            def send(self, raw):
                return transport(raw)
        return _FnTransport()
    raise ValueError('ProtocolSession requires transport.send(raw)')


class ProtocolSession(object):
    def __init__(self, transport=None, role='band', timer=None, config=None, hello=None):
        self.transport = _adapt_transport(transport)
        self.role = role or 'band'
        self.timer = _adapt_timer(timer)
        self.cfg = dict(DEFAULT_CONFIG)
        if config:
            self.cfg.update(config)
        self.reassembler = Reassembler(max_message_bytes=self.cfg['maxMessageBytes'])
        self._idSeq = 0
        self._idPrefix = 'b' if self.role == 'band' else 'p'
        self.state = 'idle'
        self.peerHello = None
        self.helloInfo = hello or {
            'role': self.role,
            'appVersion': '1.0.0',
            'caps': {'fragments': True, 'maxSegChars': 400},
        }
        self._handlers = {}
        self._seen = {}
        self._seenOrder = []
        self._outbox = []
        self._inflight = None
        self._chunkQueue = []
        self._pendingAcks = {}
        self._timers = {}
        self._missedPongs = 0
        self._helloRetries = 0
        self._pingSeq = 0
        self._helloAckedFor = None
        self._stats = {
            'txFrames': 0, 'txBytes': 0,
            'rxFrames': 0, 'rxBytes': 0,
            'retries': 0, 'chunksSent': 0, 'chunksRecv': 0,
        }

    # ---- events ----

    def on(self, event_type, fn):
        self._handlers.setdefault(event_type, []).append(fn)
        return self

    def off(self, event_type, fn):
        lst = self._handlers.get(event_type)
        if lst is None:
            return self
        self._handlers[event_type] = [f for f in lst if f is not fn]
        return self

    def emit(self, event_type, *args):
        lst = self._handlers.get(event_type)
        if lst:
            for fn in list(lst):
                try:
                    fn(*args)
                except Exception:
                    pass
        any_list = self._handlers.get('*')
        if any_list:
            for fn in list(any_list):
                try:
                    fn(event_type, *args)
                except Exception:
                    pass

    def nextId(self):
        self._idSeq += 1
        return self._idPrefix + '-' + str(self._idSeq)

    def stats(self):
        out = dict(self._stats)
        out['state'] = self.state
        return out

    # ---- lifecycle ----

    def start(self):
        if self.state in ('ready', 'hello_sent'):
            return self
        self._clearAllTimers()
        self.state = 'hello_sent'
        self._helloRetries = 0
        self._sendHello()
        return self

    def _helloPayload(self):
        return {
            'version': self.cfg['version'],
            'role': self.role,
            'appVersion': self.helloInfo.get('appVersion') or '1.0.0',
            'deviceId': self.helloInfo.get('deviceId') or (self.role + '-device'),
            'caps': self.helloInfo.get('caps') or {},
        }

    def _sendHello(self):
        frame = make_frame(self.nextId(), 'hello', self._helloPayload())
        self._rawSend(frame)

        def on_timeout():
            if self.state != 'ready':
                self._helloRetries += 1
                if self._helloRetries >= self.cfg['maxHelloRetries']:
                    self._setOffline('hello_timeout')
                else:
                    self._sendHello()

        self._timers['hello'] = self.timer.setTimeout(on_timeout, self.cfg['helloTimeoutMs'])

    def _becomeReady(self, peer_hello):
        if self.state == 'ready':
            return
        self.peerHello = peer_hello
        self.state = 'ready'
        self._missedPongs = 0
        if self._timers.get('hello') is not None:
            self.timer.clearTimeout(self._timers['hello'])
            del self._timers['hello']
        self.emit('ready', peer_hello)
        self._flushOutbox()
        self._startHeartbeat()

    def _startHeartbeat(self):
        if self._timers.get('ping') is not None:
            return

        def tick():
            if self.state != 'ready':
                return
            self._pingSeq += 1
            seq = self._pingSeq
            frame = make_frame(self.nextId(), 'ping', {'seq': seq, 't': self.timer.now()})
            if self._timers.get('pong') is not None:
                self.timer.clearTimeout(self._timers['pong'])

            def on_pong_timeout():
                self._missedPongs += 1
                if self._missedPongs >= self.cfg['maxMissedPongs']:
                    self._setOffline('heartbeat_timeout')
                else:
                    self.emit('heartbeat_missed', self._missedPongs)

            self._timers['pong'] = self.timer.setTimeout(on_pong_timeout, self.cfg['pongTimeoutMs'])
            self._timers['ping'] = self.timer.setTimeout(tick, self.cfg['pingIntervalMs'])
            self._rawSend(frame)

        self._timers['ping'] = self.timer.setTimeout(tick, self.cfg['pingIntervalMs'])

    def _setOffline(self, reason):
        if self.state == 'closed':
            return
        self.state = 'offline'
        self._clearHeartbeat()
        if self._inflight is not None:
            task = self._inflight
            self._inflight = None
            if task.get('timer') is not None:
                self.timer.clearTimeout(task['timer'])
            task['seq'] = 0
            task['retries'] = 0
            self._chunkQueue.insert(0, task)
        for fid in list(self._pendingAcks.keys()):
            p = self._pendingAcks[fid]
            if p.get('timer') is not None:
                self.timer.clearTimeout(p['timer'])
            del self._pendingAcks[fid]
            self.emit('ack_timeout', p['frame'])
        self.emit('offline', reason)

    def _clearHeartbeat(self):
        if self._timers.get('ping') is not None:
            self.timer.clearTimeout(self._timers['ping'])
            del self._timers['ping']
        if self._timers.get('pong') is not None:
            self.timer.clearTimeout(self._timers['pong'])
            del self._timers['pong']

    def _clearAllTimers(self):
        self._clearHeartbeat()
        for k in list(self._timers.keys()):
            self.timer.clearTimeout(self._timers[k])
            del self._timers[k]
        for fid in list(self._pendingAcks.keys()):
            p = self._pendingAcks[fid]
            if p.get('timer') is not None:
                self.timer.clearTimeout(p['timer'])
        self._pendingAcks = {}
        if self._inflight is not None and self._inflight.get('timer') is not None:
            self.timer.clearTimeout(self._inflight['timer'])
            self._inflight = None

    def onTransportClose(self, code=None, data=None):
        self._setOffline('transport_close')
        self.emit('close', {'code': code, 'data': data})

    def reconnect(self):
        self.state = 'hello_sent'
        self._helloRetries = 0
        self._missedPongs = 0
        self._sendHello()
        self.emit('reconnecting')
        return self

    def destroy(self):
        self._clearAllTimers()
        self.state = 'closed'
        self._handlers = {}

    # ---- sending ----

    def sendFrame(self, frame_type, payload=None, opts=None):
        frame = make_frame(self.nextId(), frame_type, payload)
        if opts is not None and 'priority' in opts:
            priority = opts['priority']
        else:
            priority = is_priority_type(frame_type)
        self._enqueue(frame, {'priority': priority})
        return frame['id']

    def sendChat(self, opts):
        opts = opts or {}
        return self.sendFrame('send', {
            'clientMsgId': opts.get('clientMsgId') or self.nextId(),
            'sessionId': opts.get('sessionId') or 'main',
            'text': str(opts.get('text') or ''),
            'ts': opts.get('ts') or self.timer.now(),
        })

    def sendApprovalResult(self, approval_id, decision):
        return self.sendFrame('approval_res', {
            'approvalId': approval_id,
            'decision': decision,
            'by': self.role,
            'ts': self.timer.now(),
        }, {'priority': True})

    def sendSync(self, info=None):
        payload = {'ts': self.timer.now()}
        if info:
            payload.update(info)
        return self.sendFrame('sync', payload, {'priority': True})

    def _enqueue(self, frame, opts):
        encoded = encode_frame(frame)
        byte_len = len(utf8_encode(encoded))
        if byte_len > self.cfg['maxMessageBytes']:
            self.emit('error', {'code': ERR['PAYLOAD_TOO_LARGE'], 'id': frame['id'],
                                'msg': 'frame exceeds maxMessageBytes'})
            return False
        priority = bool(opts.get('priority')) if opts else False
        if priority and (self.state == 'ready' or frame['type'] in SYSTEM_TYPES):
            self._transmit(frame, encoded, byte_len, True)
            return True
        if self.state != 'ready':
            if len(self._outbox) >= self.cfg['maxOutbox']:
                self.emit('error', {'code': ERR['REJECTED'], 'id': frame['id'], 'msg': 'outbox full'})
                return False
            if priority:
                self._outbox.insert(0, {'frame': frame, 'priority': True})
            else:
                self._outbox.append({'frame': frame, 'priority': False})
            return True
        self._transmit(frame, encoded, byte_len, priority)
        return True

    def _flushOutbox(self):
        if self.state != 'ready':
            return
        pending = self._outbox
        self._outbox = []
        for item in pending:
            encoded = encode_frame(item['frame'])
            byte_len = len(utf8_encode(encoded))
            self._transmit(item['frame'], encoded, byte_len, item['priority'])

    def _rawSend(self, frame):
        raw = encode_frame(frame)
        self._stats['txFrames'] += 1
        self._stats['txBytes'] += len(utf8_encode(raw))
        try:
            self.transport.send(raw)
        except Exception:
            self.emit('error', {'code': ERR['OFFLINE'], 'id': frame['id'], 'msg': 'transport send failed'})
        return raw

    def _transmit(self, frame, encoded, byte_len, priority):
        needs_ack = frame['type'] not in SYSTEM_TYPES
        if byte_len > self.cfg['maxDirectBytes']:
            task = {
                'frame': frame,
                'encoded': encoded,
                'priority': priority,
                'split': split_payload(encoded, chunk_bytes=self.cfg['chunkBytes']),
                'seq': 0,
                'retries': 0,
                'timer': None,
                'started': False,
            }
            if needs_ack:
                def retransmit():
                    task['seq'] = 0
                    task['retries'] = 0
                    task['split'] = split_payload(task['encoded'], chunk_bytes=self.cfg['chunkBytes'])
                    if task['priority']:
                        self._chunkQueue.insert(0, task)
                    else:
                        self._chunkQueue.append(task)
                    self._pumpChunks()

                self._registerAck(frame, retransmit)
            if priority:
                self._chunkQueue.insert(0, task)
            else:
                self._chunkQueue.append(task)
            self._pumpChunks()
            return
        if needs_ack:
            self._registerAck(frame, lambda: self._rawSend(frame))
            self._armAck(frame['id'])
        self._rawSend(frame)

    def _pumpChunks(self):
        if self._inflight is not None or self.state != 'ready':
            return
        if not self._chunkQueue:
            return
        task = self._chunkQueue.pop(0)
        self._inflight = task
        self._sendCurrentChunk(task)

    def _sendCurrentChunk(self, task):
        seq = task['seq']
        chunk_frame = make_frame(self.nextId(), 'chunk', {
            'ref': task['frame']['id'],
            'seq': seq,
            'total': task['split']['total'],
            'size': task['split']['size'],
            'sha': task['split']['sha'],
            'data': task['split']['parts'][seq],
        })
        self._stats['chunksSent'] += 1

        def on_timeout():
            if self._inflight is not task:
                return
            task['retries'] += 1
            self._stats['retries'] += 1
            if task['retries'] > self.cfg['maxChunkRetries']:
                self._inflight = None
                self.emit('error', {'code': ERR['TIMEOUT'], 'id': task['frame']['id'],
                                    'msg': 'chunk ack timeout'})
                self._pumpChunks()
            else:
                self._sendCurrentChunk(task)

        task['timer'] = self.timer.setTimeout(on_timeout, self.cfg['chunkAckTimeoutMs'])
        self._rawSend(chunk_frame)

    def _onChunkAck(self, payload):
        payload = payload or {}
        task = self._inflight
        if task is None or payload.get('ref') != task['frame']['id']:
            return
        if payload.get('seq') != task['seq']:
            return
        if task.get('timer') is not None:
            self.timer.clearTimeout(task['timer'])
        task['timer'] = None
        task['retries'] = 0
        task['seq'] += 1
        if task['seq'] >= task['split']['total']:
            self._inflight = None
            needs_ack = task['frame']['type'] not in SYSTEM_TYPES
            if needs_ack:
                self._armAck(task['frame']['id'])
            self._pumpChunks()
        else:
            self._sendCurrentChunk(task)

    def _registerAck(self, frame, retransmit):
        self._pendingAcks[frame['id']] = {
            'frame': frame,
            'retries': 0,
            'timer': None,
            'retransmit': retransmit,
        }

    def _armAck(self, frame_id):
        entry = self._pendingAcks.get(frame_id)
        if entry is None or entry.get('timer') is not None:
            return

        def arm():
            def on_timeout():
                if frame_id not in self._pendingAcks:
                    return
                entry['timer'] = None
                if entry['retries'] >= self.cfg['maxFrameRetries']:
                    del self._pendingAcks[frame_id]
                    self.emit('ack_timeout', entry['frame'])
                    return
                entry['retries'] += 1
                self._stats['retries'] += 1
                entry['retransmit']()
                arm()

            entry['timer'] = self.timer.setTimeout(on_timeout, self.cfg['frameAckTimeoutMs'])

        arm()

    def _resolveAck(self, ref):
        p = self._pendingAcks.get(ref)
        if p is None:
            return
        if p.get('timer') is not None:
            self.timer.clearTimeout(p['timer'])
        del self._pendingAcks[ref]
        self.emit('ack', p['frame'])

    # ---- receiving ----

    def handleRaw(self, raw):
        decoded = decode_frame(raw)
        if not decoded['ok']:
            self.emit('error', decoded['error'])
            if decoded['error']['code'] == ERR['VERSION_INCOMPATIBLE']:
                self.emit('incompatible', decoded.get('frame'))
            return
        frame = decoded['frame']
        self._stats['rxFrames'] += 1
        self._stats['rxBytes'] += len(utf8_encode(raw))
        ftype = frame['type']

        if ftype == 'chunk':
            self._stats['chunksRecv'] += 1
            self._handleChunk(frame)
            return
        if ftype == 'chunk_ack':
            self._onChunkAck(frame['payload'])
            return
        if ftype in ('hello', 'hello_ack'):
            self._handleHello(frame)
            return
        if ftype == 'ping':
            pong = make_frame(self.nextId(), 'pong', {'seq': frame['payload'].get('seq'),
                                                       't': self.timer.now()})
            self._rawSend(pong)
            self.emit('ping', frame['payload'])
            return
        if ftype == 'pong':
            self._missedPongs = 0
            if self._timers.get('pong') is not None:
                self.timer.clearTimeout(self._timers['pong'])
                del self._timers['pong']
            self.emit('pong', frame['payload'])
            return
        if ftype == 'ack':
            self._resolveAck(frame['payload'].get('ref'))
            return
        if ftype == 'cancel':
            ref = frame['payload'].get('ref')
            self.reassembler.cancel(ref)
            if self._inflight is not None and self._inflight['frame']['id'] == ref:
                if self._inflight.get('timer') is not None:
                    self.timer.clearTimeout(self._inflight['timer'])
                self._inflight = None
                self._pumpChunks()
            self.emit('cancel', frame['payload'])
            return
        if ftype == 'err':
            merged = {'code': ERR['REJECTED']}
            merged.update(frame['payload'])
            self.emit('error', merged)
            self.emit('peer_error', frame['payload'])
            return

        # Application frame: ack always (even duplicates), dedupe emission by id.
        self._rawSend(make_frame(self.nextId(), 'ack', {'ref': frame['id']}))
        if frame['id'] in self._seen:
            self.emit('duplicate', frame)
            return
        self._rememberSeen(frame['id'])
        self.emit(ftype, frame['payload'], frame)
        self.emit('frame', frame)

    def _rememberSeen(self, fid):
        self._seen[fid] = True
        self._seenOrder.append(fid)
        while len(self._seenOrder) > self.cfg['maxSeenIds']:
            old = self._seenOrder.pop(0)
            self._seen.pop(old, None)

    def _handleHello(self, frame):
        payload = frame['payload']
        version = payload.get('version')
        if isinstance(version, bool) or version != self.cfg['version']:
            self.emit('incompatible', payload)
            self._rawSend(make_frame(self.nextId(), 'err', {
                'code': ERR['VERSION_INCOMPATIBLE'],
                'got': version,
                'want': self.cfg['version'],
                'ref': frame['id'],
            }))
            return
        if frame['type'] == 'hello':
            if not self._helloAckedFor or self._helloAckedFor != payload.get('deviceId'):
                self._helloAckedFor = payload.get('deviceId')
            self._rawSend(make_frame(self.nextId(), 'hello_ack', self._helloPayload()))
            self.emit('peer_hello', payload)
            if self.state != 'ready':
                self._becomeReady(payload)
            else:
                self.emit('peer_hello_update', payload)
        else:
            self.emit('peer_hello', payload)
            if self.state != 'ready':
                self._becomeReady(payload)

    def _handleChunk(self, frame):
        p = frame['payload']
        res = self.reassembler.add_chunk(p.get('ref'), p)
        if res['status'] != 'error':
            self._rawSend(make_frame(self.nextId(), 'chunk_ack', {'ref': p.get('ref'), 'seq': p.get('seq')}))
        if res['status'] == 'complete':
            decoded = decode_frame(res['frameStr'])
            if not decoded['ok']:
                self.emit('error', decoded['error'])
                return
            self.handleRaw(res['frameStr'])
        elif res['status'] == 'error':
            self.emit('error', {
                'code': res['code'], 'msg': res['msg'],
                'ref': p.get('ref'), 'seq': p.get('seq'),
            })
            self._rawSend(make_frame(self.nextId(), 'err', {
                'code': res['code'], 'ref': p.get('ref'), 'seq': p.get('seq'),
            }))

    # ---- Pythonic aliases ----
    on_transport_close = onTransportClose
    send_frame = sendFrame
    send_chat = sendChat
    send_approval_result = sendApprovalResult
    send_sync = sendSync
    handle_raw = handleRaw
    next_id = nextId

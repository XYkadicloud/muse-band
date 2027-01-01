# -*- coding: utf-8 -*-
"""Phone sync server: protocol session + chat/history/code/img/sync/approval/data/action.

Role is always "phone". The transport is injected as a callable
send_raw(raw_str) so tests can loop back to a fake band ProtocolSession.
"""

from __future__ import annotations

import base64
import copy
import json
import uuid
from collections import deque

from . import protocol
from . import preprocess
from .protocol import ProtocolSession, ERR, now_ms
from .store import BoardStore, MessageStore
from .space_validate import validateSpace, ACTION_KINDS, DEFAULT_COMMAND_WHITELIST
from .sdk_adapter import MuseSdkAdapter, FakeSession, compress_avatar, compress_image, SdkError

MAX_SEEN_CLIENT_IDS = 512
MAX_DIAG_EVENTS = 200
MAX_APPROVAL_HISTORY = 256
VALID_DECISIONS = ('allow', 'always', 'once', 'deny')

DEFAULT_APPROVAL_OPTIONS = [
    {'id': 'once', 'label': '仅这次允许', 'style': 'primary'},
    {'id': 'always', 'label': '始终允许', 'style': 'ghost'},
    {'id': 'deny', 'label': '拒绝', 'style': 'danger'},
]


def _is_integer(v):
    if isinstance(v, bool):
        return False
    if isinstance(v, int):
        return True
    if isinstance(v, float):
        return v.is_integer()
    return False


class _ServerTransport(object):
    def __init__(self, server):
        self.server = server

    def send(self, raw):
        self.server._record_tx(raw)
        self.server._send_raw(raw)


class PhoneSyncServer(object):
    def __init__(self, send_raw, adapter=None, state_dir=None, store=None,
                 message_store=None, timer=None, config=None,
                 device_id='phone-device', app_version='1.0.0',
                 on_event=None, img_provider=None):
        if callable(send_raw):
            self._send_raw = send_raw
        elif hasattr(send_raw, 'send') and callable(send_raw.send):
            self._send_raw = send_raw.send
        else:
            raise ValueError('PhoneSyncServer requires send_raw(raw)')
        self.store = store if store is not None else BoardStore(state_dir=state_dir)
        self.message_store = message_store if message_store is not None else MessageStore()
        if message_store is None and self.store.get_messages():
            for m in self.store.get_messages():
                try:
                    self.message_store.addMessage(m)
                except Exception:
                    pass
        self.adapter = adapter if adapter is not None else MuseSdkAdapter(session=FakeSession())
        self.on_event = on_event
        self.img_provider = img_provider
        self.timer = None
        self.session = ProtocolSession(
            transport=_ServerTransport(self),
            role='phone',
            timer=timer,
            config=config,
            hello={
                'role': 'phone',
                'appVersion': app_version,
                'deviceId': device_id,
                'caps': {
                    'fragments': True,
                    'maxSegChars': preprocess.DEFAULT_MAX_SEGMENT_CHARS,
                    'fragmentTypes': preprocess.FRAGMENT_TYPES,
                },
            },
        )
        self.timer = self.session.timer
        self._events = deque(maxlen=MAX_DIAG_EVENTS)
        self._processed_client_ids = {}
        self._processed_order = deque()
        self._reply_by_client_msg_id = {}
        self._code_blocks = {}  # codeId -> {'text','lang','messageId'}
        self._last_status = {}
        self._pending_approvals = {}  # approvalId -> {'payload','timer','deadline'}
        self._resolved_approvals = {}  # approvalId -> approval_done payload
        self._resolved_order = deque()
        self._approval_seq = 0
        self._chat_started = {}
        self._sdk_mode = 'real' if not isinstance(getattr(self.adapter, 'session', None), FakeSession) else 'fake'
        self._wire_session()
        self._wire_adapter()

    # ---- wiring ----

    def _wire_session(self):
        s = self.session
        s.on('ready', self._on_ready)
        s.on('send', self._on_send_frame)
        s.on('history_req', self._on_history_req)
        s.on('code_req', self._on_code_req)
        s.on('img_req', self._on_img_req)
        s.on('sync', self._on_sync)
        s.on('approval_res', self._on_approval_res)
        s.on('action', self._on_action)
        s.on('offline', self._on_offline)
        s.on('error', self._on_session_error)
        s.on('incompatible', self._on_incompatible)
        s.on('close', self._on_close)

    def _wire_adapter(self):
        if hasattr(self.adapter, 'set_callbacks'):
            self.adapter.set_callbacks(
                on_status=self._on_adapter_status,
                on_reply=self._on_adapter_reply,
                on_approval_request=self._on_adapter_approval_request,
                on_approval_resolved=self._on_adapter_approval_resolved,
                on_error=self._on_adapter_error,
            )

    # ---- diagnostics events (desensitized) ----

    def _record_event(self, direction, raw, stage=None, latency_ms=0):
        try:
            byte_len = len(raw.encode('utf-8')) if isinstance(raw, str) else len(raw or b'')
        except Exception:
            byte_len = 0
        ftype = 'raw'
        fid = None
        try:
            obj = json.loads(raw) if isinstance(raw, str) else None
            if isinstance(obj, dict):
                ftype = obj.get('type') if isinstance(obj.get('type'), str) else 'raw'
                fid = obj.get('id') if isinstance(obj.get('id'), str) else None
        except Exception:
            pass
        if stage is None:
            stage = {
                'hello': 'handshake', 'hello_ack': 'handshake',
                'ping': 'heartbeat', 'pong': 'heartbeat',
                'chunk': 'chunk', 'chunk_ack': 'chunk',
                'ack': 'ack', 'reply': 'reply', 'status': 'status',
                'approval_req': 'approval', 'approval_res': 'approval',
                'approval_done': 'approval',
                'data': 'data', 'theme': 'theme', 'history': 'history',
                'code': 'code', 'img': 'img',
            }.get(ftype, 'frame')
        self._events.append({
            'dir': direction,
            'type': ftype,
            'id': fid,
            'stage': stage,
            'bytes': byte_len,
            'latencyMs': int(latency_ms),
        })

    def _record_tx(self, raw):
        self._record_event('tx', raw)

    def handle_raw(self, raw):
        self._record_event('rx', raw)
        self.session.handleRaw(raw)

    on_incoming = handle_raw

    def _emit_event(self, event):
        if self.on_event is not None:
            try:
                self.on_event(event)
            except Exception:
                pass

    # ---- session events ----

    def _on_ready(self, peer_hello):
        self._emit_event({'type': 'ready', 'peerRole': peer_hello.get('role') if isinstance(peer_hello, dict) else None})

    def _on_offline(self, reason):
        self._emit_event({'type': 'offline', 'reason': reason})

    def _on_close(self, info):
        self._emit_event({'type': 'close', 'code': info.get('code') if isinstance(info, dict) else None})

    def _on_incompatible(self, payload):
        version = payload.get('version') if isinstance(payload, dict) else None
        self._emit_event({'type': 'incompatible', 'version': version})

    def _on_session_error(self, err):
        code = err.get('code') if isinstance(err, dict) else None
        self._emit_event({'type': 'error', 'code': code})

    # ---- adapter callbacks ----

    def _on_adapter_status(self, session_id, state, text=None):
        self._send_status(session_id, state, text)

    def _on_adapter_reply(self, reply):
        if not isinstance(reply, dict):
            return
        sid = reply.get('sessionId') or 'main'
        text = reply.get('text') or ''
        msg_id = reply.get('messageId') or ('a-' + str(now_ms()))
        client_msg_id = reply.get('clientMsgId')
        ts = now_ms()
        meta = {
            'id': msg_id,
            'role': 'assistant',
            'ts': ts,
            'revision': reply.get('revision') or 1,
            'markdown': text,
            'sessionId': sid,
        }
        if client_msg_id:
            meta['clientMsgId'] = client_msg_id
        built = preprocess.buildMessage(meta)
        message = built['message']
        for cid, content in built['codeBlocks'].items():
            lang = 'text'
            for f in message['fragments']:
                if f.get('t') == 'code' and f.get('id') == cid:
                    lang = f.get('lang') or 'text'
                    break
            self._code_blocks[cid] = {'text': content, 'lang': lang, 'messageId': msg_id}
        self.message_store.addMessage(message)
        payload = {
            'messageId': msg_id,
            'role': 'assistant',
            'sessionId': sid,
            'ts': ts,
            'revision': message.get('revision') or 1,
            'fragments': message['fragments'],
        }
        if client_msg_id:
            payload['clientMsgId'] = client_msg_id
        if message.get('status'):
            payload['status'] = message['status']
        if client_msg_id:
            self._reply_by_client_msg_id[client_msg_id] = copy.deepcopy(payload)
        self.session.sendFrame('reply', payload)

    def _on_adapter_approval_request(self, payload):
        if isinstance(payload, dict):
            self._register_approval(payload)

    def _on_adapter_approval_resolved(self, result):
        # adapter.resolve_approval is called from server approval resolution;
        # don't emit duplicate done here.
        pass

    def _on_adapter_error(self, error):
        code = getattr(error, 'code', 'error')
        self._emit_event({'type': 'error', 'code': code})

    # ---- status ----

    def _send_status(self, session_id, state, text=None):
        sid = session_id or 'main'
        if state not in ('thinking', 'replying', 'searching', 'idle'):
            return
        if self._last_status.get(sid) == state:
            return
        self._last_status[sid] = state
        payload = {'state': state, 'sessionId': sid}
        if text:
            payload['text'] = text
        if self.session.state == 'ready':
            self.session.sendFrame('status', payload)
        self._emit_event({'type': 'status', 'sessionId': sid, 'state': state})

    # ---- chat send ----

    def _remember_client_id(self, client_msg_id):
        if client_msg_id in self._processed_client_ids:
            return
        self._processed_client_ids[client_msg_id] = True
        self._processed_order.append(client_msg_id)
        while len(self._processed_order) > MAX_SEEN_CLIENT_IDS:
            old = self._processed_order.popleft()
            self._processed_client_ids.pop(old, None)

    def _on_send_frame(self, payload, frame):
        if not isinstance(payload, dict):
            return
        client_msg_id = payload.get('clientMsgId')
        sid = payload.get('sessionId') or 'main'
        text = payload.get('text')
        ts = payload.get('ts')
        if not isinstance(client_msg_id, str) or not client_msg_id:
            client_msg_id = 'c-' + (frame.get('id') if isinstance(frame, dict) else str(now_ms()))
        if not isinstance(text, str):
            text = str(text or '')
        self._process_chat_send(client_msg_id, sid, text, ts)

    def _process_chat_send(self, client_msg_id, sid, text, ts=None):
        if client_msg_id in self._processed_client_ids:
            stored = self._reply_by_client_msg_id.get(client_msg_id)
            if stored is not None and self.session.state == 'ready':
                self.session.sendFrame('reply', copy.deepcopy(stored))
            return False
        self._remember_client_id(client_msg_id)
        ts_val = ts if _is_integer(ts) and ts > 0 else now_ms()
        user_id = 'u-' + str(client_msg_id)
        built_user = preprocess.buildMessage({
            'id': user_id,
            'role': 'user',
            'ts': ts_val,
            'revision': 1,
            'markdown': text,
            'sessionId': sid,
            'clientMsgId': client_msg_id,
        })
        self.message_store.addMessage(built_user['message'])
        self.store.set_messages(self.message_store.messages)
        self._chat_started[client_msg_id] = self.timer.now()
        self._send_status(sid, 'thinking')
        try:
            result = self.adapter.send_chat(sid, text, client_msg_id=client_msg_id)
            is_async = hasattr(result, 'add_done_callback') or hasattr(result, 'result')
            if is_async:
                def on_done(fut):
                    try:
                        fut.result()
                    except Exception:
                        pass
                    self._send_status(sid, 'idle')
                try:
                    result.add_done_callback(on_done)
                except Exception:
                    pass
            else:
                self._send_status(sid, 'idle')
        except Exception:
            self._send_status(sid, 'idle')
            self._emit_event({'type': 'error', 'code': 'send_failed'})
        return True

    # ---- history ----

    def _history_page(self, session_id, limit=20, before_ts=None):
        if not _is_integer(limit) or limit <= 0:
            limit = 20
        limit = min(20, int(limit))
        sid = session_id or 'main'
        msgs = []
        for m in self.message_store.messages:
            msid = m.get('sessionId') or 'main'
            if msid != sid:
                continue
            if before_ts is not None and _is_integer(before_ts):
                if (m.get('ts') or 0) >= before_ts:
                    continue
            msgs.append(m)
        page = msgs[-limit:] if msgs else []
        has_older = len(msgs) > len(page)
        return page, has_older

    def _on_history_req(self, payload, frame):
        payload = payload if isinstance(payload, dict) else {}
        sid = payload.get('sessionId') or 'main'
        limit = payload.get('limit') or 20
        before_ts = payload.get('beforeTs')
        page, has_older = self._history_page(sid, limit, before_ts)
        self.session.sendFrame('history', {
            'sessionId': sid,
            'messages': page,
            'hasOlder': has_older,
            'revision': 1,
        })

    # ---- code ----

    def _on_code_req(self, payload, frame):
        payload = payload if isinstance(payload, dict) else {}
        code_id = payload.get('codeId')
        entry = self._code_blocks.get(code_id)
        if entry is None:
            self._send_err('stale', 'unknown codeId', frame)
            return
        content = entry.get('text') or ''
        total = len(content)
        offset = payload.get('offset')
        if not _is_integer(offset) or offset < 0:
            offset = 0
        offset = int(offset)
        if offset > total:
            offset = total
        limit = payload.get('limit')
        if not _is_integer(limit) or limit <= 0:
            limit = 400
        limit = min(400, int(limit))
        text = content[offset:offset + limit]
        chars = len(text)
        eof = offset + chars >= total
        out = {
            'codeId': code_id,
            'lang': entry.get('lang') or 'text',
            'offset': offset,
            'chars': chars,
            'totalChars': total,
            'text': text,
            'eof': eof,
        }
        msg_id = payload.get('messageId') or entry.get('messageId')
        if msg_id:
            # Keep messageId near the front after codeId, matching protocol examples.
            out = {
                'codeId': code_id,
                'messageId': msg_id,
                'lang': entry.get('lang') or 'text',
                'offset': offset,
                'chars': chars,
                'totalChars': total,
                'text': text,
                'eof': eof,
            }
        self.session.sendFrame('code', out)

    # ---- image ----

    def _on_img_req(self, payload, frame):
        payload = payload if isinstance(payload, dict) else {}
        image_id = payload.get('imageId')
        message_id = payload.get('messageId')
        if not isinstance(image_id, str) or not image_id:
            self._send_err('bad_frame', 'imageId required', frame)
            return
        img = None
        if self.img_provider is not None:
            try:
                img = self.img_provider(image_id, message_id)
            except Exception:
                img = None
        if img is None:
            self._send_err('unsupported', 'image not available', frame)
            return
        if isinstance(img, (bytes, bytearray)):
            try:
                compressed = compress_image(bytes(img), max_size=96)
            except Exception:
                raw = bytes(img)
                compressed = {
                    'mime': 'image/png',
                    'width': 0,
                    'height': 0,
                    'bytes': len(raw),
                    'data': base64.b64encode(raw).decode('ascii'),
                }
            img = compressed
        if not isinstance(img, dict):
            self._send_err('unsupported', 'image provider returned invalid data', frame)
            return
        data = img.get('data')
        raw = img.get('raw')
        if not isinstance(data, str):
            if isinstance(raw, (bytes, bytearray)):
                data = base64.b64encode(bytes(raw)).decode('ascii')
            else:
                self._send_err('unsupported', 'image data missing', frame)
                return
        out = {
            'imageId': image_id,
            'mime': img.get('mime') or 'image/png',
            'width': img.get('width') or 0,
            'height': img.get('height') or 0,
            'bytes': img.get('bytes') if _is_integer(img.get('bytes')) else len(base64.b64decode(data)),
            'data': data,
        }
        if img.get('revision') is not None:
            out['revision'] = img['revision']
        self.session.sendFrame('img', out)

    # ---- sync ----

    def _on_sync(self, payload, frame):
        payload = payload if isinstance(payload, dict) else {}
        pending = payload.get('pending') if isinstance(payload.get('pending'), list) else []
        delivered = []
        unknown = []
        for cid in pending:
            if not isinstance(cid, str):
                continue
            if cid in self._processed_client_ids:
                delivered.append(cid)
            else:
                unknown.append(cid)
        band_revs = payload.get('dataRevs') if isinstance(payload.get('dataRevs'), dict) else {}
        local_revs = self.store.data_revs()
        for board in self.store.boards:
            cur_rev = self.store.boards[board]['revision']
            if cur_rev is None:
                continue
            if band_revs.get(board) != local_revs.get(board):
                self._send_board_full(board)
        band_theme_rev = payload.get('themeRev')
        band_avatar_rev = payload.get('avatarRev')
        local_theme_rev = self.store.theme_rev()
        local_avatar_rev = self.store.avatar_rev()
        if (local_theme_rev > 0 and band_theme_rev != local_theme_rev) or \
                (local_avatar_rev > 0 and band_avatar_rev != local_avatar_rev):
            self._send_theme()
        ack = {
            'ts': self.timer.now(),
            'delivered': delivered,
            'unknown': unknown,
            'pendingApprovals': list(self._pending_approvals.keys()),
            'dataRevs': local_revs,
            'themeRev': local_theme_rev,
            'avatarRev': local_avatar_rev,
            'serverTs': self.timer.now(),
        }
        self.session.sendFrame('sync_ack', ack, {'priority': True})

    def _send_board_full(self, board):
        b = self.store.get_board(board)
        if b is None:
            return
        payload = {
            'board': board,
            'mode': 'full',
            'revision': b['revision'],
            'updatedAt': b['updatedAt'] or now_ms(),
            'items': b['items'],
        }
        self.session.sendFrame('data', payload)

    def _theme_payload(self):
        t = self.store.get_theme()
        payload = {'themeColor': t.get('themeColor') or '#4f8cff'}
        if t.get('assistantName') is not None:
            payload['assistantName'] = t.get('assistantName')
        avatar = t.get('avatar')
        if isinstance(avatar, dict):
            payload['avatar'] = {
                'mime': avatar.get('mime') or 'image/png',
                'width': avatar.get('width') or 0,
                'height': avatar.get('height') or 0,
                'bytes': avatar.get('bytes') or 0,
                'data': avatar.get('data') or '',
                'rev': avatar.get('rev') or t.get('avatarRev') or 0,
            }
            payload['avatarRev'] = t.get('avatarRev') or avatar.get('rev') or 0
        elif t.get('avatarRev'):
            payload['avatarRev'] = t.get('avatarRev')
        payload['revision'] = t.get('revision') or 0
        payload['updatedAt'] = t.get('updatedAt') or now_ms()
        return payload

    def _send_theme(self):
        if self.session.state == 'ready':
            self.session.sendFrame('theme', self._theme_payload())

    # ---- public data / theme publishing ----

    def publish_data(self, payload):
        """Apply a board update to the cache and forward it to the band if newer."""
        if not isinstance(payload, dict):
            return {'applied': False, 'reason': 'bad_payload'}
        board = payload.get('board')
        mode = payload.get('mode')
        outbound_items = None
        if board == 'spaces':
            if mode == 'full':
                pass  # use validated snapshot after apply
            elif mode == 'delta':
                validated = []
                for item in payload.get('items') or []:
                    res = validateSpace(item)
                    if res['ok']:
                        validated.append(res['space'])
                outbound_items = validated
        res = self.store.apply_data(payload)
        if not res.get('applied'):
            return res
        if self.session.state != 'ready':
            return res
        out_payload = {
            'board': board,
            'mode': mode,
            'revision': res.get('revision'),
            'updatedAt': payload.get('updatedAt') or self.store.get_board(board).get('updatedAt') or now_ms(),
            'items': outbound_items if outbound_items is not None else copy.deepcopy(payload.get('items') or []),
        }
        if board == 'spaces' and mode == 'full':
            out_payload['items'] = self.store.get_board('spaces')['items']
        if isinstance(payload.get('removedIds'), list):
            out_payload['removedIds'] = copy.deepcopy(payload['removedIds'])
        self.session.sendFrame('data', out_payload)
        return res

    def publish_theme(self, payload):
        res = self.store.apply_theme(payload)
        if res.get('applied') and self.session.state == 'ready':
            self._send_theme()
        return res

    def set_theme_color(self, theme_color, assistant_name=None, revision=None):
        theme = self.store.set_theme_color(theme_color, assistant_name=assistant_name,
                                           revision=revision)
        if self.session.state == 'ready':
            self._send_theme()
        return theme

    def set_avatar(self, image_bytes=None, data_base64=None, mime='image/png',
                   width=0, height=0, rev=None):
        if image_bytes is not None:
            try:
                compressed = compress_avatar(bytes(image_bytes), size=50)
                image_bytes = compressed['raw']
                mime = compressed['mime']
                width = compressed['width']
                height = compressed['height']
            except Exception:
                # Pillow unavailable (e.g. Android without Pillow wheel): keep raw
                # bytes so avatar sync still works; size metadata stays caller-provided.
                pass
        avatar = self.store.set_avatar(image_bytes=image_bytes, data_base64=data_base64,
                                       mime=mime, width=width, height=height, rev=rev)
        if self.session.state == 'ready':
            self._send_theme()
        return avatar

    # ---- approvals ----

    def _new_approval_id(self):
        self._approval_seq += 1
        aid = 'ap-' + uuid.uuid4().hex[:12] + '-' + str(self._approval_seq)
        while aid in self._pending_approvals or aid in self._resolved_approvals:
            self._approval_seq += 1
            aid = 'ap-' + uuid.uuid4().hex[:12] + '-' + str(self._approval_seq)
        return aid

    def _remember_resolved(self, approval_id, done_payload):
        self._resolved_approvals[approval_id] = copy.deepcopy(done_payload)
        self._resolved_order.append(approval_id)
        while len(self._resolved_order) > MAX_APPROVAL_HISTORY:
            old = self._resolved_order.popleft()
            self._resolved_approvals.pop(old, None)

    def _register_approval(self, payload):
        if not isinstance(payload, dict):
            return None
        approval_id = payload.get('approvalId')
        if not isinstance(approval_id, str) or not approval_id:
            approval_id = self._new_approval_id()
        if approval_id in self._pending_approvals:
            return self._pending_approvals[approval_id]['payload']
        if approval_id in self._resolved_approvals:
            # Already resolved: resend done (idempotent).
            if self.session.state == 'ready':
                self.session.sendFrame('approval_done', copy.deepcopy(self._resolved_approvals[approval_id]),
                                       {'priority': True})
            return None
        timeout_sec = payload.get('timeoutSec')
        if isinstance(timeout_sec, bool) or not isinstance(timeout_sec, (int, float)) or timeout_sec <= 0:
            timeout_sec = 60
        options = payload.get('options')
        if not isinstance(options, list) or not options:
            options = copy.deepcopy(DEFAULT_APPROVAL_OPTIONS)
        normalized = {
            'approvalId': approval_id,
            'kind': payload.get('kind') or 'run',
            'title': str(payload.get('title') or '需要批准'),
            'options': copy.deepcopy(options),
            'timeoutSec': int(timeout_sec),
            'ts': payload.get('ts') if _is_integer(payload.get('ts')) else now_ms(),
            'sessionId': payload.get('sessionId') or 'main',
        }
        if payload.get('target') is not None:
            normalized['target'] = str(payload.get('target'))
        if payload.get('detail') is not None:
            normalized['detail'] = str(payload.get('detail'))
        entry = {
            'payload': normalized,
            'timer': None,
            'deadline': self.timer.now() + int(timeout_sec) * 1000,
        }

        def on_timeout():
            if approval_id in self._pending_approvals:
                self._resolve_pending(approval_id, 'deny', 'phone', reason='timeout')

        entry['timer'] = self.timer.setTimeout(on_timeout, int(timeout_sec) * 1000)
        self._pending_approvals[approval_id] = entry
        # Keep the SDK adapter's pending map in sync so resolve_approval() knows
        # about approvals created through server.create_approval() too.
        pending = getattr(self.adapter, 'pending_approvals', None)
        if isinstance(pending, dict) and approval_id not in pending:
            pending[approval_id] = copy.deepcopy(normalized)
        if self.session.state == 'ready':
            self.session.sendFrame('approval_req', copy.deepcopy(normalized), {'priority': True})
        ev = {'type': 'approval_req'}
        ev.update(copy.deepcopy(normalized))
        self._emit_event(ev)
        return normalized

    def create_approval(self, title, kind='run', target=None, detail=None,
                        options=None, timeout_sec=60, session_id='main',
                        approval_id=None):
        payload = {
            'approvalId': approval_id or self._new_approval_id(),
            'kind': kind or 'run',
            'title': str(title or '需要批准'),
            'options': copy.deepcopy(options) if isinstance(options, list) and options else copy.deepcopy(DEFAULT_APPROVAL_OPTIONS),
            'timeoutSec': int(timeout_sec) if isinstance(timeout_sec, (int, float)) and not isinstance(timeout_sec, bool) and timeout_sec > 0 else 60,
            'ts': now_ms(),
            'sessionId': session_id or 'main',
        }
        if target is not None:
            payload['target'] = str(target)
        if detail is not None:
            payload['detail'] = str(detail)
        return self._register_approval(payload)

    def _resolve_pending(self, approval_id, decision, by, reason='resolved'):
        if approval_id in self._resolved_approvals:
            return {'ok': True, 'idempotent': True, **copy.deepcopy(self._resolved_approvals[approval_id])}
        entry = self._pending_approvals.pop(approval_id, None)
        if entry is None:
            return {'ok': False, 'error': 'unknown approval', 'approvalId': approval_id}
        if entry.get('timer') is not None:
            try:
                self.timer.clearTimeout(entry['timer'])
            except Exception:
                pass
        done = {
            'approvalId': approval_id,
            'decision': decision,
            'by': by,
            'ts': now_ms(),
            'reason': reason,
        }
        self._remember_resolved(approval_id, done)
        try:
            self.adapter.resolve_approval(approval_id, decision, by=by, reason=reason)
        except Exception:
            pass
        if self.session.state == 'ready':
            self.session.sendFrame('approval_done', copy.deepcopy(done), {'priority': True})
        ev = {'type': 'approval_done'}
        ev.update(copy.deepcopy(done))
        self._emit_event(ev)
        result = {'ok': True}
        result.update(done)
        return result

    def _on_approval_res(self, payload, frame):
        payload = payload if isinstance(payload, dict) else {}
        approval_id = payload.get('approvalId')
        decision = payload.get('decision')
        by = payload.get('by') or 'band'
        if not isinstance(approval_id, str) or not approval_id or decision not in VALID_DECISIONS:
            self._send_err('bad_frame', 'invalid approval_res', frame)
            return
        if approval_id in self._resolved_approvals:
            if self.session.state == 'ready':
                self.session.sendFrame('approval_done', copy.deepcopy(self._resolved_approvals[approval_id]),
                                       {'priority': True})
            return
        if approval_id in self._pending_approvals:
            self._resolve_pending(approval_id, decision, by, reason='resolved')
            return
        done = {
            'approvalId': approval_id,
            'decision': decision,
            'by': by,
            'ts': now_ms(),
            'reason': 'expired',
        }
        self._remember_resolved(approval_id, done)
        if self.session.state == 'ready':
            self.session.sendFrame('approval_done', copy.deepcopy(done), {'priority': True})
        ev = {'type': 'approval_done'}
        ev.update(copy.deepcopy(done))
        self._emit_event(ev)

    def submit_approval(self, approval_id, decision, by='phone'):
        if decision not in VALID_DECISIONS:
            return {'ok': False, 'error': 'invalid decision', 'approvalId': approval_id}
        return self._resolve_pending(approval_id, decision, by or 'phone', reason='resolved')

    # ---- actions ----

    def _on_action(self, payload, frame):
        payload = payload if isinstance(payload, dict) else {}
        space_id = payload.get('spaceId')
        rev = payload.get('rev')
        action_id = payload.get('actionId')
        kind = payload.get('kind')
        value = payload.get('value')
        action_payload = payload.get('payload')
        if kind not in ACTION_KINDS:
            self._send_err('bad_frame', 'invalid action kind', frame)
            return
        if kind == 'message':
            text = action_payload if isinstance(action_payload, str) else ''
            if not text:
                self._send_err('bad_frame', 'action payload required', frame)
                return
            ts = payload.get('ts') if _is_integer(payload.get('ts')) else now_ms()
            cid = 'act-%s-%s-%s' % (space_id or 'space', action_id or 'a', ts)
            self._process_chat_send(cid, 'main', text, ts)
            return
        if kind == 'command':
            cmd = action_payload if isinstance(action_payload, str) else ''
            if cmd not in DEFAULT_COMMAND_WHITELIST:
                self._send_err('unsupported', 'command not allowed', frame)
                return
            params = payload.get('params') if isinstance(payload.get('params'), dict) else {}
            if not params:
                if cmd == 'band.ask':
                    params = {'title': str(space_id or '空间动作'), 'detail': str(action_id or '')}
                elif cmd == 'band.notify':
                    params = {'title': str(space_id or '空间动作'), 'body': str(action_id or '')}
                elif cmd == 'band.show':
                    params = {'text': str(action_id or space_id or '')}
            try:
                result = self.adapter.handle_device_command(cmd, params)
            except Exception:
                result = {'ok': False, 'error': 'command failed'}
            ev = {'type': 'action', 'spaceId': space_id, 'actionId': action_id,
                  'kind': kind, 'payload': cmd, 'value': value, 'ok': bool(result.get('ok'))}
            self._emit_event(ev)
            if not result.get('ok'):
                self._send_err('unsupported', str(result.get('error') or 'command failed'), frame)
            return
        if kind == 'refresh':
            b = self.store.get_board('spaces')
            found = None
            for item in b['items']:
                if isinstance(item, dict) and item.get('id') == space_id:
                    found = item
                    break
            if found is None:
                self._send_err('stale', 'space not found', frame)
                return
            payload_out = {
                'board': 'spaces',
                'mode': 'full',
                'revision': b['revision'],
                'updatedAt': b['updatedAt'] or now_ms(),
                'items': copy.deepcopy(b['items']),
            }
            self.session.sendFrame('data', payload_out)
            self._emit_event({'type': 'action', 'spaceId': space_id, 'actionId': action_id,
                              'kind': kind, 'payload': action_payload, 'value': value, 'ok': True})
            return
        if kind == 'openChat':
            self._emit_event({'type': 'action', 'spaceId': space_id, 'actionId': action_id,
                              'kind': kind, 'payload': action_payload, 'value': value, 'ok': True})
            return

    def _send_err(self, code, msg, frame=None):
        payload = {'code': code, 'msg': msg}
        if isinstance(frame, dict) and frame.get('id'):
            payload['ref'] = frame['id']
        self.session.sendFrame('err', payload)

    # ---- diagnostics / status ----

    def status(self):
        return {
            'connected': self.session.state == 'ready',
            'state': self.session.state,
            'role': 'phone',
            'sdkMode': self._sdk_mode,
            'stats': self.session.stats(),
            'messages': self.message_store.length,
            'outbox': len(self.session._outbox),
            'pendingApprovals': list(self._pending_approvals.keys()),
            'resolvedApprovals': len(self._resolved_approvals),
            'dataRevs': self.store.data_revs(),
            'themeRev': self.store.theme_rev(),
            'avatarRev': self.store.avatar_rev(),
            'serverTs': self.timer.now(),
        }

    def diagnostics(self):
        return {
            'status': self.status(),
            'stats': self.session.stats(),
            'events': list(self._events),
            'outbox': len(self.session._outbox),
            'messages': self.message_store.length,
            'pendingApprovals': list(self._pending_approvals.keys()),
            'dataRevs': self.store.data_revs(),
            'themeRev': self.store.theme_rev(),
            'avatarRev': self.store.avatar_rev(),
        }

    def close(self):
        self.session.destroy()

    destroy = close

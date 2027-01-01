# -*- coding: utf-8 -*-
"""Adapter around the Muse Gadgets SDK (musegadget).

The real SDK is imported lazily so this module and its tests never require the
SDK or a network. Tests inject FakeSession/FakeSdk. Facts verified against
/root/muse-band/work/sdk-research/linux are documented in docs/SDK接口核查.md.

Known SDK limits (code-verified):
- send_chat / subscribe_chat / open_side_chat / MuseTurn / request exist.
- No approval event or approval callback API: approval falls back to the
  device command band.ask.
- No session list API; no feed/goals/spaces API.
- request() can use device-token operations GET /chat/history?limit=N,
  GET /fs/raw/<path> (Range), POST /fs/upload; response structure for
  /chat/history is not documented, so it is parsed defensively.
"""

from __future__ import annotations

import asyncio
import base64
import inspect
import json
import os
import time
import uuid
from io import BytesIO

from .protocol import base64_encode, now_ms

DEVICE_COMMANDS = ('band.notify', 'band.show', 'band.ask', 'device.health')

PHONE_COMMAND_SPECS = {
    'band.notify': {
        'description': 'Show a notification on the paired phone / band sync UI.',
        'required': {
            'title': {'type': 'string', 'description': 'Short notification title.'},
        },
        'optional': {
            'body': {'type': 'string', 'description': 'Notification body text.'},
            'level': {'type': 'string', 'description': 'info | warn | approval'},
        },
    },
    'band.show': {
        'description': 'Show a short text message on the band screen.',
        'required': {
            'text': {'type': 'string', 'description': 'Text to show (plain text).'},
        },
        'optional': {
            'title': {'type': 'string', 'description': 'Optional title.'},
        },
    },
    'band.ask': {
        'description': 'Ask the user to approve an action; shown on the band approval page.',
        'required': {
            'title': {'type': 'string', 'description': 'What needs approval.'},
        },
        'optional': {
            'kind': {'type': 'string', 'description': 'Approval kind, e.g. run or network.'},
            'target': {'type': 'string', 'description': 'Target of the action.'},
            'detail': {'type': 'string', 'description': 'Extra detail shown on the phone.'},
            'timeoutSec': {'type': 'integer', 'description': 'Timeout in seconds, default 60.'},
            'sessionId': {'type': 'string', 'description': 'Chat session for the request.'},
        },
    },
    'device.health': {
        'description': 'Phone sync status: battery, network and band connection.',
        'required': {},
        'optional': {},
    },
}

DEVICE_GUIDE = """# 小米手环 Muse 手机同步器

这是运行在安卓手机上的 Muse 同步器设备。它把 Muse 的对话、动态、目标、空间和批准请求
同步到小米手环 9 的 Vela 快应用（192x490 胶囊屏，只显示纯文本与预处理片段）。

## 命令

- `band.notify`：在手机同步器界面显示一条通知，参数 `title`（必填）、`body`、`level`。
- `band.show`：在手环屏幕显示一条简短纯文本，参数 `text`（必填）、`title`。
- `band.ask`：请求用户批准一项操作；同步器会在手环上显示全屏批准页，参数 `title`（必填）、
  `kind`、`target`、`detail`、`timeoutSec`、`sessionId`。用户处理后结果经对话回传。
- `device.health`：返回手机电量、网络状态与手环连接状态（由宿主注入，不含任何凭据）。

本设备不提供 `system.run`、文件读写或任意命令执行；不要尝试调用未列出的命令。

## 使用与限制

- 手环端只显示同步器预处理好的消息片段；回复完整下发，不流式、不逐字。
- 手环历史先取最近 20 条，缓存约 60 条；离线时显示缓存并排队发送。
- 批准只有一次提醒并强震，超时默认拒绝；离线时不能处理批准。
- 无语音通话、语音输入、音频转发；图片只传输极低分辨率压缩图。
"""


class SdkError(Exception):
    def __init__(self, message, code='sdk_error', status=None):
        super().__init__(message)
        self.code = code
        self.status = status


class SdkUnavailableError(SdkError):
    def __init__(self, message='musegadget SDK is not installed'):
        super().__init__(message, code='sdk_unavailable')


class ApprovalRequest(dict):
    pass


def map_activity_state(activity_code):
    """Map SDK activity_code to protocol status state.

    thinking / replying / searching. None means no state change.
    """
    if not isinstance(activity_code, str):
        return None
    code = activity_code.strip().lower()
    if code in ('researching', 'searching'):
        return 'searching'
    if code in ('thinking', 'planning'):
        return 'thinking'
    if code in ('responding', 'generating', 'processing', 'executing', 'working', 'speaking'):
        return 'replying'
    return None


def to_sdk_session_id(session_id):
    """Map protocol session IDs to SDK/LinkSession IDs.

    The phone protocol uses ``'main'`` for the main chat, while the real SDK
    uses ``None`` for the main chat and a non-empty string for side chats.
    Passing ``'main'`` to ``LinkSession.send_chat``/``subscribe_chat`` would
    target a *side chat* named ``main`` instead of the main conversation.
    """
    if session_id is None or session_id == '' or session_id == 'main':
        return None
    return session_id


def _final_text(payload):
    if not isinstance(payload, dict):
        return None
    for key in ('display_text', 'transcript', 'text'):
        val = payload.get(key)
        if isinstance(val, str):
            return val
    content = payload.get('content')
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and item.get('type') == 'text' and isinstance(item.get('text'), str):
                if isinstance(item.get('recipient'), str) and item['recipient'].strip().lower() == 'commentary':
                    continue
                parts.append(item['text'])
        return '\n'.join(parts)
    return None


class _LocalTurn(object):
    """Fallback turn collector with MuseTurn-compatible observable state.

    Used when musegadget is unavailable (tests / pure-Python runs). The real
    SDK path uses musegadget.muse_turn.MuseTurn.
    """

    def __init__(self, session_id=None):
        self.session_id = session_id
        self.acknowledged = False
        self.busy = False
        self.task_finished = False
        self.activity_code = None
        self.replies = {}
        self._pending = []
        self._user_ids = set()
        self._reply_keys = {}
        self._status = None
        self.last_activity = time.monotonic()

    def acknowledge(self, response):
        result = response.get('result', response) if isinstance(response, dict) else {}
        if not isinstance(result, dict):
            result = {}
        ids = set()
        for k in ('message_id', 'reply_to_message_id'):
            v = result.get(k)
            if isinstance(v, str) and v:
                ids.add(v)
        if not ids:
            raise SdkError('Muse acknowledgement omitted the user message ID', code='bad_ack')
        self._user_ids = ids
        if self.session_id is None and isinstance(result.get('session_id'), str):
            self.session_id = result['session_id']
        self.acknowledged = True
        held = []
        pending, self._pending = self._pending, []
        for ev in pending:
            held.extend(self.feed(ev))
        return held

    def feed(self, event):
        out = []
        if not isinstance(event, dict) or event.get('type') != 'event':
            return out
        payload = event.get('payload')
        if not isinstance(payload, dict):
            return out
        ev_session = payload.get('session_id') or event.get('session_id')
        if ev_session and self.session_id and ev_session != self.session_id:
            return out
        if not self.acknowledged:
            self._pending.append(event)
            return out
        name = event.get('event')
        self.last_activity = time.monotonic()
        if name in ('agent.status', 'task.status'):
            activity = payload.get('activity_code')
            status = payload.get('status')
            terminal = isinstance(status, str) and status in ('completed', 'failed', 'errored', 'cancelled', 'canceled')
            if isinstance(activity, str):
                self.busy = activity not in ('', 'online', 'idle') and not terminal
                if name == 'agent.status':
                    self.activity_code = activity
            elif isinstance(status, str):
                self.busy = status not in ('', 'idle') and not terminal
            if name == 'task.status' and terminal:
                self.task_finished = True
                self.busy = False
            if name == 'agent.status' and isinstance(activity, str):
                out.append({'kind': 'status', 'activity_code': activity,
                            'activity_text': payload.get('activity_text')})
            if name == 'task.status' and terminal:
                out.append({'kind': 'task_finished'})
            return out
        if name in ('delta.message_start', 'delta.text_append', 'delta.message_done', 'message.assistant'):
            if payload.get('role') == 'user' or name == 'message.user':
                return out
            mid = payload.get('message_id') or event.get('message_id') or payload.get('id')
            if not isinstance(mid, str) or not mid:
                return out
            parent = payload.get('reply_to_message_id') or payload.get('parent_message_id')
            if parent and parent not in self._user_ids and parent not in self._reply_keys:
                return out
            key = self._reply_keys.get(mid, mid)
            rep = self.replies.get(key, {'message_id': mid, 'text': '', 'streamed': '', 'done': False})
            if name == 'delta.text_append' and isinstance(payload.get('text'), str):
                rep['text'] += payload['text']
                rep['streamed'] += payload['text']
            if name in ('delta.message_done', 'message.assistant'):
                ft = _final_text(payload)
                if ft is not None:
                    rep['text'] = ft
                if name == 'delta.message_done' or payload.get('display_text_ready') is not False:
                    rep['done'] = True
            self.replies[key] = rep
            self._reply_keys[mid] = key
            out.append({'kind': 'reply', 'message_id': mid, 'text': rep['text'],
                        'done': rep['done']})
            return out
        return out

    def complete(self, now=None):
        if not self.acknowledged:
            return False
        all_done = all(r.get('done') for r in self.replies.values())
        if not all_done:
            return False
        if self.task_finished:
            return not self.busy
        now_val = time.monotonic() if now is None else now
        return (not self.busy) and (now_val - self.last_activity >= 3.0)

    def reply_text(self):
        texts = []
        for rep in self.replies.values():
            t = (rep.get('text') or '').strip()
            if t:
                texts.append(t)
        return '\n\n'.join(texts)

    def reply_message_id(self):
        if not self.replies:
            return None
        keys = list(self.replies.keys())
        return self.replies[keys[-1]].get('message_id') or keys[-1]


class _TurnWrapper(object):
    """Uses musegadget.muse_turn.MuseTurn when importable, else _LocalTurn."""

    def __init__(self, session_id=None):
        self._sdk = None
        self._turn = None
        self._local = None
        try:
            from musegadget.muse_turn import MuseTurn  # lazy optional import
            self._sdk = MuseTurn
            self._turn = MuseTurn(session_id)
        except Exception:
            self._local = _LocalTurn(session_id)
        self.session_id = session_id

    @property
    def activity_code(self):
        if self._turn is not None:
            return getattr(self._turn, 'activity_code', None)
        return self._local.activity_code

    def acknowledge(self, result, ack):
        if self._turn is not None:
            return self._turn.acknowledge(ack)
        return self._local.acknowledge(ack)

    def feed(self, event):
        if self._turn is not None:
            return self._turn.feed(event)
        return self._local.feed(event)

    def complete(self, now=None):
        if self._turn is not None:
            return self._turn.complete(time.monotonic() if now is None else now)
        return self._local.complete(now)

    def reply_text(self):
        if self._turn is not None:
            return '\n\n'.join(r.text.strip() for r in self._turn.replies.values() if r.text.strip())
        return self._local.reply_text()

    def reply_message_id(self):
        if self._turn is not None:
            if not self._turn.replies:
                return None
            keys = list(self._turn.replies.keys())
            return self._turn.replies[keys[-1]].message_id
        return self._local.reply_message_id()

    def session_id_resolved(self, ack):
        if self.session_id:
            return self.session_id
        if self._turn is not None and getattr(self._turn, 'session_id', None):
            return self._turn.session_id
        if self._local is not None and self._local.session_id:
            return self._local.session_id
        if isinstance(ack, dict) and isinstance(ack.get('session_id'), str):
            return ack['session_id']
        return 'main'


class FakeSession(object):
    """In-memory LinkSession stand-in for tests and bridge fake mode."""

    def __init__(self):
        self.calls = []
        self.requests = []
        self.side_chats = set()
        self._script = {}
        self._pending = {}
        self._waiters = []
        self._seq = 0
        self.request_handler = None
        self.connected = True

    def queue_reply(self, session_id=None, text='', message_id=None, activity_codes=None,
                    chunks=None):
        sid = session_id or 'main'
        self._script.setdefault(sid, []).append({
            'text': text,
            'message_id': message_id,
            'activity_codes': activity_codes or ['thinking'],
            'chunks': chunks,
        })

    def _next_reply_item(self, sid, message):
        queue = self._script.get(sid)
        if queue:
            return queue.pop(0)
        # Default fake reply echoes the user text (useful for smoke tests).
        return {'text': '收到：' + message, 'message_id': None,
                'activity_codes': ['thinking'], 'chunks': None}

    async def send_chat(self, message, session_id=None, *, output_modality='text', device=None):
        sid = session_id or 'main'
        self.calls.append({'op': 'send_chat', 'message': message, 'session_id': sid,
                           'output_modality': output_modality})
        self._seq += 1
        user_id = 'u-%d' % self._seq
        item = self._next_reply_item(sid, message)
        if not item.get('message_id'):
            item['message_id'] = 'a-%d' % self._seq
        self._pending.setdefault(sid, []).append(item)
        for w_sid, ev in list(self._waiters):
            if w_sid == sid:
                ev.set()
        return {
            'ok': True,
            'status': 200,
            'response': {
                'message_id': user_id,
                'reply_to_message_id': user_id,
                'session_id': sid,
                'is_thread': bool(session_id),
            },
        }

    def _events_for(self, sid, item):
        codes = item.get('activity_codes') or []
        for code in codes:
            yield {'type': 'event', 'event': 'agent.status',
                   'payload': {'session_id': sid, 'activity_code': code, 'activity_text': ''}}
        mid = item.get('message_id')
        yield {'type': 'event', 'event': 'delta.message_start',
               'payload': {'session_id': sid, 'message_id': mid}}
        chunks = item.get('chunks')
        if chunks:
            for part in chunks:
                yield {'type': 'event', 'event': 'delta.text_append',
                       'payload': {'session_id': sid, 'message_id': mid, 'text': part}}
        else:
            yield {'type': 'event', 'event': 'delta.text_append',
                   'payload': {'session_id': sid, 'message_id': mid, 'text': item.get('text') or ''}}
        yield {'type': 'event', 'event': 'delta.message_done',
               'payload': {'session_id': sid, 'message_id': mid}}
        yield {'type': 'event', 'event': 'task.status',
               'payload': {'session_id': sid, 'status': 'completed', 'task_id': 't-' + mid}}

    async def subscribe_chat(self, session_id=None, *, opened=None):
        sid = session_id or 'main'
        if opened is not None:
            opened.set()
        while True:
            if self._pending.get(sid):
                item = self._pending[sid].pop(0)
                for ev in self._events_for(sid, item):
                    yield ev
                return
            ev = asyncio.Event()
            self._waiters.append((sid, ev))
            try:
                await asyncio.wait_for(ev.wait(), timeout=5.0)
            finally:
                try:
                    self._waiters.remove((sid, ev))
                except ValueError:
                    pass

    async def open_side_chat(self, session_id):
        self.calls.append({'op': 'open_side_chat', 'session_id': session_id})
        exists = session_id in self.side_chats
        return {'session_id': session_id, 'exists': exists}

    async def request(self, method, path, body=b'', *, headers=None, timeout=60,
                      service='daemon'):
        self.requests.append({'method': method, 'path': path, 'body': body,
                              'headers': headers, 'service': service})
        if self.request_handler is not None:
            result = self.request_handler(method, path, body, headers, service)
            if inspect.isawaitable(result):
                result = await result
            if isinstance(result, dict):
                return result
        return {'ok': True, 'status': 200, 'response': {}}


class FakeSdk(FakeSession):
    pass


def _make_headers(pairs):
    if not pairs:
        return []
    try:
        from musegadget.noise import Header  # lazy
        return [Header(k, v) for k, v in pairs]
    except Exception:
        return [(k, v) for k, v in pairs]


class MuseSdkAdapter(object):
    def __init__(self, session=None, on_status=None, on_reply=None,
                 on_approval_request=None, on_approval_resolved=None,
                 on_error=None, host_provider=None, loop=None,
                 model_id='muse-band-phone-sync', model_name='Muse Band Phone Sync',
                 guide=None, reply_timeout=90.0, open_timeout=10.0):
        self.session = session if session is not None else FakeSession()
        self.on_status = on_status
        self.on_reply = on_reply
        self.on_approval_request = on_approval_request
        self.on_approval_resolved = on_approval_resolved
        self.on_error = on_error
        self.host_provider = host_provider
        self.loop = loop
        self.model_id = model_id
        self.model_name = model_name
        self.guide = DEVICE_GUIDE if guide is None else guide
        self.reply_timeout = reply_timeout
        self.open_timeout = open_timeout
        self.acks = {}
        self.pending_approvals = {}
        self.resolved_approvals = {}
        self.status_events = []
        self._approval_seq = 0
        self.relay_approval_via_chat = False

    # ---- callbacks / sync-async dispatch ----

    def set_callbacks(self, on_status=None, on_reply=None, on_approval_request=None,
                      on_approval_resolved=None, on_error=None):
        if on_status is not None:
            self.on_status = on_status
        if on_reply is not None:
            self.on_reply = on_reply
        if on_approval_request is not None:
            self.on_approval_request = on_approval_request
        if on_approval_resolved is not None:
            self.on_approval_resolved = on_approval_resolved
        if on_error is not None:
            self.on_error = on_error

    def _dispatch(self, coro):
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if self.loop is not None and self.loop.is_running():
            if running is self.loop:
                return asyncio.ensure_future(coro)
            return asyncio.run_coroutine_threadsafe(coro, self.loop)
        if running is not None:
            return asyncio.ensure_future(coro)
        return asyncio.run(coro)

    def _emit_status(self, session_id, state, text=None):
        if self.status_events and self.status_events[-1] == (session_id, state):
            return
        self.status_events.append((session_id, state))
        if self.on_status is not None:
            try:
                if text is None:
                    self.on_status(session_id, state)
                else:
                    self.on_status(session_id, state, text)
            except TypeError:
                try:
                    self.on_status(session_id, state)
                except Exception:
                    pass
            except Exception:
                pass

    def _emit_error(self, error):
        if self.on_error is not None:
            try:
                self.on_error(error)
            except Exception:
                pass

    # ---- chat ----

    def send_chat(self, session_id, text, client_msg_id=None):
        return self._dispatch(self.send_chat_async(session_id, text, client_msg_id=client_msg_id))

    async def send_chat_async(self, session_id, text, client_msg_id=None):
        return await self._send_and_collect(session_id, text, client_msg_id=client_msg_id)

    async def _send_and_collect(self, session_id, text, client_msg_id=None):
        sid = session_id or 'main'
        sdk_sid = to_sdk_session_id(sid)
        turn = _TurnWrapper(sdk_sid)
        opened = asyncio.Event()
        done = asyncio.Event()
        current_state = {'state': None}
        stream_error = {'error': None}

        def handle_events(events):
            for ev in events:
                kind = None
                activity_code = None
                if isinstance(ev, dict):
                    kind = ev.get('kind')
                    activity_code = ev.get('activity_code')
                else:
                    cls = type(ev).__name__
                    if cls == 'AgentStatus':
                        kind = 'status'
                        activity_code = getattr(ev, 'activity_code', None)
                    elif cls == 'Reply':
                        kind = 'reply'
                    elif cls == 'TaskFinished':
                        kind = 'task_finished'
                if kind == 'status':
                    mapped = map_activity_state(activity_code)
                    if mapped and mapped != current_state['state']:
                        current_state['state'] = mapped
                        self._emit_status(sid, mapped)
                elif kind == 'reply':
                    if current_state['state'] != 'replying':
                        current_state['state'] = 'replying'
                        self._emit_status(sid, 'replying')

        async def consume():
            try:
                async for ev in self.session.subscribe_chat(sdk_sid, opened=opened):
                    events = turn.feed(ev)
                    handle_events(events)
                    if turn.complete():
                        done.set()
                        break
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                stream_error['error'] = exc
            finally:
                done.set()

        consumer = asyncio.ensure_future(consume())
        try:
            try:
                await asyncio.wait_for(opened.wait(), timeout=self.open_timeout)
            except asyncio.TimeoutError:
                pass
            self._emit_status(sid, 'thinking')
            result = await self.session.send_chat(text, sdk_sid)
            ack = self._acknowledge(result)
            if client_msg_id:
                self.acks[client_msg_id] = ack
            events = turn.acknowledge(result, ack)
            handle_events(events)
            if turn.complete():
                done.set()
            if not done.is_set():
                try:
                    await asyncio.wait_for(done.wait(), timeout=self.reply_timeout)
                except asyncio.TimeoutError:
                    raise SdkError('Muse reply timeout', code='timeout')
            if stream_error['error'] is not None and not turn.reply_text():
                raise SdkError('chat subscription failed: %s' % type(stream_error['error']).__name__,
                               code='stream_error')
            text_out = turn.reply_text()
            message_id = turn.reply_message_id() or (ack.get('reply_to_message_id') if isinstance(ack, dict) else None)
            resolved_sid = sid if sdk_sid is None else (turn.session_id_resolved(ack) or sid)
            reply = {
                'sessionId': resolved_sid,
                'messageId': message_id or ('a-' + str(now_ms())),
                'role': 'assistant',
                'text': text_out,
                'revision': 1,
                'activityCode': turn.activity_code,
            }
            if client_msg_id:
                reply['clientMsgId'] = client_msg_id
            if isinstance(ack, dict):
                reply['ack'] = ack
                if isinstance(ack.get('message_id'), str):
                    reply['ackMessageId'] = ack['message_id']
            if self.on_reply is not None:
                try:
                    self.on_reply(reply)
                except Exception:
                    pass
            self._emit_status(sid, 'idle')
            return reply
        except Exception as exc:
            self._emit_status(sid, 'idle')
            self._emit_error(exc)
            raise
        finally:
            if not consumer.done():
                consumer.cancel()
            try:
                await consumer
            except (asyncio.CancelledError, Exception):
                pass

    def _acknowledge(self, result):
        if not isinstance(result, dict):
            raise SdkError('invalid chat result', code='bad_ack')
        if not result.get('ok'):
            raise SdkError('Muse rejected conversation request: HTTP %s' % result.get('status'),
                           code='rejected', status=result.get('status'))
        response = result.get('response')
        if not isinstance(response, dict):
            raise SdkError('Muse did not acknowledge the request', code='bad_ack')
        return response

    async def subscribe_chat(self, session_id=None, opened=None):
        async for ev in self.session.subscribe_chat(to_sdk_session_id(session_id), opened=opened):
            yield ev

    # ---- side chat / raw request ----

    def open_side_chat(self, session_id):
        return self._dispatch(self.open_side_chat_async(session_id))

    async def open_side_chat_async(self, session_id):
        side = await self.session.open_side_chat(session_id)
        if isinstance(side, dict):
            return {'sessionId': side.get('session_id') or session_id,
                    'exists': bool(side.get('exists'))}
        return {'sessionId': getattr(side, 'session_id', session_id),
                'exists': bool(getattr(side, 'exists', False))}

    def request(self, method, path, body=b'', headers=None, timeout=60, service='daemon'):
        return self._dispatch(self.request_async(method, path, body, headers=headers,
                                                 timeout=timeout, service=service))

    async def request_async(self, method, path, body=b'', headers=None, timeout=60,
                            service='daemon'):
        try:
            result = await self.session.request(method, path, body, headers=headers,
                                                timeout=timeout, service=service)
            if not isinstance(result, dict):
                return {'ok': False, 'status': None, 'response': None,
                        'error': 'invalid SDK response'}
            return result
        except Exception as exc:
            return {'ok': False, 'status': getattr(exc, 'status', None), 'response': None,
                    'error': type(exc).__name__ + ': ' + str(exc)}

    def get_chat_history(self, limit=1):
        return self._dispatch(self.get_chat_history_async(limit))

    async def get_chat_history_async(self, limit=1):
        """GET /chat/history?limit=N (device-token operation).

        Response structure is not documented in the SDK; parsed defensively.
        Returns explicit error on failure; never guesses fields.
        """
        n = limit if isinstance(limit, int) and limit > 0 else 1
        res = await self.request_async('GET', '/chat/history?limit=%d' % n)
        out = {
            'ok': bool(res.get('ok')),
            'status': res.get('status'),
            'unverified': True,
            'note': 'SDK 文档未写明 /chat/history 响应结构，仅防御式解析',
        }
        if not res.get('ok'):
            out['error'] = res.get('error') or ('HTTP %s' % res.get('status'))
            out['messages'] = None
            out['raw'] = res.get('response')
            return out
        raw = res.get('response')
        out['raw'] = raw
        messages = None
        if isinstance(raw, list):
            messages = raw
        elif isinstance(raw, dict):
            for key in ('messages', 'history', 'items'):
                val = raw.get(key)
                if isinstance(val, list):
                    messages = val
                    break
            if messages is None and isinstance(raw.get('result'), dict):
                inner = raw['result']
                for key in ('messages', 'history', 'items'):
                    val = inner.get(key)
                    if isinstance(val, list):
                        messages = val
                        break
        if messages is None:
            out['messages'] = None
            out['error'] = 'unrecognized /chat/history response structure'
        else:
            out['messages'] = messages
        return out

    def get_fs_raw(self, path, range_start=None, range_end=None, range_header=None):
        return self._dispatch(self.get_fs_raw_async(path, range_start, range_end, range_header))

    async def get_fs_raw_async(self, path, range_start=None, range_end=None, range_header=None):
        """GET /fs/raw/<path> with optional Range header (device-token op)."""
        if not isinstance(path, str) or not path:
            return {'ok': False, 'status': None, 'data': None, 'error': 'path is required'}
        rel = path.lstrip('/')
        encoded = '/'.join(_percent_encode_segment(seg) for seg in rel.split('/'))
        headers = []
        if range_header is not None:
            headers.append(('Range', range_header))
        elif range_start is not None or range_end is not None:
            end = '' if range_end is None else str(int(range_end))
            start = '' if range_start is None else str(int(range_start))
            headers.append(('Range', 'bytes=%s-%s' % (start, end)))
        res = await self.request_async('GET', '/fs/raw/' + encoded,
                                       headers=_make_headers(headers))
        out = {'ok': bool(res.get('ok')), 'status': res.get('status'),
               'response': res.get('response'), 'unverified': True}
        if not res.get('ok'):
            out['error'] = res.get('error') or ('HTTP %s' % res.get('status'))
        return out

    def upload_fs(self, path, data, overwrite=True, create_parent=True,
                  filename='upload.bin'):
        return self._dispatch(self.upload_fs_async(path, data, overwrite, create_parent, filename))

    async def upload_fs_async(self, path, data, overwrite=True, create_parent=True,
                              filename='upload.bin'):
        """POST /fs/upload multipart/form-data (device-token op)."""
        if not isinstance(path, str) or not path:
            return {'ok': False, 'status': None, 'error': 'path is required'}
        if isinstance(data, str):
            raw = data.encode('utf-8')
        elif isinstance(data, (bytes, bytearray)):
            raw = bytes(data)
        else:
            return {'ok': False, 'status': None, 'error': 'data must be bytes'}
        boundary = '----muse-sync-' + uuid.uuid4().hex
        parts = []
        def field(name, value):
            parts.append(('--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n' %
                          (boundary, name, value)).encode('utf-8'))
        field('path', path)
        field('overwrite', 'true' if overwrite else 'false')
        field('create_parent', 'true' if create_parent else 'false')
        safe_name = filename.replace('"', '')
        parts.append(('--%s\r\nContent-Disposition: form-data; name="file"; filename="%s"\r\n'
                      'Content-Type: application/octet-stream\r\n\r\n' % (boundary, safe_name)).encode('utf-8'))
        parts.append(raw)
        parts.append(('\r\n--%s--\r\n' % boundary).encode('utf-8'))
        body = b''.join(parts)
        headers = _make_headers([('Content-Type', 'multipart/form-data; boundary=' + boundary)])
        res = await self.request_async('POST', '/fs/upload', body, headers=headers)
        out = {'ok': bool(res.get('ok')), 'status': res.get('status'),
               'response': res.get('response'), 'unverified': True}
        if not res.get('ok'):
            out['error'] = res.get('error') or ('HTTP %s' % res.get('status'))
        return out

    # ---- approval fallback (SDK has no approval event/API) ----

    def create_approval_request(self, title, kind='run', target=None, detail=None,
                                options=None, timeout_sec=60, session_id='main'):
        self._approval_seq += 1
        approval_id = 'ap-' + uuid.uuid4().hex[:12] + '-' + str(self._approval_seq)
        if not isinstance(options, list) or not options:
            options = [
                {'id': 'once', 'label': '仅这次允许', 'style': 'primary'},
                {'id': 'always', 'label': '始终允许', 'style': 'ghost'},
                {'id': 'deny', 'label': '拒绝', 'style': 'danger'},
            ]
        payload = {
            'approvalId': approval_id,
            'kind': kind or 'run',
            'title': str(title or '需要批准'),
            'options': options,
            'timeoutSec': int(timeout_sec) if isinstance(timeout_sec, (int, float)) and timeout_sec > 0 else 60,
            'ts': now_ms(),
            'sessionId': session_id or 'main',
        }
        if target is not None:
            payload['target'] = str(target)
        if detail is not None:
            payload['detail'] = str(detail)
        self.pending_approvals[approval_id] = payload
        if self.on_approval_request is not None:
            try:
                self.on_approval_request(payload)
            except Exception:
                pass
        return payload

    def resolve_approval(self, approval_id, decision, by='band', reason=None):
        if approval_id in self.resolved_approvals:
            return dict(self.resolved_approvals[approval_id])
        payload = self.pending_approvals.pop(approval_id, None)
        if payload is None:
            return {'ok': False, 'error': 'unknown approval', 'approvalId': approval_id}
        result = {
            'approvalId': approval_id,
            'decision': decision,
            'by': by,
            'ts': now_ms(),
        }
        if reason is not None:
            result['reason'] = reason
        self.resolved_approvals[approval_id] = result
        if self.on_approval_resolved is not None:
            try:
                self.on_approval_resolved(result)
            except Exception:
                pass
        if self.relay_approval_via_chat:
            # SDK has no approval reply API; fallback is relaying via main chat.
            try:
                self.send_chat('main', '批准结果：%s %s' % (approval_id, decision))
            except Exception:
                pass
        return result

    # ---- device commands ----

    def handle_device_command(self, name, params=None, timeout_ms=None):
        params = params if isinstance(params, dict) else {}
        if name == 'band.notify':
            title = params.get('title')
            if not isinstance(title, str) or not title.strip():
                return {'ok': False, 'error': 'title is required'}
            return {'ok': True, 'payload': {'notified': True, 'title': title.strip(),
                                             'body': str(params.get('body') or ''),
                                             'level': str(params.get('level') or 'info')}}
        if name == 'band.show':
            text = params.get('text')
            if not isinstance(text, str) or not text.strip():
                return {'ok': False, 'error': 'text is required'}
            return {'ok': True, 'payload': {'shown': True, 'text': text.strip(),
                                             'title': str(params.get('title') or '')}}
        if name == 'band.ask':
            title = params.get('title')
            if not isinstance(title, str) or not title.strip():
                return {'ok': False, 'error': 'title is required'}
            timeout_sec = params.get('timeoutSec')
            if timeout_sec is None:
                timeout_sec = 60
            elif isinstance(timeout_sec, bool) or not isinstance(timeout_sec, (int, float)):
                return {'ok': False, 'error': 'timeoutSec must be a number'}
            payload = self.create_approval_request(
                title=title.strip(),
                kind=params.get('kind') or 'run',
                target=params.get('target'),
                detail=params.get('detail'),
                options=params.get('options') if isinstance(params.get('options'), list) else None,
                timeout_sec=timeout_sec,
                session_id=params.get('sessionId') or 'main',
            )
            return {'ok': True, 'payload': {'approvalId': payload['approvalId'], 'status': 'pending'}}
        if name == 'device.health':
            health = {
                'battery': None,
                'network': None,
                'bandConnected': False,
                'version': '1.0.0',
            }
            provider = self.host_provider
            if callable(provider):
                try:
                    supplied = provider()
                except Exception as exc:
                    return {'ok': False, 'error': 'health provider failed: ' + type(exc).__name__}
            elif isinstance(provider, dict):
                supplied = provider
            else:
                supplied = {}
            if isinstance(supplied, dict):
                health.update(supplied)
            return {'ok': True, 'payload': health}
        return {'ok': False, 'error': 'unsupported command: ' + str(name)}

    def build_device_description(self, node_id='phone-sync', display_name='Muse Band Phone Sync',
                                 version='1.0.0', commands=None):
        """Construct SDK DeviceDescription via public AGENTS.md interface.

        Does not duplicate SDK internals: uses musegadget.link_client.DeviceDescription.
        """
        try:
            from musegadget.link_client import DeviceDescription
        except Exception:
            raise SdkUnavailableError('musegadget SDK is not installed; DeviceDescription unavailable')
        return DeviceDescription(
            node_id=node_id,
            display_name=display_name,
            version=version,
            commands=commands if commands is not None else PHONE_COMMAND_SPECS,
            model_id=self.model_id,
            model_name=self.model_name,
            guide=self.guide,
        )

    # ---- image helpers (Pillow optional) ----

    def compress_avatar(self, image_bytes, size=50):
        return compress_avatar(image_bytes, size=size)

    def compress_image(self, image_bytes, max_size=96):
        return compress_image(image_bytes, max_size=max_size)


def _percent_encode_segment(seg):
    out = []
    for b in seg.encode('utf-8'):
        c = chr(b)
        if c.isalnum() or c in "-_.~":
            out.append(c)
        else:
            out.append('%%%02X' % b)
    return ''.join(out)


def _require_pil():
    try:
        from PIL import Image  # type: ignore
        return Image
    except Exception:
        raise SdkError('Pillow is not installed; cannot compress images', code='pil_unavailable')


def compress_image(image_bytes, max_size=96, mime='image/png'):
    Image = _require_pil()
    try:
        img = Image.open(BytesIO(bytes(image_bytes)))
        if img.mode not in ('RGB', 'RGBA'):
            img = img.convert('RGBA' if 'A' in img.getbands() else 'RGB')
        img.thumbnail((max_size, max_size), Image.LANCZOS)
        out = BytesIO()
        img.save(out, format='PNG', optimize=True)
        raw = out.getvalue()
    except Exception as exc:
        raise SdkError('invalid image: ' + type(exc).__name__, code='bad_image')
    return {
        'mime': mime,
        'width': img.width,
        'height': img.height,
        'bytes': len(raw),
        'data': base64_encode(raw),
        'raw': raw,
    }


def compress_avatar(image_bytes, size=50):
    return compress_image(image_bytes, max_size=size, mime='image/png')

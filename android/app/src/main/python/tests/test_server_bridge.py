# -*- coding: utf-8 -*-
"""End-to-end backend tests: fake band <-> PhoneSyncServer <-> FakeSdk <-> MuseSyncBridge.

Covers the acceptance items that pure unit tests did not: real (in-process)
message round trip with byte counts and incremental stats, chunked large reply,
code on-demand fetch, history pagination, approval lifecycle (band/phone/timeout,
idempotency), theme/avatar sync, board data channel + sync reconciliation, and
the Kotlin-facing bridge contract (JSON status/diagnostics/events, desensitized
diagnostics).
"""

import base64
import json
import os
import struct
import sys
import tempfile
import unittest
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
PY_ROOT = os.path.dirname(HERE)
if PY_ROOT not in sys.path:
    sys.path.insert(0, PY_ROOT)

from muse_sync import protocol as P  # noqa: E402
from muse_sync.bridge import MuseSyncBridge  # noqa: E402
from muse_sync.preprocess import buildMessage  # noqa: E402
from muse_sync.sdk_adapter import FakeSession, FakeSdk, MuseSdkAdapter  # noqa: E402
from muse_sync.server import PhoneSyncServer  # noqa: E402
from muse_sync.store import BoardStore, MessageStore  # noqa: E402


def _make_png(width, height, rgb=(255, 107, 129)):
    raw = b''.join(b'\x00' + bytes(rgb) * width for _ in range(height))

    def chunk(tag, data):
        return (struct.pack('>I', len(data)) + tag + data +
                struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff))

    return (b'\x89PNG\r\n\x1a\n' +
            chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)) +
            chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))


class FakeClock(object):
    def __init__(self):
        self.nowMs = 0
        self.seq = 1
        self.timers = {}

    def now(self):
        return self.nowMs

    def setTimeout(self, fn, ms):
        tid = self.seq
        self.seq += 1
        self.timers[tid] = {'fn': fn, 'at': self.nowMs + (ms or 0)}
        return tid

    def clearTimeout(self, tid):
        self.timers.pop(tid, None)

    def advance(self, ms):
        target = self.nowMs + ms
        guard = 0
        while guard < 100000:
            guard += 1
            next_id = None
            next_at = float('inf')
            for tid, t in self.timers.items():
                if t['at'] <= target and t['at'] < next_at:
                    next_at = t['at']
                    next_id = tid
            if next_id is None:
                break
            t = self.timers.pop(next_id)
            self.nowMs = t['at']
            t['fn']()
        self.nowMs = target


class ClockTimer(object):
    def __init__(self, clock):
        self.clock = clock

    def setTimeout(self, fn, ms):
        return self.clock.setTimeout(fn, ms)

    def clearTimeout(self, tid):
        return self.clock.clearTimeout(tid)

    def now(self):
        return self.clock.now()


def make_link(server, clock, hello=None):
    """Connect a fake band ProtocolSession to the server's session."""
    events = []

    class BandTransport(object):
        def send(self, raw):
            events.append({'from': 'band', 'raw': raw})
            server.handle_raw(raw)

    band = P.ProtocolSession(
        transport=BandTransport(),
        role='band',
        timer=ClockTimer(clock),
        hello=hello or {
            'role': 'band',
            'appVersion': '1.0.0',
            'deviceId': 'band-test',
            'caps': {'fragments': True, 'maxSegChars': 400},
        },
    )
    return band, events


class ServerFixture(object):
    def __init__(self, sdk=None, img_provider=None, state_dir=None, timer_clock=None):
        self.clock = FakeClock()
        self.timer = ClockTimer(self.clock)
        self.sdk = sdk if sdk is not None else FakeSession()
        self.adapter = MuseSdkAdapter(session=self.sdk)
        self.events = []
        self.tx = []
        self.state_dir = state_dir
        self.server = None
        self.band = None
        self.band_events = []
        self._img_provider = img_provider
        # late binding: server needs band.handleRaw, band needs server.handle_raw
        self.server = PhoneSyncServer(
            send_raw=self._send_to_band,
            adapter=self.adapter,
            state_dir=state_dir,
            timer=self.timer,
            on_event=self.events.append,
            img_provider=img_provider,
        )
        self.band, self.band_tx_log = make_link(self.server, self.clock)
        self.band_events = []
        self._wire_band_events()
        self.server.session.start()
        self.band.start()

    def _send_to_band(self, raw):
        self.tx.append(raw)
        self.band.handleRaw(raw)

    def _wire_band_events(self):
        for t in ('reply', 'status', 'history', 'code', 'img', 'data', 'theme',
                  'approval_req', 'approval_done', 'sync_ack', 'err'):
            self.band.on(t, self._collector(t))

    def _collector(self, t):
        def handler(payload=None, *rest):
            self.band_events.append({'type': t, 'payload': payload})
        return handler

    def of(self, t):
        return [e['payload'] for e in self.band_events if e['type'] == t]

    def close(self):
        try:
            self.server.close()
        except Exception:
            pass


class ServerRoundTripTest(unittest.TestCase):
    def setUp(self):
        self.fx = ServerFixture()

    def tearDown(self):
        self.fx.close()

    def test_handshake_and_small_chat_roundtrip_with_stats(self):
        fx = self.fx
        self.assertEqual(fx.server.session.state, 'ready')
        self.assertEqual(fx.band.state, 'ready')
        self.assertEqual(fx.band.peerHello['role'], 'phone')

        sdk = fx.sdk
        sdk.queue_reply('main', text='**你好**，我是 Muse。', message_id='a-1')
        stats0 = fx.server.session.stats()
        fid = fx.band.sendChat({'clientMsgId': 'c-1', 'sessionId': 'main',
                                'text': '你好，帮我看一下', 'ts': 1000})
        self.assertTrue(fid)

        # status thinking -> reply -> status idle all observed on the band
        statuses = [p.get('state') for p in fx.of('status')]
        self.assertIn('thinking', statuses)
        self.assertEqual(statuses[-1], 'idle')
        replies = fx.of('reply')
        self.assertEqual(len(replies), 1)
        reply = replies[0]
        self.assertEqual(reply['clientMsgId'], 'c-1')
        self.assertEqual(reply['messageId'], 'a-1')
        self.assertEqual(reply['role'], 'assistant')
        frags = reply['fragments']
        self.assertTrue(any(f.get('t') == 'p' for f in frags))
        runs = [r for f in frags if f.get('t') == 'p' for r in f.get('runs', [])]
        self.assertTrue(any(r.get('t') == 'b' and r.get('s') == '你好' for r in runs))

        # server stored both user and assistant messages; fake SDK saw one send_chat
        self.assertEqual(fx.server.message_store.length, 2)
        self.assertEqual([c['op'] for c in sdk.calls], ['send_chat'])
        self.assertEqual(sdk.calls[0]['message'], '你好，帮我看一下')

        # byte counters and incremental deltas are non-zero (log-number acceptance)
        stats1 = fx.server.session.stats()
        self.assertGreater(stats1['txFrames'], stats0['txFrames'])
        self.assertGreater(stats1['rxFrames'], stats0['rxFrames'])
        self.assertGreater(stats1['txBytes'], stats0['txBytes'])
        self.assertGreater(stats1['rxBytes'], stats0['rxBytes'])
        diag = fx.server.diagnostics()
        self.assertEqual(diag['messages'], 2)
        ev = diag['events']
        self.assertTrue(any(e['dir'] == 'rx' and e['type'] == 'send' and e['bytes'] > 0 for e in ev))
        self.assertTrue(any(e['dir'] == 'tx' and e['type'] == 'reply' and e['bytes'] > 0 for e in ev))
        # diagnostics are desensitized: only allowed keys, never message text
        allowed = {'dir', 'type', 'id', 'stage', 'bytes', 'latencyMs'}
        for e in ev:
            self.assertTrue(set(e.keys()) <= allowed, e)
        self.assertNotIn('帮我看一下', json.dumps(ev, ensure_ascii=False))

        # duplicate clientMsgId is idempotent: no second send_chat, same reply resent
        raw = P.encode_frame(P.make_frame('b-dup', 'send', {
            'clientMsgId': 'c-1', 'sessionId': 'main', 'text': '你好，帮我看一下', 'ts': 1000,
        }))
        fx.server.handle_raw(raw)
        self.assertEqual(len(sdk.calls), 1)
        self.assertEqual(fx.server.message_store.length, 2)
        self.assertEqual(len(fx.of('reply')), 2)
        self.assertEqual(fx.of('reply')[1]['messageId'], 'a-1')

    def test_large_reply_chunked_and_code_fetch(self):
        fx = self.fx
        fx.band.on('chunk', lambda *_: None)
        code = '\n'.join('print("line %d")' % i for i in range(60))
        md = ('这是一段很长的回复。' * 120) + '\n\n```python\n' + code + '\n```\n\n结尾段落。'
        fx.sdk.queue_reply('main', text=md, message_id='a-big')
        fx.band.sendChat({'clientMsgId': 'c-big', 'sessionId': 'main', 'text': '长回复', 'ts': 2000})
        replies = fx.of('reply')
        self.assertEqual(len(replies), 1)
        frags = replies[0]['fragments']
        self.assertGreater(len(frags), 1)
        # paragraphs are split to ~400 char segments; code body is not inline
        p_texts = [''.join(r.get('s', '') for r in f.get('runs', []))
                   for f in frags if f.get('t') == 'p']
        self.assertTrue(all(len(t) <= 400 for t in p_texts))
        self.assertGreaterEqual(len(p_texts), 2)
        code_frags = [f for f in frags if f.get('t') == 'code']
        self.assertEqual(len(code_frags), 1)
        code_id = code_frags[0].get('id')
        self.assertTrue(code_id)
        self.assertNotIn('print("line 59")', json.dumps(frags, ensure_ascii=False))
        stats = fx.server.session.stats()
        self.assertGreater(stats['chunksSent'], 0)

        # fetch code on demand in <=400 char windows
        collected = []
        offset = 0
        while True:
            fx.band.sendFrame('code_req', {'codeId': code_id, 'messageId': 'a-big',
                                           'offset': offset, 'limit': 400})
            pages = fx.of('code')
            page = pages[-1]
            self.assertEqual(page['codeId'], code_id)
            self.assertLessEqual(len(page['text']), 400)
            collected.append(page['text'])
            offset += len(page['text'])
            if page['eof']:
                break
        self.assertEqual(''.join(collected), code)
        self.assertEqual(page['totalChars'], len(code))

    def test_history_pagination(self):
        fx = self.fx
        for i in range(25):
            fx.server.message_store.addMessage(buildMessage({
                'id': 'u-%d' % i, 'role': 'user', 'ts': 1000 + i, 'revision': 1,
                'markdown': 'msg %d' % i, 'sessionId': 'main',
            })['message'])
        fx.band.sendFrame('history_req', {'sessionId': 'main', 'limit': 20})
        hist = fx.of('history')[-1]
        self.assertEqual(len(hist['messages']), 20)
        self.assertTrue(hist['hasOlder'])
        self.assertEqual(hist['messages'][0]['id'], 'u-5')
        oldest_ts = hist['messages'][0]['ts']
        fx.band.sendFrame('history_req', {'sessionId': 'main', 'limit': 20, 'beforeTs': oldest_ts})
        older = fx.of('history')[-1]
        self.assertEqual(len(older['messages']), 5)
        self.assertFalse(older['hasOlder'])
        self.assertEqual(older['messages'][0]['id'], 'u-0')

    def test_approval_band_phone_timeout_idempotent(self):
        fx = self.fx
        # 1) band-side approval: server creates request -> band sees approval_req
        req = fx.server.create_approval('运行命令', kind='run', target='ssh 手机服务器',
                                        detail='重启 dsh 服务', timeout_sec=60)
        aid = req['approvalId']
        reqs = fx.of('approval_req')
        self.assertEqual(len(reqs), 1)
        self.assertEqual(reqs[0]['approvalId'], aid)
        self.assertEqual([o['id'] for o in reqs[0]['options']], ['once', 'always', 'deny'])

        # band resolves -> approval_done broadcast, adapter notified
        fx.band.sendApprovalResult(aid, 'once')
        dones = fx.of('approval_done')
        self.assertEqual(len(dones), 1)
        self.assertEqual(dones[0]['decision'], 'once')
        self.assertEqual(dones[0]['by'], 'band')
        self.assertIn(aid, fx.adapter.resolved_approvals)

        # duplicate resolve is idempotent
        fx.band.sendApprovalResult(aid, 'deny')
        self.assertEqual(len(fx.of('approval_done')), 2)
        self.assertEqual(fx.of('approval_done')[-1]['decision'], 'once')

        # 2) phone-side resolution pushes approval_done to band
        req2 = fx.server.create_approval('删除文件', timeout_sec=30)
        aid2 = req2['approvalId']
        res = fx.server.submit_approval(aid2, 'always', by='phone')
        self.assertTrue(res['ok'])
        self.assertEqual(fx.of('approval_done')[-1]['approvalId'], aid2)
        self.assertEqual(fx.of('approval_done')[-1]['by'], 'phone')

        # 3) timeout defaults to deny with reason timeout
        req3 = fx.server.create_approval('访问网络', timeout_sec=5)
        aid3 = req3['approvalId']
        before = len(fx.of('approval_done'))
        fx.clock.advance(5000)
        dones = fx.of('approval_done')
        self.assertEqual(len(dones), before + 1)
        self.assertEqual(dones[-1]['approvalId'], aid3)
        self.assertEqual(dones[-1]['decision'], 'deny')
        self.assertEqual(dones[-1]['reason'], 'timeout')

        # 4) band.ask device command fallback creates approval and reaches band
        cmd = fx.adapter.handle_device_command('band.ask', {'title': '安装应用', 'target': 'apk'})
        self.assertTrue(cmd['ok'])
        aid4 = cmd['payload']['approvalId']
        self.assertEqual(fx.of('approval_req')[-1]['approvalId'], aid4)

    def test_theme_avatar_and_board_sync(self):
        fx = self.fx
        fx.server.set_theme_color('#ff6b81', assistant_name='千石ユノ', revision=1)
        theme = fx.of('theme')[-1]
        self.assertEqual(theme['themeColor'], '#ff6b81')
        self.assertEqual(theme['assistantName'], '千石ユノ')
        self.assertEqual(theme['revision'], 1)

        # avatar: 80x80 PNG compressed to 50x50 when Pillow is present;
        # without Pillow (e.g. minimal CI/Android) raw bytes are kept safely.
        png = _make_png(80, 80)
        fx.server.set_avatar(image_bytes=png, mime='image/png', rev=3)
        theme = fx.of('theme')[-1]
        self.assertEqual(theme['avatarRev'], 3)
        raw = base64.b64decode(theme['avatar']['data'])
        try:
            import PIL  # noqa: F401
            has_pil = True
        except Exception:
            has_pil = False
        if has_pil:
            self.assertEqual(theme['avatar']['width'], 50)
            self.assertEqual(theme['avatar']['height'], 50)
            self.assertLessEqual(len(raw), 8 * 1024)
        else:
            self.assertEqual(raw, png)

        # board data channel: full publish reaches band; delta merges; stale ignored
        res = fx.server.publish_data({
            'board': 'feed', 'mode': 'full', 'revision': 1, 'updatedAt': 100,
            'items': [{'id': 'f1', 'title': '动态一'}, {'id': 'f2', 'title': '动态二'}],
        })
        self.assertTrue(res['applied'])
        data = fx.of('data')[-1]
        self.assertEqual(data['board'], 'feed')
        self.assertEqual(len(data['items']), 2)
        res = fx.server.publish_data({
            'board': 'feed', 'mode': 'delta', 'revision': 2, 'updatedAt': 200,
            'items': [{'id': 'f3', 'title': '动态三'}], 'removedIds': ['f1'],
        })
        self.assertTrue(res['applied'])
        self.assertEqual(fx.of('data')[-1]['revision'], 2)
        self.assertEqual(fx.server.store.get_board('feed')['items'][0]['id'], 'f2')
        res = fx.server.publish_data({
            'board': 'feed', 'mode': 'full', 'revision': 1, 'items': [],
        })
        self.assertFalse(res['applied'])

        # invalid space rejected, valid space applied
        fx.server.publish_data({'board': 'spaces', 'mode': 'full', 'revision': 1,
                                'items': [{'id': 'sp1', 'schema': 'bad'}]})
        # invalid space is never stored/forwarded (validation error recorded)
        self.assertEqual(fx.server.store.get_board('spaces')['items'], [])
        self.assertTrue(fx.server.store.space_errors)
        if fx.of('data'):
            self.assertEqual(fx.of('data')[-1]['items'], [])
        space = {
            'schema': 'muse.space.v1', 'id': 'sp1', 'rev': 1, 'title': 'MC 看板',
            'updatedAt': 1700000000000,
            'components': [{'type': 'big', 'text': '运行中', 'tone': 'success'}],
        }
        ok = fx.server.publish_data({'board': 'spaces', 'mode': 'full', 'revision': 1,
                                     'items': [space]})
        self.assertTrue(ok['applied'])

        # reconnect + sync reconciles boards/theme and reports delivered/unknown ids
        fx.band.sendChat({'clientMsgId': 'c-sync', 'sessionId': 'main', 'text': 'hi', 'ts': 5000})
        fx.server.session.onTransportClose(None, 'bt_disconnected')
        self.assertEqual(fx.server.session.state, 'offline')
        fx.band.onTransportClose(None, 'bt_disconnected')
        fx.server.session.reconnect()
        fx.band.reconnect()
        self.assertEqual(fx.server.session.state, 'ready')
        fx.band.sendSync({'pending': ['c-sync', 'c-unknown'],
                          'dataRevs': {'feed': 1}, 'themeRev': 0})
        ack = fx.of('sync_ack')[-1]
        self.assertIn('c-sync', ack['delivered'])
        self.assertIn('c-unknown', ack['unknown'])
        self.assertGreater(ack['dataRevs']['feed'], 1)
        # stale board rev triggers full data resend for feed
        self.assertTrue(any(d['board'] == 'feed' for d in fx.of('data')[-3:]))

    def test_action_message_creates_chat_turn(self):
        fx = self.fx
        fx.sdk.queue_reply('main', text='已收到空间操作', message_id='a-act')
        fx.band.sendFrame('action', {
            'spaceId': 'sp1', 'rev': 1, 'actionId': 'refresh', 'kind': 'message',
            'payload': '查看服务器状态', 'ts': 7000,
        })
        self.assertEqual(len(fx.sdk.calls), 1)
        self.assertEqual(fx.sdk.calls[0]['message'], '查看服务器状态')
        self.assertEqual(fx.of('reply')[-1]['messageId'], 'a-act')


class ApprovalRelayTest(unittest.TestCase):
    def test_real_adapter_relays_approval_result_via_chat(self):
        sdk = FakeSession()
        adapter = MuseSdkAdapter(session=sdk)
        adapter.relay_approval_via_chat = True
        payload = adapter.create_approval_request('安装应用', target='apk', timeout_sec=30)
        res = adapter.resolve_approval(payload['approvalId'], 'once', by='band')
        self.assertEqual(res['decision'], 'once')
        self.assertTrue(any(c['op'] == 'send_chat' for c in sdk.calls))
        msg = sdk.calls[-1]['message']
        self.assertIn(payload['approvalId'], msg)
        self.assertIn('once', msg)


class BridgeContractTest(unittest.TestCase):
    def test_bridge_fake_sdk_full_flow_and_json_contract(self):
        tmp = tempfile.mkdtemp(prefix='muse-bridge-test-')
        bridge = MuseSyncBridge(
            state_dir=tmp,
            fake_sdk=True,
            host_provider=lambda: {'battery': 88, 'network': 'wifi'},
        )
        clock = FakeClock()
        bridge.server.timer = ClockTimer(clock)
        bridge.server.session.timer = bridge.server.timer

        out_to_band = []
        bridge_out = []
        bridge_events = []

        class BridgeTransport(object):
            def send(self, raw):
                bridge.on_incoming(raw)

        band = P.ProtocolSession(transport=BridgeTransport(), role='band',
                                 timer=ClockTimer(clock),
                                 hello={'role': 'band', 'appVersion': '1.0.0',
                                        'deviceId': 'band-test'})

        def to_band(raw):
            bridge_out.append(raw)
            band.handleRaw(raw)

        bridge.start(on_outgoing=to_band, on_event=bridge_events.append)
        bridge.on_band_connected()
        band.start()
        self.assertEqual(bridge.server.session.state, 'ready')

        status = json.loads(bridge.status_json())
        self.assertTrue(status['connected'])
        self.assertEqual(status['sdkMode'], 'fake')
        self.assertEqual(status['state'], 'ready')
        # Status may include the non-sensitive pairing summary (hasSdkToken /
        # sdkTokenProblem), but never a token value or credential field.
        self.assertNotIn('mgst_', json.dumps(status))
        self.assertNotIn('access_token', json.dumps(status))
        self.assertNotIn('refresh_token', json.dumps(status))
        self.assertEqual(status['pairing']['paired'], False)
        self.assertEqual(status['pairing']['hasSdkToken'], False)

        # chat via bridge (FakeSdk echoes)
        replies = []
        band.on('reply', lambda p, *_: replies.append(p))
        band.sendChat({'clientMsgId': 'c-bridge', 'sessionId': 'main', 'text': '你好', 'ts': 10})
        self.assertEqual(len(replies), 1)
        self.assertEqual(replies[0]['clientMsgId'], 'c-bridge')
        self.assertIn('收到：你好', json.dumps(replies[0], ensure_ascii=False))

        # theme + avatar update persisted and pushed
        themes = []
        band.on('theme', lambda p, *_: themes.append(p))
        out = bridge.set_theme_color('#4f8cff', assistant_name='Muse')
        self.assertEqual(out['themeColor'], '#4f8cff')
        self.assertEqual(themes[-1]['themeColor'], '#4f8cff')

        # approval through bridge + phone submit
        req = bridge.server.create_approval('测试批准', timeout_sec=10)
        aid = req['approvalId']
        self.assertTrue(bridge.submit_approval(aid, 'allow', by='phone'))
        self.assertFalse(bridge.submit_approval(aid, 'allow', by='phone') is False)

        # events queue drained once and callback fired
        events = bridge.drain_events()
        self.assertTrue(any(e.get('type') == 'approval_req' for e in events))
        self.assertTrue(any(e.get('type') == 'approval_done' for e in events))
        self.assertEqual(bridge.drain_events(), [])
        self.assertGreaterEqual(len(bridge_events), 2)

        diag = json.loads(bridge.diagnostics_json())
        self.assertIn('events', diag)
        self.assertEqual(diag['bridge']['sdkMode'], 'fake')
        allowed = {'dir', 'type', 'id', 'stage', 'bytes', 'latencyMs'}
        for e in diag['events']:
            self.assertTrue(set(e.keys()) <= allowed, e)
        self.assertNotIn('你好', json.dumps(diag, ensure_ascii=False))
        self.assertNotIn('测试批准', json.dumps(diag, ensure_ascii=False))

        bridge.stop()
        self.assertFalse(bridge.status()['started'])
        # persisted state survives restart
        bridge2 = MuseSyncBridge(state_dir=tmp, fake_sdk=True)
        self.assertEqual(bridge2.status()['themeColor'], '#4f8cff')
        self.assertGreaterEqual(bridge2.status()['messages'], 2)
        bridge2.stop()


if __name__ == '__main__':
    unittest.main()

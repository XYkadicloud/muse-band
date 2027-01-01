# -*- coding: utf-8 -*-
"""Port of protocol/test/session.test.mjs plus vector scenario replay."""

import base64
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PY_ROOT = os.path.dirname(HERE)
if PY_ROOT not in sys.path:
    sys.path.insert(0, PY_ROOT)

from muse_sync import protocol as P  # noqa: E402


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


def make_pair(opts=None):
    opts = opts or {}
    clock = FakeClock()
    link = {'down': False, 'drop': 0, 'hold': False, 'held': [], 'log': []}

    class Timer(object):
        def setTimeout(self, fn, ms):
            return clock.setTimeout(fn, ms)

        def clearTimeout(self, tid):
            return clock.clearTimeout(tid)

        def now(self):
            return clock.now()

    timer = Timer()
    sessions = {}

    def make_transport(side):
        class Transport(object):
            def send(self, raw):
                if link['down']:
                    return
                if link['drop'] > 0:
                    link['drop'] -= 1
                    return

                def deliver():
                    link['log'].append({'from': side, 'raw': raw})
                    target = sessions['phone' if side == 'band' else 'band']
                    if target is not None:
                        target.handleRaw(raw)

                if link['hold']:
                    link['held'].append(deliver)
                else:
                    deliver()

        return Transport()

    band = P.ProtocolSession(transport=make_transport('band'), role='band', timer=timer,
                             config=opts.get('bandConfig') or {}, hello=opts.get('bandHello'))
    phone = P.ProtocolSession(transport=make_transport('phone'), role='phone', timer=timer,
                              config=opts.get('phoneConfig') or {}, hello=opts.get('phoneHello'))
    sessions['band'] = band
    sessions['phone'] = phone

    def flush_held():
        held = link['held']
        link['held'] = []
        for fn in held:
            fn()

    return {'band': band, 'phone': phone, 'link': link, 'clock': clock, 'flushHeld': flush_held}


def run_scenario_vectors(timestamp):
    """Replays the deterministic scenarios from protocol/vectors/generate.mjs."""
    T = timestamp
    scenarios = {}

    # hello
    pair = make_pair()
    band, phone, link = pair['band'], pair['phone'], pair['link']
    events = []
    band.on('ready', lambda *_: events.append('band-ready'))
    phone.on('ready', lambda *_: events.append('phone-ready'))
    band.start()
    phone.start()
    pair2 = make_pair()
    b2, l2 = pair2['band'], pair2['link']
    inc = []
    errs = []
    b2.on('incompatible', lambda p: inc.append(p))
    b2.on('error', lambda e: errs.append(e['code']))
    l2['log'].clear()
    b2.handleRaw(P.encode_frame(P.make_frame('p-9', 'hello', {'version': 99, 'role': 'phone', 'deviceId': 'x'})))
    scenarios['hello'] = {
        'readyEvents': sorted(events),
        'bandState': band.state,
        'phoneState': phone.state,
        'bandPeerRole': band.peerHello['role'],
        'phonePeerRole': phone.peerHello['role'],
        'incompatibleVersion': inc[0].get('version') if inc else None,
        'incompatibleErrCodes': errs,
        'replyErrFrames': [json.loads(x['raw']) for x in l2['log'] if x['from'] == 'band'
                           if json.loads(x['raw']).get('type') == 'err'],
    }

    # smallChat
    pair = make_pair()
    band, phone = pair['band'], pair['phone']
    band.start()
    phone.start()
    received = []
    phone.on('send', lambda p, *_: received.append(p))
    acked = []
    band.on('ack', lambda f, *_: acked.append(f['type']))
    fid = band.sendChat({'text': '帮我看看 MC 服务器还活着吗', 'clientMsgId': 'c-1'})
    raw = P.encode_frame(P.make_frame('b-999', 'send', {'clientMsgId': 'c-2', 'sessionId': 'main', 'text': 'dup', 'ts': 1}))
    phone.handleRaw(raw)
    phone.handleRaw(raw)
    scenarios['smallChat'] = {
        'sentFrameId': fid,
        'firstPayload': received[0],
        'receivedCount': len(received),
        'ackedTypes': acked,
        'dupReceivedClientMsgIds': [p.get('clientMsgId') for p in received[1:]],
    }

    # largeReply
    pair = make_pair()
    band, phone = pair['band'], pair['phone']
    band.start()
    phone.start()
    replies = []
    band.on('reply', lambda p, *_: replies.append(p))
    acked = []
    phone.on('ack', lambda f, *_: acked.append(f['id']))
    text = '完整回复内容。' * 200
    fid = phone.sendFrame('reply', {'messageId': 'm-1', 'fragments': [{'t': 'p', 'runs': [{'t': 'text', 's': text}]}]})
    scenarios['largeReply'] = {
        'frameId': fid,
        'replyCount': len(replies),
        'textMatches': bool(replies) and replies[0]['fragments'][0]['runs'][0]['s'] == text,
        'chunksSent': phone.stats()['chunksSent'],
        'ackedIds': acked,
        'phoneStats': phone.stats(),
    }

    # droppedChunk
    pair = make_pair()
    band, phone, link, clock = pair['band'], pair['phone'], pair['link'], pair['clock']
    band.start()
    phone.start()
    replies = []
    band.on('reply', lambda p, *_: replies.append(p))
    link['drop'] = 1
    phone.sendFrame('reply', {'messageId': 'm-2', 'body': 'x' * 2500})
    before = len(replies)
    clock.advance(2600)
    scenarios['droppedChunk'] = {
        'repliesBeforeAdvance': before,
        'repliesAfterAdvance': len(replies),
        'retries': phone.stats()['retries'],
        'chunksSent': phone.stats()['chunksSent'],
    }

    # approvalPriority
    pair = make_pair()
    band, phone, link = pair['band'], pair['phone'], pair['link']
    band.start()
    phone.start()
    order = []
    band.on('reply', lambda *_: order.append('reply'))
    band.on('approval_req', lambda *_: order.append('approval'))
    link['hold'] = True
    phone.sendFrame('reply', {'body': 'z' * 2500})
    phone.sendFrame('approval_req', {'approvalId': 'ap-1', 'kind': 'run', 'title': '运行命令', 'detail': 'ssh 手机服务器'}, {'priority': True})
    pair['flushHeld']()
    order_after_first = list(order)
    guard = 0
    while link['held'] and guard < 100:
        pair['flushHeld']()
        guard += 1
    scenarios['approvalPriority'] = {
        'orderAfterFirstFlush': order_after_first,
        'finalOrder': order,
        'flushRounds': guard,
    }

    # heartbeatOfflineReconnect
    pair = make_pair()
    band, phone, link, clock = pair['band'], pair['phone'], pair['link'], pair['clock']
    band.start()
    phone.start()
    offline_reason = []
    band.on('offline', lambda r, *_: offline_reason.append(r))
    link['down'] = True
    clock.advance(50000)
    state_offline = band.state
    received = []
    phone.on('send', lambda p, *_: received.append(p))
    syncs = []
    phone.on('sync', lambda p, *_: syncs.append(p))
    band.sendChat({'text': '离线排队消息', 'clientMsgId': 'q-1'})
    received_while_offline = len(received)
    link['down'] = False
    band.reconnect()
    clock.advance(10)
    state_after = band.state
    band.sendSync({'pending': ['q-1'], 'lastMessageId': 'm-9'})
    scenarios['heartbeatOfflineReconnect'] = {
        'offlineReason': offline_reason[0] if offline_reason else None,
        'stateOffline': state_offline,
        'receivedWhileOffline': received_while_offline,
        'stateAfterReconnect': state_after,
        'receivedText': received[0].get('text') if received else None,
        'receivedClientMsgId': received[0].get('clientMsgId') if received else None,
        'syncs': syncs,
    }

    # transportClose
    pair = make_pair()
    band, phone = pair['band'], pair['phone']
    band.start()
    phone.start()
    close_event = []
    band.on('close', lambda e, *_: close_event.append(e))
    band.onTransportClose(1006, 'peer gone')
    scenarios['transportClose'] = {'state': band.state, 'closeEvent': close_event[0] if close_event else None}

    # ackTimeout
    pair = make_pair()
    band, phone, link, clock = pair['band'], pair['phone'], pair['link'], pair['clock']
    band.start()
    phone.start()
    acks = []
    band.on('ack_timeout', lambda f, *_: acks.append(f['id']))
    link['drop'] = 9999
    band.sendFrame('approval_res', {'approvalId': 'a1', 'decision': 'allow', 'by': 'band'}, {'priority': True})
    clock.advance(4000 * 3 + 10)
    scenarios['ackTimeout'] = {'ackTimeoutIds': acks}

    # checksumError
    pair = make_pair()
    band, phone = pair['band'], pair['phone']
    band.start()
    phone.start()
    errs = []
    phone.on('error', lambda e, *_: errs.append(e['code']))
    band.handleRaw(P.encode_frame(P.make_frame('p-77', 'chunk', {
        'ref': 'p-88', 'seq': 0, 'total': 1, 'size': 5, 'sha': 'deadbeef',
        'data': base64.b64encode(b'hello').decode('ascii'),
    })))
    scenarios['checksumError'] = {'errorCodes': errs}

    # cancelLateChunk
    pair = make_pair()
    band, phone = pair['band'], pair['phone']
    band.start()
    phone.start()
    errs = []
    phone.on('error', lambda e, *_: errs.append(e['code']))
    band.handleRaw(P.encode_frame(P.make_frame('p-1', 'cancel', {'ref': 'r-1'})))
    band.handleRaw(P.encode_frame(P.make_frame('p-2', 'chunk', {
        'ref': 'r-1', 'seq': 0, 'total': 2, 'size': 10, 'sha': 'aa', 'data': 'aGVsbG8=',
    })))
    scenarios['cancelLateChunk'] = {'errorCodes': errs}

    return scenarios


class ProtocolSessionTest(unittest.TestCase):
    def test_hello_handshake_ready_and_version_mismatch(self):
        pair = make_pair()
        band, phone = pair['band'], pair['phone']
        events = []
        band.on('ready', lambda *_: events.append('band-ready'))
        phone.on('ready', lambda *_: events.append('phone-ready'))
        band.start()
        phone.start()
        self.assertEqual(sorted(events), ['band-ready', 'phone-ready'])
        self.assertEqual(band.state, 'ready')
        self.assertEqual(phone.state, 'ready')
        self.assertEqual(band.peerHello['role'], 'phone')
        self.assertEqual(phone.peerHello['role'], 'band')

        pair2 = make_pair()
        b2 = pair2['band']
        inc = []
        b2.on('incompatible', lambda p: inc.append(p))
        raw = P.encode_frame(P.make_frame('p-9', 'hello', {'version': 99, 'role': 'phone', 'deviceId': 'x'}))
        b2.handleRaw(raw)
        self.assertTrue(inc and inc[0]['version'] == 99)

    def test_small_chat_round_trip_ack_dedupe(self):
        pair = make_pair()
        band, phone = pair['band'], pair['phone']
        band.start()
        phone.start()
        received = []
        phone.on('send', lambda p, *_: received.append(p))
        acked = []
        band.on('ack', lambda f, *_: acked.append(f['type']))
        band.sendChat({'text': '帮我看看 MC 服务器还活着吗', 'clientMsgId': 'c-1'})
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0]['text'], '帮我看看 MC 服务器还活着吗')
        self.assertEqual(received[0]['clientMsgId'], 'c-1')
        self.assertEqual(received[0]['sessionId'], 'main')
        self.assertEqual(acked, ['send'])
        raw = P.encode_frame(P.make_frame('b-999', 'send', {'clientMsgId': 'c-2', 'sessionId': 'main', 'text': 'dup', 'ts': 1}))
        phone.handleRaw(raw)
        phone.handleRaw(raw)
        self.assertEqual(len(received), 2)

    def test_large_reply_chunked_reassembled_acknowledged(self):
        pair = make_pair()
        band, phone = pair['band'], pair['phone']
        band.start()
        phone.start()
        replies = []
        band.on('reply', lambda p, *_: replies.append(p))
        text = '完整回复内容。' * 200
        acked = []
        phone.on('ack', lambda f, *_: acked.append(f['id']))
        fid = phone.sendFrame('reply', {'messageId': 'm-1', 'fragments': [{'t': 'p', 'runs': [{'t': 'text', 's': text}]}]})
        self.assertEqual(len(replies), 1)
        self.assertEqual(replies[0]['fragments'][0]['runs'][0]['s'], text)
        self.assertGreater(phone.stats()['chunksSent'], 5)
        self.assertEqual(acked, [fid])

    def test_dropped_chunk_retransmit_and_max_retries_error(self):
        pair = make_pair()
        band, phone, link, clock = pair['band'], pair['phone'], pair['link'], pair['clock']
        band.start()
        phone.start()
        replies = []
        band.on('reply', lambda p, *_: replies.append(p))
        link['drop'] = 1
        phone.sendFrame('reply', {'messageId': 'm-2', 'body': 'x' * 2500})
        self.assertEqual(len(replies), 0)
        clock.advance(2600)
        self.assertEqual(len(replies), 1)
        self.assertGreaterEqual(phone.stats()['retries'], 1)

        pair2 = make_pair()
        b2, p2, l2, c2 = pair2['band'], pair2['phone'], pair2['link'], pair2['clock']
        b2.start()
        p2.start()
        errs = []
        p2.on('error', lambda e, *_: errs.append(e['code']))
        l2['drop'] = 9999
        p2.sendFrame('reply', {'body': 'y' * 3000})
        c2.advance(2600 * 6)
        self.assertIn('timeout', errs)

    def test_approval_jumps_ahead_of_inflight_chunked_transfer(self):
        pair = make_pair()
        band, phone, link = pair['band'], pair['phone'], pair['link']
        band.start()
        phone.start()
        order = []
        band.on('reply', lambda *_: order.append('reply'))
        band.on('approval_req', lambda *_: order.append('approval'))
        link['hold'] = True
        phone.sendFrame('reply', {'body': 'z' * 2500})
        phone.sendFrame('approval_req', {'approvalId': 'ap-1', 'kind': 'run', 'title': '运行命令', 'detail': 'ssh 手机服务器'}, {'priority': True})
        pair['flushHeld']()
        self.assertEqual(order, ['approval'])
        guard = 0
        while link['held'] and guard < 100:
            guard += 1
            pair['flushHeld']()
        self.assertEqual(order, ['approval', 'reply'])

    def test_heartbeat_timeout_offline_reconnect_sync_flush(self):
        pair = make_pair()
        band, phone, link, clock = pair['band'], pair['phone'], pair['link'], pair['clock']
        band.start()
        phone.start()
        offline = []
        band.on('offline', lambda r, *_: offline.append(r))
        link['down'] = True
        clock.advance(50000)
        self.assertEqual(band.state, 'offline')
        self.assertEqual(offline, ['heartbeat_timeout'])
        received = []
        phone.on('send', lambda p, *_: received.append(p))
        syncs = []
        phone.on('sync', lambda p, *_: syncs.append(p))
        band.sendChat({'text': '离线排队消息', 'clientMsgId': 'q-1'})
        self.assertEqual(len(received), 0)
        link['down'] = False
        band.reconnect()
        clock.advance(10)
        self.assertEqual(band.state, 'ready')
        band.sendSync({'pending': ['q-1'], 'lastMessageId': 'm-9'})
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0]['text'], '离线排队消息')
        self.assertEqual(len(syncs), 1)
        self.assertEqual(syncs[0]['pending'], ['q-1'])

    def test_transport_close_offline_reconnect_resets_handshake(self):
        pair = make_pair()
        band, phone, clock = pair['band'], pair['phone'], pair['clock']
        band.start()
        phone.start()
        close_events = []
        band.on('close', lambda e, *_: close_events.append(e))
        band.onTransportClose(1006, 'peer gone')
        self.assertEqual(band.state, 'offline')
        self.assertTrue(close_events and close_events[0]['code'] == 1006)
        ready = []
        band.on('ready', lambda *_: ready.append(1))
        band.reconnect()
        clock.advance(10)
        self.assertEqual(len(ready), 1)
        self.assertEqual(band.state, 'ready')

    def test_ack_timeout_on_direct_frame_retries_once(self):
        pair = make_pair()
        band, phone, link, clock = pair['band'], pair['phone'], pair['link'], pair['clock']
        band.start()
        phone.start()
        acks = []
        band.on('ack_timeout', lambda f, *_: acks.append(f['id']))
        link['drop'] = 9999
        band.sendFrame('approval_res', {'approvalId': 'a1', 'decision': 'allow', 'by': 'band'}, {'priority': True})
        clock.advance(4000 * 3 + 10)
        self.assertEqual(len(acks), 1)

    def test_chunk_reassembly_rejects_bad_checksum_and_sends_err(self):
        pair = make_pair()
        band, phone, link = pair['band'], pair['phone'], pair['link']
        band.start()
        phone.start()
        errs = []
        phone.on('error', lambda e, *_: errs.append(e))
        link['log'].clear()
        band.handleRaw(P.encode_frame(P.make_frame('p-77', 'chunk', {
            'ref': 'p-88', 'seq': 0, 'total': 1, 'size': 5, 'sha': 'deadbeef',
            'data': base64.b64encode(b'hello').decode('ascii'),
        })))
        self.assertTrue(any(e['code'] == 'checksum_mismatch' for e in errs))
        err_frames = [json.loads(x['raw']) for x in link['log'] if x['from'] == 'band']
        self.assertTrue(any(f['type'] == 'err' and f['payload']['code'] == 'checksum_mismatch' for f in err_frames))

    def test_late_chunk_after_cancel_ignored(self):
        pair = make_pair()
        band, phone = pair['band'], pair['phone']
        band.start()
        phone.start()
        errs = []
        phone.on('error', lambda e, *_: errs.append(e))
        band.handleRaw(P.encode_frame(P.make_frame('p-1', 'cancel', {'ref': 'r-1'})))
        band.handleRaw(P.encode_frame(P.make_frame('p-2', 'chunk', {
            'ref': 'r-1', 'seq': 0, 'total': 2, 'size': 10, 'sha': 'aa', 'data': 'aGVsbG8=',
        })))
        self.assertTrue(any(e['code'] == 'cancelled' for e in errs))

    def test_duplicate_chunk_is_acked_but_not_appended(self):
        pair = make_pair()
        band, phone = pair['band'], pair['phone']
        band.start()
        phone.start()
        replies = []
        band.on('reply', lambda p, *_: replies.append(p))
        frame = P.make_frame('p-50', 'reply', {'messageId': 'm-50', 'body': 'q' * 1200})
        encoded = P.encode_frame(frame)
        split = P.split_payload(encoded, 512)
        for i in range(split['total']):
            payload = {'ref': 'p-50', 'seq': i, 'total': split['total'], 'size': split['size'],
                       'sha': split['sha'], 'data': split['parts'][i]}
            band.handleRaw(P.encode_frame(P.make_frame('p-5' + str(i), 'chunk', payload)))
            if i == 0:
                band.handleRaw(P.encode_frame(P.make_frame('p-5-dup', 'chunk', payload)))
        self.assertEqual(len(replies), 1)
        self.assertEqual(replies[0]['messageId'], 'm-50')

    def test_offline_outbox_queue_and_priority_order(self):
        pair = make_pair()
        band, phone = pair['band'], pair['phone']
        band.start()
        phone.start()
        link = pair['link']
        link['down'] = True
        pair['clock'].advance(50000)
        self.assertEqual(band.state, 'offline')
        received = []
        phone.on('send', lambda p, *_: received.append(p.get('text')))
        phone.on('approval_res', lambda p, *_: received.append(p.get('approvalId')))
        band.sendChat({'text': 'first', 'clientMsgId': 'c-a'})
        band.sendFrame('approval_res', {'approvalId': 'a1', 'decision': 'allow', 'by': 'band'}, {'priority': True})
        band.sendChat({'text': 'second', 'clientMsgId': 'c-b'})
        link['down'] = False
        band.reconnect()
        pair['clock'].advance(10)
        self.assertEqual(received, ['a1', 'first', 'second'])

    def test_outbox_full_rejects(self):
        pair = make_pair({'bandConfig': {'maxOutbox': 2}})
        band = pair['band']
        errs = []
        band.on('error', lambda e, *_: errs.append(e['code']))
        band.sendChat({'text': 'a', 'clientMsgId': '1'})
        band.sendChat({'text': 'b', 'clientMsgId': '2'})
        band.sendChat({'text': 'c', 'clientMsgId': '3'})
        self.assertIn('rejected', errs)

    def test_frame_dedupe_and_destroy(self):
        pair = make_pair()
        band, phone = pair['band'], pair['phone']
        band.start()
        phone.start()
        seen = []
        phone.on('send', lambda p, *_: seen.append(p['clientMsgId']))
        phone.on('duplicate', lambda f, *_: seen.append('dup:' + f['id']))
        raw = P.encode_frame(P.make_frame('b-77', 'send', {'clientMsgId': 'x', 'sessionId': 'main', 'text': 't', 'ts': 1}))
        phone.handleRaw(raw)
        phone.handleRaw(raw)
        self.assertEqual(seen, ['x', 'dup:b-77'])
        band.destroy()
        self.assertEqual(band.state, 'closed')


if __name__ == '__main__':
    unittest.main()

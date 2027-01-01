# -*- coding: utf-8 -*-
"""Checks that the Python protocol implementation matches the committed JS vectors."""

import base64
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PY_ROOT = os.path.dirname(HERE)
if PY_ROOT not in sys.path:
    sys.path.insert(0, PY_ROOT)
VECTORS_DIR = os.path.abspath(os.path.join(PY_ROOT, '..', '..', '..', '..', '..', 'protocol', 'vectors'))

from muse_sync import protocol as P  # noqa: E402


def load_vector(name):
    with open(os.path.join(VECTORS_DIR, name), 'r', encoding='utf-8') as fh:
        return json.load(fh)


class ProtocolVectorsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frames_doc = load_vector('frames.json')
        cls.chunks_doc = load_vector('chunks.json')
        cls.scenarios_doc = load_vector('scenarios.json')

    def test_vectors_files_exist(self):
        for name in ('frames.json', 'chunks.json', 'scenarios.json'):
            self.assertTrue(os.path.isfile(os.path.join(VECTORS_DIR, name)), name)

    def test_constants_match_js(self):
        doc = self.frames_doc
        self.assertEqual(P.PROTO_VERSION, doc['protoVersion'])
        self.assertEqual(P.FRAME_TYPES, doc['frameTypes'])
        self.assertEqual(P.PRIORITY_TYPES, doc['priorityTypes'])
        self.assertEqual(P.ERR, doc['err'])
        for t in doc['frameTypes']:
            self.assertEqual(P.is_priority_type(t), t in doc['priorityTypes'])

    def test_frames_encode_decode_match(self):
        for item in self.frames_doc['frames']:
            with self.subTest(name=item['name']):
                frame = item['frame']
                made = P.make_frame(frame['id'], frame['type'], frame.get('payload'))
                self.assertEqual(made, frame)
                self.assertEqual(list(made.keys()), ['v', 'id', 'type', 'payload'])
                encoded = P.encode_frame(frame)
                self.assertEqual(encoded, item['encoded'])
                self.assertEqual(P.decode_frame(encoded)['ok'], item['decodeOk'])
                decoded = P.decode_frame(item['encoded'])
                self.assertTrue(decoded['ok'])
                self.assertEqual(decoded['frame'], frame)

    def test_invalid_frames_match_error_codes(self):
        for item in self.frames_doc['invalidFrames']:
            with self.subTest(name=item['name']):
                if 'rawLength' in item:
                    raw = item['fill'] * item['rawLength']
                else:
                    raw = item['raw']
                res = P.decode_frame(raw)
                self.assertFalse(res['ok'])
                self.assertEqual(res['error']['code'], item['errorCode'])
                self.assertEqual(res['error']['msg'], item['msg'])

    def test_encode_frame_fixed_key_order_and_default_payload(self):
        f = P.make_frame('p-1', 'ping')
        self.assertEqual(f['payload'], {})
        raw = P.encode_frame(f)
        self.assertEqual(raw, '{"v":1,"id":"p-1","type":"ping","payload":{}}')
        # non-ascii payload kept raw (ensure_ascii=False)
        f2 = P.make_frame('p-2', 'reply', {'text': '你好'})
        self.assertIn('你好', P.encode_frame(f2))

    def test_split_payload_matches_vector(self):
        doc = self.chunks_doc
        self.assertEqual(doc['chunkBytes'], P.DEFAULT_CHUNK_BYTES)
        encoded = P.encode_frame(doc['frame'])
        self.assertEqual(encoded, doc['encoded'])
        split = P.split_payload(encoded, doc['chunkBytes'])
        self.assertEqual(split['size'], doc['split']['size'])
        self.assertEqual(split['total'], doc['split']['total'])
        self.assertEqual(split['sha'], doc['split']['sha'])
        self.assertEqual(split['parts'], doc['split']['parts'])

    def test_reassembly_out_of_order(self):
        doc = self.chunks_doc
        split = doc['split']
        frame_id = doc['frame']['id']
        r = P.Reassembler({})
        statuses = []
        last = None
        for i in range(split['total'] - 1, -1, -1):
            last = r.add_chunk(frame_id, {
                'seq': i, 'total': split['total'], 'size': split['size'],
                'sha': split['sha'], 'data': split['parts'][i],
            })
            statuses.append(last['status'])
        expected = doc['reassembly']['reversed']
        self.assertEqual(statuses, expected['statuses'])
        self.assertEqual(last['status'], expected['lastStatus'])
        self.assertEqual(last['frameStr'], expected['frameStr'])

    def test_reassembly_duplicate_acknowledged_not_appended(self):
        doc = self.chunks_doc
        split = doc['split']
        r = P.Reassembler({})
        statuses = []
        payload0 = {'seq': 0, 'total': split['total'], 'size': split['size'],
                    'sha': split['sha'], 'data': split['parts'][0]}
        statuses.append(r.add_chunk('dup', payload0)['status'])
        statuses.append(r.add_chunk('dup', payload0)['status'])
        last = None
        for i in range(1, split['total']):
            last = r.add_chunk('dup', {
                'seq': i, 'total': split['total'], 'size': split['size'],
                'sha': split['sha'], 'data': split['parts'][i],
            })
            statuses.append(last['status'])
        expected = doc['reassembly']['duplicate']
        self.assertEqual(statuses, expected['statuses'])
        self.assertEqual(last['status'], expected['lastStatus'])
        self.assertEqual(last['frameStr'], expected['frameStr'])

    def test_reassembly_tampered_checksum(self):
        doc = self.chunks_doc
        split = doc['split']
        exp = doc['reassembly']['tampered']
        idx = exp['tamperedPartIndex']
        r = P.Reassembler({})
        last = None
        for i in range(split['total']):
            last = r.add_chunk('tamper', {
                'seq': i, 'total': split['total'], 'size': split['size'], 'sha': split['sha'],
                'data': exp['tamperedPart'] if i == idx else split['parts'][i],
            })
        self.assertEqual(last['status'], exp['lastStatus'])
        self.assertEqual(last['code'], exp['code'])
        # sanity: tampered part really is the vector one
        raw = bytearray(base64.b64decode(split['parts'][idx]))
        raw[0] ^= 0xff
        self.assertEqual(base64.b64encode(bytes(raw)).decode('ascii'), exp['tamperedPart'])

    def test_reassembly_cancel_late_chunk(self):
        doc = self.chunks_doc
        split = doc['split']
        exp = doc['reassembly']['cancelLate']
        r = P.Reassembler({})
        first = r.add_chunk('cancel', {
            'seq': 0, 'total': split['total'], 'size': split['size'],
            'sha': split['sha'], 'data': split['parts'][0],
        })
        r.cancel('cancel')
        late = r.add_chunk('cancel', {
            'seq': 1, 'total': split['total'], 'size': split['size'],
            'sha': split['sha'], 'data': split['parts'][1],
        })
        self.assertEqual(first['status'], exp['first'])
        self.assertEqual(late['status'], exp['lateStatus'])
        self.assertEqual(late['code'], exp['lateCode'])

    def test_reassembly_oversized(self):
        exp = self.chunks_doc['reassembly']['oversized']
        r = P.Reassembler(max_message_bytes=100)
        res = r.add_chunk('big', {'seq': 0, 'total': 1, 'size': 1000, 'sha': 'x', 'data': 'AAAA'})
        self.assertEqual(res['status'], exp['status'])
        self.assertEqual(res['code'], exp['code'])

    def test_reassembler_limits_and_bad_chunk(self):
        r = P.Reassembler(max_refs=2, max_cancelled=2)
        base = {'total': 2, 'size': 4, 'sha': 'x', 'data': 'AAAA'}
        self.assertEqual(r.add_chunk('a', dict(base, seq=0))['status'], 'partial')
        self.assertEqual(r.add_chunk('b', dict(base, seq=0))['status'], 'partial')
        self.assertEqual(r.add_chunk('c', dict(base, seq=0))['status'], 'partial')
        self.assertEqual(len(r.pending_refs()), 2)
        self.assertNotIn('a', r.pending_refs())
        bad = r.add_chunk('d', {'seq': 2, 'total': 2, 'size': 4, 'sha': 'x', 'data': 'AAAA'})
        self.assertEqual(bad['code'], 'bad_chunk')
        self.assertEqual(r.add_chunk('d', {'seq': 0, 'total': 1, 'size': 4, 'sha': 'x', 'data': '!!!!'})['code'], 'bad_chunk')
        for i in range(4):
            r.cancel('x' + str(i))
        self.assertLessEqual(len(r.cancelled), 2)

    def test_scenarios_match_vector(self):
        from test_protocol_session import run_scenario_vectors
        out = run_scenario_vectors(self.scenarios_doc['timestamp'])
        self.assertEqual(out, self.scenarios_doc['scenarios'])


if __name__ == '__main__':
    unittest.main()

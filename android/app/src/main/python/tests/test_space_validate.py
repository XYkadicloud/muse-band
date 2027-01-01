# -*- coding: utf-8 -*-
"""Port of core/test/space_validate.test.mjs."""

import copy
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PY_ROOT = os.path.dirname(HERE)
if PY_ROOT not in sys.path:
    sys.path.insert(0, PY_ROOT)

from muse_sync import space_validate as sv  # noqa: E402

example = {
    'schema': 'muse-space/1',
    'id': 'minecraft-server-board',
    'rev': 12,
    'title': 'Minecraft 服务器共同看板',
    'updatedAt': '2026-12-27T12:30:00+08:00',
    'ttlSec': 3600,
    'summary': '服务器运行中。岁夏已开服，进程在跑、19132 已监听；未改设置、未回档。',
    'body': [
        {'t': 'big', 'label': '服务器当前状态', 'value': '运行中', 'tone': 'ok'},
        {'t': 'text', 'text': '2026-12-27 中午用户要求重开，岁夏已开服，服务端进程在跑、游戏端口已监听；没改设置、未回档，游玩时不要擅自停服。', 'size': 'm'},
        {'t': 'card', 'title': '核实信息', 'children': [
            {'t': 'kv', 'k': '最后核实', 'v': '2026-12-27 12:30'},
            {'t': 'kv', 'k': '核实人', 'v': '岁夏'},
            {'t': 'kv', 'k': '端口', 'v': '19132 已监听'},
        ]},
        {'t': 'card', 'title': '备份状态', 'children': [
            {'t': 'text', 'text': '本地保留 8 份、每 10 分钟自动备份、其余上传 Drive。', 'size': 'm'},
        ]},
        {'t': 'card', 'title': '待处理问题', 'children': [
            {'t': 'text', 'text': '机器人不重装、不安排进服；恢复分区/WinRE 已移除，系统损坏需 U 盘重装。', 'size': 'm', 'tone': 'warn'},
        ]},
        {'t': 'button', 'label': '更新状态', 'style': 'primary',
         'action': {'id': 'refresh-status', 'kind': 'message', 'payload': '请核实 Minecraft 服务器当前状态并更新共同看板空间。'}},
        {'t': 'text', 'text': '数据来自共同看板，过期请点更新状态。', 'size': 's', 'tone': 'muted'},
    ],
}


def variant(**changes):
    out = copy.deepcopy(example)
    out.update(changes)
    return out


class SpaceValidateTest(unittest.TestCase):
    def test_constants(self):
        self.assertEqual(sv.SPACE_SCHEMA, 'muse-space/1')
        self.assertEqual(sv.TONES, ['default', 'muted', 'accent', 'ok', 'warn', 'bad'])
        self.assertEqual(sv.SIZES, ['s', 'm', 'l'])
        self.assertEqual(sv.BUTTON_STYLES, ['primary', 'ghost', 'danger'])
        self.assertEqual(sv.ACTION_KINDS, ['message', 'command', 'refresh', 'openChat'])
        self.assertEqual(sv.DEFAULT_COMMAND_WHITELIST, ['band.notify', 'band.show', 'band.ask'])
        self.assertEqual(sv.LIMITS['maxBytes'], 8192)
        self.assertEqual(sv.LIMITS['maxTextChars'], 240)
        self.assertEqual(sv.LIMITS['maxComponents'], 40)
        self.assertEqual(sv.LIMITS['maxTtl'], 86400)
        self.assertEqual(sv.LIMITS['minTtl'], 60)
        self.assertEqual(sv.LIMITS['defaultTtl'], 3600)

    def test_spec_example_validates_within_budget(self):
        res = sv.validateSpace(example)
        self.assertTrue(res['ok'], res['errors'])
        self.assertLess(res['bytes'], 4096)
        self.assertEqual(len(res['space']['body']), 7)
        self.assertEqual(len(res['space']['body'][2]['children']), 3)
        self.assertEqual(sv.compactSpace(res['space']), sv.compactSpace(sv.validateSpace(example)['space']))
        self.assertNotIn(': ', sv.compactSpace(res['space']))

    def test_stale_rev_rejected_when_prev_rev_given(self):
        res = sv.validateSpace(example, {'prevRev': 12})
        self.assertFalse(res['ok'])
        self.assertTrue(any(e['code'] == 'stale_rev' for e in res['errors']))
        ok = sv.validateSpace(example, {'prevRev': 11})
        self.assertTrue(ok['ok'])

    def test_unknown_schema_bad_id_bad_fields_rejected(self):
        self.assertEqual(sv.validateSpace(variant(schema='muse-space/2'))['errors'][0]['code'], 'schema_unsupported')
        self.assertTrue(any(e['code'] == 'bad_id' for e in sv.validateSpace(variant(id='Bad_ID'))['errors']))
        self.assertTrue(any(e['code'] == 'bad_rev' for e in sv.validateSpace(variant(rev=-1))['errors']))
        self.assertTrue(any(e['code'] == 'bad_updatedAt' for e in sv.validateSpace(variant(updatedAt='2026-12-27 12:30'))['errors']))
        self.assertTrue(any(e['code'] == 'bad_ttl' for e in sv.validateSpace(variant(ttlSec=10))['errors']))

    def test_too_many_components_top_card_children(self):
        many = variant(body=[{'t': 'text', 'text': '第%d行' % i} for i in range(25)])
        r1 = sv.validateSpace(many)
        self.assertFalse(r1['ok'])
        self.assertTrue(any(e['code'] == 'too_many_top_components' for e in r1['errors']))
        card = variant(body=[{'t': 'card', 'title': 'x', 'children': [{'t': 'kv', 'k': 'a', 'v': 'b'} for _ in range(13)]}])
        self.assertTrue(any(e['code'] == 'card_too_many_children' for e in sv.validateSpace(card)['errors']))
        nested = variant(body=[{'t': 'card', 'title': 'x', 'children': [
            {'t': 'card', 'title': 'y', 'children': [{'t': 'kv', 'k': 'a', 'v': 'b'}]}]}])
        self.assertTrue(any(e['code'] == 'nested_card' for e in sv.validateSpace(nested)['errors']))

    def test_text_too_long_and_title_truncated_warning(self):
        long_text = variant(body=[{'t': 'text', 'text': '字' * 241}])
        r = sv.validateSpace(long_text)
        self.assertFalse(r['ok'])
        self.assertTrue(any(e['code'] == 'text_too_long' for e in r['errors']))
        long_title = sv.validateSpace(variant(title='标' * 30))
        self.assertTrue(long_title['ok'])
        self.assertEqual(len(long_title['space']['title']), 24)
        self.assertTrue(long_title['space']['title'].endswith('…'))
        self.assertTrue(any(w['code'] == 'truncated' for w in long_title['warnings']))

    def test_actions_validated(self):
        dup = variant(body=[
            {'t': 'button', 'label': 'A', 'action': {'id': 'same', 'kind': 'message', 'payload': 'x'}},
            {'t': 'button', 'label': 'B', 'action': {'id': 'same', 'kind': 'message', 'payload': 'y'}},
        ])
        self.assertTrue(any(e['code'] == 'duplicate_action_id' for e in sv.validateSpace(dup)['errors']))
        bad_cmd = variant(body=[
            {'t': 'button', 'label': '停服', 'action': {'id': 'stop', 'kind': 'command', 'payload': 'rm -rf /'}},
        ])
        self.assertTrue(any(e['code'] == 'command_not_allowed' for e in sv.validateSpace(bad_cmd)['errors']))
        ok_cmd = variant(body=[
            {'t': 'button', 'label': '通知', 'action': {'id': 'notify', 'kind': 'command', 'payload': 'band.notify'}},
        ])
        self.assertTrue(sv.validateSpace(ok_cmd)['ok'])
        long_payload = variant(body=[
            {'t': 'button', 'label': '长', 'action': {'id': 'long', 'kind': 'message', 'payload': 'x' * 201}},
        ])
        self.assertTrue(any(e['code'] == 'bad_action_payload' for e in sv.validateSpace(long_payload)['errors']))
        # unknown enum downgraded with warning (JS enumVal semantics)
        bad_kind = variant(body=[
            {'t': 'button', 'label': 'X', 'action': {'id': 'k', 'kind': 'exec', 'payload': 'x'}},
        ])
        rbk = sv.validateSpace(bad_kind)
        self.assertTrue(rbk['ok'])
        self.assertEqual(rbk['space']['body'][0]['action']['kind'], 'message')
        self.assertTrue(any(w['code'] == 'enum_default' for w in rbk['warnings']))
        # missing kind is an error
        miss_kind = variant(body=[
            {'t': 'button', 'label': 'X', 'action': {'id': 'k', 'payload': 'x'}},
        ])
        self.assertTrue(any(e['code'] == 'bad_action_kind' for e in sv.validateSpace(miss_kind)['errors']))

    def test_enums_clamped_unknown_component_downgraded_empty_text_dropped(self):
        inp = variant(body=[
            {'t': 'progress', 'percent': 150, 'label': 'CPU', 'tone': 'weird'},
            {'t': 'mystery', 'foo': 1},
            {'t': 'text', 'text': '   '},
            {'t': 'toggle', 'label': '开关', 'checked': True, 'action': {'id': 'tg', 'kind': 'message', 'payload': '切换'}, 'extra': 1},
        ])
        res = sv.validateSpace(inp)
        self.assertTrue(res['ok'], res['errors'])
        self.assertEqual(res['space']['body'][0]['percent'], 100)
        self.assertEqual(res['space']['body'][0]['tone'], 'default')
        self.assertEqual(res['space']['body'][1]['t'], 'text')
        self.assertIn('不支持', res['space']['body'][1]['text'])
        self.assertEqual(len(res['space']['body']), 3)
        self.assertNotIn('extra', res['space']['body'][2])
        self.assertTrue(any(w['code'] == 'unknown_component' for w in res['warnings']))

    def test_too_many_buttons_chars_bytes_rejected(self):
        buttons = variant(body=[
            {'t': 'button', 'label': '按钮%d' % i, 'action': {'id': 'b%d' % i, 'kind': 'message', 'payload': 'x'}}
            for i in range(7)
        ])
        self.assertTrue(any(e['code'] == 'too_many_buttons' for e in sv.validateSpace(buttons)['errors']))
        chars = variant(body=[{'t': 'text', 'text': ('字' * 230) + str(i)} for i in range(6)])
        self.assertTrue(any(e['code'] == 'too_many_chars' for e in sv.validateSpace(chars)['errors']))
        big = variant(
            summary='简' * 120,
            body=[
                {'t': 'row', 'title': '行标题' * 6, 'sub': '说明' * 24, 'value': '值' * 8,
                 'action': {'id': 'r%d' % i, 'kind': 'message', 'payload': '说明' * 90}}
                for i in range(20)
            ],
        )
        rb = sv.validateSpace(big)
        self.assertFalse(rb['ok'])
        codes = {e['code'] for e in rb['errors']}
        self.assertTrue(codes & {'too_large', 'too_many_rows', 'bad_action_payload', 'too_many_chars'})

    def test_bad_json_and_whitelist_limits(self):
        res = sv.validateSpace('not an object')
        self.assertFalse(res['ok'])
        self.assertTrue(res['errors'])
        # command whitelist can be extended via opts
        custom = variant(body=[
            {'t': 'button', 'label': '自定义', 'action': {'id': 'custom', 'kind': 'command', 'payload': 'band.custom'}},
        ])
        self.assertFalse(sv.validateSpace(custom)['ok'])
        ok = sv.validateSpace(custom, {'commandWhitelist': ['band.custom']})
        self.assertTrue(ok['ok'])
        # JS reference allows an empty body array; non-array body is bad_body
        empty = sv.validateSpace(variant(body=[]))
        self.assertTrue(empty['ok'])
        self.assertEqual(empty['space']['body'], [])
        not_array = sv.validateSpace(variant(body='oops'))
        self.assertFalse(not_array['ok'])
        self.assertTrue(any(e['code'] == 'bad_body' for e in not_array['errors']))


if __name__ == '__main__':
    unittest.main()

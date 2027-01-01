# -*- coding: utf-8 -*-
"""MessageStore (port of core/test/message_store.test.mjs) + BoardStore/cache tests."""

import base64
import json
import os
import shutil
import stat
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PY_ROOT = os.path.dirname(HERE)
if PY_ROOT not in sys.path:
    sys.path.insert(0, PY_ROOT)

from muse_sync.store import BoardStore, MessageStore, STATE_FILE_NAME  # noqa: E402


def mk(i):
    return {'id': 'm-' + str(i), 'role': 'user' if i % 2 else 'assistant', 'ts': i * 1000, 'revision': 1, 'fragments': []}


def good_space(rev=1, title='空间'):
    return {
        'schema': 'muse-space/1',
        'id': 'minecraft-server-board',
        'rev': rev,
        'title': title,
        'updatedAt': '2026-12-27T12:30:00+08:00',
        'ttlSec': 3600,
        'summary': '服务器运行中。',
        'body': [{'t': 'text', 'text': '运行中', 'size': 'm'}],
    }


class MessageStoreTest(unittest.TestCase):
    def test_initial_page_latest_20_load_older_previous_20(self):
        s = MessageStore()
        for i in range(1, 46):
            s.addMessage(mk(i))
        page1 = s.initialPage()
        self.assertEqual(len(page1), 20)
        self.assertEqual(page1[0]['id'], 'm-26')
        self.assertEqual(page1[19]['id'], 'm-45')
        self.assertTrue(s.hasOlder())
        older = s.loadOlder()
        self.assertEqual(len(older), 20)
        self.assertEqual(older[0]['id'], 'm-6')
        self.assertEqual(older[19]['id'], 'm-25')
        self.assertTrue(s.hasOlder())
        oldest = s.loadOlder()
        self.assertEqual(len(oldest), 5)
        self.assertEqual(oldest[0]['id'], 'm-1')
        self.assertFalse(s.hasOlder())
        self.assertEqual(s.loadOlder(), [])

    def test_soft_60_hard_70_reclaim_and_cap(self):
        s = MessageStore()
        for i in range(1, 66):
            s.addMessage(mk(i))
        self.assertEqual(s.length, 65)
        self.assertGreater(s.dirtySinceReclaim, 0)
        self.assertEqual(s.reclaim(), 60)
        self.assertEqual(s.messages[0]['id'], 'm-6')
        self.assertEqual(s.messages[59]['id'], 'm-65')
        self.assertEqual(s.dirtySinceReclaim, 0)
        for i in range(66, 76):
            s.addMessage(mk(i))
        self.assertLessEqual(s.length, 70)
        self.assertEqual(s.messages[s.length - 1]['id'], 'm-75')
        self.assertEqual(s.newest['id'], 'm-75')

    def test_duplicate_id_updates_only_with_newer_revision(self):
        s = MessageStore()
        s.addMessage({'id': 'a', 'role': 'assistant', 'ts': 1, 'revision': 1, 'fragments': []})
        res = s.addMessage({'id': 'a', 'role': 'assistant', 'ts': 1, 'revision': 1, 'fragments': []})
        self.assertEqual(res, {'added': False, 'updated': True})
        self.assertEqual(s.length, 1)
        s.updateRevision('a', 2, {'fragments': [{'t': 'p', 'runs': [{'t': 'text', 's': 'new'}]}]})
        self.assertEqual(s.messages[0]['revision'], 2)
        self.assertFalse(s.updateRevision('a', 1, {'fragments': []}))
        self.assertEqual(s.messages[0]['revision'], 2)
        self.assertFalse(s.updateRevision('missing', 5, {}))
        # older revision duplicate does not overwrite
        s.addMessage({'id': 'a', 'role': 'assistant', 'ts': 1, 'revision': 1, 'fragments': []})
        self.assertEqual(s.messages[0]['revision'], 2)

    def test_out_of_order_ts_insertion_keeps_chronological_order(self):
        s = MessageStore()
        s.addMessage(mk(3))
        s.addMessage(mk(1))
        s.addMessage(mk(2))
        self.assertEqual([m['id'] for m in s.messages], ['m-1', 'm-2', 'm-3'])

    def test_missing_id_raises_and_clear(self):
        s = MessageStore()
        with self.assertRaises(ValueError):
            s.addMessage({'ts': 1})
        s.addMessage(mk(1))
        s.clear()
        self.assertEqual(s.length, 0)
        self.assertIsNone(s.newest)


class BoardStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='muse-sync-test-')
        self.env_backup = os.environ.get('MUSEGADGET_STATE_DIR')

    def tearDown(self):
        if self.env_backup is None:
            os.environ.pop('MUSEGADGET_STATE_DIR', None)
        else:
            os.environ['MUSEGADGET_STATE_DIR'] = self.env_backup
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_full_and_delta_merge_with_removed_ids(self):
        st = BoardStore(state_dir=self.tmp)
        r = st.apply_data({
            'board': 'feed', 'mode': 'full', 'revision': 3, 'updatedAt': '2026-12-31T12:00:00+08:00',
            'items': [{'id': 'f1', 'title': 'A'}, {'id': 'f2', 'title': 'B'}, {'id': 'f3', 'title': 'C'}],
        })
        self.assertTrue(r['applied'])
        self.assertEqual(st.data_revs()['feed'], 3)
        r = st.apply_data({
            'board': 'feed', 'mode': 'delta', 'revision': 4, 'updatedAt': '2026-12-31T12:05:00+08:00',
            'items': [{'id': 'f2', 'title': 'B2'}, {'id': 'f4', 'title': 'D'}],
            'removedIds': ['f1'],
        })
        self.assertTrue(r['applied'])
        b = st.get_board('feed')
        self.assertEqual(b['revision'], 4)
        self.assertEqual([it['id'] for it in b['items']], ['f2', 'f3', 'f4'])
        self.assertEqual(b['items'][0]['title'], 'B2')

    def test_stale_revision_dropped_and_bad_payloads(self):
        st = BoardStore(state_dir=self.tmp)
        st.apply_data({'board': 'goals', 'mode': 'full', 'revision': 5, 'items': [{'id': 'g1'}]})
        r = st.apply_data({'board': 'goals', 'mode': 'delta', 'revision': 4, 'items': [{'id': 'g2'}]})
        self.assertFalse(r['applied'])
        self.assertEqual(r['reason'], 'stale')
        self.assertEqual([it['id'] for it in st.get_board('goals')['items']], ['g1'])
        self.assertEqual(st.apply_data({'board': 'nope', 'mode': 'full', 'revision': 1, 'items': []})['reason'], 'bad_board')
        self.assertEqual(st.apply_data({'board': 'docs', 'mode': 'weird', 'revision': 1, 'items': []})['reason'], 'bad_mode')
        self.assertEqual(st.apply_data({'board': 'docs', 'mode': 'full', 'revision': 'x', 'items': []})['reason'], 'bad_revision')
        self.assertEqual(st.apply_data({'board': 'docs', 'mode': 'full', 'revision': 1, 'items': {}})['reason'], 'bad_items')
        self.assertEqual(st.apply_data(None)['reason'], 'bad_payload')
        # equal revision is accepted (>=)
        self.assertTrue(st.apply_data({'board': 'goals', 'mode': 'full', 'revision': 5, 'items': []})['applied'])

    def test_spaces_validated_prev_good_snapshot_kept(self):
        st = BoardStore(state_dir=self.tmp)
        r = st.apply_data({'board': 'spaces', 'mode': 'full', 'revision': 1, 'items': [good_space(1, '好空间')]})
        self.assertTrue(r['applied'])
        self.assertEqual(st.get_board('spaces')['items'][0]['title'], '好空间')
        # invalid space (bad title length/field) with newer rev: keep previous good snapshot
        bad = good_space(2, '坏')
        bad['updatedAt'] = 'not-iso'
        r = st.apply_data({'board': 'spaces', 'mode': 'full', 'revision': 2, 'items': [bad]})
        self.assertTrue(r['applied'])
        items = st.get_board('spaces')['items']
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['rev'], 1)
        self.assertEqual(items[0]['title'], '好空间')
        self.assertIn('minecraft-server-board', st.space_errors)
        # stale rev space in delta also rejected, previous snapshot kept
        stale = good_space(1, '旧')
        st.apply_data({'board': 'spaces', 'mode': 'delta', 'revision': 3, 'items': [stale]})
        self.assertEqual(st.get_board('spaces')['items'][0]['rev'], 1)
        # valid newer space replaces snapshot
        good2 = good_space(2, '新空间')
        st.apply_data({'board': 'spaces', 'mode': 'delta', 'revision': 4, 'items': [good2]})
        items = st.get_board('spaces')['items']
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['rev'], 2)
        self.assertEqual(items[0]['title'], '新空间')
        self.assertNotIn('minecraft-server-board', st.space_errors)
        # spaces delta removedIds removes item
        st.apply_data({'board': 'spaces', 'mode': 'delta', 'revision': 5, 'items': [], 'removedIds': ['minecraft-server-board']})
        self.assertEqual(st.get_board('spaces')['items'], [])

    def test_theme_avatar_persist_and_reload(self):
        st = BoardStore(state_dir=self.tmp)
        st.set_theme_color('#ff6688', assistant_name='千石ユノ')
        self.assertEqual(st.theme_rev(), 1)
        raw_avatar = b'\x89PNG\r\n\x1a\nfake'
        av = st.set_avatar(image_bytes=raw_avatar, mime='image/png', width=50, height=50)
        self.assertEqual(av['rev'], 1)
        self.assertEqual(av['bytes'], len(raw_avatar))
        self.assertEqual(st.avatar_rev(), 1)
        st.apply_data({'board': 'docs', 'mode': 'full', 'revision': 2, 'items': [{'id': 'd1'}]})
        # reload from disk
        st2 = BoardStore(state_dir=self.tmp)
        self.assertEqual(st2.get_theme()['themeColor'], '#ff6688')
        self.assertEqual(st2.get_theme()['assistantName'], '千石ユノ')
        self.assertEqual(st2.theme_rev(), 1)
        self.assertEqual(st2.avatar_rev(), 1)
        self.assertEqual(st2.get_theme()['avatar']['data'], base64.b64encode(raw_avatar).decode('ascii'))
        self.assertEqual(st2.get_board('docs')['items'][0]['id'], 'd1')
        # persisted file has no token-like fields, mode 0600, no temp files
        path = os.path.join(self.tmp, STATE_FILE_NAME)
        self.assertTrue(os.path.isfile(path))
        mode = stat.S_IMODE(os.stat(path).st_mode)
        self.assertEqual(mode, 0o600)
        with open(path, 'r', encoding='utf-8') as fh:
            text = fh.read()
        self.assertNotIn('token', text.lower())
        self.assertEqual([n for n in os.listdir(self.tmp) if n.endswith('.tmp')], [])

    def test_theme_apply_revision_and_validation(self):
        st = BoardStore(state_dir=self.tmp)
        r = st.apply_theme({
            'themeColor': '#112233', 'assistantName': '小助手', 'revision': 2,
            'updatedAt': '2026-12-31T12:00:00+08:00',
            'avatar': {'mime': 'image/png', 'width': 50, 'height': 50, 'bytes': 3, 'data': base64.b64encode(b'abc').decode('ascii'), 'rev': 1},
            'avatarRev': 1,
        })
        self.assertTrue(r['applied'])
        self.assertEqual(st.theme_rev(), 2)
        self.assertEqual(st.avatar_rev(), 1)
        self.assertEqual(st.apply_theme({'themeColor': '#000000', 'revision': 1})['reason'], 'stale')
        self.assertEqual(st.apply_theme({'themeColor': 'red', 'revision': 3})['reason'], 'bad_themeColor')
        self.assertEqual(st.apply_theme({'revision': 3, 'avatar': {'data': '!!!notbase64'}})['reason'], 'bad_avatar')
        self.assertEqual(st.apply_theme({'revision': -1})['reason'], 'bad_revision')
        with self.assertRaises(ValueError):
            st.set_theme_color('nope')

    def test_env_state_dir_and_messages_persistence(self):
        os.environ['MUSEGADGET_STATE_DIR'] = self.tmp
        st = BoardStore()
        self.assertEqual(st.state_file, os.path.join(self.tmp, STATE_FILE_NAME))
        st.set_messages([{'id': 'm-1', 'role': 'user', 'ts': 1, 'revision': 1, 'fragments': []}])
        st.save()
        st2 = BoardStore()
        self.assertEqual(len(st2.get_messages()), 1)
        self.assertEqual(st2.get_messages()[0]['id'], 'm-1')
        # corrupt file falls back gracefully
        with open(st.state_file, 'w', encoding='utf-8') as fh:
            fh.write('{broken')
        st3 = BoardStore()
        self.assertEqual(st3.get_board('feed')['revision'], 0)
        # persist=False does not touch disk
        st4 = BoardStore(state_dir=self.tmp, persist=False)
        st4.set_theme_color('#010203')
        with open(st.state_file, 'w', encoding='utf-8') as fh:
            fh.write('{}')
        st4.save()
        with open(st.state_file, encoding='utf-8') as fh:
            self.assertEqual(fh.read(), '{}')


if __name__ == '__main__':
    unittest.main()

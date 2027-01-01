# -*- coding: utf-8 -*-
"""Port of core/test/md2fragments.test.mjs plus hardcoded JS-reference vectors."""

import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PY_ROOT = os.path.dirname(HERE)
if PY_ROOT not in sys.path:
    sys.path.insert(0, PY_ROOT)

from muse_sync import preprocess as pp  # noqa: E402


class PreprocessTest(unittest.TestCase):
    def test_inline_runs_bold_italic_code_link(self):
        runs = pp.parseInline('看 **重点** 和 *斜体* 与 `code`，详情在 [共同看板](https://example.com/secret) 里。')
        types = [r['t'] for r in runs]
        for t in ('b', 'i', 'code', 'link'):
            self.assertIn(t, types)
        link = next(r for r in runs if r['t'] == 'link')
        self.assertEqual(link['s'], '共同看板')
        self.assertNotIn('https://', json.dumps(runs, ensure_ascii=False))
        # JS reference output (hardcoded vector)
        self.assertEqual(runs, [
            {'t': 'text', 's': '看 '},
            {'t': 'b', 's': '重点'},
            {'t': 'text', 's': ' 和 '},
            {'t': 'i', 's': '斜体'},
            {'t': 'text', 's': ' 与 '},
            {'t': 'code', 's': 'code'},
            {'t': 'text', 's': '，详情在 '},
            {'t': 'link', 's': '共同看板'},
            {'t': 'text', 's': ' 里。'},
        ])

    def test_headings_lists_quote_hr(self):
        md = '# 标题\n\n段落一\n\n- 项目一\n- 项目二\n\n1. 第一\n2. 第二\n\n> 引用内容\n\n---\n\n结尾'
        res = pp.parseMarkdown(md)
        fragments = res['fragments']
        ts = [f['t'] for f in fragments]
        for t in ('h', 'li', 'quote', 'hr'):
            self.assertIn(t, ts)
        h = next(f for f in fragments if f['t'] == 'h')
        self.assertEqual(h['level'], 1)
        self.assertEqual(h['runs'][0]['s'], '标题')
        ordered = [f for f in fragments if f['t'] == 'li' and f.get('ordered')]
        self.assertEqual([f['n'] for f in ordered], [1, 2])
        # JS reference vector
        self.assertEqual(res, {
            'fragments': [
                {'t': 'h', 'level': 1, 'runs': [{'t': 'text', 's': '标题'}]},
                {'t': 'p', 'runs': [{'t': 'text', 's': '段落一'}]},
                {'t': 'li', 'ordered': False, 'runs': [{'t': 'text', 's': '项目一'}]},
                {'t': 'li', 'ordered': False, 'runs': [{'t': 'text', 's': '项目二'}]},
                {'t': 'li', 'ordered': True, 'n': 1, 'runs': [{'t': 'text', 's': '第一'}]},
                {'t': 'li', 'ordered': True, 'n': 2, 'runs': [{'t': 'text', 's': '第二'}]},
                {'t': 'quote', 'runs': [{'t': 'text', 's': '引用内容'}]},
                {'t': 'hr'},
                {'t': 'p', 'runs': [{'t': 'text', 's': '结尾'}]},
            ],
            'codeBlocks': {},
        })

    def test_code_block_metadata_and_content_separate(self):
        md = '前面\n\n```go\nfunc main() {\n  fmt.Println("hi")\n}\n```\n\n后面'
        res = pp.parseMarkdown(md, {'idPrefix': 'm1'})
        fragments = res['fragments']
        code = next(f for f in fragments if f['t'] == 'code')
        self.assertEqual(code['lang'], 'go')
        self.assertEqual(code['lines'], 3)
        self.assertGreater(code['chars'], 10)
        self.assertNotIn('fmt.Println', json.dumps(fragments, ensure_ascii=False))
        self.assertIn('fmt.Println', res['codeBlocks'][code['id']])
        # JS reference vector
        self.assertEqual(res, {
            'fragments': [
                {'t': 'p', 'runs': [{'t': 'text', 's': '前面'}]},
                {'t': 'code', 'id': 'm1-1', 'lang': 'go', 'lines': 3, 'chars': 35},
                {'t': 'p', 'runs': [{'t': 'text', 's': '后面'}]},
            ],
            'codeBlocks': {'m1-1': 'func main() {\n  fmt.Println("hi")\n}'},
        })

    def test_table_removed_with_notice(self):
        md = '| a | b |\n|---|---|\n| 1 | 2 |\n| 3 | 4 |\n\n之后'
        res = pp.parseMarkdown(md)
        fragments = res['fragments']
        self.assertEqual(len([f for f in fragments if f['t'] == 'li']), 0)
        notice = next((f for f in fragments if f['t'] == 'p' and '表格' in f['runs'][0]['s']), None)
        self.assertIsNotNone(notice)
        self.assertTrue(any(f['t'] == 'p' and '之后' in f['runs'][0]['s'] for f in fragments))
        self.assertEqual(res, {
            'fragments': [
                {'t': 'p', 'runs': [{'t': 'text', 's': '（表格已省略，请在手机端查看）'}]},
                {'t': 'p', 'runs': [{'t': 'text', 's': '之后'}]},
            ],
            'codeBlocks': {},
        })

    def test_long_paragraph_splits_400_prefer_sentence_boundary(self):
        sentence = '这是一句用于测试切段的中文句子，长度适中。'
        md = sentence * 40
        res = pp.parseMarkdown(md)
        fragments = res['fragments']
        self.assertGreaterEqual(len(fragments), 2)
        for f in fragments:
            length = pp.fragmentsCharCount([f])
            self.assertLessEqual(length, 400, 'segment len %d' % length)
            last = f['runs'][-1]['s']
            self.assertRegex(last.strip(), r'[。！？.!?]$')

    def test_split_runs_preserves_formatting(self):
        runs = [{'t': 'text', 's': '甲' * 250}, {'t': 'b', 's': '乙' * 250}]
        pieces = pp.splitRuns(runs, 400)
        self.assertEqual(len(pieces), 2)
        self.assertEqual(sum(len(r['s']) for r in pieces[0]), 400)
        self.assertEqual(sum(len(r['s']) for r in pieces[1]), 100)
        self.assertEqual(pieces[1][0]['t'], 'b')
        self.assertEqual([[r['t'] + ':' + str(len(r['s'])) for r in p] for p in pieces],
                         [['text:250', 'b:150'], ['b:100']])

    def test_emoji_stripped_arrows_stars_kept(self):
        self.assertEqual(pp.stripUnsupportedEmoji('你好😀🎉★→世界'), '你好★→世界')
        self.assertEqual(pp.stripUnsupportedEmoji('👨‍👩‍👧‍👦家庭'), '家庭')
        res = pp.parseMarkdown('测试😀文本 ✓')
        self.assertNotIn('😀', json.dumps(res, ensure_ascii=False))
        self.assertEqual(pp.stripUnsupportedEmoji('测试😀文本 ✓'), '测试文本 ✓')
        self.assertEqual(pp.DEFAULT_MAX_SEGMENT_CHARS, 400)
        self.assertEqual(pp.FRAGMENT_TYPES, ['p', 'h', 'li', 'quote', 'hr', 'code', 'img', 'file', 'card', 'options'])

    def test_images_files_card_options_build_message(self):
        md = '看这张图：\n\n![海报](https://x/y.png)\n\n:::card 附件卡片\n\n[下载](file.md)'
        meta = {
            'id': 'm-9', 'role': 'assistant', 'ts': 123, 'markdown': md,
            'options': ['开服', {'id': 'b2', 'label': '先不开'}],
            'attachments': [{'type': 'file', 'name': '开发总文档.md', 'size': 2048}, {'type': 'image', 'alt': '附件图'}],
        }
        res = pp.buildMessage(meta)
        message = res['message']
        self.assertEqual(message['id'], 'm-9')
        self.assertEqual(message['role'], 'assistant')
        self.assertEqual(message['revision'], 1)
        ts = [f['t'] for f in message['fragments']]
        for t in ('img', 'card', 'file', 'options'):
            self.assertIn(t, ts)
        file_frag = next(f for f in message['fragments'] if f['t'] == 'file')
        self.assertEqual(file_frag['md'], True)
        opts = next(f for f in message['fragments'] if f['t'] == 'options')
        self.assertEqual(len(opts['items']), 2)
        self.assertEqual(opts['items'][1]['label'], '先不开')
        # JS reference vector
        self.assertEqual(res, {
            'message': {
                'id': 'm-9', 'role': 'assistant', 'ts': 123, 'revision': 1,
                'fragments': [
                    {'t': 'p', 'runs': [{'t': 'text', 's': '看这张图：'}]},
                    {'t': 'img', 'id': 'm-9-img-1', 'alt': '海报', 'w': 0, 'h': 0},
                    {'t': 'card', 'id': 'm-9-card-1', 'title': '附件卡片'},
                    {'t': 'p', 'runs': [{'t': 'link', 's': '下载'}]},
                    {'t': 'file', 'id': 'm-9-file-1', 'name': '开发总文档.md', 'size': 2048, 'md': True},
                    {'t': 'img', 'id': 'm-9-img-2', 'alt': '附件图', 'w': 0, 'h': 0},
                    {'t': 'options', 'id': 'm-9-opt-1', 'items': [
                        {'id': 'o1', 'label': '开服'}, {'id': 'b2', 'label': '先不开'}]},
                ],
            },
            'codeBlocks': {},
        })

    def test_inline_link_to_md_url_not_sent(self):
        res = pp.parseMarkdown('普通链接 [文档](https://a/b.md)')
        self.assertTrue(any(r['t'] == 'link' and r['s'] == '文档' for r in res['fragments'][0]['runs']))
        self.assertNotIn('https://', json.dumps(res, ensure_ascii=False))

    def test_build_message_optional_fields_and_fragments_char_count(self):
        res = pp.buildMessage({
            'id': 'm-1', 'role': 'assistant', 'ts': 1, 'sessionId': 'main',
            'clientMsgId': 'c-1', 'status': 'done', 'markdown': '你好',
        })
        m = res['message']
        self.assertEqual(m['sessionId'], 'main')
        self.assertEqual(m['clientMsgId'], 'c-1')
        self.assertEqual(m['status'], 'done')
        self.assertEqual(pp.fragmentsCharCount(m['fragments']), 2)


if __name__ == '__main__':
    unittest.main()

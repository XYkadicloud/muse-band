# -*- coding: utf-8 -*-
"""Phone-side caches: MessageStore (port of core/message_store.js) and BoardStore.

BoardStore caches data boards (feed/goals/today/spaces/docs), theme/avatar/name
with revisions, validates spaces, and persists to a JSON file atomically in
state_dir (parameter or MUSEGADGET_STATE_DIR). No tokens are ever stored here.
"""

from __future__ import annotations

import base64
import copy
import json
import os
import tempfile
import time

from .space_validate import validateSpace

DEFAULT_LIMITS = {'softLimit': 60, 'hardLimit': 70, 'pageSize': 20}
BOARDS = ('feed', 'goals', 'today', 'spaces', 'docs')
STATE_FILE_NAME = 'muse_sync_state.json'


class MessageStore(object):
    def __init__(self, opts=None):
        opts = opts or {}
        self.softLimit = opts.get('softLimit') or DEFAULT_LIMITS['softLimit']
        self.hardLimit = opts.get('hardLimit') or DEFAULT_LIMITS['hardLimit']
        self.pageSize = opts.get('pageSize') or DEFAULT_LIMITS['pageSize']
        self.messages = []  # oldest -> newest
        self.loadedCount = 0
        self.dirtySinceReclaim = 0

    @property
    def length(self):
        return len(self.messages)

    @property
    def newest(self):
        return self.messages[-1] if self.messages else None

    def findIndex(self, msg_id):
        for i, m in enumerate(self.messages):
            if m.get('id') == msg_id:
                return i
        return -1

    def addMessage(self, msg):
        if not msg or not msg.get('id'):
            raise ValueError('message needs id')
        idx = self.findIndex(msg['id'])
        if idx != -1:
            cur = self.messages[idx]
            if (msg.get('revision') or 1) >= (cur.get('revision') or 1):
                self.messages[idx] = msg
            return {'added': False, 'updated': True}
        self.messages.append(msg)
        ts = msg.get('ts')
        if isinstance(ts, (int, float)) and not isinstance(ts, bool):
            for i in range(len(self.messages) - 1, 0, -1):
                left_ts = self.messages[i - 1].get('ts') or 0
                cur_ts = self.messages[i].get('ts') or 0
                if left_ts > cur_ts:
                    self.messages[i - 1], self.messages[i] = self.messages[i], self.messages[i - 1]
                else:
                    break
        self.dirtySinceReclaim += 1
        if len(self.messages) > self.hardLimit:
            self.reclaim()
        return {'added': True, 'updated': False}

    def initialPage(self, limit=None):
        n = limit or self.pageSize
        self.loadedCount = min(n, len(self.messages))
        return self.messages[len(self.messages) - self.loadedCount:]

    def loadOlder(self, limit=None):
        n = limit or self.pageSize
        end = len(self.messages) - self.loadedCount
        if end <= 0:
            return []
        start = max(0, end - n)
        slice_ = self.messages[start:end]
        self.loadedCount += len(slice_)
        return slice_

    def hasOlder(self):
        return len(self.messages) > self.loadedCount

    def reclaim(self):
        if len(self.messages) > self.softLimit:
            drop = len(self.messages) - self.softLimit
            del self.messages[:drop]
            self.loadedCount = max(0, self.loadedCount - drop)
        self.dirtySinceReclaim = 0
        return len(self.messages)

    def updateRevision(self, msg_id, revision, patch=None):
        idx = self.findIndex(msg_id)
        if idx == -1:
            return False
        cur_rev = self.messages[idx].get('revision') or 1
        if revision < cur_rev:
            return False
        new_msg = dict(self.messages[idx])
        if patch:
            new_msg.update(patch)
        new_msg['revision'] = revision
        self.messages[idx] = new_msg
        return True

    def clear(self):
        self.messages = []
        self.loadedCount = 0
        self.dirtySinceReclaim = 0

    # snake_case aliases
    find_index = findIndex
    add_message = addMessage
    initial_page = initialPage
    load_older = loadOlder
    has_older = hasOlder
    update_revision = updateRevision


def _is_integer(v):
    if isinstance(v, bool):
        return False
    if isinstance(v, int):
        return True
    if isinstance(v, float):
        return v.is_integer()
    return False


def _iso_now():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def _valid_color(color):
    if not isinstance(color, str) or len(color) != 7 or not color.startswith('#'):
        return False
    try:
        int(color[1:], 16)
    except ValueError:
        return False
    return all(c in '0123456789abcdefABCDEF' for c in color[1:])


def _deepcopy(obj):
    return copy.deepcopy(obj)


class BoardStore(object):
    def __init__(self, state_dir=None, state_file=None, persist=True):
        self.boards = {}
        for b in BOARDS:
            self.boards[b] = {'revision': None, 'updatedAt': None, 'items': []}
        self.theme = {
            'themeColor': '#4f8cff',
            'assistantName': None,
            'revision': 0,
            'updatedAt': None,
            'avatar': None,
            'avatarRev': 0,
        }
        self.space_errors = {}
        self.messages = []
        self.state_dir = state_dir if state_dir is not None else os.environ.get('MUSEGADGET_STATE_DIR')
        if state_file is not None:
            self.state_file = state_file
        elif self.state_dir:
            self.state_file = os.path.join(self.state_dir, STATE_FILE_NAME)
        else:
            self.state_file = None
        self.persist = persist
        if self.persist and self.state_file:
            self.load()

    # ---- data boards ----

    def _validate_spaces(self, items, existing_items):
        existing_by_id = {}
        for it in existing_items:
            if isinstance(it, dict) and isinstance(it.get('id'), str):
                existing_by_id[it['id']] = it
        out = []
        for item in items:
            sid = item.get('id') if isinstance(item, dict) else None
            prev = existing_by_id.get(sid)
            opts = {}
            if prev is not None and _is_integer(prev.get('rev')):
                opts['prevRev'] = prev['rev']
            res = validateSpace(item, opts)
            if res['ok']:
                out.append(_deepcopy(res['space']))
                self.space_errors.pop(sid, None)
            else:
                if sid:
                    self.space_errors[sid] = res['errors']
                if prev is not None:
                    # Keep the last good snapshot for this space id.
                    out.append(_deepcopy(prev))
        return out

    def apply_data(self, payload):
        if not isinstance(payload, dict):
            return {'applied': False, 'board': None, 'revision': None, 'reason': 'bad_payload'}
        board = payload.get('board')
        if board not in BOARDS:
            return {'applied': False, 'board': board, 'revision': None, 'reason': 'bad_board'}
        mode = payload.get('mode')
        if mode not in ('full', 'delta'):
            return {'applied': False, 'board': board, 'revision': None, 'reason': 'bad_mode'}
        revision = payload.get('revision')
        if not _is_integer(revision) or revision < 0:
            return {'applied': False, 'board': board, 'revision': revision, 'reason': 'bad_revision'}
        revision = int(revision)
        items = payload.get('items')
        if not isinstance(items, list):
            return {'applied': False, 'board': board, 'revision': revision, 'reason': 'bad_items'}
        cur = self.boards[board]
        if cur['revision'] is not None and revision < cur['revision']:
            return {'applied': False, 'board': board, 'revision': revision, 'reason': 'stale'}
        updated_at = payload.get('updatedAt')
        if updated_at is None:
            updated_at = _iso_now()
        removed_ids = payload.get('removedIds') if isinstance(payload.get('removedIds'), list) else []

        if mode == 'full':
            if board == 'spaces':
                new_items = self._validate_spaces(items, cur['items'])
            else:
                new_items = [_deepcopy(it) for it in items]
        else:
            if board == 'spaces':
                new_items = self._validate_spaces(items, cur['items'])
                by_id = {}
                order = []
                for it in cur['items']:
                    if isinstance(it, dict) and isinstance(it.get('id'), str):
                        by_id[it['id']] = it
                        order.append(it['id'])
                for it in new_items:
                    sid = it.get('id') if isinstance(it, dict) else None
                    if isinstance(sid, str):
                        if sid not in by_id:
                            order.append(sid)
                        by_id[sid] = it
                new_items = [by_id[sid] for sid in order]
                removed = set(x for x in removed_ids if isinstance(x, str))
                new_items = [it for it in new_items
                             if not (isinstance(it, dict) and it.get('id') in removed)]
            else:
                new_items = [_deepcopy(it) for it in cur['items']]
                by_id = {}
                order = []
                for it in new_items:
                    if isinstance(it, dict) and isinstance(it.get('id'), str):
                        by_id[it['id']] = it
                        order.append(it['id'])
                for it in items:
                    item_copy = _deepcopy(it)
                    iid = item_copy.get('id') if isinstance(item_copy, dict) else None
                    if isinstance(iid, str):
                        if iid not in by_id:
                            order.append(iid)
                        by_id[iid] = item_copy
                    else:
                        new_items.append(item_copy)
                merged = [by_id[sid] for sid in order]
                removed = set(x for x in removed_ids if isinstance(x, str))
                merged = [it for it in merged
                          if not (isinstance(it, dict) and it.get('id') in removed)]
                new_items = merged + [it for it in new_items if not (isinstance(it, dict) and isinstance(it.get('id'), str))]

        self.boards[board] = {
            'revision': revision,
            'updatedAt': updated_at,
            'items': new_items,
        }
        self.save()
        return {'applied': True, 'board': board, 'revision': revision, 'reason': None}

    def get_board(self, board):
        if board not in self.boards:
            return None
        cur = self.boards[board]
        return {
            'board': board,
            'revision': cur['revision'] if cur['revision'] is not None else 0,
            'updatedAt': cur['updatedAt'],
            'items': _deepcopy(cur['items']),
        }

    def data_revs(self):
        out = {}
        for b in BOARDS:
            rev = self.boards[b]['revision']
            out[b] = rev if rev is not None else 0
        return out

    # ---- theme / avatar ----

    def apply_theme(self, payload):
        if not isinstance(payload, dict):
            return {'applied': False, 'reason': 'bad_payload'}
        cur = self.theme
        revision = payload.get('revision')
        if revision is not None:
            if not _is_integer(revision) or revision < 0:
                return {'applied': False, 'reason': 'bad_revision'}
            revision = int(revision)
            if revision < (cur.get('revision') or 0):
                return {'applied': False, 'reason': 'stale'}
        else:
            revision = (cur.get('revision') or 0) + 1

        if 'themeColor' in payload:
            color = payload.get('themeColor')
            if not _valid_color(color):
                return {'applied': False, 'reason': 'bad_themeColor'}
        updated_at = payload.get('updatedAt')
        if updated_at is None:
            updated_at = _iso_now()

        if 'themeColor' in payload:
            cur['themeColor'] = payload['themeColor']
        if 'assistantName' in payload and isinstance(payload['assistantName'], str):
            cur['assistantName'] = payload['assistantName']

        old_avatar_rev = cur.get('avatarRev') or 0
        new_avatar_rev = payload.get('avatarRev')
        if new_avatar_rev is not None:
            if not _is_integer(new_avatar_rev) or new_avatar_rev < 0:
                return {'applied': False, 'reason': 'bad_avatarRev'}
            new_avatar_rev = int(new_avatar_rev)
        avatar = payload.get('avatar')
        if isinstance(avatar, dict):
            data = avatar.get('data')
            if not isinstance(data, str):
                return {'applied': False, 'reason': 'bad_avatar'}
            try:
                decoded = base64.b64decode(data.encode('ascii'), validate=True)
            except Exception:
                return {'applied': False, 'reason': 'bad_avatar'}
            a_rev = avatar.get('rev')
            if a_rev is None:
                a_rev = new_avatar_rev if new_avatar_rev is not None else old_avatar_rev + 1
            if not _is_integer(a_rev) or a_rev < 0:
                return {'applied': False, 'reason': 'bad_avatar'}
            a_rev = int(a_rev)
            if a_rev > old_avatar_rev:
                cur['avatar'] = {
                    'mime': avatar.get('mime') or 'image/png',
                    'width': avatar.get('width') or 0,
                    'height': avatar.get('height') or 0,
                    'bytes': avatar.get('bytes') if _is_integer(avatar.get('bytes')) else len(decoded),
                    'data': data,
                    'rev': a_rev,
                }
                cur['avatarRev'] = max(old_avatar_rev, a_rev, new_avatar_rev or 0)
            elif new_avatar_rev is not None and new_avatar_rev > old_avatar_rev:
                cur['avatarRev'] = new_avatar_rev
        elif new_avatar_rev is not None and new_avatar_rev > old_avatar_rev:
            cur['avatarRev'] = new_avatar_rev

        cur['revision'] = revision
        cur['updatedAt'] = updated_at
        self.save()
        return {'applied': True, 'theme': self.get_theme(), 'reason': None}

    def set_theme_color(self, theme_color, assistant_name=None, revision=None):
        if not _valid_color(theme_color):
            raise ValueError('themeColor must be #rrggbb')
        cur = self.theme
        if revision is None:
            revision = (cur.get('revision') or 0) + 1
        cur['themeColor'] = theme_color
        if assistant_name is not None:
            cur['assistantName'] = assistant_name
        cur['revision'] = int(revision)
        cur['updatedAt'] = _iso_now()
        self.save()
        return self.get_theme()

    def set_avatar(self, image_bytes=None, data_base64=None, mime='image/png',
                   width=0, height=0, rev=None):
        if image_bytes is not None:
            raw = bytes(image_bytes)
            data = base64.b64encode(raw).decode('ascii')
            nbytes = len(raw)
        elif data_base64 is not None:
            try:
                raw = base64.b64decode(data_base64.encode('ascii'), validate=True)
            except Exception:
                raise ValueError('avatar data must be valid base64')
            data = data_base64
            nbytes = len(raw)
        else:
            raise ValueError('image_bytes or data_base64 required')
        cur = self.theme
        if rev is None:
            rev = (cur.get('avatarRev') or 0) + 1
        cur['avatar'] = {
            'mime': mime,
            'width': int(width),
            'height': int(height),
            'bytes': nbytes,
            'data': data,
            'rev': int(rev),
        }
        cur['avatarRev'] = int(rev)
        self.save()
        return dict(cur['avatar'])

    def get_theme(self):
        out = _deepcopy(self.theme)
        return out

    def theme_rev(self):
        return self.theme.get('revision') or 0

    def avatar_rev(self):
        return self.theme.get('avatarRev') or 0

    # ---- messages (optional persistence used by bridge) ----

    def set_messages(self, messages):
        self.messages = _deepcopy(messages or [])
        self.save()

    def get_messages(self):
        return _deepcopy(self.messages)

    # ---- persistence ----

    def to_dict(self):
        return {
            'version': 1,
            'boards': _deepcopy(self.boards),
            'theme': _deepcopy(self.theme),
            'messages': _deepcopy(self.messages),
        }

    def save(self):
        if not self.persist or not self.state_file:
            return False
        directory = os.path.dirname(self.state_file) or '.'
        os.makedirs(directory, exist_ok=True)
        data = json.dumps(self.to_dict(), ensure_ascii=False, separators=(',', ':'))
        fd, tmp_path = tempfile.mkstemp(prefix='.muse_sync_state.', suffix='.tmp', dir=directory)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            try:
                os.chmod(tmp_path, 0o600)
            except OSError:
                pass
            os.replace(tmp_path, self.state_file)
        except Exception:
            try:
                if os.path.exists(tmp_path):
                    os.unlink(tmp_path)
            except OSError:
                pass
            raise
        return True

    def load(self):
        if not self.state_file or not os.path.exists(self.state_file):
            return False
        try:
            with open(self.state_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
        except (OSError, ValueError):
            return False
        if not isinstance(data, dict):
            return False
        boards = data.get('boards')
        if isinstance(boards, dict):
            for b in BOARDS:
                saved = boards.get(b)
                if isinstance(saved, dict):
                    self.boards[b] = {
                        'revision': saved.get('revision'),
                        'updatedAt': saved.get('updatedAt'),
                        'items': saved.get('items') if isinstance(saved.get('items'), list) else [],
                    }
        theme = data.get('theme')
        if isinstance(theme, dict):
            cur = self.theme
            if _valid_color(theme.get('themeColor')):
                cur['themeColor'] = theme['themeColor']
            if isinstance(theme.get('assistantName'), str) or theme.get('assistantName') is None:
                cur['assistantName'] = theme.get('assistantName')
            if _is_integer(theme.get('revision')):
                cur['revision'] = int(theme['revision'])
            if theme.get('updatedAt') is not None:
                cur['updatedAt'] = theme.get('updatedAt')
            if isinstance(theme.get('avatar'), dict):
                cur['avatar'] = _deepcopy(theme['avatar'])
            if _is_integer(theme.get('avatarRev')):
                cur['avatarRev'] = int(theme['avatarRev'])
        if isinstance(data.get('messages'), list):
            self.messages = data['messages']
        return True


BoardCache = BoardStore

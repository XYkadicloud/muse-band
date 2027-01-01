# -*- coding: utf-8 -*-
"""Tests for the vendored Muse Gadgets SDK runtime integration.

Covers:
- sdk_env Android environment setup and pwd/fcntl shims;
- pairing helpers (token validation/atomic write, pairing status, BLE run_pairing wiring);
- bridge status pairing fields, save_sdk_token, refresh_sdk, and clear token errors;
- real musegadget imports / Service construction / unpaired background runtime;
- MuseTurn wrapper alignment and main-chat session_id -> None mapping.

No network requests are made and no real device is required.
"""

import asyncio
import json
import os
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
PY_ROOT = os.path.dirname(HERE)
if PY_ROOT not in sys.path:
    sys.path.insert(0, PY_ROOT)

from muse_sync import sdk_env  # noqa: E402
from muse_sync import pairing as pairing_mod  # noqa: E402
from muse_sync.bridge import MuseSyncBridge  # noqa: E402
from muse_sync.sdk_adapter import (  # noqa: E402
    DEVICE_GUIDE, MuseSdkAdapter, _TurnWrapper, _make_headers, to_sdk_session_id,
)

VALID_TOKEN = 'mgst_' + ('A' * 42) + 'A'
OTHER_VALID_TOKEN = 'mgst_' + ('Q' * 42) + 'E'
INVALID_TOKEN = 'mgst_' + ('A' * 42) + 'B'  # last char outside canonical base64url set


class _EnvMixin(object):
    """Preserve process env / config globals that sdk_env mutates."""

    ENV_KEYS = ('MUSEGADGET_STATE_DIR', 'MUSEGADGET_SDK_TOKEN', 'SSL_CERT_FILE')

    def setUp(self):
        self._saved_env = {k: os.environ.get(k) for k in self.ENV_KEYS}
        try:
            from musegadget import config
            self._saved_default_state_dir = config.DEFAULT_STATE_DIR
        except Exception:
            self._saved_default_state_dir = None
        for k in self.ENV_KEYS:
            os.environ.pop(k, None)

    def tearDown(self):
        for k, v in self._saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        try:
            from musegadget import config
            if self._saved_default_state_dir is not None:
                config.DEFAULT_STATE_DIR = self._saved_default_state_dir
        except Exception:
            pass


class SdkEnvTest(_EnvMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp(prefix='muse-sdk-env-')

    def test_configure_sets_state_dir_default_and_ca(self):
        state = os.path.join(self.tmp, 'muse_sync')
        result = sdk_env.configure_android_env(state)
        self.assertEqual(os.environ.get('MUSEGADGET_STATE_DIR'), state)
        self.assertTrue(os.path.isdir(state))
        self.assertTrue(result['sdkAvailable'])
        from musegadget import config
        self.assertEqual(config.state_dir(), Path(state))
        self.assertNotEqual(config.DEFAULT_STATE_DIR, Path(state))
        self.assertEqual(config.DEFAULT_STATE_DIR, Path(self.tmp) / 'musegadget-default')
        # certifi is present in the test environment; CA file must be readable.
        self.assertTrue(result['sslCertFile'])
        self.assertTrue(os.path.isfile(os.environ['SSL_CERT_FILE']))
        # On normal Linux, pwd/fcntl are real modules: no shims installed.
        self.assertEqual(result['shims'], [])

    def test_ssl_falls_back_to_chaquopy_bundle(self):
        state = os.path.join(self.tmp, 'files', 'muse_sync')
        bundle = os.path.join(self.tmp, 'files', 'chaquopy', 'cacert.pem')
        os.makedirs(os.path.dirname(bundle), exist_ok=True)
        with open(bundle, 'w', encoding='utf-8') as fh:
            fh.write('dummy-ca')
        saved_certifi = sys.modules.get('certifi', 'missing')
        sys.modules['certifi'] = None  # make `import certifi` fail
        try:
            ca = sdk_env.select_ca_file(state)
            self.assertEqual(ca, bundle)
            result = sdk_env.configure_android_env(state)
            self.assertEqual(result['sslCertFile'], bundle)
            self.assertEqual(os.environ['SSL_CERT_FILE'], bundle)
        finally:
            if saved_certifi == 'missing':
                sys.modules.pop('certifi', None)
            else:
                sys.modules['certifi'] = saved_certifi

    def test_pwd_shim_factory(self):
        mod = sdk_env.make_pwd_module(self.tmp)
        entry = mod.getpwuid(os.getuid() if hasattr(os, 'getuid') else 0)
        self.assertEqual(entry.pw_name, 'android')
        self.assertEqual(entry.pw_uid, os.getuid() if hasattr(os, 'getuid') else 0)
        self.assertEqual(entry.pw_gid, os.getgid() if hasattr(os, 'getgid') else 0)
        self.assertEqual(entry.pw_dir, self.tmp)
        self.assertIs(mod.getpwnam('nobody'), entry)
        self.assertEqual(mod.getpwall(), [entry])

    def test_fcntl_shim_factory(self):
        mod = sdk_env.make_fcntl_module()
        self.assertEqual(mod.LOCK_SH, 1)
        self.assertEqual(mod.LOCK_EX, 2)
        self.assertEqual(mod.LOCK_NB, 8)
        self.assertEqual(mod.LOCK_UN, 4)
        self.assertIsNone(mod.flock(3, mod.LOCK_EX | mod.LOCK_NB))
        self.assertIsNone(mod.lockf(3, mod.LOCK_EX))

    def test_install_shims_when_modules_missing(self):
        saved_pwd = sys.modules.get('pwd', 'missing')
        saved_fcntl = sys.modules.get('fcntl', 'missing')
        try:
            installed = sdk_env.install_compat_shims(self.tmp, force_missing=('pwd', 'fcntl'))
            self.assertIn('pwd', installed)
            self.assertIn('fcntl', installed)
            import pwd as shim_pwd
            import fcntl as shim_fcntl
            self.assertEqual(shim_pwd.getpwuid(0).pw_name, 'android')
            self.assertIsNone(shim_fcntl.flock(1, shim_fcntl.LOCK_EX))
        finally:
            if saved_pwd == 'missing':
                sys.modules.pop('pwd', None)
            else:
                sys.modules['pwd'] = saved_pwd
            if saved_fcntl == 'missing':
                sys.modules.pop('fcntl', None)
            else:
                sys.modules['fcntl'] = saved_fcntl


class PairingModuleTest(_EnvMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp(prefix='muse-pairing-')

    def test_save_sdk_token_validation_and_atomic_write(self):
        state = os.path.join(self.tmp, 'muse_sync')
        with self.assertRaises(ValueError):
            pairing_mod.save_sdk_token(state, '')
        with self.assertRaises(ValueError):
            pairing_mod.save_sdk_token(state, 'not-a-token')
        with self.assertRaises(ValueError) as ctx:
            pairing_mod.save_sdk_token(state, INVALID_TOKEN)
        self.assertNotIn(INVALID_TOKEN, str(ctx.exception))
        token_path = os.path.join(state, 'sdk_token')
        self.assertFalse(os.path.exists(token_path))

        pairing_mod.save_sdk_token(state, '  ' + VALID_TOKEN + '\n')
        self.assertTrue(os.path.isfile(token_path))
        with open(token_path, 'r', encoding='utf-8') as fh:
            self.assertEqual(fh.read(), VALID_TOKEN)
        self.assertEqual(stat.S_IMODE(os.stat(token_path).st_mode), 0o600)
        # No temp files left behind.
        self.assertEqual([n for n in os.listdir(state) if n.startswith('.sdk-token-')], [])

        # Invalid update must not clobber the saved valid token.
        with self.assertRaises(ValueError):
            pairing_mod.save_sdk_token(state, INVALID_TOKEN)
        with open(token_path, 'r', encoding='utf-8') as fh:
            self.assertEqual(fh.read(), VALID_TOKEN)

    def test_ble_name_and_pairing_summary(self):
        state = os.path.join(self.tmp, 'muse_sync')
        name = pairing_mod.get_ble_name(state)
        self.assertTrue(name.startswith('MuseGadget'))
        self.assertEqual(pairing_mod.pairing_summary(state), '未配对')

    def test_pairing_info_unpaired_and_token_problem(self):
        state = os.path.join(self.tmp, 'muse_sync')
        info = pairing_mod.pairing_info(state)
        self.assertFalse(info['paired'])
        self.assertEqual(info['label'], '未配对')
        self.assertTrue(info['bleName'].startswith('MuseGadget'))
        self.assertFalse(info['hasSdkToken'])
        self.assertEqual(info['sdkTokenProblem'], '')

        # Invalid token file: reported without echoing token content.
        os.makedirs(state, exist_ok=True)
        with open(os.path.join(state, 'sdk_token'), 'w', encoding='utf-8') as fh:
            fh.write(INVALID_TOKEN)
        info = pairing_mod.pairing_info(state)
        self.assertFalse(info['hasSdkToken'])
        self.assertTrue(info['sdkTokenProblem'])
        self.assertNotIn(INVALID_TOKEN, json.dumps(info))
        self.assertNotIn('mgst_', json.dumps(info))

        pairing_mod.save_sdk_token(state, VALID_TOKEN)
        info = pairing_mod.pairing_info(state)
        self.assertTrue(info['hasSdkToken'])
        self.assertEqual(info['sdkTokenProblem'], '')
        self.assertNotIn(VALID_TOKEN, json.dumps(info))

    def test_pairing_info_valid_pairing_without_leaking_credentials(self):
        state = os.path.join(self.tmp, 'muse_sync')
        os.makedirs(state, exist_ok=True)
        pairing = {
            'access_token': 'device-access-secret-value',
            'refresh_token': 'device-refresh-secret-value',
            'token_type': 'device',
            'username': 'alice',
            'api_url': 'https://api.muse.ai',
            'api_url_v2': '',
            'noise_host': 'noise.muse.ai',
            'access_token_saved_at': 1700000000,
            'node_id': 'gadget-abcdef',
            'sdk_token_hint': 'mgst_AAAAAAA',
        }
        with open(os.path.join(state, 'pairing.json'), 'w', encoding='utf-8') as fh:
            json.dump(pairing, fh)
        info = pairing_mod.pairing_info(state)
        self.assertTrue(info['paired'])
        self.assertEqual(info['label'], '已配对')
        self.assertEqual(info['nodeId'], 'gadget-abcdef')
        self.assertEqual(info['username'], 'alice')
        self.assertNotIn('secret', json.dumps(info))
        self.assertIn('node_id=gadget-abcdef', pairing_mod.pairing_summary(state))

    def test_pairing_info_without_state_dir_does_not_crash(self):
        os.environ.pop('MUSEGADGET_STATE_DIR', None)
        info = pairing_mod.pairing_info(None)
        self.assertFalse(info['paired'])
        self.assertEqual(info['label'], '未配对')
        self.assertIn('bleName', info)

    def test_run_pairing_rejects_invalid_token_before_transport(self):
        class DummyTransport(object):
            def __init__(self):
                self.called = False

            def send_packet(self, packet):
                self.called = True
                return True

            def mtu(self):
                self.called = True
                return 23

            def attach_controller(self, controller):
                self.called = True

            def disconnect(self, delay=0.0):
                self.called = True

            def shutdown(self):
                self.called = True

            def is_open(self):
                self.called = True
                return False

        transport = DummyTransport()
        with self.assertRaises(ValueError) as ctx:
            pairing_mod.run_pairing(transport, os.path.join(self.tmp, 's'), INVALID_TOKEN, 0.1)
        self.assertNotIn(INVALID_TOKEN, str(ctx.exception))
        self.assertFalse(transport.called)

    def test_run_pairing_wires_controller_and_returns_false_when_transport_closed(self):
        import musegadget.pair as sdk_pair

        class ClosedTransport(object):
            def __init__(self):
                self.attached = False
                self.shutdown_called = False

            def send_packet(self, packet):
                return True

            def mtu(self):
                return 23

            def attach_controller(self, controller):
                self.attached = True

            def disconnect(self, delay=0.0):
                pass

            def shutdown(self):
                self.shutdown_called = True

            def is_open(self):
                return False

        saved_wait = sdk_pair.FIRST_PROBE_WAIT_S
        saved_online = sdk_pair.network.is_online
        sdk_pair.FIRST_PROBE_WAIT_S = 0.0
        sdk_pair.network.is_online = lambda: False
        transport = ClosedTransport()
        try:
            result = pairing_mod.run_pairing(
                transport, os.path.join(self.tmp, 'muse_sync'), VALID_TOKEN, 0.2)
        finally:
            sdk_pair.FIRST_PROBE_WAIT_S = saved_wait
            sdk_pair.network.is_online = saved_online
        self.assertFalse(result)
        self.assertTrue(transport.attached)


class BridgeTokenAndPairingTest(_EnvMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp(prefix='muse-bridge-pair-')

    def test_status_pairing_fields_and_save_sdk_token(self):
        bridge = MuseSyncBridge(state_dir=self.tmp, fake_sdk=True)
        try:
            status = bridge.status()
            self.assertEqual(status['sdkMode'], 'fake')
            pairing = status['pairing']
            for key in ('paired', 'label', 'nodeId', 'username', 'bleName',
                        'hasSdkToken', 'sdkTokenProblem'):
                self.assertIn(key, pairing)
            self.assertFalse(pairing['paired'])
            self.assertEqual(pairing['label'], '未配对')
            self.assertFalse(pairing['hasSdkToken'])
            self.assertTrue(pairing['bleName'].startswith('MuseGadget'))
            self.assertNotIn('mgst_', bridge.status_json())
            parsed = json.loads(bridge.pairing_status_json())
            self.assertEqual(parsed['label'], '未配对')
            self.assertTrue(bridge.ble_name().startswith('MuseGadget'))

            with self.assertRaises(ValueError):
                bridge.save_sdk_token(INVALID_TOKEN)
            self.assertFalse(os.path.exists(os.path.join(self.tmp, 'sdk_token')))
            self.assertFalse(bridge.status()['pairing']['hasSdkToken'])

            self.assertTrue(bridge.save_sdk_token(VALID_TOKEN))
            token_path = os.path.join(self.tmp, 'sdk_token')
            self.assertTrue(os.path.isfile(token_path))
            self.assertEqual(stat.S_IMODE(os.stat(token_path).st_mode), 0o600)
            self.assertEqual(bridge._sdk_token, VALID_TOKEN)
            status = bridge.status()
            self.assertTrue(status['pairing']['hasSdkToken'])
            self.assertEqual(status['pairing']['sdkTokenProblem'], '')
            self.assertNotIn(VALID_TOKEN, bridge.status_json())
            self.assertNotIn(VALID_TOKEN, bridge.diagnostics_json())
            self.assertNotIn('mgst_', bridge.status_json())
            self.assertNotIn('mgst_', bridge.diagnostics_json())
        finally:
            bridge.stop()

    def test_status_pairing_reports_valid_pairing_without_secrets(self):
        pairing = {
            'access_token': 'device-access-secret-value',
            'refresh_token': 'device-refresh-secret-value',
            'token_type': 'device',
            'username': 'alice',
            'access_token_saved_at': 1700000000,
            'node_id': 'gadget-abcdef',
        }
        with open(os.path.join(self.tmp, 'pairing.json'), 'w', encoding='utf-8') as fh:
            json.dump(pairing, fh)
        bridge = MuseSyncBridge(state_dir=self.tmp, fake_sdk=True)
        try:
            status = bridge.status()
            self.assertTrue(status['pairing']['paired'])
            self.assertEqual(status['pairing']['label'], '已配对')
            self.assertEqual(status['pairing']['nodeId'], 'gadget-abcdef')
            self.assertEqual(status['pairing']['username'], 'alice')
            text = bridge.status_json()
            self.assertNotIn('secret', text)
            self.assertNotIn('access_token', text)
            self.assertNotIn('refresh_token', text)
        finally:
            bridge.stop()

    def test_status_without_state_dir_does_not_crash(self):
        os.environ.pop('MUSEGADGET_STATE_DIR', None)
        bridge = MuseSyncBridge(fake_sdk=True)
        try:
            status = bridge.status()
            self.assertIn('pairing', status)
            self.assertFalse(status['pairing']['paired'])
            self.assertFalse(status['stateDirConfigured'])
            json.loads(bridge.status_json())
        finally:
            bridge.stop()

    def test_refresh_sdk_updates_token_from_state_without_starting(self):
        bridge = MuseSyncBridge(state_dir=self.tmp, fake_sdk=False)
        try:
            self.assertIsNone(bridge._real_runtime._sdk_token)
            pairing_mod.save_sdk_token(self.tmp, VALID_TOKEN)
            bridge.refresh_sdk()
            self.assertEqual(bridge._sdk_token, VALID_TOKEN)
            self.assertEqual(bridge._real_runtime._sdk_token, VALID_TOKEN)
            self.assertIsNone(bridge._real_runtime.thread)
        finally:
            bridge.stop()

    def test_runtime_start_rejects_invalid_token_without_leaking_it(self):
        bridge = MuseSyncBridge(state_dir=self.tmp, fake_sdk=False, sdk_token=INVALID_TOKEN)
        try:
            with self.assertRaises(Exception) as ctx:
                bridge._real_runtime.start()
            message = str(ctx.exception)
            self.assertIn('SDK token', message)
            self.assertNotIn(INVALID_TOKEN, message)
            self.assertNotIn('mgst_', message)
        finally:
            bridge.stop()

    def test_runtime_start_rejects_invalid_saved_token(self):
        with open(os.path.join(self.tmp, 'sdk_token'), 'w', encoding='utf-8') as fh:
            fh.write(INVALID_TOKEN)
        bridge = MuseSyncBridge(state_dir=self.tmp, fake_sdk=False)
        try:
            with self.assertRaises(Exception) as ctx:
                bridge._real_runtime.start()
            self.assertIn('SDK token', str(ctx.exception))
            self.assertNotIn(INVALID_TOKEN, str(ctx.exception))
        finally:
            bridge.stop()


class RealSdkRuntimeTest(_EnvMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp(prefix='muse-real-sdk-')

    def test_vendored_sdk_modules_import_and_service_constructs(self):
        sdk_env.configure_android_env(self.tmp)
        import musegadget
        from musegadget import config, identity
        from musegadget.executor import Account, Executor
        from musegadget.link_client import check_model
        from musegadget.service import Service
        self.assertTrue(musegadget.__version__)
        ident = identity.load_or_create()
        self.assertTrue(ident.node_id.startswith('gadget-'))
        account = Account.current()
        self.assertTrue(account.name)
        if hasattr(os, 'getuid'):
            self.assertEqual(account.uid, os.getuid())
        executor = Executor(account)
        service = Service(
            identity=ident,
            executor=executor,
            sdk_token=None,
            display_name='Muse Band Phone Sync',
            model_id='muse-band-phone-sync',
            model_name='Muse Band Phone Sync',
            guide=DEVICE_GUIDE,
        )
        self.assertEqual(service.model_id, 'muse-band-phone-sync')
        self.assertEqual(service.model_name, 'Muse Band Phone Sync')
        self.assertEqual(service.guide, DEVICE_GUIDE)
        desc = service.describe()
        self.assertEqual(desc.model_id, 'muse-band-phone-sync')
        self.assertEqual(desc.guide, DEVICE_GUIDE)
        check_model('muse-band-phone-sync', 'Muse Band Phone Sync', DEVICE_GUIDE)
        with self.assertRaises(ValueError):
            check_model('INVALID MODEL', 'Bad"Name', None)
        self.assertEqual(config.state_dir(), Path(self.tmp))

    def test_adapter_build_device_description_uses_vendored_sdk(self):
        sdk_env.configure_android_env(self.tmp)
        adapter = MuseSdkAdapter()
        desc = adapter.build_device_description(node_id='gadget-abcdef')
        self.assertEqual(desc.model_id, 'muse-band-phone-sync')
        self.assertEqual(desc.guide, DEVICE_GUIDE)
        self.assertIn('band.notify', desc.commands)

    def test_real_runtime_runs_unpaired_in_background_and_stops(self):
        bridge = MuseSyncBridge(state_dir=self.tmp, fake_sdk=False)
        runtime = bridge._real_runtime
        try:
            runtime.start()
            self.assertIsNotNone(runtime.thread)
            self.assertIsNotNone(runtime.service)
            # Give Service.run() time to reach the unpaired wait loop.
            deadline = time.time() + 3.0
            while time.time() < deadline and runtime.thread.is_alive() and runtime.error is None:
                time.sleep(0.05)
                if runtime.service is not None and runtime.thread.is_alive():
                    break
            time.sleep(0.3)
            self.assertIsNone(runtime.error)
            self.assertTrue(runtime.thread.is_alive())
            self.assertEqual(runtime.service.model_id, 'muse-band-phone-sync')
            self.assertEqual(runtime.service.guide, DEVICE_GUIDE)
        finally:
            runtime.stop()
            bridge.stop()
        self.assertIsNone(runtime.thread)
        self.assertIsNone(runtime.service)


class RawRecordingSession(object):
    """Session stand-in that records raw LinkSession session_id arguments."""

    def __init__(self):
        self.send_calls = []
        self.subscribe_calls = []
        self.open_calls = []
        self.request_calls = []
        self._seq = 0

    async def send_chat(self, message, session_id=None, *, output_modality='text', device=None):
        self.send_calls.append(session_id)
        self._seq += 1
        sid = session_id or 'srv-main'
        uid = 'u-%d' % self._seq
        return {
            'ok': True,
            'status': 200,
            'response': {
                'message_id': uid,
                'reply_to_message_id': uid,
                'session_id': sid,
                'is_thread': bool(session_id),
            },
        }

    async def subscribe_chat(self, session_id=None, *, opened=None):
        self.subscribe_calls.append(session_id)
        sid = session_id or 'srv-main'
        mid = 'a-%d' % max(self._seq, 1)
        if opened is not None:
            opened.set()
        yield {'type': 'event', 'event': 'agent.status',
               'payload': {'session_id': sid, 'activity_code': 'thinking', 'activity_text': ''}}
        yield {'type': 'event', 'event': 'delta.message_start',
               'payload': {'session_id': sid, 'message_id': mid}}
        yield {'type': 'event', 'event': 'delta.text_append',
               'payload': {'session_id': sid, 'message_id': mid, 'text': '回复:' + str(session_id)}}
        yield {'type': 'event', 'event': 'delta.message_done',
               'payload': {'session_id': sid, 'message_id': mid}}
        yield {'type': 'event', 'event': 'task.status',
               'payload': {'session_id': sid, 'status': 'completed', 'task_id': 't-' + mid}}

    async def open_side_chat(self, session_id):
        self.open_calls.append(session_id)
        return {'session_id': session_id, 'exists': True}

    async def request(self, method, path, body=b'', *, headers=None, timeout=60,
                      service='daemon'):
        self.request_calls.append((method, path, body, headers, service))
        return {'ok': True, 'status': 200, 'response': {}}


class AdapterRealSdkTest(_EnvMixin, unittest.TestCase):
    def test_make_headers_returns_sdk_header(self):
        from musegadget.noise import Header
        headers = _make_headers([('Range', 'bytes=0-1')])
        self.assertEqual(len(headers), 1)
        self.assertIsInstance(headers[0], Header)
        self.assertEqual(headers[0].key, 'Range')
        self.assertEqual(headers[0].value, 'bytes=0-1')

    def test_turn_wrapper_uses_real_muse_turn(self):
        from musegadget.muse_turn import AgentStatus, MuseTurn, Reply, TaskFinished
        wrapper = _TurnWrapper(None)
        self.assertIsNotNone(wrapper._turn)
        self.assertIsInstance(wrapper._turn, MuseTurn)
        self.assertIsNone(wrapper._local)

        # Events before acknowledgement are held and returned by acknowledge().
        held_before = wrapper.feed({
            'type': 'event', 'event': 'delta.text_append',
            'payload': {'session_id': 'main', 'message_id': 'a-1', 'text': '你好'},
        })
        self.assertEqual(held_before, [])
        ack = {'message_id': 'u-1', 'reply_to_message_id': 'u-1', 'session_id': 'main'}
        events = wrapper.acknowledge({}, ack)
        self.assertTrue(any(isinstance(e, Reply) for e in events))
        self.assertTrue(wrapper._turn.acknowledged)
        self.assertEqual(wrapper.session_id_resolved(ack), 'main')

        events = wrapper.feed({
            'type': 'event', 'event': 'delta.message_done',
            'payload': {'session_id': 'main', 'message_id': 'a-1'},
        })
        self.assertTrue(any(isinstance(e, Reply) and e.done for e in events))
        self.assertEqual(wrapper.reply_text(), '你好')
        self.assertEqual(wrapper.reply_message_id(), 'a-1')
        self.assertFalse(wrapper.complete(time.monotonic()))

        events = wrapper.feed({
            'type': 'event', 'event': 'agent.status',
            'payload': {'session_id': 'main', 'activity_code': 'researching', 'activity_text': '搜索中'},
        })
        self.assertEqual(wrapper.activity_code, 'researching')

        events = wrapper.feed({
            'type': 'event', 'event': 'task.status',
            'payload': {'session_id': 'main', 'status': 'completed', 'task_id': 't-1'},
        })
        self.assertTrue(any(isinstance(e, TaskFinished) for e in events))
        self.assertTrue(wrapper.complete(time.monotonic()))
        # complete() uses the SDK's required `now` argument.
        self.assertTrue(wrapper._turn.complete(time.monotonic()))

    def test_session_id_mapping(self):
        self.assertIsNone(to_sdk_session_id(None))
        self.assertIsNone(to_sdk_session_id(''))
        self.assertIsNone(to_sdk_session_id('main'))
        self.assertEqual(to_sdk_session_id('side-7'), 'side-7')

    def test_adapter_maps_main_chat_to_none_and_side_chat_unchanged(self):
        raw = RawRecordingSession()
        adapter = MuseSdkAdapter(session=raw)
        reply = adapter.send_chat('main', 'hello')
        self.assertEqual(raw.send_calls[-1], None)
        self.assertEqual(raw.subscribe_calls[-1], None)
        self.assertEqual(reply['sessionId'], 'main')
        self.assertIn('回复:', reply['text'])

        reply2 = adapter.send_chat('side-7', 'hi side')
        self.assertEqual(raw.send_calls[-1], 'side-7')
        self.assertEqual(raw.subscribe_calls[-1], 'side-7')
        self.assertEqual(reply2['sessionId'], 'side-7')
        self.assertIn('side-7', reply2['text'])

        side = adapter.open_side_chat('side-9')
        self.assertEqual(raw.open_calls, ['side-9'])
        self.assertEqual(side, {'sessionId': 'side-9', 'exists': True})

    def test_public_subscribe_chat_maps_main_to_none(self):
        raw = RawRecordingSession()
        adapter = MuseSdkAdapter(session=raw)

        async def first_event(sid):
            async for ev in adapter.subscribe_chat(sid):
                return ev
            return None

        ev = asyncio.run(first_event('main'))
        self.assertIsNotNone(ev)
        self.assertEqual(raw.subscribe_calls[-1], None)
        asyncio.run(first_event('side-3'))
        self.assertEqual(raw.subscribe_calls[-1], 'side-3')

    def test_real_session_proxy_maps_main_chat_to_none(self):
        tmp = tempfile.mkdtemp(prefix='muse-proxy-')
        bridge = MuseSyncBridge(state_dir=tmp, fake_sdk=False)
        raw = RawRecordingSession()
        bridge._real_runtime.current_session = raw
        try:
            res = asyncio.run(bridge._proxy.send_chat('hello', 'main'))
            self.assertTrue(res['ok'])
            self.assertEqual(raw.send_calls[-1], None)

            async def take_one(sid):
                async for ev in bridge._proxy.subscribe_chat(sid):
                    return ev
                return None

            ev = asyncio.run(take_one('main'))
            self.assertIsNotNone(ev)
            self.assertEqual(raw.subscribe_calls[-1], None)

            asyncio.run(bridge._proxy.send_chat('hello', 'side-5'))
            self.assertEqual(raw.send_calls[-1], 'side-5')
            asyncio.run(take_one('side-5'))
            self.assertEqual(raw.subscribe_calls[-1], 'side-5')

            side = asyncio.run(bridge._proxy.open_side_chat('side-5'))
            self.assertEqual(raw.open_calls[-1], 'side-5')
            self.assertEqual(side['session_id'], 'side-5')
        finally:
            bridge.stop()


if __name__ == '__main__':
    unittest.main()

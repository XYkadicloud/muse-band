# -*- coding: utf-8 -*-
"""Android BLE pairing and SDK-token helpers for the Muse Gadgets SDK.

All pairing cryptography/protocol logic comes from the vendored upstream
``musegadget`` package (``musegadget.ble_setup.SetupController``,
``musegadget.pairing.PairingSession``, ``musegadget.pair._verify_and_save``).
This module only:

- configures the Android environment via ``sdk_env.configure_android_env``;
- adapts Chaquopy's Java/Python boundary for the BLE transport (the Kotlin
  side implements ``send_packet`` / ``mtu`` / ``attach_controller`` etc.);
- validates and atomically saves the SDK token into the app-private state dir;
- reports pairing status without exposing any token or credential.

None of the functions here print or log token values.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
import time
from pathlib import Path

from .sdk_env import configure_android_env

log = logging.getLogger('muse_sync.pairing')


def _configure_for_inspection(state):
    """Configure SDK shims/CA/defaults without hijacking MUSEGADGET_STATE_DIR.

    Status polling may be called for an arbitrary state_dir while the process
    environment already points somewhere else; all reads below pass the
    directory explicitly, so restore the environment afterwards.
    """
    previous = os.environ.get('MUSEGADGET_STATE_DIR')
    info = configure_android_env(state)
    if previous is None:
        os.environ.pop('MUSEGADGET_STATE_DIR', None)
    elif previous != state:
        os.environ['MUSEGADGET_STATE_DIR'] = previous
    return info


def _effective_state_dir(state_dir=None):
    if state_dir:
        return str(state_dir)
    return os.environ.get('MUSEGADGET_STATE_DIR') or None


def _validate_token_shape(config, token):
    if not isinstance(token, str):
        raise ValueError('SDK token must be a string')
    token = token.strip()
    if not token:
        raise ValueError('empty SDK token')
    if not config._SDK_TOKEN.fullmatch(token):
        raise ValueError(
            'SDK token has wrong shape (%d chars); copy it again from gadgets.muse.ai' % len(token)
        )
    return token


def write_sdk_token(state_dir, token):
    """Validate and atomically write ``state_dir/sdk_token`` (mode 0600).

    Returns the normalized token. Never includes the token in errors/logs.
    """
    configure_android_env(state_dir)
    state = _effective_state_dir(state_dir)
    if not state:
        raise ValueError('state_dir is required to save the SDK token')
    from musegadget import config
    token = _validate_token_shape(config, token)

    directory = Path(state)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / config.SDK_TOKEN_FILE

    fd, temporary = tempfile.mkstemp(prefix='.sdk-token-', dir=str(directory))
    try:
        try:
            if hasattr(os, 'fchmod'):
                os.fchmod(fd, 0o600)
            else:
                os.chmod(fd, 0o600)
        except OSError:
            pass
        with os.fdopen(fd, 'w', encoding='utf-8') as output:
            output.write(token)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
        try:
            os.chmod(str(path), 0o600)
        except OSError:
            pass
    finally:
        if os.path.exists(temporary):
            try:
                os.unlink(temporary)
            except OSError:
                pass
    return token


def save_sdk_token(state_dir, token):
    """Kotlin entry point: save the SDK token for the given state dir."""
    write_sdk_token(state_dir, token)


def read_saved_token(state_dir):
    """Return ``(token, problem)`` from ``state_dir/sdk_token``.

    Ignores ``MUSEGADGET_SDK_TOKEN`` so a freshly saved token takes effect.
    """
    state = _effective_state_dir(state_dir)
    if not state:
        return None, None
    configure_android_env(state)
    from musegadget import config
    path = Path(state) / config.SDK_TOKEN_FILE
    try:
        raw = path.read_text(encoding='utf-8').strip()
    except FileNotFoundError:
        return None, None
    except OSError as exc:
        return None, '无法读取 SDK token（%s）' % type(exc).__name__
    if not raw:
        return None, None
    if not config._SDK_TOKEN.fullmatch(raw):
        return None, 'SDK token 格式无效（%d 字符），请从 gadgets.muse.ai 重新复制' % len(raw)
    return raw, None


def get_ble_name(state_dir=None):
    """BLE advertising name derived from the persisted device identity."""
    configure_android_env(state_dir)
    from musegadget import identity
    return identity.load_or_create().ble_name


def pairing_info(state_dir=None):
    """Non-sensitive pairing/identity summary for UI status (never tokens)."""
    info = {
        'paired': False,
        'label': '未配对',
        'nodeId': None,
        'username': None,
        'bleName': '',
        'hasSdkToken': False,
        'sdkTokenProblem': '',
    }
    state = _effective_state_dir(state_dir)
    if not state:
        # No state directory configured: report what can be read safely.
        try:
            configure_android_env(None)
            from musegadget import config
            try:
                if config.sdk_token():
                    info['hasSdkToken'] = True
            except ValueError as exc:
                info['sdkTokenProblem'] = str(exc) or 'SDK token 格式无效'
            except Exception:
                pass
        except Exception:
            pass
        return info

    try:
        _configure_for_inspection(state)
        from musegadget import config, identity
        directory = Path(state)

        try:
            pairing_state, saved = config.pairing_state(directory)
        except Exception:
            pairing_state, saved = None, None
        if pairing_state == config.VALID and isinstance(saved, dict):
            info['paired'] = True
            info['label'] = '已配对'
            node_id = saved.get('node_id')
            if isinstance(node_id, str):
                info['nodeId'] = node_id
            username = saved.get('username')
            if isinstance(username, str):
                info['username'] = username

        try:
            ident = identity.load_or_create(directory)
            info['bleName'] = ident.ble_name
            if info['nodeId'] is None:
                info['nodeId'] = ident.node_id
        except Exception:
            pass

        try:
            token = config.sdk_token(directory)
            if token:
                info['hasSdkToken'] = True
        except ValueError as exc:
            info['sdkTokenProblem'] = str(exc) or 'SDK token 格式无效'
        except Exception as exc:
            info['sdkTokenProblem'] = 'SDK token 读取失败（%s）' % type(exc).__name__
    except Exception as exc:
        if not info['sdkTokenProblem']:
            info['sdkTokenProblem'] = '配对状态读取失败（%s）' % type(exc).__name__
    return info


def pairing_summary(state_dir=None):
    """Short human-readable summary of the saved pairing, for the UI."""
    info = pairing_info(state_dir)
    if not info.get('paired'):
        return '未配对'
    parts = ['已配对']
    if info.get('nodeId'):
        parts.append('node_id=%s' % info['nodeId'])
    if info.get('username'):
        parts.append('user=%s' % info['username'])
    return ' '.join(parts)


def pairing_status_json(state_dir=None):
    return json.dumps(pairing_info(state_dir), ensure_ascii=False)


class _TransportAdapter(object):
    """Bridge Chaquopy's list/jarray conversion gap for the upstream transport protocol."""

    def __init__(self, native):
        self._native = native

    def send_packets(self, packets):
        from musegadget.ble_framing import CHUNK_STAGGER_S
        packets = list(packets)
        for i, packet in enumerate(packets):
            if i:
                time.sleep(CHUNK_STAGGER_S)
            if not self._native.send_packet(bytes(packet)):
                log.warning('setup reply packet %d/%d dropped', i + 1, len(packets))

    def mtu(self):
        return int(self._native.mtu())

    def attach_controller(self, controller):
        class _BytesBoundary(object):
            def on_write(self, value):
                controller.on_write(bytes(value))

            def __getattr__(self, name):
                return getattr(controller, name)

        self._native.attach_controller(_BytesBoundary())

    def disconnect(self, delay=0.0):
        self._native.disconnect(float(delay))

    def shutdown(self):
        self._native.shutdown()


def run_pairing(transport, state_dir=None, sdk_token='', timeout_s=600):
    """Open BLE setup until the Muse app pairs this phone or the window closes."""
    configure_android_env(state_dir)
    from musegadget import __version__, identity
    from musegadget.ble_setup import SetupController
    from musegadget.pair import FIRST_PROBE_WAIT_S, _SystemNetwork, _verify_and_save
    from musegadget.pairing import PairingSession

    token = (sdk_token or '').strip()
    if token:
        from musegadget import config
        token = _validate_token_shape(config, token)
    else:
        token, problem = read_saved_token(state_dir)
        if problem:
            raise ValueError(problem)

    ident = identity.load_or_create()
    pairing = PairingSession(
        node_id=ident.setup_node_id,
        device_id=ident.device_id,
        mac=ident.mac,
        firmware_version=__version__,
        sdk_token=token or None,
    )
    completed = threading.Event()
    system_network = _SystemNetwork()
    native = transport
    adapter = _TransportAdapter(transport)
    controller = SetupController(
        pairing=pairing,
        identity=ident,
        version=__version__,
        transport=adapter,
        network=system_network,
        provision=lambda credentials, commit: _verify_and_save(
            credentials, commit, ident.setup_node_id, token or None
        ),
        on_complete=completed.set,
    )
    window = threading.Timer(timeout_s, adapter.shutdown)
    window.daemon = True
    try:
        system_network.start(FIRST_PROBE_WAIT_S)
        adapter.attach_controller(controller)
        log.info('setup open for %ds as %s', timeout_s, ident.ble_name)
        controller.start()
        window.start()
        deadline = time.monotonic() + timeout_s
        is_open = getattr(native, 'is_open', None)
        while not completed.wait(0.2):
            if (callable(is_open) and not is_open()) or time.monotonic() >= deadline:
                break
    finally:
        window.cancel()
        if completed.is_set():
            # Give the phone time to read the final auth_ok notification.
            time.sleep(1.5)
        try:
            controller.stop()
        except Exception:
            pass
        try:
            system_network.stop()
        except Exception:
            pass
    return completed.is_set()

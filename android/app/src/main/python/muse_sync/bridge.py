# -*- coding: utf-8 -*-
"""Chaquopy / host bridge facade for the phone sync core.

Pure Python, no Android imports. Kotlin hosts call:
  bridge = MuseSyncBridge(state_dir=..., fake_sdk=False)
  bridge.start(on_outgoing=lambda raw: interconnect.send(raw))
  bridge.on_incoming(raw)          # from interconnect onmessage
  bridge.status() / bridge.diagnostics() / bridge.drain_events()
  bridge.set_theme_color('#ff6688', assistant_name='...')
  bridge.submit_approval(approval_id, 'once')
  bridge.on_band_connected()
  bridge.stop()

Tokens are never persisted or logged by this module. The SDK reads its token
from MUSEGADGET_SDK_TOKEN or state_dir/sdk_token (see musegadget config.py).
"""

from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from collections import deque

from .store import BoardStore, MessageStore
from .sdk_adapter import (
    MuseSdkAdapter, FakeSession, FakeSdk, SdkError, SdkUnavailableError,
    DEVICE_GUIDE, PHONE_COMMAND_SPECS, compress_avatar, to_sdk_session_id,
)
from . import pairing as pairing_mod
from .server import PhoneSyncServer


class _RealSessionProxy(object):
    """Session-like facade over the currently connected real SDK LinkSession."""

    def __init__(self, runtime):
        self._runtime = runtime

    def _session(self):
        session = self._runtime.current_session
        if session is None:
            raise ConnectionError('not connected to the Muse')
        return session

    async def send_chat(self, message, session_id=None, *, output_modality='text', device=None):
        return await self._session().send_chat(
            message, to_sdk_session_id(session_id),
            output_modality=output_modality, device=device)

    async def subscribe_chat(self, session_id=None, *, opened=None):
        session = self._session()
        async for event in session.subscribe_chat(to_sdk_session_id(session_id), opened=opened):
            yield event

    async def open_side_chat(self, session_id):
        return await self._session().open_side_chat(session_id)

    async def request(self, method, path, body=b'', *, headers=None, timeout=60,
                      service='daemon'):
        return await self._session().request(method, path, body, headers=headers,
                                             timeout=timeout, service=service)


class _RealSdkRuntime(object):
    """Starts musegadget.service.Service in a background asyncio loop (lazy import)."""

    def __init__(self, bridge, state_dir=None, sdk_token=None):
        self.bridge = bridge
        self.state_dir = state_dir
        self._sdk_token = sdk_token
        self.loop = None
        self.thread = None
        self.service = None
        self.current_session = None
        self.error = None
        self._stop_event = None

    def start(self):
        if self.thread is not None:
            return
        from .sdk_env import configure_android_env
        configure_android_env(self.state_dir)
        try:
            from musegadget import config, device_guide, identity as identity_mod  # lazy
            from musegadget.executor import Account, Executor
            from musegadget.service import Service
        except Exception as exc:
            raise SdkUnavailableError(
                'musegadget SDK is not installed or cannot be imported: ' + type(exc).__name__)
        token = self._sdk_token.strip() if isinstance(self._sdk_token, str) else None
        if token:
            try:
                valid = bool(config._SDK_TOKEN.fullmatch(token))
            except Exception:
                valid = False
            if not valid:
                raise SdkUnavailableError('SDK token 格式无效，请从 gadgets.muse.ai 重新复制')
        else:
            try:
                token = config.sdk_token()
            except ValueError:
                raise SdkUnavailableError('SDK token 格式无效，请从 gadgets.muse.ai 重新复制') from None
            except OSError as exc:
                raise SdkUnavailableError('无法读取 SDK token: ' + type(exc).__name__) from None
        self._sdk_token = token
        self.error = None
        bridge = self.bridge
        runtime = self

        class PhoneService(Service):
            def describe(self):
                return bridge.adapter.build_device_description(
                    node_id=self.identity.node_id,
                    display_name=self.display_name,
                    version='1.0.0',
                    commands=PHONE_COMMAND_SPECS,
                )

            def run_command(self, name, params, timeout_ms=None):
                return bridge.adapter.handle_device_command(name, params, timeout_ms)

            async def serve(self, session, vm, stop):
                runtime.current_session = session
                try:
                    return await session.run(stop)
                finally:
                    if runtime.current_session is session:
                        runtime.current_session = None

        loop = asyncio.new_event_loop()
        self.loop = loop
        try:
            ident = identity_mod.load_or_create()
            account = Account.current()
            executor_obj = Executor(account)
            service = PhoneService(
                identity=ident,
                executor=executor_obj,
                sdk_token=token,
                display_name='Muse Band Phone Sync',
                model_id=bridge.model_id,
                model_name=bridge.model_name,
                guide=bridge.adapter.guide,
            )
            self.service = service
        except Exception as exc:
            self.error = exc
            message = 'could not initialize musegadget service: ' + type(exc).__name__
            detail = str(exc).strip()
            if detail and 'mgst_' not in detail and len(detail) <= 120:
                message += ': ' + detail
            raise SdkUnavailableError(message) from None

        def run_loop():
            asyncio.set_event_loop(loop)
            try:
                loop.run_until_complete(self.service.run())
            except Exception as exc:
                self.error = exc
            finally:
                try:
                    loop.close()
                except Exception:
                    pass

        self.thread = threading.Thread(target=run_loop, name='muse-sdk-service', daemon=True)
        self.thread.start()
        if self.bridge.adapter is not None:
            self.bridge.adapter.loop = loop

    def stop(self):
        service, loop, thread = self.service, self.loop, self.thread
        if service is not None and loop is not None:
            try:
                if not loop.is_closed():
                    loop.call_soon_threadsafe(service.stop)
            except Exception:
                pass
        if thread is not None:
            thread.join(timeout=5.0)
        self.thread = None
        self.service = None
        self.loop = None
        self.current_session = None


class MuseSyncBridge(object):
    def __init__(self, state_dir=None, sdk_token=None, sdk_token_path=None,
                 fake_sdk=True, sdk=None, config=None, device_id='phone-device',
                 app_version='1.0.0', timer=None, on_event=None, img_provider=None,
                 host_provider=None, model_id='muse-band-phone-sync',
                 model_name='Muse Band Phone Sync', guide=None):
        self.state_dir = state_dir if state_dir is not None else os.environ.get('MUSEGADGET_STATE_DIR')
        self._sdk_token = self._resolve_token(sdk_token, sdk_token_path)
        self.fake_sdk = bool(fake_sdk)
        self.model_id = model_id
        self.model_name = model_name
        self._sdk_mode = 'fake' if fake_sdk and sdk is None else ('injected' if sdk is not None else 'real')
        self.store = BoardStore(state_dir=self.state_dir)
        self.message_store = MessageStore()
        for m in self.store.get_messages():
            try:
                self.message_store.addMessage(m)
            except Exception:
                pass
        self._real_runtime = None
        self._health_provider = self._make_health_provider(host_provider)
        if sdk is not None:
            self.sdk_session = sdk
        elif fake_sdk:
            self.sdk_session = FakeSdk()
        else:
            self.sdk_session = None
        if self.sdk_session is None:
            # Real SDK: lazy runtime + proxy; nothing imported until start().
            self._real_runtime = _RealSdkRuntime(self, state_dir=self.state_dir, sdk_token=self._sdk_token)
            self._proxy = _RealSessionProxy(self._real_runtime)
            self.adapter = MuseSdkAdapter(session=self._proxy, host_provider=self._health_provider,
                                          model_id=model_id, model_name=model_name, guide=guide)
            # SDK has no approval-reply API; relay approval results via main chat.
            self.adapter.relay_approval_via_chat = True
            self.sdk_session = self._proxy
        else:
            self.adapter = MuseSdkAdapter(session=self.sdk_session, host_provider=self._health_provider,
                                          model_id=model_id, model_name=model_name, guide=guide)
        self._lock = threading.RLock()
        self._events_queue = deque(maxlen=200)
        self._event_callback = on_event
        self._outgoing = None
        self._started = False
        self._band_connected = False
        self.server = PhoneSyncServer(
            send_raw=self._bridge_send_raw,
            adapter=self.adapter,
            state_dir=self.state_dir,
            store=self.store,
            message_store=self.message_store,
            timer=timer,
            config=config,
            device_id=device_id,
            app_version=app_version,
            on_event=self._on_server_event,
            img_provider=img_provider,
        )

    def _resolve_token(self, sdk_token, sdk_token_path):
        token = None
        if sdk_token_path:
            try:
                with open(sdk_token_path, 'r', encoding='utf-8') as f:
                    token = f.read().strip()
            except OSError:
                token = None
        elif isinstance(sdk_token, str) and sdk_token:
            # Accept either a token value or a path to a private token file.
            if ('/' in sdk_token or '\\' in sdk_token) and os.path.isfile(sdk_token):
                try:
                    with open(sdk_token, 'r', encoding='utf-8') as f:
                        token = f.read().strip()
                except OSError:
                    token = None
            else:
                token = sdk_token.strip()
        return token

    def _make_health_provider(self, host_provider):
        def provider():
            out = {}
            if callable(host_provider):
                try:
                    supplied = host_provider()
                    if isinstance(supplied, dict):
                        out.update(supplied)
                except Exception:
                    pass
            elif isinstance(host_provider, dict):
                out.update(host_provider)
            out['bandConnected'] = bool(self._band_connected)
            return out
        return provider

    def __repr__(self):
        return 'MuseSyncBridge(mode=%s, state_dir_configured=%s)' % (
            self._sdk_mode, bool(self.state_dir))

    # ---- outgoing transport ----

    def _bridge_send_raw(self, raw):
        if self._outgoing is None:
            raise ConnectionError('bridge outgoing transport not set')
        self._outgoing(raw)

    def _on_server_event(self, event):
        self._band_connected = self.server.session.state == 'ready'
        if isinstance(event, dict):
            try:
                self._events_queue.append(dict(event))
            except Exception:
                pass
            if self._event_callback is not None:
                try:
                    self._event_callback(event)
                except Exception:
                    pass

    # ---- lifecycle ----

    def start(self, on_outgoing, on_event=None):
        if not callable(on_outgoing):
            raise ValueError('start requires on_outgoing(raw) callable')
        with self._lock:
            self._outgoing = on_outgoing
            if on_event is not None:
                self._event_callback = on_event
            if self._started:
                return self.status()
            if self._real_runtime is not None:
                self._real_runtime.start()
                if self.adapter is not None:
                    self.adapter.loop = self._real_runtime.loop
            self._started = True
            self.server.session.start()
            return self.status()

    def stop(self):
        with self._lock:
            self._started = False
            try:
                self.store.set_messages(self.message_store.messages)
            except Exception:
                pass
            try:
                self.server.close()
            except Exception:
                pass
            if self._real_runtime is not None:
                try:
                    self._real_runtime.stop()
                except Exception:
                    pass
            self._band_connected = False
            self._outgoing = None

    def on_incoming(self, raw):
        with self._lock:
            self.server.handle_raw(raw)

    def on_band_connected(self):
        with self._lock:
            self._band_connected = True
            if not self._started:
                return self.status()
            if self.server.session.state not in ('ready', 'hello_sent'):
                self.server.session.reconnect()
            return self.status()

    def on_band_disconnected(self, reason=None):
        with self._lock:
            self._band_connected = False
            try:
                self.server.session.onTransportClose(None, reason)
            except Exception:
                pass
            return self.status()

    # ---- queries ----

    def status(self):
        with self._lock:
            base = self.server.status()
            base['bandConnected'] = bool(self._band_connected and self.server.session.state == 'ready')
            base['sdkMode'] = self._sdk_mode
            base['started'] = self._started
            base['themeColor'] = self.store.theme.get('themeColor')
            base['assistantName'] = self.store.theme.get('assistantName')
            base['stateDirConfigured'] = bool(self.state_dir)
            base['pairing'] = self.pairing_status()
            return base

    def status_json(self):
        return json.dumps(self.status(), ensure_ascii=False)

    def pairing_status(self):
        """Non-sensitive pairing/identity summary (never token values)."""
        try:
            return pairing_mod.pairing_info(self.state_dir)
        except Exception as exc:
            return {
                'paired': False,
                'label': '未配对',
                'nodeId': None,
                'username': None,
                'bleName': '',
                'hasSdkToken': False,
                'sdkTokenProblem': '配对状态读取失败（%s）' % type(exc).__name__,
            }

    def pairing_status_json(self):
        return json.dumps(self.pairing_status(), ensure_ascii=False)

    def ble_name(self):
        try:
            return pairing_mod.get_ble_name(self.state_dir)
        except Exception:
            return ''

    def save_sdk_token(self, token):
        """Validate and atomically save the SDK token; restart real SDK if running."""
        with self._lock:
            saved = pairing_mod.write_sdk_token(self.state_dir, token)
            self._sdk_token = saved
            if self._real_runtime is not None and self._started:
                self._restart_real_runtime(token=saved)
            return True

    def _read_state_token(self):
        state = self.state_dir or os.environ.get('MUSEGADGET_STATE_DIR')
        if not state:
            return None
        try:
            with open(os.path.join(state, 'sdk_token'), 'r', encoding='utf-8') as f:
                token = f.read().strip()
            return token or None
        except OSError:
            return None

    def _restart_real_runtime(self, token=None):
        rt = self._real_runtime
        if rt is None:
            return
        was_started = self._started
        try:
            rt.stop()
        except Exception:
            pass
        if self.adapter is not None:
            self.adapter.loop = None
        if token is None:
            token = self._read_state_token()
        if token is not None:
            self._sdk_token = token
        rt.state_dir = self.state_dir
        rt._sdk_token = self._sdk_token
        if was_started:
            rt.start()
            if self.adapter is not None:
                self.adapter.loop = rt.loop

    def refresh_sdk(self):
        """Restart the real SDK runtime (e.g. after pairing saved new state)."""
        with self._lock:
            if self._real_runtime is None:
                token = self._read_state_token()
                if token is not None:
                    self._sdk_token = token
                return self.status()
            self._restart_real_runtime()
            return self.status()

    def diagnostics(self):
        with self._lock:
            diag = self.server.diagnostics()
            diag['status'] = self.status()
            diag['bridge'] = {
                'started': self._started,
                'bandConnected': self._band_connected,
                'sdkMode': self._sdk_mode,
            }
            return diag

    def diagnostics_json(self):
        return json.dumps(self.diagnostics(), ensure_ascii=False)

    def drain_events(self):
        with self._lock:
            out = list(self._events_queue)
            self._events_queue.clear()
            return out

    # ---- theme / avatar ----

    def set_theme_color(self, theme_color, assistant_name=None, avatar=None,
                        avatar_mime='image/png', avatar_size=None, revision=None):
        with self._lock:
            self.store.set_theme_color(theme_color, assistant_name=assistant_name,
                                       revision=revision)
            if avatar is not None:
                if isinstance(avatar, (bytes, bytearray)):
                    try:
                        compressed = compress_avatar(bytes(avatar), size=avatar_size or 50)
                        self.store.set_avatar(image_bytes=compressed['raw'],
                                              mime=compressed['mime'],
                                              width=compressed['width'],
                                              height=compressed['height'])
                    except Exception:
                        # Pillow may be unavailable on Android; keep raw avatar bytes.
                        self.store.set_avatar(image_bytes=bytes(avatar), mime=avatar_mime)
                elif isinstance(avatar, dict):
                    self.store.set_avatar(image_bytes=avatar.get('raw'),
                                          data_base64=avatar.get('data'),
                                          mime=avatar.get('mime') or avatar_mime,
                                          width=avatar.get('width') or 0,
                                          height=avatar.get('height') or 0,
                                          rev=avatar.get('rev'))
            if self._started and self.server.session.state == 'ready':
                try:
                    self.server._send_theme()
                except Exception:
                    pass
            t = self.store.get_theme()
            return {
                'themeColor': t.get('themeColor'),
                'assistantName': t.get('assistantName'),
                'revision': t.get('revision'),
                'updatedAt': t.get('updatedAt'),
                'avatarRev': t.get('avatarRev'),
            }

    # ---- approvals ----

    def submit_approval(self, approval_id, decision, by='phone'):
        with self._lock:
            res = self.server.submit_approval(approval_id, decision, by=by)
            return bool(res.get('ok'))

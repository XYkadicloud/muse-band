# -*- coding: utf-8 -*-
"""Android/Chaquopy environment setup for the vendored Muse Gadgets SDK.

The upstream SDK is written for Linux (systemd, BlueZ, pwd/fcntl, system CA
store). This module adapts the parts that differ on Android:

- points ``MUSEGADGET_STATE_DIR`` at the app-private directory;
- points ``config.DEFAULT_STATE_DIR`` at a *different* private path so the
  SDK's ``_owned()`` check never mistakes the app's shared state directory
  for its own Debian default;
- provides a readable CA bundle via ``SSL_CERT_FILE`` (certifi when bundled,
  otherwise Chaquopy's ``files/chaquopy/cacert.pem``);
- installs minimal ``pwd`` / ``fcntl`` shims only when the real modules
  cannot be imported (Android Chaquopy has no ``pwd``; ``fcntl`` may be
  absent).

All of this must happen before ``musegadget`` is imported, because several
SDK modules import ``fcntl``/``pwd`` at module import time.
"""

from __future__ import annotations

import logging
import os
import sys
import types
from pathlib import Path

log = logging.getLogger(__name__)


def _safe_uid():
    fn = getattr(os, 'getuid', None)
    if callable(fn):
        try:
            return int(fn())
        except Exception:
            pass
    return 0


def _safe_gid():
    fn = getattr(os, 'getgid', None)
    if callable(fn):
        try:
            return int(fn())
        except Exception:
            pass
    return 0


class _PasswdEntry(object):
    """Minimal passwd.struct_passwd stand-in."""

    def __init__(self, name, uid, gid, home):
        self.pw_name = name
        self.pw_uid = uid
        self.pw_gid = gid
        self.pw_dir = home
        self.pw_shell = '/system/bin/sh'
        self.pw_gecos = ''

    def __repr__(self):
        return 'pwd(pw_name=%r, pw_uid=%r, pw_gid=%r, pw_dir=%r)' % (
            self.pw_name, self.pw_uid, self.pw_gid, self.pw_dir)


def make_pwd_module(state_dir=None):
    """Build a minimal ``pwd`` module for platforms without one (Android)."""
    home = str(state_dir) if state_dir else '/'
    entry = _PasswdEntry('android', _safe_uid(), _safe_gid(), home)
    mod = types.ModuleType('pwd')
    mod.struct_passwd = _PasswdEntry

    def getpwuid(uid):
        return entry

    def getpwnam(name):
        return entry

    def getpwall():
        return [entry]

    mod.getpwuid = getpwuid
    mod.getpwnam = getpwnam
    mod.getpwall = getpwall
    return mod


def make_fcntl_module():
    """Build a minimal no-op ``fcntl`` module (file locking unsupported)."""
    mod = types.ModuleType('fcntl')
    mod.LOCK_SH = 1
    mod.LOCK_EX = 2
    mod.LOCK_UN = 4
    mod.LOCK_NB = 8
    mod.F_GETFD = 1
    mod.F_SETFD = 2
    mod.FD_CLOEXEC = 1

    def flock(fd, operation):
        return None

    def lockf(fd, cmd, length=0, start=0, whence=0):
        return None

    def fcntl(fd, cmd, *args):
        return 0

    mod.flock = flock
    mod.lockf = lockf
    mod.fcntl = fcntl
    return mod


def install_compat_shims(state_dir=None, force_missing=()):
    """Install ``pwd`` / ``fcntl`` shims only when the real modules are absent.

    Returns the list of shim names that were installed. ``force_missing`` is
    for tests; production callers pass nothing.
    """
    force = set(force_missing or ())
    installed = []

    if 'pwd' in force:
        sys.modules['pwd'] = make_pwd_module(state_dir)
        installed.append('pwd')
    else:
        try:
            import pwd  # noqa: F401
        except Exception:
            sys.modules['pwd'] = make_pwd_module(state_dir)
            installed.append('pwd')

    if 'fcntl' in force:
        sys.modules['fcntl'] = make_fcntl_module()
        installed.append('fcntl')
    else:
        try:
            import fcntl  # noqa: F401
        except Exception:
            sys.modules['fcntl'] = make_fcntl_module()
            installed.append('fcntl')

    # Some Chaquopy/Android Python builds lack the uid helpers; the SDK's
    # executor/account code expects them. Real platforms keep the real ones.
    if not hasattr(os, 'getuid'):
        os.getuid = lambda: 0
    if not hasattr(os, 'getgid'):
        os.getgid = lambda: 0
    if not hasattr(os, 'geteuid'):
        os.geteuid = getattr(os, 'getuid', lambda: 0)
    if not hasattr(os, 'getegid'):
        os.getegid = getattr(os, 'getgid', lambda: 0)
    return installed


def select_ca_file(state_dir=None, allow_certifi=True):
    """Pick a readable CA bundle for OpenSSL on Android."""
    if allow_certifi:
        try:
            import certifi
            path = certifi.where()
            if path and os.path.isfile(path) and os.access(path, os.R_OK):
                return path
        except Exception:
            pass
    if state_dir:
        base = Path(state_dir)
        candidates = [
            base.parent / 'chaquopy' / 'cacert.pem',
            base / 'chaquopy' / 'cacert.pem',
        ]
        for candidate in candidates:
            if candidate.is_file() and os.access(str(candidate), os.R_OK):
                return str(candidate)
    return None


def configure_android_env(state_dir=None):
    """Configure environment/config for the vendored SDK before importing it.

    Safe to call repeatedly. Returns a small summary dict (no secrets).
    """
    state = str(state_dir) if state_dir else os.environ.get('MUSEGADGET_STATE_DIR')
    if state_dir:
        os.environ['MUSEGADGET_STATE_DIR'] = state
    if state:
        try:
            os.makedirs(state, mode=0o700, exist_ok=True)
        except OSError:
            pass

    shims = install_compat_shims(state)

    ca_file = select_ca_file(state)
    if ca_file:
        os.environ['SSL_CERT_FILE'] = ca_file

    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=logging.INFO,
            format='%(asctime)s %(levelname)s %(name)s: %(message)s',
        )

    result = {
        'stateDir': state,
        'defaultStateDir': None,
        'sslCertFile': os.environ.get('SSL_CERT_FILE'),
        'shims': shims,
        'sdkAvailable': False,
    }
    try:
        from musegadget import config
    except Exception as exc:
        result['sdkError'] = type(exc).__name__
        log.warning('musegadget import failed: %s', type(exc).__name__)
        return result

    if state:
        state_path = Path(state)
        default = state_path.parent / 'musegadget-default'
        if default == state_path:
            default = state_path.parent / (state_path.name + '-default')
        config.DEFAULT_STATE_DIR = default
    result['defaultStateDir'] = str(config.DEFAULT_STATE_DIR)
    result['sdkAvailable'] = True
    return result

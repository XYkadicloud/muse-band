"""Muse Band phone-side sync backend (pure Python, standard library core).

The package mirrors the JS reference implementation under ``protocol/js`` and
``core`` so the Android host (Chaquopy) can reuse the same protocol semantics.
Optional dependencies (cryptography, websockets, Pillow) are not required for
import; the real Muse Gadgets SDK (``musegadget``) is imported lazily.
"""

from .protocol import (  # noqa: F401
    DEFAULT_CONFIG,
    ERR,
    FRAME_TYPES,
    PRIORITY_TYPES,
    PROTO_VERSION,
    ProtocolSession,
    Reassembler,
    decode_frame,
    encode_frame,
    make_frame,
    split_payload,
)
from .preprocess import buildMessage, parseMarkdown, stripUnsupportedEmoji  # noqa: F401
from .space_validate import compactSpace, validateSpace  # noqa: F401
from .store import BoardStore, MessageStore  # noqa: F401
from .sdk_adapter import MuseSdkAdapter, FakeSdk, FakeSession  # noqa: F401
from .server import PhoneSyncServer  # noqa: F401
from .bridge import MuseSyncBridge  # noqa: F401

__all__ = [
    'PROTO_VERSION',
    'FRAME_TYPES',
    'PRIORITY_TYPES',
    'ERR',
    'DEFAULT_CONFIG',
    'encode_frame',
    'decode_frame',
    'make_frame',
    'split_payload',
    'Reassembler',
    'ProtocolSession',
    'stripUnsupportedEmoji',
    'parseMarkdown',
    'buildMessage',
    'validateSpace',
    'compactSpace',
    'MessageStore',
    'BoardStore',
    'MuseSdkAdapter',
    'FakeSdk',
    'FakeSession',
    'PhoneSyncServer',
    'MuseSyncBridge',
]

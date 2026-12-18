"""The customer's AI key, ciphered at rest (IA2, NGK-189).

AES-256-GCM with a key derived (HKDF-SHA256) from ``NAGARE_IA_SEGREDO`` or, when it is not
set, from the JWT secret the server already keeps. The stored text is
``v1:<nonce>:<ciphertext>`` in URL-safe base64. Rotating the secret leaves the stored key
unreadable: the administrator pastes it again (the screen says so). The key is never
returned by the API, never logged and never put in an error message.
"""

from __future__ import annotations

import base64
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from ..config import settings

__all__ = ["KeyUnreadable", "open_key", "seal_key"]

_VERSION = "v1"
_INFO = b"nagare-ai-provider-key"


class KeyUnreadable(Exception):
    """The stored key cannot be read with the current secret (it was rotated)."""


def _secret() -> bytes:
    raw = os.environ.get("NAGARE_IA_SEGREDO") or settings.jwt_secret
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=_INFO).derive(
        raw.encode("utf-8")
    )


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def seal_key(plain: str) -> str:
    """Cipher ``plain`` for the database."""
    nonce = os.urandom(12)
    sealed = AESGCM(_secret()).encrypt(nonce, plain.encode("utf-8"), _INFO)
    return f"{_VERSION}:{_b64(nonce)}:{_b64(sealed)}"


def open_key(stored: str | None) -> str | None:
    """The plain key, or ``None`` when there is none. :class:`KeyUnreadable` when the
    secret changed since it was stored."""
    if not stored:
        return None
    try:
        version, nonce, sealed = stored.split(":", 2)
        if version != _VERSION:
            raise KeyUnreadable
        return AESGCM(_secret()).decrypt(_unb64(nonce), _unb64(sealed), _INFO).decode("utf-8")
    except (ValueError, InvalidTag) as exc:
        raise KeyUnreadable from exc

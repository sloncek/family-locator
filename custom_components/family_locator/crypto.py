"""OwnTracks end-to-end payload encryption (libsodium secretbox: XSalsa20-Poly1305).

Same format as the OwnTracks apps and Recorder: base64(nonce || mac || ciphertext), with the key
being the shared secret's UTF-8 bytes, zero-padded or cut to 32 bytes.
"""

from __future__ import annotations

import base64
import secrets
import string

from nacl.secret import SecretBox

_ALPHABET = string.ascii_letters + string.digits


def new_key() -> str:
    """32 random letters/digits = a full 32-byte key, safe in a URL fragment."""
    return "".join(secrets.choice(_ALPHABET) for _ in range(SecretBox.KEY_SIZE))


def _box(key: str) -> SecretBox:
    return SecretBox(key.encode("utf-8")[: SecretBox.KEY_SIZE].ljust(SecretBox.KEY_SIZE, b"\0"))


def decrypt_payload(key: str, data: str) -> str:
    return _box(key).decrypt(base64.b64decode(data, validate=True)).decode("utf-8")


def encrypt_payload(key: str, text: str) -> str:
    return base64.b64encode(bytes(_box(key).encrypt(text.encode("utf-8")))).decode("ascii")

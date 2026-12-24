"""Encryption of biometric data and secrets at rest.

Key hierarchy
    master key (32 bytes)
        In a container it is stored encrypted with a key made from the host's password by Argon2id, see
        ``lock_master``. The desktop app keeps it in the operating system keychain and hands it over on
        stdin; without a keychain it lives in ``secure/master.key`` (mode 0600).
    event key (32 bytes, random per event)
        Stored in ``events.wrapped_key``, encrypted with the master key. Every embedding, face crop and
        reference image of an event is encrypted with its event key. Deleting the event deletes the wrapped
        key, which makes stray copies of the ciphertext in old database pages or file blocks unreadable.

All ciphertexts are ChaCha20-Poly1305 as ``nonce (12) || ciphertext || tag (16)`` with a context string as
associated data, so a blob cannot be moved to another row without detection. It is as strong as AES-256-GCM and
also fast and free of timing leaks on processors without AES instructions, such as the Raspberry Pi 4.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .util import MementoError, write_private


class KeyError_(MementoError):
    status = 500
    code = "key_error"


def encrypt(key: bytes, data: bytes, context: str) -> bytes:
    nonce = os.urandom(12)
    return nonce + ChaCha20Poly1305(key).encrypt(nonce, data, context.encode())


def decrypt(key: bytes, blob: bytes, context: str) -> bytes:
    try:
        return ChaCha20Poly1305(key).decrypt(blob[:12], blob[12:], context.encode())
    except (InvalidTag, ValueError) as exc:
        raise KeyError_("Encrypted data could not be read with the current key.") from exc


def derive(key: bytes, purpose: str) -> bytes:
    return HKDF(hashes.SHA256(), 32, None, f"memento:{purpose}".encode()).derive(key)


def passphrase_key(passphrase: str, salt: bytes) -> bytes:
    """Every guess costs 256 MiB of memory, which makes guessing on graphics cards slow and expensive."""
    kdf = Argon2id(salt=salt, length=32, iterations=3, lanes=4, memory_cost=256 * 1024)
    return kdf.derive(passphrase.encode("utf-8"))


def lock_master(master: bytes, password: str) -> str:
    salt = os.urandom(16)
    sealed = encrypt(passphrase_key(password, salt), master, "master")
    return json.dumps(
        {"version": 1, "salt": base64.b64encode(salt).decode(), "key": base64.b64encode(sealed).decode()}
    )


def unlock_master(slot: str, password: str) -> bytes:
    stored = json.loads(slot)
    key = passphrase_key(password, base64.b64decode(stored["salt"]))
    return decrypt(key, base64.b64decode(stored["key"]), "master")


def token_hash(token: str) -> str:
    """Tokens carry at least 128 random bits, so a plain digest is enough to store them safely."""
    return hashlib.sha256(token.encode()).hexdigest()


def new_token(nbytes: int = 24) -> str:
    return secrets.token_urlsafe(nbytes)


def pin_hash(pin: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    digest = hashlib.scrypt(pin.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"{base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def pin_matches(pin: str, stored: str) -> bool:
    salt, _, _ = stored.partition("$")
    return hmac.compare_digest(pin_hash(pin, base64.b64decode(salt)), stored)


class Keyring:
    """Holds the master key and unwraps event keys on demand."""

    def __init__(self, master: bytes, protection: str) -> None:
        if len(master) != 32:
            raise KeyError_("The master key must be 32 bytes long.")
        self._master = master
        #: ``password``, ``keychain`` or ``file``; shown to the host in Settings.
        self.protection = protection
        self._wrap = derive(master, "event-keys")
        self.secrets = derive(master, "secrets")
        self._events: dict[str, bytes] = {}
        self._lock = threading.Lock()

    @classmethod
    def load(cls, secure_dir: Path, provided: bytes | None = None, protection: str = "keychain") -> Keyring:
        if provided is not None:
            return cls(provided, protection)
        path = secure_dir / "master.key"
        if path.exists():
            return cls(base64.b64decode(path.read_bytes()), "file")
        master = os.urandom(32)
        write_private(path, base64.b64encode(master))
        return cls(master, "file")

    @property
    def fingerprint(self) -> str:
        """Identifies the key without revealing it; used to detect a database opened with another key."""
        return hashlib.sha256(derive(self._master, "fingerprint")).hexdigest()[:16]

    def export_master(self) -> bytes:
        return self._master

    def new_event_key(self, event_id: str) -> bytes:
        return encrypt(self._wrap, os.urandom(32), f"event:{event_id}")

    def event_key(self, event_id: str, wrapped: bytes) -> bytes:
        with self._lock:
            key = self._events.get(event_id)
            if key is None:
                key = decrypt(self._wrap, wrapped, f"event:{event_id}")
                self._events[event_id] = key
            return key

    def forget_event(self, event_id: str) -> None:
        with self._lock:
            self._events.pop(event_id, None)

    def seal(self, value: str, context: str) -> bytes:
        return encrypt(self.secrets, value.encode(), context)

    def open(self, blob: bytes, context: str) -> str:
        return decrypt(self.secrets, blob, context).decode()

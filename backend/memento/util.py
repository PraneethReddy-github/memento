"""Small shared helpers: identifiers, clocks, disk space and path containment."""

from __future__ import annotations

import base64
import contextlib
import os
import re
import secrets
import shutil
import sys
import time
import unicodedata
from datetime import UTC, datetime
from pathlib import Path


class MementoError(Exception):
    """An expected failure with a message that is safe to show to the person using the app."""

    status = 400
    code = "invalid_request"

    def __init__(self, message: str, *, code: str | None = None, status: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        if code:
            self.code = code
        if status:
            self.status = status


class NotFound(MementoError):
    status = 404
    code = "not_found"


class Forbidden(MementoError):
    status = 403
    code = "forbidden"


class Conflict(MementoError):
    status = 409
    code = "conflict"


class InsufficientSpace(MementoError):
    status = 507
    code = "insufficient_space"


def new_id() -> str:
    """100 random bits, lower-case base32. Identifiers are never the only access control."""
    return base64.b32encode(secrets.token_bytes(13)).decode().lower()[:20]


def now_ms() -> int:
    return time.time_ns() // 1_000_000


def iso(ms: int | None) -> str | None:
    if ms is None:
        return None
    return datetime.fromtimestamp(ms / 1000, UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


DAY_MS = 86_400_000


def free_bytes(path: Path) -> int:
    probe = path
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    return shutil.disk_usage(probe).free


#: Space that is never handed out, so that SQLite and the operating system keep working.
RESERVE_BYTES = 512 * 1024 * 1024


def ensure_space(path: Path, needed: int, reserve: int = RESERVE_BYTES) -> None:
    free = free_bytes(path)
    if free < needed + reserve:
        raise InsufficientSpace(
            f"Not enough free disk space: {human_size(needed)} needed, "
            f"{human_size(max(0, free - reserve))} available (after a {human_size(reserve)} safety reserve)."
        )


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if abs(n) < 1000:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1000
    return f"{n:.1f} TB"


_UNSAFE = re.compile(r'[\x00-\x1f\x7f<>:"/\\|?*]')
_RESERVED = {
    "con",
    "prn",
    "aux",
    "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}


def safe_filename(name: str, fallback: str = "file", limit: int = 150) -> str:
    """Reduce an untrusted name to a plain file name that is valid on Linux, Windows and macOS."""
    name = unicodedata.normalize("NFC", name).replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(c for c in name if unicodedata.category(c) not in ("Cf", "Cs", "Co"))
    name = _UNSAFE.sub("_", name).strip(" .")
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    if stem.lower() in _RESERVED:
        stem = f"_{stem}"
    if not stem:
        stem = fallback
    ext = ext[:12]
    encoded = stem.encode("utf-8")[: limit - len(ext) - 1]
    stem = encoded.decode("utf-8", "ignore").rstrip(" .") or fallback
    return f"{stem}.{ext}" if ext else stem


def inside(root: Path, relative: str) -> Path:
    """Join a stored relative path to ``root`` and refuse anything that would leave it."""
    base = root.resolve()
    target = (base / relative).resolve()
    if target != base and base not in target.parents:
        raise Forbidden("Path is outside the managed library.")
    return target


def unlink_quietly(path: Path | None) -> None:
    if path is not None:
        with contextlib.suppress(OSError):
            path.unlink(missing_ok=True)


def write_private(path: Path, data: bytes) -> None:
    """Atomically write a file that only the current user can read."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        tmp.replace(path)
    except BaseException:
        unlink_quietly(tmp)
        raise


class InstanceLock:
    """Makes sure that only one process works on a data folder. The system releases it when the process dies."""

    def __init__(self, path: Path, wait_seconds: float = 12) -> None:
        self._handle = path.open("a+b")
        deadline = time.monotonic() + wait_seconds
        # A previous instance may still be finishing its last requests.
        while not self._try():
            if time.monotonic() > deadline:
                self._handle.close()
                raise MementoError(
                    "Memento is already running with this data folder.", code="already_running", status=409
                )
            time.sleep(0.2)

    def _try(self) -> bool:
        try:
            if sys.platform == "win32":
                import msvcrt

                self._handle.seek(0)
                msvcrt.locking(self._handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True

    def release(self) -> None:
        self._handle.close()

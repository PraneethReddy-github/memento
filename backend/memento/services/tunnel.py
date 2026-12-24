"""Cloudflare Tunnel: verified download and process supervision."""

from __future__ import annotations

import hashlib
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..util import MementoError, ensure_space, unlink_quietly

VERSION = "2026.12.2"
_BASE = f"https://github.com/cloudflare/cloudflared/releases/download/{VERSION}"

#: Asset name and SHA-256 per platform; see docs/networking.md for how to update them.
RELEASES: dict[tuple[str, str], tuple[str, str]] = {
    ("linux", "amd64"): (
        "cloudflared-linux-amd64",
        "758796d8fdea3c095a6899865e50a7a80b99d12d63a6e0e881ac14dcb1da51c2",
    ),
    ("linux", "arm64"): (
        "cloudflared-linux-arm64",
        "4dcab96c353485a9b7f3919c2762f2875560553469460c821a696b6f16e2d947",
    ),
    ("darwin", "amd64"): (
        "cloudflared-darwin-amd64.tgz",
        "f64432dc7b116f78f70853900cc2bb2fd8bc2d9b38acd704b23dcdce2cacfa97",
    ),
    ("darwin", "arm64"): (
        "cloudflared-darwin-arm64.tgz",
        "9a01239dc2fbdb1af4b7ea7230db612069ae2e6a2ca4466ee70e18b04b7156e3",
    ),
    ("windows", "amd64"): (
        "cloudflared-windows-amd64.exe",
        "6957105acaf646bd45a85f651057bde93738a7124dc41d6324f8abfe530a7264",
    ),
}

_URL = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")


class TunnelError(MementoError):
    status = 502
    code = "tunnel_error"


def _platform() -> tuple[str, str]:
    machine = platform.machine().lower()
    arch = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}.get(machine, machine)
    system = {"win32": "windows", "darwin": "darwin"}.get(sys.platform, "linux")
    return system, arch


class Tunnel:
    """Runs ``cloudflared`` and restarts it with increasing delays while sharing is on."""

    def __init__(self, bin_dir: Path, on_change: Callable[[], None]) -> None:
        self._dir = bin_dir
        self._on_change = on_change
        self._process: subprocess.Popen[str] | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self.state = "stopped"
        self.url: str | None = None
        self.error: str | None = None
        self.log: deque[str] = deque(maxlen=200)

    # -- binary ----------------------------------------------------------------------------------

    @property
    def _own(self) -> Path:
        return self._dir / ("cloudflared.exe" if sys.platform == "win32" else "cloudflared")

    def binary(self) -> str | None:
        override = os.environ.get("MEMENTO_CLOUDFLARED")
        if override and Path(override).is_file():
            return override
        if self._own.is_file():
            return str(self._own)
        return shutil.which("cloudflared")

    def can_install(self) -> bool:
        return _platform() in RELEASES

    def install(self) -> None:
        """Download the pinned release after the host asked for it, and verify its checksum."""
        entry = RELEASES.get(_platform())
        if entry is None:
            raise TunnelError(
                "There is no automatic installation for this system. Install cloudflared yourself."
            )
        name, expected = entry
        self._dir.mkdir(parents=True, exist_ok=True)
        ensure_space(self._dir, 60_000_000)
        part = self._dir / f"{name}.part"
        try:
            request = urllib.request.Request(f"{_BASE}/{name}", headers={"User-Agent": "Memento"})  # noqa: S310
            digest = hashlib.sha256()
            with urllib.request.urlopen(request, timeout=30) as response, part.open("wb") as out:  # noqa: S310
                while chunk := response.read(256 * 1024):
                    digest.update(chunk)
                    out.write(chunk)
            if digest.hexdigest() != expected:
                raise TunnelError("The downloaded file did not match its checksum and was discarded.")
            if name.endswith(".tgz"):
                with tarfile.open(part) as archive:
                    member = archive.extractfile("cloudflared")
                    if member is None:
                        raise TunnelError("The downloaded archive is incomplete.")
                    self._own.write_bytes(member.read())
            else:
                part.replace(self._own)
            self._own.chmod(0o755)
        except OSError as exc:
            raise TunnelError(
                f"cloudflared could not be downloaded ({getattr(exc, 'reason', exc)})."
            ) from exc
        finally:
            unlink_quietly(part)
        self._on_change()

    # -- process ---------------------------------------------------------------------------------

    def start(self, port: int, *, token: str | None, hostname: str | None) -> None:
        self.stop()
        binary = self.binary()
        if not binary:
            raise TunnelError("cloudflared is not installed yet.", code="cloudflared_missing")
        if token is not None and not hostname:
            raise TunnelError("Enter the public hostname that belongs to the tunnel.")
        self._stop = threading.Event()
        self.state, self.error = "starting", None
        self.url = f"https://{hostname}" if token else None
        self.log.clear()
        self._thread = threading.Thread(
            target=self._supervise, args=(binary, port, token, self._stop), name="tunnel", daemon=True
        )
        self._thread.start()
        self._on_change()

    def _supervise(self, binary: str, port: int, token: str | None, stop: threading.Event) -> None:
        delay = 2.0
        while not stop.is_set():
            started = time.monotonic()
            code = self._run_once(binary, port, token, stop)
            if stop.is_set():
                break
            if time.monotonic() - started > 120:
                delay = 2.0
            self.state = "reconnecting"
            self.error = self._explain(code)
            if token is None:
                self.url = None
            self._on_change()
            stop.wait(delay)
            delay = min(60.0, delay * 2)
        self.state = "stopped"

    def _run_once(self, binary: str, port: int, token: str | None, stop: threading.Event) -> int | None:
        args = [binary, "tunnel", "--no-autoupdate"]
        env = dict(os.environ)
        if token:
            # The token goes through the environment because command lines are visible to other users.
            env["TUNNEL_TOKEN"] = token
            args.append("run")
        else:
            args += ["--url", f"http://127.0.0.1:{port}"]
        flags: dict[str, Any] = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
        try:
            process = subprocess.Popen(
                args,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                cwd=self._dir if self._dir.is_dir() else None,
                **flags,
            )
        except OSError as exc:
            self.log.append(str(exc))
            return None
        with self._lock:
            self._process = process
        if stop.is_set():
            process.terminate()
        assert process.stderr
        for line in process.stderr:
            clean = line.strip()
            if token:
                clean = clean.replace(token, "***")
            self.log.append(clean)
            if token is None and (match := _URL.search(clean)):
                self.url = match[0]
                self._on_change()
            if "Registered tunnel connection" in clean and self.state != "connected":
                self.state, self.error = "connected", None
                self._on_change()
        return process.wait()

    def _explain(self, code: int | None) -> str:
        recent = " ".join(list(self.log)[-12:])
        if "Unauthorized" in recent or "Invalid tunnel secret" in recent or "token is not valid" in recent:
            return "Cloudflare rejected the tunnel token."
        if any(
            m in recent
            for m in (
                "no such host",
                "dial tcp",
                "i/o timeout",
                "failed to request quick Tunnel",
                "network is unreachable",
            )
        ):
            return "Cloudflare could not be reached. Check the internet connection and firewall."
        return f"cloudflared stopped unexpectedly (code {code})."

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            process, self._process = self._process, None
        if process and process.poll() is None:
            process.terminate()
            try:
                process.wait(8)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(5)
        self._thread = None
        self.state, self.url = "stopped", None

    def status(self) -> dict[str, Any]:
        return {
            "installed": self.binary() is not None,
            "can_install": self.can_install(),
            "version": VERSION,
            "state": self.state,
            "url": self.url,
            "error": self.error,
            "action": None,
            "log": list(self.log)[-40:],
        }

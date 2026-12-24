"""Tailscale Funnel: a public address that stays the same, without a domain of your own.

The programs are part of the container image. The encryption ends on this computer, so the relay servers of
Tailscale only see encrypted data.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .tunnel import TunnelError

_CONSENT = re.compile(r"https://login\.tailscale\.com/\S+")


class Tailscale:
    """Runs ``tailscaled`` and ``tailscale funnel`` while sharing is on. Without them nothing is reachable."""

    def __init__(self, state_dir: Path, on_change: Callable[[], None]) -> None:
        #: Survives a restored backup: with a new identity, Tailscale would give this computer another address.
        self._dir = state_dir
        self._on_change = on_change
        # Only the image sets this. The host interface relies on it, see server.Gate.
        self._bin = Path(os.environ.get("MEMENTO_TAILSCALE") or "/nonexistent")
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._processes: dict[str, subprocess.Popen[str]] = {}
        self._public = False
        self._consent: str | None = None
        self._answer = ""
        self.state = "stopped"
        self.url: str | None = None
        self.error: str | None = None
        #: What the host has to do on the website of Tailscale before it can go on.
        self.action: dict[str, str] | None = None
        self.log: deque[str] = deque(maxlen=200)

    @property
    def installed(self) -> bool:
        return (self._bin / "tailscaled").is_file()

    @property
    def running(self) -> bool:
        return self._thread is not None

    def start(self, port: int) -> None:
        self.stop()
        if not self.installed:
            raise TunnelError("Tailscale is only part of the container.", code="tailscale_missing")
        self._dir.mkdir(mode=0o700, exist_ok=True)
        self._stop = threading.Event()
        self.log.clear()
        self.state = "starting"
        self._thread = threading.Thread(
            target=self._supervise, args=(port, self._stop), name="tailscale", daemon=True
        )
        self._thread.start()
        self._on_change()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(25)
        self._thread = None

    # -- processes -------------------------------------------------------------------------------

    def _supervise(self, port: int, stop: threading.Event) -> None:
        delay = 2.0
        try:
            while not stop.is_set():
                started = time.monotonic()
                # Without its own logging, which would send usage data to Tailscale.
                self._spawn(
                    "tailscaled",
                    "--tun=userspace-networking",
                    f"--statedir={self._dir}",
                    "--no-logs-no-support",
                )
                while self._alive("tailscaled") and not stop.wait(15 if self.state == "connected" else 1):
                    self._step(port)
                self._end()
                if not stop.is_set():
                    self._update("reconnecting", error="Tailscale stopped unexpectedly.")
                    delay = 2.0 if time.monotonic() - started > 120 else min(60.0, delay * 2)
                    stop.wait(delay)
        finally:
            self._end()
            self.url = None
            self._update("stopped")

    def _step(self, port: int) -> None:
        """Look at the state and start whatever is missing."""
        try:
            result = subprocess.run(
                self._command("tailscale", "status", "--json", "--peers=false"),
                capture_output=True,
                timeout=10,
                check=True,
            )
            status = json.loads(result.stdout)
        except (OSError, ValueError, subprocess.SubprocessError):
            return  # tailscaled is still starting
        state, own = status.get("BackendState"), status.get("Self") or {}
        if state != "Running":
            self._public = False
            if not self._alive("login"):
                self._spawn("login", "up", "--hostname=memento", "--accept-dns=false")
            link = status.get("AuthURL") or ""
            if link.startswith("https://"):
                text = "Sign in to Tailscale, or create a free account, to connect this computer. Memento then goes on by itself."
                self._update("starting", action={"text": text, "url": link})
            elif state == "NeedsMachineAuth":
                text = "Approve the new device “memento” in your Tailscale account."
                url = "https://login.tailscale.com/admin/machines"
                self._update("starting", action={"text": text, "url": url})
            else:
                self._update("starting")
            return
        self.url = f"https://{own['DNSName'].rstrip('.')}"
        if self._consent:
            text = "Allow Funnel in your Tailscale account, so that guests can reach this computer. Memento then goes on by itself."
            self._update("starting", action={"text": text, "url": self._consent})
        elif self._answer:
            self._update("reconnecting", error=f"Tailscale does not open the address: {self._answer}")
        elif self._public and own.get("Online"):
            self._update("connected")
        elif self._public:
            self._update(
                "reconnecting", error="Tailscale could not be reached. Check the internet connection."
            )
        if not self._alive("funnel"):
            if "funnel" in self._processes and self._stop.wait(5):
                return
            self._public = False
            self._spawn("funnel", "funnel", "--yes", f"http://127.0.0.1:{port}")

    def _command(self, program: str, *args: str) -> list[str]:
        return [str(self._bin / program), f"--socket={self._dir / 'tailscaled.sock'}", *args]

    def _spawn(self, role: str, *args: str) -> None:
        program = "tailscaled" if role == "tailscaled" else "tailscale"
        try:
            process = subprocess.Popen(
                self._command(program, *args),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        except OSError as exc:
            self.log.append(str(exc))
            return
        self._processes[role] = process
        threading.Thread(
            target=self._read, args=(role, process), name=f"tailscale-{role}", daemon=True
        ).start()

    def _read(self, role: str, process: subprocess.Popen[str]) -> None:
        assert process.stdout
        for line in process.stdout:
            if not (clean := line.strip()):
                continue
            self.log.append(clean)
            if role != "funnel" or self._public:
                continue
            if clean.startswith("Available on the internet"):
                self._public, self._consent, self._answer = True, None, ""
            elif match := _CONSENT.search(clean):
                self._consent, self._answer = match[0], ""
            elif not self._consent:
                self._answer = clean

    def _alive(self, role: str) -> bool:
        process = self._processes.get(role)
        return process is not None and process.poll() is None

    def _end(self) -> None:
        # The public address first: it ends together with the program that opened it.
        for role in ("funnel", "login", "tailscaled"):
            process = self._processes.pop(role, None)
            if process and process.poll() is None:
                process.terminate()
                try:
                    process.wait(6)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
        self._public, self._consent, self._answer = False, None, ""

    def _update(self, state: str, *, error: str | None = None, action: dict[str, str] | None = None) -> None:
        if (state, error, action) != (self.state, self.error, self.action):
            self.state, self.error, self.action = state, error, action
            self._on_change()

    def status(self) -> dict[str, Any]:
        return {
            "installed": self.installed,
            "can_install": False,
            "version": "",
            "state": self.state,
            "url": self.url,
            "error": self.error,
            "action": self.action,
            "log": list(self.log)[-40:],
        }

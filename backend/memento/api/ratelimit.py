"""Small in-memory token buckets for the participant server."""

from __future__ import annotations

import threading
import time

from ..util import MementoError


class TooManyRequests(MementoError):
    status = 429
    code = "rate_limited"


class RateLimiter:
    def __init__(self) -> None:
        self._buckets: dict[tuple[str, str], tuple[float, float]] = {}
        self._lock = threading.Lock()
        self._swept = time.monotonic()

    def allow(self, name: str, key: str, limit: int, seconds: float, cost: float = 1) -> bool:
        """At most ``limit`` units per ``seconds``, refilled continuously."""
        now = time.monotonic()
        with self._lock:
            if now - self._swept > 120:
                self._swept = now
                self._buckets = {k: v for k, v in self._buckets.items() if now - v[1] < 3600}
            tokens, stamp = self._buckets.get((name, key), (float(limit), now))
            tokens = min(float(limit), tokens + (now - stamp) * limit / seconds)
            allowed = tokens >= cost
            self._buckets[(name, key)] = (tokens - cost if allowed else tokens, now)
            return allowed

    def refund(self, name: str, key: str) -> None:
        """Give one unit back, for limits that should only count failures."""
        with self._lock:
            tokens, stamp = self._buckets.get((name, key), (0.0, time.monotonic()))
            # ``allow`` caps the value at the limit again.
            self._buckets[(name, key)] = (tokens + 1, stamp)

    def check(self, name: str, key: str, limit: int, seconds: float, message: str | None = None) -> None:
        if not self.allow(name, key, limit, seconds):
            raise TooManyRequests(message or "Too many requests. Please wait a moment and try again.")

"""In-process change notifications that keep the desktop interface up to date."""

from __future__ import annotations

import queue
import threading


class Bus:
    """Subscribers receive sets of topics; bursts are merged so that imports do not flood the interface."""

    def __init__(self) -> None:
        self._subscribers: list[queue.Queue[str]] = []
        self._lock = threading.Lock()

    def subscribe(self) -> queue.Queue[str]:
        q: queue.Queue[str] = queue.Queue(maxsize=2000)
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[str]) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def publish(self, *topics: str) -> None:
        with self._lock:
            targets = list(self._subscribers)
        for q in targets:
            for topic in topics:
                try:
                    q.put_nowait(topic)
                except queue.Full:
                    break  # the reader refreshes everything after a gap

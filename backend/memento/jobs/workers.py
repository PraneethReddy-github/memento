"""Pools of worker processes with progress reporting, cancellation, crash recovery and memory limits."""

from __future__ import annotations

import contextlib
import multiprocessing as mp
import os
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from multiprocessing.connection import Connection
from pathlib import Path
from typing import Any

from ..util import MementoError


class WorkerCrashed(MementoError):
    status = 500
    code = "worker_crashed"


class Cancelled(Exception):
    pass


class TaskFailed(MementoError):
    """An expected failure inside a task, for example a damaged file. Retrying does not help."""

    status = 422


@dataclass(slots=True)
class WorkerConfig:
    models: Path
    threads: int = 2
    accelerate: bool = False
    low_priority: bool = True
    #: Share of time a worker may be busy, 10-100.
    cpu_percent: int = 100
    memory_mb: int = 2048


def _worker_main(conn: Connection, config: WorkerConfig) -> None:
    import signal

    signal.signal(signal.SIGINT, signal.SIG_IGN)
    if config.low_priority:
        try:
            import psutil

            nice = psutil.BELOW_NORMAL_PRIORITY_CLASS if sys.platform == "win32" else 10
            psutil.Process().nice(nice)
        except Exception:  # noqa: S110 - scheduling hints are best effort
            pass
    from .tasks import TASKS, Runtime

    runtime = Runtime(config.models, config.threads, config.accelerate)
    while True:
        try:
            name, args = conn.recv()
        except (EOFError, OSError):
            return
        started = time.monotonic()
        last = [0.0]

        def progress(value: float, message: str | None = None, last: list[float] = last) -> None:
            now = time.monotonic()
            if now - last[0] >= 0.25:
                last[0] = now
                conn.send(("progress", value, message))

        try:
            reply: tuple[str, Any, str | None] = ("ok", TASKS[name](runtime, progress, **args), None)
        except MementoError as exc:
            reply = ("failed", exc.message, exc.code)
        except MemoryError:
            reply = ("error", "Not enough memory to process this file.", "out_of_memory")
        except FileNotFoundError:
            reply = ("failed", "The file is no longer available.", "missing_file")
        except Exception as exc:
            reply = ("error", f"{type(exc).__name__}: {exc}", "unexpected")
        try:
            conn.send(reply)
        except (OSError, ValueError):
            return
        if config.cpu_percent < 100:
            busy = time.monotonic() - started
            time.sleep(min(30.0, busy * (100 - config.cpu_percent) / max(10, config.cpu_percent)))


class _Worker:
    def __init__(self, config: WorkerConfig, name: str) -> None:
        context = mp.get_context("spawn")
        self.conn, child = context.Pipe()
        self.process = context.Process(target=_worker_main, args=(child, config), name=name, daemon=True)
        self.process.start()
        child.close()
        self.used_at = time.monotonic()

    def stop(self) -> None:
        with contextlib.suppress(OSError):
            self.conn.close()
        if self.process.is_alive():
            self._kill_children()
            self.process.terminate()
            self.process.join(2)
            if self.process.is_alive():
                self.process.kill()
                self.process.join(2)

    def _kill_children(self) -> None:
        """FFmpeg runs as a child of the worker and must not outlive a cancelled job."""
        import psutil

        try:
            for child in psutil.Process(self.process.pid).children(recursive=True):
                child.kill()
        except psutil.Error:
            pass

    def rss_mb(self) -> float:
        import psutil

        try:
            return psutil.Process(self.process.pid).memory_info().rss / 1e6
        except psutil.Error:
            return 0.0


class WorkerPool:
    def __init__(self, name: str, size: int, config: WorkerConfig, idle_seconds: float = 300) -> None:
        self.name = name
        self.config = config
        self._size = size
        self._idle_seconds = idle_seconds
        self._idle: list[_Worker] = []
        self._busy = 0
        self._condition = threading.Condition()
        self._closed = False

    @property
    def size(self) -> int:
        return self._size

    def configure(self, size: int, config: WorkerConfig) -> None:
        with self._condition:
            changed = config != self.config
            self._size, self.config = size, config
            retired, self._idle = (self._idle, []) if changed else ([], self._idle)
            self._condition.notify_all()
        for worker in retired:
            worker.stop()

    def _acquire(self, cancel: threading.Event | None) -> _Worker:
        with self._condition:
            while not self._closed and self._busy >= self._size:
                if cancel is not None and cancel.is_set():
                    raise Cancelled
                self._condition.wait(0.5)
            if self._closed:
                raise Cancelled
            self._busy += 1
            while self._idle:
                worker = self._idle.pop()
                if worker.process.is_alive():
                    return worker
                worker.stop()
            config = self.config
        try:
            return _Worker(config, f"memento-{self.name}")
        except BaseException:
            with self._condition:
                self._busy -= 1
                self._condition.notify()
            raise

    def _release(self, worker: _Worker, config: WorkerConfig, healthy: bool) -> None:
        keep = healthy and not self._closed and config == self.config
        keep = keep and worker.rss_mb() <= config.memory_mb
        with self._condition:
            self._busy -= 1
            if keep and len(self._idle) + self._busy < max(1, self._size):
                worker.used_at = time.monotonic()
                self._idle.append(worker)
                worker = None  # type: ignore[assignment]
            self._condition.notify()
        if worker is not None:
            worker.stop()

    def run(
        self,
        task: str,
        args: dict[str, Any],
        *,
        cancel: threading.Event | None = None,
        progress: Callable[[float, str | None], None] | None = None,
        timeout: float = 3600,
    ) -> Any:
        """Execute one task and block until it finished, failed, crashed or was cancelled."""
        worker = self._acquire(cancel)
        config = self.config
        healthy = False
        deadline = time.monotonic() + timeout
        try:
            try:
                worker.conn.send((task, args))
                while True:
                    if cancel is not None and cancel.is_set():
                        raise Cancelled
                    if self._closed:
                        raise Cancelled
                    if time.monotonic() > deadline:
                        raise TaskFailed("Processing took too long and was stopped.", code="timeout")
                    if not worker.conn.poll(0.2):
                        if not worker.process.is_alive():
                            raise EOFError
                        continue
                    kind, value, extra = worker.conn.recv()
                    if kind == "progress":
                        if progress:
                            progress(value, extra)
                        continue
                    healthy = True
                    if kind == "ok":
                        return value
                    if kind == "failed":
                        raise TaskFailed(value, code=extra)
                    raise MementoError(value, code=extra, status=500)
            except (EOFError, ConnectionError, BrokenPipeError, OSError) as exc:
                raise WorkerCrashed("The processing worker stopped unexpectedly on this file.") from exc
        finally:
            self._release(worker, config, healthy)

    def reap_idle(self) -> None:
        """Release model memory after a quiet period."""
        limit = time.monotonic() - self._idle_seconds
        with self._condition:
            old = [w for w in self._idle if w.used_at < limit or not w.process.is_alive()]
            self._idle = [w for w in self._idle if w not in old]
        for worker in old:
            worker.stop()

    def pids(self) -> list[int]:
        with self._condition:
            return [w.process.pid for w in self._idle if w.process.pid]

    def close(self) -> None:
        with self._condition:
            self._closed = True
            idle, self._idle = self._idle, []
            self._condition.notify_all()
        for worker in idle:
            worker.stop()


def default_cpu_workers() -> int:
    return max(1, min(8, (os.cpu_count() or 2) // 2))

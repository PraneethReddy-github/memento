"""Persistent background queue: priorities, pause, cancel, retry and recovery after a restart."""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ..db import Row, marks
from ..util import DAY_MS, InsufficientSpace, MementoError, NotFound, now_ms
from .workers import Cancelled, TaskFailed, WorkerConfig, WorkerPool

if TYPE_CHECKING:
    from ..app import App

log = logging.getLogger("memento.jobs")

#: Kind → (label, pool). The pools bound memory: only ``analysis`` loads the large models.
KINDS: dict[str, tuple[str, str]] = {
    "import": ("Indexing media", "disk"),
    "metadata": ("Reading metadata", "media"),
    "renditions": ("Creating previews", "media"),
    "faces": ("Finding faces", "analysis"),
    "scenes": ("Classifying scenes", "analysis"),
    "video": ("Analysing videos", "analysis"),
    "proxy": ("Preparing video playback", "video"),
    "clip": ("Cutting clips", "video"),
    "grouping": ("Grouping people", "logic"),
    "matching": ("Matching participants", "logic"),
    "similar": ("Finding duplicates and bursts", "logic"),
    "collections": ("Updating collections", "logic"),
    "categories": ("Applying categories", "logic"),
    "archive": ("Preparing downloads", "disk"),
    "export": ("Exporting event", "disk"),
    "backup": ("Creating backup", "disk"),
    "models": ("Downloading models", "disk"),
}

#: Higher runs first. Work somebody is waiting for beats bulk analysis.
PRIORITY = {
    "matching": 60,
    "archive": 50,
    "clip": 50,
    "models": 45,
    "import": 40,
    "metadata": 30,
    "renditions": 20,
    "grouping": 15,
    "collections": 12,
    "categories": 12,
    "similar": 8,
    "video": 4,
    "faces": 5,
    "scenes": 3,
    "proxy": 2,
}

LOGIC_WORKERS = 2
DISK_WORKERS = 2


@dataclass
class Running:
    id: int
    kind: str
    event_id: str | None
    asset_id: str | None
    dedupe_key: str | None
    cancel: threading.Event
    started: float
    progress: float | None = None
    message: str | None = None


class JobContext:
    """Handed to every handler; gives access to the app, cancellation and progress."""

    def __init__(self, app: App, job: Row, running: Running) -> None:
        self.app = app
        self.db = app.db
        self.job = job
        self.payload: dict[str, Any] = json.loads(job["payload"])
        self._running = running
        self._saved = 0.0

    @property
    def event_id(self) -> str:
        return self.job["event_id"]

    @property
    def asset_id(self) -> str:
        return self.job["asset_id"]

    @property
    def cancel(self) -> threading.Event:
        return self._running.cancel

    def check(self) -> None:
        if self.cancel.is_set():
            raise Cancelled

    def progress(self, value: float | None, message: str | None = None) -> None:
        self._running.progress = value
        if message is not None:
            self._running.message = message
        now = time.monotonic()
        if now - self._saved > 1:
            self._saved = now
            self.app.bus.publish("jobs")

    def work(self, pool: str, task: str, timeout: float = 3600, **args: Any) -> Any:
        return self.app.jobs.pools[pool].run(
            task, args, cancel=self.cancel, progress=self.progress, timeout=timeout
        )


Handler = Callable[[JobContext], None]
HANDLERS: dict[str, Handler] = {}


def handler(kind: str) -> Callable[[Handler], Handler]:
    if kind not in KINDS:
        raise KeyError(kind)

    def register(fn: Handler) -> Handler:
        HANDLERS[kind] = fn
        return fn

    return register


class Discard(Exception):
    """The job has no purpose any more, for example because its media was deleted."""


class JobQueue:
    def __init__(self, app: App) -> None:
        self._app = app
        self._db = app.db
        self._running: dict[int, Running] = {}
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._dispatcher: threading.Thread | None = None
        self._threads: set[threading.Thread] = set()
        self._recent: deque[tuple[float, str]] = deque(maxlen=4000)
        config = self._config()
        settings = app.settings.current.processing
        self.pools: dict[str, WorkerPool] = {
            "media": WorkerPool("media", settings.cpu_workers, config),
            "analysis": WorkerPool("analysis", 1, config),
            "video": WorkerPool("video", 1, config),
            # Selfies and searches: somebody is waiting, so they never queue behind bulk work.
            "interactive": WorkerPool("interactive", 1, self._config(interactive=True), idle_seconds=240),
        }

    def _config(self, interactive: bool = False) -> WorkerConfig:
        p = self._app.settings.current.processing
        return WorkerConfig(
            models=self._app.paths.models,
            threads=p.analysis_threads,
            accelerate=p.hardware_acceleration,
            low_priority=p.low_priority and not interactive,
            cpu_percent=100 if interactive else p.cpu_percent,
            memory_mb=p.memory_mb,
        )

    def reconfigure(self) -> None:
        p = self._app.settings.current.processing
        config = self._config()
        self.pools["media"].configure(p.cpu_workers, config)
        self.pools["analysis"].configure(1, config)
        self.pools["video"].configure(1, config)
        self.pools["interactive"].configure(1, self._config(interactive=True))
        self._wake.set()

    # -- lifecycle -------------------------------------------------------------------------------

    def recover(self) -> int:
        """Requeue work that was interrupted by a crash or shutdown."""
        with self._db.write() as conn:
            # A successor may already be waiting under the same key; the interrupted job is then redundant.
            conn.execute(
                "UPDATE jobs SET state = 'cancelled', finished_at = ?, message = 'Superseded' "
                "WHERE state = 'running' AND dedupe_key IN "
                "(SELECT dedupe_key FROM jobs WHERE state IN ('queued', 'paused') AND dedupe_key IS NOT NULL)",
                (now_ms(),),
            )
            return conn.execute(
                "UPDATE jobs SET state = 'queued', started_at = NULL, progress = NULL WHERE state = 'running'"
            ).rowcount

    def start(self) -> None:
        self.recover()
        self._dispatcher = threading.Thread(target=self._loop, name="job-dispatcher", daemon=True)
        self._dispatcher.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        with self._lock:
            for running in self._running.values():
                running.cancel.set()
        for pool in self.pools.values():
            pool.close()
        if self._dispatcher:
            self._dispatcher.join(5)
        for thread in list(self._threads):
            thread.join(10)

    # -- adding work -----------------------------------------------------------------------------

    def add(
        self,
        kind: str,
        *,
        event_id: str | None = None,
        asset_id: str | None = None,
        payload: dict[str, Any] | None = None,
        dedupe: str | None = None,
        priority: int | None = None,
        delay_ms: int = 0,
        max_attempts: int = 3,
    ) -> int | None:
        """Queue a job. With ``dedupe`` an identical waiting job absorbs this one and None is returned."""
        now = now_ms()
        with self._db.write() as conn:
            cursor = conn.execute(
                "INSERT INTO jobs (event_id, asset_id, kind, pool, payload, dedupe_key, priority, "
                "max_attempts, run_after, created_at) VALUES (?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT (dedupe_key) WHERE dedupe_key IS NOT NULL AND state IN ('queued', 'paused') "
                "DO NOTHING",
                (
                    event_id,
                    asset_id,
                    kind,
                    KINDS[kind][1],
                    json.dumps(payload or {}),
                    dedupe,
                    PRIORITY.get(kind, 0) if priority is None else priority,
                    max_attempts,
                    now + delay_ms if delay_ms else 0,
                    now,
                ),
            )
            job_id = cursor.lastrowid if cursor.rowcount else None
        self._wake.set()
        return job_id

    def add_for_asset(self, kind: str, asset: Row, **options: Any) -> int | None:
        return self.add(
            kind, event_id=asset["event_id"], asset_id=asset["id"], dedupe=f"{kind}:{asset['id']}", **options
        )

    def add_for_event(self, kind: str, event_id: str, delay_ms: int = 0, **options: Any) -> int | None:
        return self.add(kind, event_id=event_id, dedupe=f"{kind}:{event_id}", delay_ms=delay_ms, **options)

    # -- dispatching -----------------------------------------------------------------------------

    def _capacity(self) -> dict[str, int]:
        limits = {
            "disk": DISK_WORKERS,
            "logic": LOGIC_WORKERS,
            **{name: self.pools[name].size for name in ("media", "analysis", "video")},
        }
        with self._lock:
            for running in self._running.values():
                limits[KINDS[running.kind][1]] -= 1
        return limits

    def _claim(self, pool: str) -> tuple[Row, Running] | None:
        with self._lock:
            busy = [r.dedupe_key for r in self._running.values() if r.dedupe_key]
        guard = f"AND (j.dedupe_key IS NULL OR j.dedupe_key NOT IN ({marks(busy)}))" if busy else ""
        with self._db.write() as conn:
            job = conn.execute(
                "SELECT j.* FROM jobs j LEFT JOIN events e ON e.id = j.event_id "
                "WHERE j.state = 'queued' AND j.pool = ? AND j.run_after <= ? "
                f"AND COALESCE(e.jobs_paused, 0) = 0 {guard} ORDER BY j.priority DESC, j.id LIMIT 1",
                (pool, now_ms(), *busy),
            ).fetchone()
            if job is None:
                return None
            conn.execute(
                "UPDATE jobs SET state = 'running', started_at = ?, attempts = attempts + 1, error = NULL "
                "WHERE id = ?",
                (now_ms(), job["id"]),
            )
        running = Running(
            job["id"],
            job["kind"],
            job["event_id"],
            job["asset_id"],
            job["dedupe_key"],
            threading.Event(),
            time.monotonic(),
        )
        with self._lock:
            self._running[job["id"]] = running
        return job, running

    def _loop(self) -> None:
        last_reap = time.monotonic()
        while not self._stop.is_set():
            started = False
            try:
                if not self._app.settings.current.paused:
                    for pool, free in self._capacity().items():
                        while free > 0 and not self._stop.is_set():
                            claimed = self._claim(pool)
                            if claimed is None:
                                break
                            thread = threading.Thread(target=self._execute, args=claimed, daemon=True)
                            self._threads.add(thread)
                            thread.start()
                            free -= 1
                            started = True
                if time.monotonic() - last_reap > 30:
                    last_reap = time.monotonic()
                    for worker_pool in self.pools.values():
                        worker_pool.reap_idle()
            except (sqlite3.Error, MementoError):
                log.exception("Job dispatcher error")
                self._stop.wait(1)
            if not started:
                self._wake.wait(0.5)
                self._wake.clear()

    def _execute(self, job: Row, running: Running) -> None:
        context = JobContext(self._app, job, running)
        state, error, delay = "done", None, None
        try:
            HANDLERS[job["kind"]](context)
        except Cancelled:
            # A shutdown is not a cancellation by the host; the job resumes after the restart.
            state = "queued" if self._stop.is_set() else "cancelled"
        except Discard:
            state = "cancelled"
        except NotFound:
            state = "cancelled"
        except (TaskFailed, InsufficientSpace) as exc:
            state, error = "failed", exc.message
        except Exception as exc:
            error = exc.message if isinstance(exc, MementoError) else f"{type(exc).__name__}: {exc}"
            if self._stop.is_set():
                state = "queued"
            elif job["attempts"] + 1 < job["max_attempts"]:
                state, delay = "queued", 2000 * 4 ** job["attempts"]
            else:
                state = "failed"
                log.exception("Job %s (%s) failed", job["id"], job["kind"])
        try:
            self._finish(job, state, error, delay)
        except sqlite3.Error:
            log.exception("Could not store the result of job %s", job["id"])
        finally:
            with self._lock:
                self._running.pop(job["id"], None)
                if state == "done":
                    self._recent.append((time.monotonic(), job["kind"]))
            self._threads.discard(threading.current_thread())
            self._wake.set()
            self._app.bus.publish("jobs")

    def _finish(self, job: Row, state: str, error: str | None, delay: int | None) -> None:
        if self._db._closed:
            return
        now = now_ms()
        final = state in ("done", "failed", "cancelled")
        with self._db.write() as conn:
            if state == "queued" and job["dedupe_key"]:
                duplicate = conn.execute(
                    "SELECT 1 FROM jobs WHERE dedupe_key = ? AND state IN ('queued', 'paused')",
                    (job["dedupe_key"],),
                ).fetchone()
                if duplicate:
                    state, final = "cancelled", True
            conn.execute(
                "UPDATE jobs SET state = ?, error = ?, run_after = ?, finished_at = ?, progress = ?, "
                "started_at = CASE WHEN ? = 'queued' THEN NULL ELSE started_at END WHERE id = ?",
                (
                    state,
                    error,
                    now + (delay or 0),
                    now if final else None,
                    1 if state == "done" else None,
                    state,
                    job["id"],
                ),
            )
        if state == "failed":
            self._app.on_job_failed(job, error or "Unknown error")

    # -- control ---------------------------------------------------------------------------------

    def _scope(self, ids: list[int] | None, kind: str | None, event_id: str | None) -> tuple[str, list[Any]]:
        where: list[str] = ["1=1"]
        params: list[Any] = []
        if ids is not None:
            where.append(f"id IN ({marks(ids)})")
            params += ids
        if kind:
            where.append("kind = ?")
            params.append(kind)
        if event_id:
            where.append("event_id = ?")
            params.append(event_id)
        return " AND ".join(where), params

    def cancel(
        self, *, ids: list[int] | None = None, kind: str | None = None, event_id: str | None = None
    ) -> int:
        where, params = self._scope(ids, kind, event_id)
        # Failed jobs only leave the list when they are named one by one, so that no error disappears unseen.
        waiting = "('queued', 'paused')" if ids is None else "('queued', 'paused', 'failed')"
        with self._db.write() as conn:
            count = conn.execute(
                f"UPDATE jobs SET state = 'cancelled', finished_at = ? WHERE state IN {waiting} AND {where}",
                (now_ms(), *params),
            ).rowcount
        with self._lock:
            for running in self._running.values():
                chosen = ids is None or running.id in ids
                chosen &= kind is None or running.kind == kind
                chosen &= event_id is None or running.event_id == event_id
                if chosen:
                    running.cancel.set()
                    count += 1
        self._app.bus.publish("jobs")
        return count

    def cancel_event_and_wait(self, event_id: str, timeout: float = 20) -> None:
        self.cancel(event_id=event_id)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._lock:
                if not any(r.event_id == event_id for r in self._running.values()):
                    return
            time.sleep(0.05)

    def retry(
        self, *, ids: list[int] | None = None, kind: str | None = None, event_id: str | None = None
    ) -> int:
        where, params = self._scope(ids, kind, event_id)
        with self._db.write() as conn:
            rows = conn.execute(
                f"SELECT id, dedupe_key FROM jobs WHERE state IN ('failed', 'cancelled') AND {where} ORDER BY id DESC",
                params,
            ).fetchall()
            count, seen = 0, set()
            for row in rows:
                key = row["dedupe_key"]
                if key:
                    waiting = conn.execute(
                        "SELECT 1 FROM jobs WHERE dedupe_key = ? AND state IN ('queued', 'paused')", (key,)
                    ).fetchone()
                    if waiting or key in seen:
                        continue
                    seen.add(key)
                conn.execute(
                    "UPDATE jobs SET state = 'queued', attempts = 0, error = NULL, run_after = 0, "
                    "finished_at = NULL, started_at = NULL, progress = NULL WHERE id = ?",
                    (row["id"],),
                )
                count += 1
        self._wake.set()
        self._app.bus.publish("jobs")
        return count

    def pause(
        self,
        paused: bool,
        *,
        ids: list[int] | None = None,
        kind: str | None = None,
        event_id: str | None = None,
    ) -> int:
        """Hold back or release waiting jobs. Running jobs finish first."""
        where, params = self._scope(ids, kind, event_id)
        source, target = ("queued", "paused") if paused else ("paused", "queued")
        count = self._db.execute(
            f"UPDATE jobs SET state = ? WHERE state = ? AND {where}", (target, source, *params)
        )
        self._wake.set()
        self._app.bus.publish("jobs")
        return count

    def prioritise(
        self,
        delta: int,
        *,
        ids: list[int] | None = None,
        kind: str | None = None,
        event_id: str | None = None,
    ) -> int:
        where, params = self._scope(ids, kind, event_id)
        count = self._db.execute(
            f"UPDATE jobs SET priority = MAX(-100, MIN(100, priority + ?)) WHERE state IN ('queued', 'paused') AND {where}",
            (delta, *params),
        )
        self._app.bus.publish("jobs")
        return count

    def clear_finished(self) -> int:
        count = self._db.execute("DELETE FROM jobs WHERE state IN ('done', 'cancelled')")
        self._app.bus.publish("jobs")
        return count

    def prune(self) -> None:
        self._db.execute(
            "DELETE FROM jobs WHERE (state IN ('done', 'cancelled') AND finished_at < ?) "
            "OR (state = 'failed' AND finished_at < ?)",
            (now_ms() - 2 * DAY_MS, now_ms() - 30 * DAY_MS),
        )

    # -- reporting -------------------------------------------------------------------------------

    def running(self) -> list[Row]:
        now = time.monotonic()
        with self._lock:
            return [
                {
                    "id": r.id,
                    "kind": r.kind,
                    "event_id": r.event_id,
                    "asset_id": r.asset_id,
                    "progress": r.progress,
                    "message": r.message,
                    "seconds": round(now - r.started, 1),
                }
                for r in self._running.values()
            ]

    def summary(self) -> Row:
        """Per-kind counts with throughput measured over the last minute."""
        counts: dict[str, dict[str, int]] = {}
        for row in self._db.all("SELECT kind, state, COUNT(*) AS n FROM jobs GROUP BY kind, state"):
            counts.setdefault(row["kind"], {})[row["state"]] = row["n"]
        now = time.monotonic()
        with self._lock:
            recent = [(at, kind) for at, kind in self._recent if now - at <= 60]
        kinds: list[dict[str, Any]] = []
        for kind, (label, pool) in KINDS.items():
            if kind not in counts:
                continue
            c = counts[kind]
            stamps = [at for at, k in recent if k == kind]
            window = max(5.0, now - min(stamps)) if stamps else 0
            rate = len(stamps) / window if window else 0.0
            waiting = c.get("queued", 0) + c.get("running", 0)
            kinds.append(
                {
                    "kind": kind,
                    "label": label,
                    "pool": pool,
                    "queued": c.get("queued", 0),
                    "running": c.get("running", 0),
                    "paused": c.get("paused", 0),
                    "failed": c.get("failed", 0),
                    "done": c.get("done", 0),
                    "per_minute": round(rate * 60, 1),
                    "eta_seconds": round(waiting / rate) if rate and waiting else None,
                }
            )
        waiting = sum(k["queued"] + k["running"] for k in kinds)
        etas = [k["eta_seconds"] for k in kinds if k["eta_seconds"] is not None]
        return {
            "paused": self._app.settings.current.paused,
            "waiting": waiting,
            "running": sum(k["running"] for k in kinds),
            "failed": sum(k["failed"] for k in kinds),
            "done": sum(k["done"] for k in kinds),
            # Pools run side by side, so the slowest one determines the end.
            "eta_seconds": max(etas) if etas and waiting else None,
            "kinds": kinds,
        }

    def wait_idle(self, timeout: float = 120) -> bool:
        """For tests: block until nothing is waiting or running."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not self._db.value("SELECT COUNT(*) FROM jobs WHERE state IN ('queued', 'running')"):
                with self._lock:
                    if not self._running:
                        return True
            time.sleep(0.05)
        return False

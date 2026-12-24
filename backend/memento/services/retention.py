"""Periodic housekeeping: retention periods, abandoned transfers and watched folders."""

from __future__ import annotations

import logging
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from ..settings import EventPolicy
from ..util import DAY_MS, Conflict, MementoError, NotFound, new_id, now_ms
from .library import walk_media

if TYPE_CHECKING:
    from ..app import App
    from ..db import Row

log = logging.getLogger("memento.housekeeping")


class Housekeeping:
    WATCH_SECONDS = 15.0
    CLEAN_SECONDS = 1800.0

    def __init__(self, app: App) -> None:
        self._app = app
        self._db = app.db
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        #: Per folder: path → (size, mtime, handed to an import).
        self._seen: dict[str, dict[str, tuple[int, int, bool]]] = {}

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="housekeeping", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(5)

    def _loop(self) -> None:
        cleaned = float("-inf")
        while not self._stop.is_set():
            for task in (
                self.scan_watched,
                self.clean if time.monotonic() - cleaned > self.CLEAN_SECONDS else None,
            ):
                if task is None or self._stop.is_set():
                    continue
                try:
                    task()
                    if task == self.clean:
                        cleaned = time.monotonic()
                except Exception:
                    log.exception("Housekeeping task failed")
            self._stop.wait(self.WATCH_SECONDS)

    # -- retention -------------------------------------------------------------------------------

    def clean(self) -> None:
        """Run every retention rule. One failing step never keeps the others from running."""
        app = self._app
        for step in (
            self._erase_due_biometrics,
            app.uploads.cleanup,
            app.downloads.cleanup,
            app.library.purge_expired_trash,
            app.jobs.prune,
            self._expire_records,
        ):
            try:
                step()
            except Exception:
                log.exception("Retention step %s failed", step.__name__)

    def _erase_due_biometrics(self) -> None:
        now = now_ms()
        for event_id, due in self.biometric_deadlines().items():
            if due <= now:
                self._app.people.purge_biometrics(event_id, reason="retention period ended")

    def _expire_records(self) -> None:
        now = now_ms()
        self._db.execute(
            "DELETE FROM sessions WHERE expires_at < ? OR revoked_at < ?", (now - DAY_MS, now - DAY_MS)
        )
        self._db.execute("DELETE FROM invitations WHERE kind = 'device' AND expires_at < ?", (now,))
        days = self._app.settings.current.privacy.audit_days
        self._db.execute("DELETE FROM audit_log WHERE at < ?", (now - days * DAY_MS,))

    def biometric_deadlines(self) -> dict[str, int]:
        """When the face data of each event will be erased, for events that still have any."""
        out = {}
        for event in self._db.all(
            "SELECT e.* FROM events e WHERE EXISTS (SELECT 1 FROM faces f WHERE f.event_id = e.id) "
            "OR EXISTS (SELECT 1 FROM reference_images r WHERE r.event_id = e.id)"
        ):
            due = self.deadline(event)
            if due is not None:
                out[event["id"]] = due
        return out

    @staticmethod
    def deadline(event: Row) -> int | None:
        days = EventPolicy.model_validate_json(event["policy"]).biometric_days
        if days is None:
            return None
        ends = [event["archived_at"]] if event["archived_at"] else []
        if event["end_date"]:
            end = datetime.fromisoformat(event["end_date"]).replace(tzinfo=UTC)
            # An event imported long after it took place gets the full period from its creation.
            ends.append(max(int(end.timestamp() * 1000) + DAY_MS, event["created_at"]))
        return min(ends) + days * DAY_MS if ends else None

    # -- watched folders -------------------------------------------------------------------------

    def add_watch(self, event_id: str, path: str, mode: str) -> str:
        folder = Path(path)
        if not folder.is_absolute() or not folder.is_dir():
            raise MementoError("Choose an existing folder.")
        resolved = folder.resolve()
        for own in (self._app.paths.root.resolve(), self._app.paths.library.resolve()):
            if resolved == own or own in resolved.parents or resolved in own.parents:
                raise MementoError("Choose a folder that does not contain Memento’s own data.")
        watch_id = new_id()
        added = self._db.insert(
            "watched_folders",
            {"id": watch_id, "event_id": event_id, "path": str(folder), "mode": mode, "created_at": now_ms()},
            or_ignore=True,
        )
        if not added:
            raise Conflict("This folder is already being watched.")
        # Existing content is imported right away; afterwards only new files are.
        self._app.library.start_import(event_id, [str(folder)], mode, "watch")
        self._seen[watch_id] = {str(p): (*_stamp(p), True) for p in walk_media([folder], lambda *_: None)}
        self._app.bus.publish("watches")
        return watch_id

    def remove_watch(self, watch_id: str) -> None:
        if not self._db.execute("DELETE FROM watched_folders WHERE id = ?", (watch_id,)):
            raise NotFound("This folder is not being watched.")
        self._seen.pop(watch_id, None)
        self._app.bus.publish("watches")

    def scan_watched(self) -> int:
        """Import files that are new and have stopped growing since the previous scan."""
        started = 0
        for watch in self._db.all(
            "SELECT w.* FROM watched_folders w JOIN events e ON e.id = w.event_id WHERE w.enabled = 1 AND e.status = 'active'"
        ):
            folder = Path(watch["path"])
            available = folder.is_dir()
            self._db.update(
                "watched_folders", watch["id"], {"last_scan_at": now_ms(), "available": int(available)}
            )
            if available != bool(watch["available"]):
                self._app.bus.publish("watches")
            if not available:
                continue
            seen = self._seen.setdefault(watch["id"], {})
            ready = []
            for path in walk_media([folder], lambda *_: None):
                try:
                    stamp = _stamp(path)
                except OSError:
                    continue
                key = str(path)
                before = seen.get(key)
                if before and before[2] and before[:2] == stamp:
                    continue
                if before and before[:2] == stamp:
                    ready.append(key)
                    seen[key] = (*stamp, True)
                else:
                    known = self._db.value(
                        "SELECT 1 FROM asset_files f JOIN assets a ON a.id = f.asset_id "
                        "WHERE f.source_path = ? AND a.event_id = ? AND a.size = ?",
                        (key, watch["event_id"], stamp[0]),
                    )
                    seen[key] = (*stamp, bool(known))
            if ready:
                self._app.library.start_import(watch["event_id"], ready, watch["mode"], "watch")
                started += len(ready)
        return started

    def watches(self, event_id: str | None) -> list[Row]:
        return self._db.all(
            "SELECT w.*, e.name AS event_name FROM watched_folders w JOIN events e ON e.id = w.event_id "
            "WHERE ? IS NULL OR w.event_id = ? ORDER BY w.created_at DESC",
            (event_id, event_id),
        )


def _stamp(path: Path) -> tuple[int, int]:
    stat = path.stat()
    return stat.st_size, stat.st_mtime_ns

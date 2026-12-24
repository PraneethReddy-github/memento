"""Resumable uploads from participants."""

from __future__ import annotations

import os
import threading
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

from ..db import Row
from ..media import formats
from ..util import (
    Conflict,
    Forbidden,
    MementoError,
    NotFound,
    ensure_space,
    new_id,
    now_ms,
    safe_filename,
    unlink_quietly,
)

if TYPE_CHECKING:
    from ..app import App

CHUNK_LIMIT = 16 * 1024 * 1024
STALE_MS = 48 * 3_600_000
MAX_OPEN = 200


class Uploads:
    """Uploads arrive in chunks at a verified offset, so an interrupted transfer continues where it stopped."""

    def __init__(self, app: App) -> None:
        self._app = app
        self._db = app.db
        self._busy: set[str] = set()
        self._guard = threading.Lock()

    def _file(self, row: Row) -> Path:
        return self._app.paths.uploads / row["event_id"] / f"{row['id']}.part"

    def _policy(self, person: Row):  # type: ignore[no-untyped-def]
        policy = self._app.events.policy(person["event_id"])
        if person["status"] != "active":
            raise Forbidden("The host has to approve you before you can upload.")
        if not policy.contributions:
            raise Forbidden("The host has not enabled uploads for this event.")
        return policy

    def used_bytes(self, participant_id: str) -> int:
        """Accepted media plus everything announced and still in transfer."""
        stored = self._db.value(
            "SELECT COALESCE(SUM(size), 0) FROM assets WHERE contributor_id = ?", (participant_id,)
        )
        pending = self._db.value(
            "SELECT COALESCE(SUM(size), 0) FROM uploads WHERE participant_id = ? AND state IN ('uploading', 'checking')",
            (participant_id,),
        )
        return stored + pending

    def create(self, person: Row, filename: str, size: int, last_modified: int | None) -> Row:
        policy = self._policy(person)
        name = safe_filename(filename)
        if formats.lookup(name) is None:
            raise MementoError(f"“{name}” is not a supported photo or video.", code="unsupported", status=415)
        if size <= 0:
            raise MementoError(f"“{name}” is empty.")
        if size > policy.max_file_mb * 1_000_000:
            raise MementoError(
                f"“{name}” is larger than the limit of {policy.max_file_mb} MB.", code="too_large", status=413
            )
        if self.used_bytes(person["id"]) + size > policy.participant_quota_mb * 1_000_000:
            raise MementoError("Your upload quota for this event is used up.", code="quota", status=413)
        open_count = self._db.value(
            "SELECT COUNT(*) FROM uploads WHERE participant_id = ? AND state = 'uploading'", (person["id"],)
        )
        if open_count >= MAX_OPEN:
            raise MementoError("Too many unfinished uploads. Finish or cancel some first.", status=429)
        ensure_space(self._app.paths.uploads, size)
        upload_id, now = new_id(), now_ms()
        self._db.insert(
            "uploads",
            {
                "id": upload_id,
                "event_id": person["event_id"],
                "participant_id": person["id"],
                "filename": name,
                "size": size,
                "last_modified": last_modified
                if last_modified and 0 < last_modified <= now + 86_400_000
                else None,
                "created_at": now,
                "updated_at": now,
            },
        )
        row = self.get(person, upload_id)
        path = self._file({**row, "event_id": person["event_id"]})
        path.parent.mkdir(parents=True, exist_ok=True)
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        return row

    def _row(self, person: Row, upload_id: str) -> Row:
        row = self._db.one(
            "SELECT * FROM uploads WHERE id = ? AND participant_id = ?", (upload_id, person["id"])
        )
        if row is None:
            raise NotFound("This upload does not exist.")
        return row

    def get(self, person: Row, upload_id: str) -> Row:
        return _present(self._row(person, upload_id))

    def list(self, person: Row) -> list[Row]:
        rows = self._db.all(
            "SELECT u.*, a.approval FROM uploads u LEFT JOIN assets a ON a.id = u.asset_id WHERE u.participant_id = ? "
            "AND u.state != 'cancelled' ORDER BY u.created_at DESC LIMIT 300",
            (person["id"],),
        )
        return [_present(r) for r in rows]

    @contextmanager
    def _exclusive(self, key: str) -> Iterator[None]:
        with self._guard:
            if key in self._busy:
                raise Conflict("Another chunk of this file is still being received.", code="upload_busy")
            self._busy.add(key)
        try:
            yield
        finally:
            with self._guard:
                self._busy.discard(key)

    @staticmethod
    async def _write(path: Path, offset: int, size: int, stream: AsyncIterator[bytes]) -> int:
        """Add one chunk to a partial file and return how much of it is there now."""
        from starlette.concurrency import run_in_threadpool

        received = path.stat().st_size if path.exists() else 0
        if offset != received:
            raise Conflict(f"Continue at byte {received}.", code="wrong_offset")
        total = 0
        with path.open("ab") as handle:
            async for chunk in stream:
                total += len(chunk)
                if total > CHUNK_LIMIT or received + total > size:
                    handle.truncate(received)
                    raise MementoError("The chunk is larger than announced.", code="too_large", status=413)
                await run_in_threadpool(handle.write, chunk)
        return received + total

    # -- the host's own media, sent from a browser ----------------------------------------------------

    def _host_file(self, event_id: str, key: str) -> Path:
        return self._app.paths.uploads / "host" / f"{event_id}-{key}.part"

    def host_received(self, event_id: str, key: str) -> int:
        self._app.events.get(event_id)
        path = self._host_file(event_id, key)
        return path.stat().st_size if path.exists() else 0

    async def host_append(
        self,
        event_id: str,
        key: str,
        name: str,
        size: int,
        modified: int | None,
        offset: int,
        stream: AsyncIterator[bytes],
    ) -> Row:
        """The key stands for the file, so that choosing it again after an interruption continues the transfer."""
        from starlette.concurrency import run_in_threadpool

        name = safe_filename(name)
        event = await run_in_threadpool(self._app.events.get, event_id)
        if event["status"] != "active":
            raise MementoError("Restore the event from the archive before adding media.")
        if formats.lookup(name) is None:
            raise MementoError(f"“{name}” is not a supported photo or video.", code="unsupported", status=415)
        path = self._host_file(event_id, key)
        with self._exclusive(path.name):
            if offset == 0:
                path.parent.mkdir(parents=True, exist_ok=True)
                await run_in_threadpool(ensure_space, path.parent, size)
            done = await self._write(path, offset, size, stream)
            if done < size:
                return {"received": done, "outcome": None}
            try:
                outcome, _ = await run_in_threadpool(
                    lambda: self._app.library.ingest(
                        event_id, path, mode="move", source="host", name=name, modified_ms=modified
                    )
                )
            finally:
                unlink_quietly(path)
        self._app.bus.publish("assets", "events")
        return {"received": done, "outcome": outcome}

    async def append(self, person: Row, upload_id: str, offset: int, stream: AsyncIterator[bytes]) -> Row:
        """Write one chunk. The offset must match what was received, which makes retries harmless."""
        from starlette.concurrency import run_in_threadpool

        row = await run_in_threadpool(self._row, person, upload_id)
        await run_in_threadpool(self._policy, person)
        if row["state"] != "uploading":
            raise Conflict("This upload is already finished.", code="upload_finished")
        with self._exclusive(upload_id):
            done = await self._write(self._file(row), offset, row["size"], stream)
            await run_in_threadpool(
                self._db.execute,
                "UPDATE uploads SET received = ?, updated_at = ? WHERE id = ?",
                (done, now_ms(), upload_id),
            )
        return {"id": upload_id, "received": done, "complete": done == row["size"]}

    def finish(self, person: Row, upload_id: str) -> Row:
        """Validate the complete file and hand it to the library."""
        policy = self._policy(person)
        row = self._row(person, upload_id)
        if row["state"] != "uploading":
            return _present(row)
        path = self._file(row)
        if not path.exists() or path.stat().st_size != row["size"]:
            raise Conflict("The file is not complete yet.", code="incomplete")
        if not self._db.execute(
            "UPDATE uploads SET state = 'checking', updated_at = ? WHERE id = ? AND state = 'uploading'",
            (now_ms(), upload_id),
        ):
            return self.get(person, upload_id)
        try:
            outcome, asset_id = self._app.library.ingest(
                row["event_id"],
                path,
                mode="move",
                source="contribution",
                name=row["filename"],
                contributor=person,
                approval="pending" if policy.contribution_approval else "approved",
                modified_ms=row["last_modified"],
            )
            if outcome == "added":
                result = {"state": "accepted", "asset_id": asset_id}
            elif outcome == "duplicate":
                # Do not reveal which item it matches: the participant may not be allowed to see it.
                result = {"state": "duplicate"}
            else:
                result = {
                    "state": "failed",
                    "error": "The content of this file is not a supported photo or video.",
                }
        except (MementoError, OSError) as exc:
            message = exc.message if isinstance(exc, MementoError) else "The file could not be stored."
            result = {"state": "failed", "error": message}
        unlink_quietly(path)
        self._db.update("uploads", upload_id, {**result, "updated_at": now_ms()})
        if result["state"] == "accepted":
            self._app.audit.record(
                "contribution.received",
                actor="participant",
                event_id=row["event_id"],
                participant=person,
                name=row["filename"],
            )
        self._app.bus.publish("assets", "events", "uploads")
        return self.get(person, upload_id)

    def cancel(self, person: Row, upload_id: str) -> None:
        row = self._row(person, upload_id)
        if row["state"] == "uploading":
            unlink_quietly(self._file(row))
            self._db.update("uploads", upload_id, {"state": "cancelled", "updated_at": now_ms()})

    def discard_open(self, participant_id: str) -> None:
        for row in self._db.all("SELECT * FROM uploads WHERE participant_id = ?", (participant_id,)):
            unlink_quietly(self._file(row))

    def cleanup(self) -> None:
        """Abandoned transfers must not hold disk space or quota forever."""
        for path in (self._app.paths.uploads / "host").glob("*.part"):
            if path.stat().st_mtime < time.time() - STALE_MS / 1000:
                unlink_quietly(path)
        for row in self._db.all(
            "SELECT * FROM uploads WHERE state = 'uploading' AND updated_at < ?", (now_ms() - STALE_MS,)
        ):
            unlink_quietly(self._file(row))
            self._db.update("uploads", row["id"], {"state": "cancelled", "updated_at": now_ms()})
        self._db.execute(
            "UPDATE uploads SET state = 'uploading' WHERE state = 'checking' AND updated_at < ?",
            (now_ms() - 600_000,),
        )


def _present(row: Row) -> Row:
    out = {k: row[k] for k in ("id", "filename", "size", "received", "state", "error", "created_at")}
    out["approval"] = row.get("approval")
    return out

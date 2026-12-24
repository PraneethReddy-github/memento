"""ZIP archives and video clips prepared in the background."""

from __future__ import annotations

import tempfile
import time
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..db import Row
from ..media import metadata, video
from ..util import (
    DAY_MS,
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

KEEP_MS = DAY_MS
MAX_OPEN = 3


class Downloads:
    def __init__(self, app: App) -> None:
        self._app = app
        self._db = app.db

    def file(self, row: Row) -> Path:
        ext = "zip" if row["kind"] == "zip" else "mp4"
        return self._app.paths.downloads / row["event_id"] / f"{row['id']}.{ext}"

    def _create(
        self, person: Row, kind: str, variant: str, filename: str, assets: list[str], payload: dict[str, Any]
    ) -> Row:
        open_jobs = self._db.value(
            "SELECT COUNT(*) FROM downloads WHERE participant_id = ? AND state = 'preparing'", (person["id"],)
        )
        if open_jobs >= MAX_OPEN:
            raise MementoError(
                "Wait until your other downloads are ready.", code="too_many_downloads", status=429
            )
        download_id = new_id()
        with self._db.write() as conn:
            self._db.insert(
                "downloads",
                {
                    "id": download_id,
                    "event_id": person["event_id"],
                    "participant_id": person["id"],
                    "kind": kind,
                    "variant": variant,
                    "filename": filename,
                    "items": len(assets),
                    "created_at": now_ms(),
                },
            )
            conn.executemany("INSERT INTO download_assets VALUES (?, ?)", [(download_id, a) for a in assets])
            self._app.jobs.add(
                "archive" if kind == "zip" else "clip",
                event_id=person["event_id"],
                payload={"download_id": download_id, **payload},
                max_attempts=1,
            )
        return self.get(person, download_id)

    def check_allowed(self, person: Row, variant: str) -> None:
        policy = self._app.events.policy(person["event_id"])
        if not policy.downloads:
            raise Forbidden("The host has turned off downloads for this event.")
        if variant == "original" and not policy.original_downloads:
            raise Forbidden("Only optimised copies can be downloaded from this event.")

    def request_zip(self, person: Row, asset_ids: list[str], variant: str) -> Row:
        self.check_allowed(person, variant)
        ids = self._app.gallery.authorized(person, asset_ids)
        if not ids:
            raise NotFound("None of the selected items is available.")
        event = self._app.events.get(person["event_id"])
        suffix = "" if variant == "original" else " (optimised)"
        row = self._create(
            person, "zip", variant, safe_filename(f"{event['name']}{suffix}.zip", "memories"), ids, {}
        )
        self._app.audit.record(
            "download.requested",
            actor="participant",
            event_id=person["event_id"],
            participant=person,
            items=len(ids),
            variant=variant,
        )
        return row

    def request_clip(self, person: Row, asset_id: str, start_ms: int, end_ms: int) -> Row:
        self.check_allowed(person, "optimized")
        asset = self._app.gallery.authorize(person, asset_id)
        if asset["kind"] != "video":
            raise MementoError("Clips can only be cut from videos.")
        duration = asset["duration_ms"] or 0
        start_ms, end_ms = max(0, start_ms), min(duration, end_ms)
        if end_ms - start_ms < 500 or end_ms - start_ms > 10 * 60_000:
            raise MementoError("A clip can be between half a second and ten minutes long.")
        stem = Path(asset["original_name"]).stem
        name = safe_filename(f"{stem} {start_ms // 60000:02d}m{start_ms // 1000 % 60:02d}s.mp4", "clip")
        return self._create(
            person, "clip", "optimized", name, [asset_id], {"start_ms": start_ms, "end_ms": end_ms}
        )

    def get(self, person: Row, download_id: str) -> Row:
        row = self._db.one(
            "SELECT * FROM downloads WHERE id = ? AND participant_id = ?", (download_id, person["id"])
        )
        if row is None:
            raise NotFound("This download no longer exists.")
        return self._present(row)

    def _present(self, row: Row) -> Row:
        progress = None
        if row["state"] == "preparing":
            job = self._db.one(
                "SELECT id FROM jobs WHERE kind IN ('archive', 'clip') AND event_id = ? AND json_extract(payload, '$.download_id') = ?",
                (row["event_id"], row["id"]),
            )
            running = next((r for r in self._app.jobs.running() if job and r["id"] == job["id"]), None)
            progress = running["progress"] if running else 0
        return {
            k: row[k]
            for k in (
                "id",
                "kind",
                "variant",
                "state",
                "filename",
                "items",
                "size",
                "error",
                "created_at",
                "expires_at",
            )
        } | {"progress": progress}

    def list(self, person: Row) -> list[Row]:
        rows = self._db.all(
            "SELECT * FROM downloads WHERE participant_id = ? AND state != 'expired' ORDER BY created_at DESC LIMIT 20",
            (person["id"],),
        )
        return [self._present(r) for r in rows]

    def open(self, person: Row, download_id: str) -> tuple[Path, Row]:
        """The finished file, if every item in it is still allowed for this participant at this moment."""
        row = self._db.one(
            "SELECT * FROM downloads WHERE id = ? AND participant_id = ?", (download_id, person["id"])
        )
        if row is None or row["state"] != "ready" or row["expires_at"] <= now_ms():
            raise NotFound("This download is not available any more.")
        self.check_allowed(person, row["variant"])
        assets = self._db.column("SELECT asset_id FROM download_assets WHERE download_id = ?", (download_id,))
        if len(assets) != row["items"] or len(self._app.gallery.authorized(person, assets)) != len(assets):
            self.expire(row)
            raise NotFound("The content of this download has changed. Please prepare it again.")
        path = self.file(row)
        if not path.is_file():
            self.expire(row)
            raise NotFound("This download is not available any more.")
        return path, row

    def expire(self, row: Row) -> None:
        unlink_quietly(self.file(row))
        self._db.update("downloads", row["id"], {"state": "expired"})

    def discard(self, participant_id: str) -> None:
        for row in self._db.all("SELECT * FROM downloads WHERE participant_id = ?", (participant_id,)):
            unlink_quietly(self.file(row))

    def remove(self, person: Row, download_id: str) -> None:
        row = self._db.one(
            "SELECT * FROM downloads WHERE id = ? AND participant_id = ?", (download_id, person["id"])
        )
        if row is None:
            raise NotFound("This download no longer exists.")
        jobs = self._db.column(
            "SELECT id FROM jobs WHERE state IN ('queued', 'running') AND json_extract(payload, '$.download_id') = ?",
            (download_id,),
        )
        if jobs:
            self._app.jobs.cancel(ids=jobs)
        unlink_quietly(self.file(row))
        self._db.execute("DELETE FROM downloads WHERE id = ?", (download_id,))

    def cleanup(self) -> None:
        for row in self._db.all(
            "SELECT * FROM downloads WHERE state = 'ready' AND expires_at <= ?", (now_ms(),)
        ):
            self.expire(row)
        # Copies without metadata that were made for single downloads.
        for path in self._app.paths.downloads.glob("*/single/*"):
            if path.is_file() and time.time() - path.stat().st_mtime > KEEP_MS / 1000:
                unlink_quietly(path)
        self._db.execute(
            "DELETE FROM downloads WHERE state IN ('expired', 'failed') AND created_at < ?",
            (now_ms() - 7 * DAY_MS,),
        )

    # -- building --------------------------------------------------------------------------------

    def shared_file(self, asset: Row, variant: str, strip: bool, scratch: Path) -> tuple[Path | bytes, str]:
        """Content and file name of one item as participants receive it."""
        name = asset["original_name"]
        if variant == "optimized":
            kind = "proxy" if asset["kind"] == "video" else "preview"
            found = self._app.library.rendition(asset["id"], kind)
            if found:
                if kind == "proxy":
                    return found[0], f"{Path(name).stem}.mp4"
                return _preview_jpeg(found[0]), f"{Path(name).stem}.jpg"
        source = self._app.library.resolve(asset["id"])
        if not strip:
            return source, name
        if asset["kind"] == "photo":
            data, ext = metadata.strip_photo(source, name)
            return data, f"{Path(name).stem}{ext}"
        target = scratch / f"{asset['id']}{Path(name).suffix.lower()}"
        video.strip_video(source, target)
        return target, name

    def build_zip(
        self, download_id: str, progress: Callable[[float], None], check: Callable[[], None]
    ) -> None:
        row = self._db.one("SELECT * FROM downloads WHERE id = ?", (download_id,))
        if row is None:
            raise NotFound("This download no longer exists.")
        person = self._app.participants.get(row["participant_id"])
        requested = self._db.column(
            "SELECT asset_id FROM download_assets WHERE download_id = ?", (download_id,)
        )
        ids = self._app.gallery.authorized(person, requested)
        policy = self._app.events.policy(row["event_id"])
        target = self.file(row)
        target.parent.mkdir(parents=True, exist_ok=True)
        totals = self._app.gallery.totals(person, ids)
        ensure_space(target.parent, totals["bytes" if row["variant"] == "original" else "optimized_bytes"])
        part = target.with_suffix(".part")
        included: list[str] = []
        used: set[str] = set()
        try:
            with (
                tempfile.TemporaryDirectory(dir=target.parent) as scratch,
                zipfile.ZipFile(part, "w", zipfile.ZIP_STORED, allowZip64=True) as archive,
            ):
                for index, asset_id in enumerate(ids):
                    check()
                    asset = self._app.library.get(asset_id)
                    try:
                        content, name = self.shared_file(
                            asset, row["variant"], policy.strip_metadata, Path(scratch)
                        )
                    except (MementoError, OSError):
                        continue  # reported through the item count below
                    entry = _unique(name, used)
                    stamp = _zip_time(asset["captured_at"])
                    info = zipfile.ZipInfo(entry, stamp)
                    info.external_attr = 0o644 << 16
                    if isinstance(content, bytes):
                        archive.writestr(info, content)
                    else:
                        info.file_size = content.stat().st_size
                        with content.open("rb") as src, archive.open(info, "w") as dst:
                            while chunk := src.read(1024 * 1024):
                                check()
                                dst.write(chunk)
                        if content.parent == Path(scratch):
                            unlink_quietly(content)
                    included.append(asset_id)
                    progress((index + 1) / len(ids))
            if not included:
                raise MementoError(
                    "None of the originals is reachable at the moment. Ask the host to reconnect the drive."
                )
            part.replace(target)
        finally:
            unlink_quietly(part)
        missing = set(requested) - set(included)
        with self._db.write() as conn:
            conn.executemany(
                "DELETE FROM download_assets WHERE download_id = ? AND asset_id = ?",
                [(download_id, a) for a in missing],
            )
            self._db.update(
                "downloads",
                download_id,
                {
                    "state": "ready",
                    "items": len(included),
                    "size": target.stat().st_size,
                    "expires_at": now_ms() + KEEP_MS,
                    "error": f"{len(missing)} items could not be included." if missing else None,
                },
            )

    def finish_clip(self, download_id: str, size: int) -> None:
        self._db.update(
            "downloads", download_id, {"state": "ready", "size": size, "expires_at": now_ms() + KEEP_MS}
        )

    def fail(self, download_id: str, message: str) -> None:
        self._db.update("downloads", download_id, {"state": "failed", "error": message})


def _preview_jpeg(path: Path) -> bytes:
    """Previews are stored as WebP; downloads use JPEG because every photo app opens it."""
    import io

    from PIL import Image

    buffer = io.BytesIO()
    with Image.open(path) as image:
        image.convert("RGB").save(buffer, "JPEG", quality=88, optimize=True)
    return buffer.getvalue()


def _unique(name: str, used: set[str]) -> str:
    stem, dot, ext = name.rpartition(".")
    candidate, n = name, 1
    while candidate.lower() in used:
        n += 1
        candidate = f"{stem} ({n}){dot}{ext}"
    used.add(candidate.lower())
    return candidate


def _zip_time(stamp: str) -> tuple[int, int, int, int, int, int]:
    from datetime import datetime

    t = datetime.fromisoformat(stamp)
    return (min(2107, max(1980, t.year)), t.month, t.day, t.hour, t.minute, t.second)

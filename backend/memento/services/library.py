"""Media library: ingestion, file resolution, queries and host edits."""

from __future__ import annotations

import hashlib
import json
import os
import threading
from collections.abc import Callable, Iterator
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from ..db import Row, chunked, marks
from ..media import formats
from ..media.images import BLUR_LIMIT
from ..util import (
    DAY_MS,
    MementoError,
    NotFound,
    ensure_space,
    inside,
    new_id,
    now_ms,
    safe_filename,
    unlink_quietly,
)

if TYPE_CHECKING:
    from ..app import App

TRASH_DAYS = 30
Outcome = Literal["added", "duplicate", "known", "unsupported"]


class MissingFile(MementoError):
    status = 410
    code = "missing_file"


#: Width per 100 units of height; items without known dimensions are treated as squares.
SHAPE = (
    "substr(a.captured_at, 1, 10) AS day, "
    "CASE WHEN a.width > 0 AND a.height > 0 THEN MIN(400, MAX(40, a.width * 100 / a.height)) ELSE 100 END AS ratio"
)


def shape_layout(rows: list[Row], *, by_day: bool) -> dict[str, Any]:
    groups: list[dict[str, Any]] = []
    for row in rows:
        day = row["day"] if by_day else None
        if not groups or groups[-1]["day"] != day:
            groups.append({"day": day, "count": 0})
        groups[-1]["count"] += 1
    return {"groups": groups, "ratios": [row["ratio"] for row in rows]}


def is_candidate(path: Path) -> bool:
    name = path.name.lower()
    return (
        not name.startswith("._") and name not in formats.IGNORED_NAMES and formats.lookup(name) is not None
    )


def walk_media(
    paths: list[Path], problems: Callable[[str, str], None], skip: frozenset[Path] = frozenset()
) -> Iterator[Path]:
    """Yield media files below ``paths`` in a stable order; links are followed for files only."""
    for start in paths:
        if start.is_file():
            yield start
            continue
        if not start.is_dir():
            problems(str(start), "The file or folder is not available.")
            continue

        def on_error(error: OSError) -> None:
            problems(str(error.filename), "The folder could not be read.")

        for folder, dirs, files in os.walk(start, onerror=on_error):
            dirs[:] = sorted(
                d
                for d in dirs
                if d.lower() not in formats.IGNORED_DIRS
                and not d.startswith(".")
                and Path(folder) / d not in skip
            )
            for name in sorted(files):
                path = Path(folder) / name
                if is_candidate(path):
                    yield path


class Library:
    def __init__(self, app: App) -> None:
        self._app = app
        self._db = app.db
        self._name_lock = threading.Lock()

    # -- file access -----------------------------------------------------------------------------

    def resolve(self, asset_id: str) -> Path:
        """Location of the original. Raises MissingFile and records it when the file is gone."""
        row = self._db.one("SELECT storage, path FROM asset_files WHERE asset_id = ?", (asset_id,))
        if row is None:
            raise NotFound("This item does not exist.")
        path = (
            inside(self._app.paths.library, row["path"]) if row["storage"] == "managed" else Path(row["path"])
        )
        if not path.is_file():
            if self._db.execute("UPDATE assets SET missing = 1 WHERE id = ? AND missing = 0", (asset_id,)):
                self._app.bus.publish("assets")
            raise MissingFile("The original file is not available. Reconnect the drive or restore the file.")
        return path

    def rendition(self, asset_id: str, kind: str) -> tuple[Path, Row] | None:
        row = self._db.one("SELECT * FROM renditions WHERE asset_id = ? AND kind = ?", (asset_id, kind))
        if row is None:
            return None
        path = inside(self._app.paths.cache, row["path"])
        return (path, row) if path.is_file() else None

    def rendition_target(self, asset: Row, kind: str) -> tuple[Path, str]:
        ext = "mp4" if kind == "proxy" else "webp"
        relative = f"{asset['event_id']}/{asset['id'][:2]}/{asset['id']}-{kind}.{ext}"
        return inside(self._app.paths.cache, relative), relative

    def analysis_source(self, asset: Row) -> Path:
        """Photos are analysed on their preview, which works even while an external drive is unplugged."""
        found = self.rendition(asset["id"], "preview")
        return found[0] if found else self.resolve(asset["id"])

    # -- ingestion -------------------------------------------------------------------------------

    def _known_source(self, event_id: str, path: Path, stat: os.stat_result) -> bool:
        return bool(
            self._db.value(
                "SELECT 1 FROM asset_files f JOIN assets a ON a.id = f.asset_id "
                "WHERE f.source_path = ? AND f.mtime_ns = ? AND a.size = ? AND a.event_id = ?",
                (str(path), stat.st_mtime_ns, stat.st_size, event_id),
            )
        )

    def _managed_target(self, event_id: str, name: str, moment: datetime) -> tuple[Path, str]:
        folder = f"{event_id}/{moment:%Y-%m}"
        base = inside(self._app.paths.library, folder)
        base.mkdir(parents=True, exist_ok=True)
        clean = safe_filename(name)
        stem, dot, ext = clean.rpartition(".")
        candidate, counter = clean, 1
        while (base / candidate).exists():
            counter += 1
            candidate = f"{stem} ({counter}){dot}{ext}"
        return base / candidate, f"{folder}/{candidate}"

    def ingest(
        self,
        event_id: str,
        path: Path,
        *,
        mode: Literal["copy", "reference", "move"],
        source: Literal["host", "watch", "contribution"],
        name: str | None = None,
        contributor: Row | None = None,
        approval: Literal["approved", "pending"] = "approved",
        modified_ms: int | None = None,
        cancelled: Callable[[], bool] = lambda: False,
    ) -> tuple[Outcome, str | None]:
        """Register one file. ``move`` takes ownership of a temporary upload; the others never touch the source."""
        name = name or path.name
        stat = path.stat()
        if mode != "move" and self._known_source(event_id, path, stat):
            return "known", None
        fmt = formats.detect(path, name)
        if fmt is None or stat.st_size == 0:
            return "unsupported", None
        moment = datetime.fromtimestamp(modified_ms / 1000 if modified_ms else stat.st_mtime)
        library = self._app.paths.library
        staged: Path | None = None
        try:
            same_size = self._db.value(
                "SELECT 1 FROM assets WHERE event_id = ? AND size = ? LIMIT 1", (event_id, stat.st_size)
            )
            if mode == "copy" and not same_size:
                # Hash while copying: slow cards are read only once.
                ensure_space(library, stat.st_size)
                folder = inside(library, event_id)
                folder.mkdir(parents=True, exist_ok=True)
                staged = folder / f".{new_id()}.part"
                digest = self._copy(path, staged, cancelled)
            else:
                digest = self._digest(path, cancelled)
            duplicate = self._db.value(
                "SELECT id FROM assets WHERE event_id = ? AND sha256 = ?", (event_id, digest)
            )
            if duplicate:
                return "duplicate", duplicate
            if mode == "copy" and staged is None:
                ensure_space(library, stat.st_size)
                folder = inside(library, event_id)
                folder.mkdir(parents=True, exist_ok=True)
                staged = folder / f".{new_id()}.part"
                self._copy(path, staged, cancelled)
            asset_id = new_id()
            with self._name_lock, self._db.write():
                if mode == "reference":
                    stored = str(path.resolve())
                else:
                    target, stored = self._managed_target(event_id, name, moment)
                    if mode == "move":
                        self._move(path, target)
                    else:
                        assert staged is not None
                        staged.replace(target)
                        staged = None
                    os.utime(target, ns=(stat.st_atime_ns, int(moment.timestamp() * 1e9)))
                try:
                    self._db.insert(
                        "assets",
                        {
                            "id": asset_id,
                            "event_id": event_id,
                            "kind": fmt.kind,
                            "original_name": safe_filename(name),
                            "mime": fmt.mime,
                            "size": stat.st_size,
                            "sha256": digest,
                            "captured_at": moment.isoformat(timespec="seconds"),
                            "added_at": now_ms(),
                            "source": source,
                            "contributor_id": contributor["id"] if contributor else None,
                            "contributor_name": contributor["display_name"] if contributor else None,
                            "approval": approval,
                        },
                    )
                    self._db.insert(
                        "asset_files",
                        {
                            "asset_id": asset_id,
                            "storage": "referenced" if mode == "reference" else "managed",
                            "path": stored,
                            "source_path": str(path) if mode != "move" else None,
                            "mtime_ns": stat.st_mtime_ns,
                            "last_checked_at": now_ms(),
                        },
                    )
                    self._app.jobs.add_for_asset("metadata", {"id": asset_id, "event_id": event_id})
                except BaseException:
                    if mode != "reference":
                        unlink_quietly(target)
                    raise
            return "added", asset_id
        finally:
            unlink_quietly(staged)

    @staticmethod
    def _move(source: Path, target: Path) -> None:
        import shutil

        shutil.move(source, target)

    @staticmethod
    def _digest(path: Path, cancelled: Callable[[], bool]) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            while chunk := handle.read(2 * 1024 * 1024):
                if cancelled():
                    raise InterruptedError
                digest.update(chunk)
        return digest.hexdigest()

    @staticmethod
    def _copy(source: Path, target: Path, cancelled: Callable[[], bool]) -> str:
        digest = hashlib.sha256()
        with source.open("rb") as src, target.open("xb") as dst:
            while chunk := src.read(2 * 1024 * 1024):
                if cancelled():
                    raise InterruptedError
                digest.update(chunk)
                dst.write(chunk)
            dst.flush()
            os.fsync(dst.fileno())
        return digest.hexdigest()

    # -- analysis bookkeeping --------------------------------------------------------------------

    def analysed(self, asset_id: str, stage: str, version: str) -> bool:
        return (
            self._db.value(
                "SELECT version FROM analysis_state WHERE asset_id = ? AND stage = ?", (asset_id, stage)
            )
            == version
        )

    def mark_analysed(self, asset_id: str, stage: str, version: str) -> None:
        self._db.execute(
            "INSERT INTO analysis_state VALUES (?, ?, ?, ?) ON CONFLICT DO UPDATE SET "
            "version = excluded.version, updated_at = excluded.updated_at",
            (asset_id, stage, version, now_ms()),
        )

    def requeue_analysis(self, event_id: str | None, stage: Literal["faces", "scenes"]) -> int:
        """Queue analysis for media that has not been through the current version of ``stage`` yet."""
        from ..jobs.handlers import CLIP_MODEL, FACES_COUNT, FACES_FULL

        done = {"faces": FACES_FULL, "scenes": CLIP_MODEL}[stage]
        if stage == "faces" and event_id and not self._app.events.policy(event_id).face_matching:
            done = FACES_COUNT
        rows = self._db.all(
            "SELECT id, event_id, kind FROM assets a WHERE status = 'ready' AND trashed_at IS NULL "
            "AND (? IS NULL OR event_id = ?) AND NOT EXISTS "
            "(SELECT 1 FROM analysis_state s WHERE s.asset_id = a.id AND s.stage = ? AND s.version = ?)",
            (event_id, event_id, stage, done),
        )
        with self._db.write():
            for row in rows:
                self._app.jobs.add_for_asset("video" if row["kind"] == "video" else stage, row)
        return len(rows)

    # -- queries ---------------------------------------------------------------------------------

    SORTS = {  # noqa: RUF012
        "captured": "a.captured_at DESC, a.id",
        "captured_asc": "a.captured_at, a.id",
        "added": "a.added_at DESC, a.id",
        "name": "a.original_name COLLATE NOCASE, a.id",
        "size": "a.size DESC, a.id",
        "quality": "a.quality DESC, a.id",
    }

    def filters(self, f: dict[str, Any]) -> tuple[str, list[Any]]:
        """Translate validated filter values into a WHERE clause over ``assets a``."""
        where: list[str] = []
        params: list[Any] = []

        def add(clause: str, *values: Any) -> None:
            where.append(clause)
            params.extend(values)

        if f.get("event_id"):
            add("a.event_id = ?", f["event_id"])
        view = f.get("view") or "library"
        add("a.trashed_at IS NOT NULL" if view == "trash" else "a.trashed_at IS NULL")
        if view == "library":
            add("a.approval = 'approved'")
        elif view == "contributions":
            add("a.source = 'contribution'")
        elif view == "pending":
            add("a.approval = 'pending'")
        elif view == "problems":
            add("(a.status = 'error' OR a.missing = 1)")
        elif view == "excluded":
            add("a.excluded = 1")
        elif view == "blurry":
            add("a.kind = 'photo' AND a.sharpness < ?", BLUR_LIMIT)
        elif view == "featured":
            add("a.featured = 1")
        elif view == "unclassified":
            add(
                "a.status = 'ready' AND NOT EXISTS (SELECT 1 FROM asset_categories ac "
                "WHERE ac.asset_id = a.id AND ac.active = 1)"
            )
        elif view == "best":
            add(
                "a.kind = 'photo' AND a.quality >= 0.7 AND NOT EXISTS (SELECT 1 FROM stack_assets sa "
                "WHERE sa.asset_id = a.id AND sa.best = 0)"
            )
        if f.get("ids") is not None:
            add(f"a.id IN ({marks(f['ids'])})", *f["ids"])
        if f.get("kind"):
            add("a.kind = ?", f["kind"])
        if f.get("category_id"):
            add(
                "EXISTS (SELECT 1 FROM asset_categories ac WHERE ac.asset_id = a.id AND ac.category_id = ? AND ac.active = 1)",
                f["category_id"],
            )
        if f.get("collection_id"):
            state = f.get("collection_state") or "approved"
            add(
                "EXISTS (SELECT 1 FROM collection_assets ca WHERE ca.asset_id = a.id AND ca.collection_id = ? AND ca.state = ?)",
                f["collection_id"],
                state,
            )
        if f.get("cluster_id"):
            add(
                "EXISTS (SELECT 1 FROM faces fc WHERE fc.asset_id = a.id AND fc.cluster_id = ? AND fc.ignored = 0)",
                f["cluster_id"],
            )
        if f.get("participant_id"):
            state = f.get("participant_state") or "approved"
            add(
                "EXISTS (SELECT 1 FROM participant_assets pa WHERE pa.asset_id = a.id AND pa.participant_id = ? AND pa.state = ?)",
                f["participant_id"],
                state,
            )
        if f.get("contributor_id"):
            add("a.contributor_id = ?", f["contributor_id"])
        if f.get("tag_id"):
            add("EXISTS (SELECT 1 FROM asset_tags t WHERE t.asset_id = a.id AND t.tag_id = ?)", f["tag_id"])
        if f.get("date_from"):
            add("a.captured_at >= ?", f["date_from"])
        if f.get("date_to"):
            add("a.captured_at < ?", f["date_to"] + "T24")
        if f.get("country"):
            add(
                "EXISTS (SELECT 1 FROM asset_metadata m WHERE m.asset_id = a.id AND m.country = ?)",
                f["country"],
            )
        if f.get("city"):
            add("EXISTS (SELECT 1 FROM asset_metadata m WHERE m.asset_id = a.id AND m.city = ?)", f["city"])
        if f.get("bounds"):
            south, west, north, east = f["bounds"]
            add(
                "EXISTS (SELECT 1 FROM asset_metadata m WHERE m.asset_id = a.id "
                "AND m.latitude BETWEEN ? AND ? AND m.longitude BETWEEN ? AND ?)",
                south,
                north,
                west,
                east,
            )
        people = f.get("people")
        if people == "none":
            add("a.face_count = 0")
        elif people == "any":
            add("a.face_count > 0")
        elif people == "group":
            add("a.face_count >= 3")
        if f.get("text"):
            like = "%" + str(f["text"]).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            add(
                "(a.original_name LIKE ? ESCAPE '\\' OR EXISTS (SELECT 1 FROM asset_metadata m WHERE m.asset_id = a.id "
                "AND (m.city LIKE ? ESCAPE '\\' OR m.country LIKE ? ESCAPE '\\' OR m.camera_model LIKE ? ESCAPE '\\')) "
                "OR EXISTS (SELECT 1 FROM asset_tags t JOIN tags g ON g.id = t.tag_id WHERE t.asset_id = a.id "
                "AND g.name LIKE ? ESCAPE '\\'))",
                *[like] * 5,
            )
        return " AND ".join(where), params

    def layout(self, f: dict[str, Any]) -> dict[str, Any]:
        """Day groups and picture shapes in display order, so that a grid of any size can be laid out at once."""
        where, params = self.filters(f)
        sort = f.get("sort") or "captured"
        rows = self._db.all(
            f"SELECT {SHAPE} FROM assets a WHERE {where} ORDER BY {self.SORTS.get(sort, self.SORTS['captured'])}",
            params,
        )
        return shape_layout(rows, by_day=sort.startswith("captured"))

    ITEM = (
        "a.id, a.event_id, a.kind, a.original_name, a.mime, a.size, a.captured_at, a.added_at, a.width, a.height, "
        "a.duration_ms, a.color, a.status, a.error, a.missing, a.source, a.contributor_name, a.approval, "
        "a.excluded, a.privacy_hold, a.hold_override, a.featured, a.face_count, a.quality, a.trashed_at"
    )

    def page(self, f: dict[str, Any], offset: int, limit: int) -> list[Row]:
        where, params = self.filters(f)
        order = self.SORTS.get(f.get("sort") or "captured", self.SORTS["captured"])
        return self._db.all(
            f"SELECT {self.ITEM} FROM assets a WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?",
            (*params, limit, offset),
        )

    def ids(self, f: dict[str, Any], offset: int = 0, limit: int = 200_000) -> list[str]:
        where, params = self.filters(f)
        order = self.SORTS.get(f.get("sort") or "captured", self.SORTS["captured"])
        return self._db.column(
            f"SELECT a.id FROM assets a WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?",
            (*params, limit, offset),
        )

    def totals(self, f: dict[str, Any]) -> Row:
        where, params = self.filters(f)
        row = self._db.one(
            f"SELECT COUNT(*) AS items, COALESCE(SUM(a.size), 0) AS bytes, "
            f"COALESCE(SUM(a.kind = 'video'), 0) AS videos FROM assets a WHERE {where}",
            params,
        )
        assert row is not None
        return row

    def get(self, asset_id: str) -> Row:
        row = self._db.one("SELECT * FROM assets WHERE id = ?", (asset_id,))
        if row is None:
            raise NotFound("This item does not exist.")
        return row

    def detail(self, asset_id: str) -> Row:
        """Everything the host's inspector shows. File locations are only ever sent to the desktop app."""
        asset = self.get(asset_id)
        asset.pop("sha256")
        asset["file"] = self._db.one(
            "SELECT storage, path, source_path, last_checked_at FROM asset_files WHERE asset_id = ?",
            (asset_id,),
        )
        if asset["file"]["storage"] == "managed":
            asset["file"]["path"] = str(inside(self._app.paths.library, asset["file"]["path"]))
        asset["metadata"] = self._db.one("SELECT * FROM asset_metadata WHERE asset_id = ?", (asset_id,))
        asset["renditions"] = self._db.all(
            "SELECT kind, width, height, size FROM renditions WHERE asset_id = ?", (asset_id,)
        )
        asset["categories"] = self._db.all(
            "SELECT c.id, c.name, ac.score, ac.source FROM asset_categories ac JOIN categories c ON c.id = ac.category_id "
            "WHERE ac.asset_id = ? AND ac.active = 1 ORDER BY ac.score DESC",
            (asset_id,),
        )
        asset["tags"] = self._db.all(
            "SELECT g.id, g.name FROM asset_tags t JOIN tags g ON g.id = t.tag_id WHERE t.asset_id = ? ORDER BY g.name",
            (asset_id,),
        )
        asset["collections"] = self._db.all(
            "SELECT c.id, c.name, c.visibility, ca.state FROM collection_assets ca JOIN collections c ON c.id = ca.collection_id "
            "WHERE ca.asset_id = ? AND ca.state != 'rejected' ORDER BY c.position",
            (asset_id,),
        )
        asset["faces"] = self._db.all(
            "SELECT f.id, f.cluster_id, f.x, f.y, f.w, f.h, f.score, f.quality, f.similarity, f.assigned_by, f.ignored, "
            "f.frame_ms, c.state AS cluster_state, p.id AS participant_id, p.display_name AS participant_name "
            "FROM faces f LEFT JOIN clusters c ON c.id = f.cluster_id "
            "LEFT JOIN participant_clusters pc ON pc.cluster_id = c.id AND pc.state = 'approved' "
            "LEFT JOIN participants p ON p.id = pc.participant_id WHERE f.asset_id = ? ORDER BY f.x",
            (asset_id,),
        )
        asset["participants"] = self._db.all(
            "SELECT p.id, p.display_name, pa.source, pa.state, pa.similarity, pa.decided_by FROM participant_assets pa "
            "JOIN participants p ON p.id = pa.participant_id WHERE pa.asset_id = ? ORDER BY p.display_name",
            (asset_id,),
        )
        asset["appearances"] = self._db.all(
            "SELECT v.start_ms, v.end_ms, v.samples, f.cluster_id, v.face_id FROM video_appearances v "
            "JOIN faces f ON f.id = v.face_id WHERE v.asset_id = ? AND f.ignored = 0 ORDER BY v.start_ms",
            (asset_id,),
        )
        asset["stack"] = self._db.one(
            "SELECT s.id, s.kind, sa.best, (SELECT COUNT(*) FROM stack_assets x WHERE x.stack_id = s.id) AS count "
            "FROM stack_assets sa JOIN stacks s ON s.id = sa.stack_id WHERE sa.asset_id = ?",
            (asset_id,),
        )
        asset["favorites"] = self._db.value("SELECT COUNT(*) FROM favorites WHERE asset_id = ?", (asset_id,))
        asset["audience"] = self._app.gallery.audience(asset)
        asset["blurry"] = asset["sharpness"] is not None and asset["sharpness"] < BLUR_LIMIT
        return asset

    # -- host edits ------------------------------------------------------------------------------

    def update_many(self, ids: list[str], changes: dict[str, Any]) -> int:
        """Bulk edit of simple flags."""
        allowed = {"featured", "excluded", "hold_override", "captured_at"}
        values = {k: v for k, v in changes.items() if k in allowed and v is not None}
        if not values:
            return 0
        if "captured_at" in values:
            try:
                stamp = datetime.fromisoformat(values["captured_at"])
            except ValueError as exc:
                raise MementoError("Enter a valid date and time.") from exc
            values["captured_at"] = stamp.replace(tzinfo=None).isoformat(timespec="seconds")
            values["captured_source"] = "host"
        for flag in ("featured", "excluded", "hold_override"):
            if flag in values:
                values[flag] = int(bool(values[flag]))
        sets = ", ".join(f"{k} = ?" for k in values)
        count = 0
        with self._db.write() as conn:
            for part in chunked(ids):
                count += conn.execute(
                    f"UPDATE assets SET {sets} WHERE id IN ({marks(part)})", (*values.values(), *part)
                ).rowcount
            if {"excluded", "hold_override"} & set(values):
                event_id = self._db.value("SELECT event_id FROM assets WHERE id = ?", (ids[0],))
                self._app.audit.record(
                    "media.visibility_changed",
                    event_id=event_id,
                    sensitive=True,
                    items=count,
                    changes={k: bool(v) for k, v in values.items() if k != "featured"},
                )
        self._app.bus.publish("assets", "collections")
        return count

    def trash(self, ids: list[str], restore: bool = False) -> int:
        count = 0
        with self._db.write() as conn:
            for part in chunked(ids):
                count += conn.execute(
                    f"UPDATE assets SET trashed_at = ? WHERE id IN ({marks(part)})",
                    (None if restore else now_ms(), *part),
                ).rowcount
        self._after_removal(ids)
        return count

    def _after_removal(self, ids: list[str]) -> None:
        events = set()
        for part in chunked(ids):
            events |= set(
                self._db.column(f"SELECT DISTINCT event_id FROM assets WHERE id IN ({marks(part)})", part)
            )
        for event_id in events:
            self._app.people.refresh_counts(event_id)
            self._app.jobs.add_for_event("collections", event_id, delay_ms=1500)
        self._app.bus.publish("assets", "people", "collections", "events")

    def purge(self, ids: list[str]) -> int:
        """Delete items for good. Managed originals are erased, referenced originals are never touched."""
        count = 0
        for part in chunked(ids, 200):
            rows = self._db.all(
                f"SELECT a.id, a.event_id, f.storage, f.path FROM assets a JOIN asset_files f ON f.asset_id = a.id "
                f"WHERE a.id IN ({marks(part)}) AND a.trashed_at IS NOT NULL",
                part,
            )
            files: list[Path] = [
                inside(self._app.paths.library, r["path"]) for r in rows if r["storage"] == "managed"
            ]
            files += [
                inside(self._app.paths.cache, r)
                for r in self._db.column(
                    f"SELECT path FROM renditions WHERE asset_id IN ({marks(part)})", part
                )
            ]
            with self._db.write() as conn:
                for row in rows:
                    conn.execute("DELETE FROM assets WHERE id = ?", (row["id"],))
                by_event: dict[str, int] = {}
                for row in rows:
                    by_event[row["event_id"]] = by_event.get(row["event_id"], 0) + 1
                for event_id, n in by_event.items():
                    self._app.audit.record("media.deleted", event_id=event_id, sensitive=True, items=n)
            for path in files:
                unlink_quietly(path)
            for event_id in by_event:
                self._app.people.after_faces_removed(event_id)
                self._app.search.forget_event(event_id)
            count += len(rows)
        self._app.bus.publish("assets", "people", "collections", "events")
        return count

    def purge_expired_trash(self) -> int:
        ids = self._db.column("SELECT id FROM assets WHERE trashed_at < ?", (now_ms() - TRASH_DAYS * DAY_MS,))
        return self.purge(ids) if ids else 0

    def set_approval(self, ids: list[str], approved: bool) -> int:
        """Decide about contributed media; approval makes it eligible for galleries."""
        state = "approved" if approved else "rejected"
        events: dict[str, int] = {}
        with self._db.write() as conn:
            for part in chunked(ids):
                rows = conn.execute(
                    f"SELECT id, event_id FROM assets WHERE id IN ({marks(part)}) AND source = 'contribution'",
                    part,
                ).fetchall()
                for row in rows:
                    conn.execute("UPDATE assets SET approval = ? WHERE id = ?", (state, row["id"]))
                    events[row["event_id"]] = events.get(row["event_id"], 0) + 1
            for event_id, n in events.items():
                self._app.audit.record(f"contribution.{state}", event_id=event_id, items=n)
        for event_id in events:
            self._app.people.sync_galleries(event_id)
            self._app.jobs.add_for_event("collections", event_id)
        self._app.bus.publish("assets", "events", "collections")
        return sum(events.values())

    def tag(self, ids: list[str], name: str, remove: bool = False) -> None:
        name = " ".join(name.split())[:60]
        if not name:
            raise MementoError("Enter a tag name.")
        with self._db.write() as conn:
            for part in chunked(ids):
                for row in conn.execute(
                    f"SELECT id, event_id FROM assets WHERE id IN ({marks(part)})", part
                ).fetchall():
                    if remove:
                        conn.execute(
                            "DELETE FROM asset_tags WHERE asset_id = ? AND tag_id IN "
                            "(SELECT id FROM tags WHERE event_id = ? AND name = ?)",
                            (row["id"], row["event_id"], name),
                        )
                        continue
                    conn.execute(
                        "INSERT OR IGNORE INTO tags (id, event_id, name) VALUES (?, ?, ?)",
                        (new_id(), row["event_id"], name),
                    )
                    conn.execute(
                        "INSERT OR IGNORE INTO asset_tags SELECT ?, id FROM tags WHERE event_id = ? AND name = ?",
                        (row["id"], row["event_id"], name),
                    )
            conn.execute("DELETE FROM tags WHERE id NOT IN (SELECT tag_id FROM asset_tags)")
        self._app.bus.publish("assets")

    def facets(self, event_id: str | None) -> Row:
        """Values offered by the filter menu, with counts."""
        scope, params = ("AND a.event_id = ?", (event_id,)) if event_id else ("", ())
        live = "a.trashed_at IS NULL AND a.approval = 'approved'"
        return {
            "categories": self._db.all(
                f"SELECT c.id, c.name, COUNT(*) AS count FROM asset_categories ac JOIN categories c ON c.id = ac.category_id "
                f"JOIN assets a ON a.id = ac.asset_id WHERE ac.active = 1 AND {live} {scope} GROUP BY c.id ORDER BY c.position",
                params,
            ),
            "places": self._db.all(
                f"SELECT m.country, m.city, COUNT(*) AS count FROM asset_metadata m JOIN assets a ON a.id = m.asset_id "
                f"WHERE m.country IS NOT NULL AND {live} {scope} GROUP BY m.country, m.city ORDER BY count DESC LIMIT 200",
                params,
            ),
            "tags": self._db.all(
                f"SELECT g.id, g.name, COUNT(*) AS count FROM asset_tags t JOIN tags g ON g.id = t.tag_id "
                f"JOIN assets a ON a.id = t.asset_id WHERE {live} {scope} GROUP BY g.id ORDER BY g.name",
                params,
            ),
            "views": self._db.one(
                f"""SELECT
                    COALESCE(SUM(a.trashed_at IS NULL AND a.approval = 'approved'), 0) AS library,
                    COALESCE(SUM(a.trashed_at IS NULL AND a.approval = 'pending'), 0) AS pending,
                    COALESCE(SUM(a.trashed_at IS NULL AND a.source = 'contribution'), 0) AS contributions,
                    COALESCE(SUM(a.trashed_at IS NULL AND (a.status = 'error' OR a.missing = 1)), 0) AS problems,
                    COALESCE(SUM(a.trashed_at IS NULL AND a.excluded = 1), 0) AS excluded,
                    COALESCE(SUM(a.trashed_at IS NULL AND a.featured = 1), 0) AS featured,
                    COALESCE(SUM(a.trashed_at IS NULL AND a.kind = 'photo' AND a.sharpness < {BLUR_LIMIT}), 0) AS blurry,
                    COALESCE(SUM(a.trashed_at IS NOT NULL), 0) AS trash
                    FROM assets a WHERE 1=1 {scope}""",
                params,
            ),
        }

    def map_points(self, f: dict[str, Any], limit: int = 20_000) -> list[list[Any]]:
        where, params = self.filters(f)
        rows = self._db.all(
            f"SELECT a.id, m.latitude, m.longitude FROM assets a JOIN asset_metadata m ON m.asset_id = a.id "
            f"WHERE m.latitude IS NOT NULL AND {where} ORDER BY a.captured_at DESC LIMIT ?",
            (*params, limit),
        )
        return [[r["id"], round(r["latitude"], 5), round(r["longitude"], 5)] for r in rows]

    # -- duplicates, bursts ----------------------------------------------------------------------

    def stacks(self, event_id: str | None, kind: str | None, offset: int, limit: int) -> Row:
        where, params = ["s.resolved = 0"], []
        if event_id:
            where.append("s.event_id = ?")
            params.append(event_id)
        if kind:
            where.append("s.kind = ?")
            params.append(kind)
        clause = " AND ".join(where)
        live = (
            "(SELECT COUNT(*) FROM stack_assets x JOIN assets a ON a.id = x.asset_id "
            "WHERE x.stack_id = s.id AND a.trashed_at IS NULL) > 1"
        )
        total = self._db.value(f"SELECT COUNT(*) FROM stacks s WHERE {clause} AND {live}", params)
        rows = self._db.all(
            f"SELECT s.id, s.kind, s.event_id FROM stacks s WHERE {clause} AND {live} ORDER BY s.rowid LIMIT ? OFFSET ?",
            (*params, limit, offset),
        )
        for row in rows:
            row["assets"] = self._db.all(
                f"SELECT {self.ITEM}, a.sharpness, sa.best FROM stack_assets sa JOIN assets a ON a.id = sa.asset_id "
                "WHERE sa.stack_id = ? AND a.trashed_at IS NULL ORDER BY sa.best DESC, a.quality DESC",
                (row["id"],),
            )
        return {"total": total, "stacks": rows}

    def resolve_stack(self, stack_id: str, keep: list[str] | None) -> int:
        """Keep the chosen items and move the others to the trash; None keeps everything."""
        members = self._db.column("SELECT asset_id FROM stack_assets WHERE stack_id = ?", (stack_id,))
        if not members:
            raise NotFound("This group no longer exists.")
        self._db.execute("UPDATE stacks SET resolved = 1 WHERE id = ?", (stack_id,))
        if keep is None:
            self._app.bus.publish("assets")
            return 0
        if not set(keep) & set(members):
            raise MementoError("Keep at least one item of the group.")
        return self.trash([m for m in members if m not in set(keep)])

    # -- file health -----------------------------------------------------------------------------

    def check_files(self, event_id: str | None = None) -> Row:
        """Look for originals that disappeared or came back, for example after a drive was reconnected."""
        library = self._app.paths.library
        found, lost = [], []
        for row in self._db.all(
            "SELECT a.id, a.missing, f.storage, f.path FROM assets a JOIN asset_files f ON f.asset_id = a.id "
            "WHERE ? IS NULL OR a.event_id = ?",
            (event_id, event_id),
        ):
            path = library / row["path"] if row["storage"] == "managed" else Path(row["path"])
            present = path.is_file()
            if present and row["missing"]:
                found.append(row["id"])
            elif not present and not row["missing"]:
                lost.append(row["id"])
        with self._db.write() as conn:
            conn.executemany("UPDATE assets SET missing = 0 WHERE id = ?", [(i,) for i in found])
            conn.executemany("UPDATE assets SET missing = 1 WHERE id = ?", [(i,) for i in lost])
        for asset_id in found:
            asset = self.get(asset_id)
            if asset["status"] != "ready":
                self._app.jobs.add_for_asset("metadata", asset)
        if found or lost:
            self._app.bus.publish("assets")
        return {"found": len(found), "missing": len(lost)}

    # -- imports ---------------------------------------------------------------------------------

    def start_import(
        self, event_id: str, paths: list[str], mode: str, source: Literal["host", "watch"] = "host"
    ) -> str:
        event = self._app.events.get(event_id)
        if event["status"] != "active":
            raise MementoError("Restore the event from the archive before adding media.")
        chosen = [Path(p) for p in paths]
        if not chosen or not all(p.is_absolute() for p in chosen):
            raise MementoError("Choose at least one file or folder.")
        for path in chosen:
            resolved = path.resolve()
            for own in (self._app.paths.root.resolve(), self._app.paths.library.resolve()):
                if resolved == own or own in resolved.parents:
                    raise MementoError("Memento’s own data folder cannot be imported.")
        import_id = new_id()
        with self._db.write():
            self._db.insert(
                "imports",
                {
                    "id": import_id,
                    "event_id": event_id,
                    "source": source,
                    "mode": mode,
                    "paths": json.dumps([str(p) for p in chosen]),
                    "created_at": now_ms(),
                },
            )
            self._app.jobs.add("import", event_id=event_id, payload={"import_id": import_id})
        self._app.bus.publish("imports")
        return import_id

    def imports(self, event_id: str | None, limit: int = 50) -> list[Row]:
        rows = self._db.all(
            "SELECT i.*, e.name AS event_name, (SELECT COUNT(*) FROM import_issues x WHERE x.import_id = i.id) AS issues "
            "FROM imports i JOIN events e ON e.id = i.event_id WHERE ? IS NULL OR i.event_id = ? "
            "ORDER BY i.created_at DESC LIMIT ?",
            (event_id, event_id, limit),
        )
        for row in rows:
            row["paths"] = json.loads(row["paths"])
        return rows

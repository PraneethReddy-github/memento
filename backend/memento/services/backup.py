"""Encrypted backups, staged restoration and plain event exports."""

from __future__ import annotations

import base64
import json
import os
import shutil
import sqlite3
import struct
import tempfile
import zipfile
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, BinaryIO

from .. import __version__, crypto
from ..db import Database
from ..util import MementoError, ensure_space, inside, now_ms, safe_filename, unlink_quietly

if TYPE_CHECKING:
    from ..app import App
    from ..paths import DataPaths

FORMAT = 1
_CHUNK = 4 * 1024 * 1024


class BackupError(MementoError):
    code = "backup_error"


def _encrypt_stream(key: bytes, src: BinaryIO, dst: BinaryIO) -> None:
    """Encrypted in chunks. Index and end marker are authenticated, so truncation and reordering are detected."""
    index = 0
    chunk = src.read(_CHUNK)
    while True:
        following = src.read(_CHUNK)
        sealed = crypto.encrypt(key, chunk, f"backup:{index}:{0 if following else 1}")
        dst.write(struct.pack(">I", len(sealed)))
        dst.write(sealed)
        if not following:
            return
        chunk, index = following, index + 1


def _decrypt_stream(key: bytes, src: BinaryIO, dst: BinaryIO) -> None:
    index = 0
    header = src.read(4)
    while header:
        size = struct.unpack(">I", header)[0]
        if size > _CHUNK + 64:
            raise BackupError("The backup file is damaged.")
        sealed = src.read(size)
        header = src.read(4)
        dst.write(crypto.decrypt(key, sealed, f"backup:{index}:{0 if header else 1}"))
        index += 1
    if not index:
        raise BackupError("The backup file is damaged.")


class Backups:
    def __init__(self, app: App) -> None:
        self._app = app
        self._db = app.db

    # -- creating --------------------------------------------------------------------------------

    def estimate(self) -> dict[str, int]:
        media = self._db.value(
            "SELECT COALESCE(SUM(a.size), 0) FROM assets a JOIN asset_files f ON f.asset_id = a.id WHERE f.storage = 'managed'"
        )
        return {"database": self._app.paths.db.stat().st_size, "media": media}

    def create(
        self,
        target: Path,
        passphrase: str,
        include_media: bool,
        progress: Callable[[float], None],
        check: Callable[[], None],
    ) -> int:
        size = self.estimate()
        ensure_space(target.parent, size["database"] * 2 + (size["media"] if include_media else 0))
        salt = os.urandom(16)
        key = crypto.passphrase_key(passphrase, salt)
        part = target.with_name(target.name + ".part")
        try:
            with (
                tempfile.TemporaryDirectory(dir=self._app.paths.root) as scratch,
                zipfile.ZipFile(part, "w", zipfile.ZIP_STORED, allowZip64=True) as archive,
            ):
                snapshot = Path(scratch) / "memento.db"
                # VACUUM INTO produces a consistent copy while the app keeps working.
                self._db.conn.execute("VACUUM INTO ?", (str(snapshot),))
                manifest = {
                    "format": FORMAT,
                    "app_version": __version__,
                    "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                    "salt": base64.b64encode(salt).decode(),
                    "master_key": base64.b64encode(
                        crypto.encrypt(key, self._app.keyring.export_master(), "backup:master")
                    ).decode(),
                    "includes_media": include_media,
                }
                archive.writestr("manifest.json", json.dumps(manifest, indent=2))
                with snapshot.open("rb") as src, archive.open("memento.db.enc", "w", force_zip64=True) as dst:
                    _encrypt_stream(key, src, dst)  # type: ignore[arg-type]
                for path in sorted(self._app.paths.secure.rglob("*.enc")):
                    archive.write(path, f"secure/{path.relative_to(self._app.paths.secure).as_posix()}")
                if include_media:
                    rows = self._db.column("SELECT path FROM asset_files WHERE storage = 'managed'")
                    for index, relative in enumerate(rows):
                        check()
                        source = inside(self._app.paths.library, relative)
                        if source.is_file():
                            archive.write(source, f"library/{relative}")
                        progress((index + 1) / len(rows))
            part.replace(target)
        finally:
            unlink_quietly(part)
        self._app.settings.put_raw(
            "last_backup", json.dumps({"at": now_ms(), "path": str(target), "media": include_media})
        )
        self._app.audit.record("backup.created", sensitive=True, media=include_media)
        return target.stat().st_size

    # -- restoring -------------------------------------------------------------------------------

    def inspect(self, source: Path) -> dict[str, Any]:
        try:
            with zipfile.ZipFile(source) as archive:
                manifest = json.loads(archive.read("manifest.json"))
        except (OSError, KeyError, zipfile.BadZipFile, ValueError) as exc:
            raise BackupError("This file is not a Memento backup, or it is damaged.") from exc
        if manifest.get("format") != FORMAT:
            raise BackupError("This backup was made by a newer version of Memento.")
        return {k: manifest[k] for k in ("app_version", "created_at", "includes_media")}

    def stage_restore(self, source: Path, passphrase: str) -> None:
        """Verify and unpack a backup next to the live data. It replaces the live data at the next start."""
        self.inspect(source)
        paths = self._app.paths
        staged = paths.staged_restore
        shutil.rmtree(staged, ignore_errors=True)
        ensure_space(paths.root, source.stat().st_size)
        work = paths.root / "restore-work"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir()
        try:
            with zipfile.ZipFile(source) as archive:
                manifest = json.loads(archive.read("manifest.json"))
                key = crypto.passphrase_key(passphrase, base64.b64decode(manifest["salt"]))
                try:
                    master = crypto.decrypt(key, base64.b64decode(manifest["master_key"]), "backup:master")
                except MementoError as exc:
                    raise BackupError("The passphrase is not correct.", code="wrong_passphrase") from exc
                with archive.open("memento.db.enc") as src, (work / "memento.db").open("wb") as dst:
                    _decrypt_stream(key, src, dst)  # type: ignore[arg-type]
                for item in archive.infolist():
                    root = item.filename.partition("/")[0]
                    if root not in ("secure", "library") or item.is_dir():
                        continue
                    target = inside(work, item.filename)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(item) as src, target.open("wb") as dst:
                        shutil.copyfileobj(src, dst, 1024 * 1024)
            self._rewrap(work / "memento.db", crypto.Keyring(master, "file"))
            work.replace(staged)
        except (zipfile.BadZipFile, sqlite3.Error, KeyError, OSError) as exc:
            raise BackupError(f"The backup could not be restored ({exc}).") from exc
        finally:
            shutil.rmtree(work, ignore_errors=True)
        self._app.audit.record("backup.restore_staged", sensitive=True)

    def _rewrap(self, path: Path, old: crypto.Keyring) -> None:
        """Encrypt the restored keys with this computer's master key."""
        db = Database(path)
        new = self._app.keyring
        try:
            db.migrate()
            if not db.integrity_check():
                raise BackupError("The database inside the backup is damaged.")
            with db.write() as conn:
                for row in db.all("SELECT id, wrapped_key FROM events"):
                    raw = old.event_key(row["id"], row["wrapped_key"])
                    wrapped = crypto.encrypt(new._wrap, raw, f"event:{row['id']}")
                    conn.execute("UPDATE events SET wrapped_key = ? WHERE id = ?", (wrapped, row["id"]))
                for row in db.all("SELECT id, token_sealed FROM invitations WHERE token_sealed IS NOT NULL"):
                    context = f"invitation:{row['id']}"
                    sealed = new.seal(old.open(row["token_sealed"], context), context)
                    conn.execute("UPDATE invitations SET token_sealed = ? WHERE id = ?", (sealed, row["id"]))
                conn.execute("DELETE FROM settings WHERE key IN ('tunnel_token', 'key_fingerprint')")
                # Everyone signs in again after a restore; previews are rebuilt from the originals.
                conn.execute("DELETE FROM sessions")
                conn.execute("DELETE FROM downloads")
                conn.execute("DELETE FROM uploads WHERE state != 'accepted'")
                conn.execute("DELETE FROM renditions")
                conn.execute("DELETE FROM jobs WHERE state IN ('queued', 'running', 'paused')")
                conn.execute(
                    "INSERT OR REPLACE INTO settings VALUES ('rebuild_previews', '1', ?)", (now_ms(),)
                )
            db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            db.close()

    # -- exporting an event ----------------------------------------------------------------------

    def export_event(
        self, event_id: str, destination: Path, progress: Callable[[float], None], check: Callable[[], None]
    ) -> dict[str, Any]:
        """Copy originals and a readable description. Face data and access secrets are never exported."""
        event = self._app.events.get(event_id)
        rows = self._db.all(
            "SELECT a.*, m.city, m.country, m.latitude, m.longitude FROM assets a LEFT JOIN asset_metadata m ON m.asset_id = a.id "
            "WHERE a.event_id = ? AND a.trashed_at IS NULL AND a.approval = 'approved' ORDER BY a.captured_at",
            (event_id,),
        )
        folder = destination / safe_filename(event["name"], "event")
        counter = 1
        while folder.exists():
            counter += 1
            folder = destination / f"{safe_filename(event['name'], 'event')} ({counter})"
        ensure_space(destination, sum(r["size"] for r in rows))
        folder.mkdir(parents=True)
        items, missing = [], []
        for index, asset in enumerate(rows):
            check()
            day = folder / asset["captured_at"][:10]
            day.mkdir(exist_ok=True)
            target = day / asset["original_name"]
            n = 1
            while target.exists():
                n += 1
                target = (
                    day / f"{Path(asset['original_name']).stem} ({n}){Path(asset['original_name']).suffix}"
                )
            try:
                shutil.copy2(self._app.library.resolve(asset["id"]), target)
            except (MementoError, OSError):
                missing.append(asset["original_name"])
                continue
            items.append(
                {
                    "file": target.relative_to(folder).as_posix(),
                    "captured_at": asset["captured_at"],
                    "kind": asset["kind"],
                    "place": ", ".join(filter(None, (asset["city"], asset["country"]))) or None,
                    "contributed_by": asset["contributor_name"],
                    "featured": bool(asset["featured"]),
                    "categories": self._db.column(
                        "SELECT c.name FROM asset_categories ac JOIN categories c ON c.id = ac.category_id WHERE ac.asset_id = ? AND ac.active = 1",
                        (asset["id"],),
                    ),
                    "collections": self._db.column(
                        "SELECT c.name FROM collection_assets ca JOIN collections c ON c.id = ca.collection_id WHERE ca.asset_id = ? AND ca.state = 'approved'",
                        (asset["id"],),
                    ),
                }
            )
            progress((index + 1) / len(rows))
        summary = {
            **{k: event[k] for k in ("name", "description", "theme", "location", "start_date", "end_date")},
            "exported_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "items": items,
            "missing": missing,
        }
        (folder / "event.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), "utf-8")
        self._app.audit.record("event.exported", event_id=event_id, sensitive=True, items=len(items))
        return {"folder": str(folder), "items": len(items), "missing": len(missing)}


def apply_staged_restore(paths: DataPaths) -> bool:
    """Swap in a staged backup before the database is opened. The previous data is kept in its own folder."""
    staged = paths.staged_restore
    if not (staged / "memento.db").is_file():
        return False
    keep = paths.root / f"before-restore-{datetime.now():%Y%m%d-%H%M%S}"
    keep.mkdir()
    for name in ("memento.db", "memento.db-wal", "memento.db-shm"):
        if (paths.root / name).exists():
            (paths.root / name).replace(keep / name)
    if paths.secure.exists():
        (keep / "secure").mkdir()
        for path in paths.secure.iterdir():
            # The key of this computer stays, whether locked by a password, a keychain or kept in a file.
            if path.name not in ("master.json", "master.key", "master.safe"):
                path.replace(keep / "secure" / path.name)
    paths.secure.mkdir(exist_ok=True)
    if (staged / "secure").is_dir():
        for path in (staged / "secure").iterdir():
            path.replace(paths.secure / path.name)
    if (staged / "library").is_dir():
        paths.library.mkdir(parents=True, exist_ok=True)
        for source in (staged / "library").rglob("*"):
            if not source.is_file():
                continue
            target = paths.library / source.relative_to(staged / "library")
            if target.exists():
                continue  # originals are never overwritten
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(source, target)
    (staged / "memento.db").replace(paths.db)
    shutil.rmtree(staged, ignore_errors=True)
    shutil.rmtree(paths.cache, ignore_errors=True)
    return True

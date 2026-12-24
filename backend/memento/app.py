"""Wires all services together and owns their start and stop order."""

from __future__ import annotations

import json
import logging
import secrets
import threading
from pathlib import Path

from .bus import Bus
from .crypto import Keyring
from .db import Database, Row
from .jobs import handlers  # noqa: F401 - registers the job handlers
from .jobs.queue import JobQueue
from .ml.models import ModelStore
from .paths import DataPaths
from .services.audit import Audit
from .services.backup import Backups, apply_staged_restore
from .services.collections import Categories, Collections, Similar
from .services.downloads import Downloads
from .services.events import Events
from .services.gallery import Gallery
from .services.hosting import Hosting
from .services.library import Library
from .services.participants import Participants
from .services.people import People
from .services.retention import Housekeeping
from .services.search import Search
from .services.uploads import Uploads
from .settings import SettingsStore
from .util import InstanceLock, MementoError, unlink_quietly

log = logging.getLogger("memento")


class WrongKey(MementoError):
    status = 500
    code = "wrong_key"


class App:
    def __init__(
        self,
        root: Path,
        *,
        master_key: bytes | None = None,
        key_protection: str = "keychain",
        models: Path | None = None,
        portal_dist: Path | None = None,
        folders: list[Path] | None = None,
    ) -> None:
        self.paths = DataPaths(root, models_override=models)
        self.portal_dist = portal_dist
        #: In a container: the only folders outside the data folder the host may use. None on a desktop.
        self.folders = folders
        self.stopping = False
        self.paths.create()
        self._lock = InstanceLock(root / "memento.lock")
        try:
            self._open(master_key, key_protection)
        except BaseException:
            self._lock.release()
            raise

    def _open(self, master_key: bytes | None, key_protection: str) -> None:
        self.restored = apply_staged_restore(self.paths)
        self.keyring = Keyring.load(self.paths.secure, master_key, key_protection)
        self.db = Database(self.paths.db)
        self.db.migrate()
        self.settings = SettingsStore(self.db)
        self._check_key()
        library = self.settings.current.library.path
        self.paths.library_override = Path(library) if library else None
        self.bus = Bus()
        self.audit = Audit(self.db)
        self.models = ModelStore(self.paths.models)
        self.jobs = JobQueue(self)
        self.events = Events(self)
        self.library = Library(self)
        self.people = People(self)
        self.participants = Participants(self)
        self.categories = Categories(self)
        self.collections = Collections(self)
        self.similar = Similar(self)
        self.search = Search(self)
        self.gallery = Gallery(self)
        self.downloads = Downloads(self)
        self.uploads = Uploads(self)
        self.backups = Backups(self)
        self.hosting = Hosting(self)
        self.housekeeping = Housekeeping(self)
        self._secrets: dict[str, str] = {}
        self._secrets_lock = threading.Lock()
        self.categories.seed()

    def _check_key(self) -> None:
        """Refuse to run with a foreign key: new data would become unreadable together with the old."""
        stored = self.settings.get_raw("key_fingerprint")
        if stored is None:
            self.settings.put_raw("key_fingerprint", json.dumps(self.keyring.fingerprint))
        elif json.loads(stored) != self.keyring.fingerprint:
            self.db.close()
            raise WrongKey(
                "This library was encrypted with a different key. Restore the original keychain entry or a backup."
            )

    def start(self) -> None:
        if self.settings.get_raw("rebuild_previews"):
            with self.db.write():
                for row in self.db.all("SELECT id, event_id FROM assets WHERE trashed_at IS NULL"):
                    self.jobs.add_for_asset("renditions", row)
                self.settings.delete_raw("rebuild_previews")
        # Half-written copies from a crash; their jobs start over.
        for folder in (self.paths.library, self.paths.downloads):
            for leftover in folder.glob("*/*.part"):
                unlink_quietly(leftover)
        self.jobs.start()
        self.housekeeping.start()

    def folder(self, value: str | Path) -> Path:
        """A file or folder chosen by the host."""
        path = Path(value)
        if not path.is_absolute():
            raise MementoError("Choose a folder on this computer.")
        if self.folders is not None:
            real = path.resolve()
            if not any(real == own or own in real.parents for own in (f.resolve() for f in self.folders)):
                raise MementoError("Choose one of the folders shared with Memento.")
        return path

    def stop(self) -> None:
        if self.stopping:
            return
        self.stopping = True
        self.hosting.stop(record=False)
        self.housekeeping.stop()
        self.jobs.stop()
        self.db.close()
        self._lock.release()

    # -- secrets handed to jobs without writing them to the database -----------------------------

    def keep_secret(self, value: str) -> str:
        handle = secrets.token_hex(8)
        with self._secrets_lock:
            self._secrets[handle] = value
        return handle

    def take_secret(self, handle: str) -> str | None:
        with self._secrets_lock:
            return self._secrets.pop(handle, None)

    def on_job_failed(self, job: Row, error: str) -> None:
        """Keep dependent records consistent when a job ends in an unexpected error."""
        payload = json.loads(job["payload"])
        if job["kind"] in ("archive", "clip") and "download_id" in payload:
            self.downloads.fail(payload["download_id"], error)
        elif job["kind"] in ("metadata", "renditions") and job["asset_id"]:
            self.db.execute(
                "UPDATE assets SET status = 'error', error = ? WHERE id = ? AND status != 'ready'",
                (error, job["asset_id"]),
            )
        self.bus.publish("jobs", "assets")

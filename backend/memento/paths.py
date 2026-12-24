"""Directory layout of a Memento data folder."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(slots=True)
class DataPaths:
    root: Path
    library_override: Path | None = None
    models_override: Path | None = None

    @property
    def db(self) -> Path:
        return self.root / "memento.db"

    @property
    def library(self) -> Path:
        """Managed originals. The host may move this to another drive."""
        return self.library_override or self.root / "library"

    @property
    def cache(self) -> Path:
        """Thumbnails, previews and proxies; everything here can be regenerated."""
        return self.root / "cache"

    @property
    def models(self) -> Path:
        return self.models_override or self.root / "models"

    @property
    def uploads(self) -> Path:
        return self.root / "uploads"

    @property
    def downloads(self) -> Path:
        return self.root / "downloads"

    @property
    def secure(self) -> Path:
        """Encrypted reference images and, without an OS keychain, the master key."""
        return self.root / "secure"

    @property
    def bin(self) -> Path:
        return self.root / "bin"

    @property
    def logs(self) -> Path:
        return self.root / "logs"

    @property
    def staged_restore(self) -> Path:
        return self.root / "restore-pending"

    def create(self) -> None:
        for path in (
            self.root,
            self.cache,
            self.models,
            self.uploads,
            self.downloads,
            self.secure,
            self.logs,
        ):
            path.mkdir(parents=True, exist_ok=True)
        if os.name == "posix":
            for path in (self.root, self.secure, self.uploads, self.downloads):
                path.chmod(0o700)

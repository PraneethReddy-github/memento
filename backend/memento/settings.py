"""Validated application settings and per-event policies."""

from __future__ import annotations

import ipaddress
import json
import re
import threading
from typing import TYPE_CHECKING, Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .jobs.workers import default_cpu_workers
from .util import MementoError, now_ms

if TYPE_CHECKING:
    from .db import Database


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Appearance(Model):
    theme: Literal["system", "light", "dark"] = "system"
    accent: Literal["safelight", "amber", "moss", "teal", "cobalt", "plum", "graphite"] = "safelight"
    reduce_motion: bool = False


class Library(Model):
    #: Folder for managed originals; None keeps them inside the data folder.
    path: str | None = None
    default_mode: Literal["copy", "reference"] = "copy"


class Processing(Model):
    cpu_workers: Annotated[int, Field(ge=1, le=16)] = Field(default_factory=default_cpu_workers)
    analysis_threads: Annotated[int, Field(ge=1, le=32)] = Field(default_factory=default_cpu_workers)
    cpu_percent: Annotated[int, Field(ge=10, le=100)] = 100
    memory_mb: Annotated[int, Field(ge=768, le=32768)] = 2048
    low_priority: bool = True
    hardware_acceleration: bool = False
    faces: bool = True
    scenes: bool = True
    videos: bool = True
    similar: bool = True
    places: bool = True
    video_interval_ms: Annotated[int, Field(ge=500, le=30_000)] = 2000
    proxy_policy: Literal["needed", "always", "never"] = "needed"
    proxy_edge: Literal[854, 1280, 1920] = 1280


class Hosting(Model):
    mode: Literal["lan", "tunnel", "custom"] = "lan"
    port: Annotated[int, Field(ge=1024, le=65535)] = 8420
    #: Preferred LAN address; None picks the address of the default route. In a container it has to be entered.
    lan_address: str | None = None
    lan_https: bool = False
    tunnel: Literal["quick", "named", "tailscale"] = "quick"
    tunnel_hostname: str | None = None
    #: With Tailscale: an address that redirects to the real one and is used in invitations instead.
    link_address: str | None = None
    custom_url: str | None = None
    #: Custom mode: listen on all interfaces because the reverse proxy runs on another computer.
    custom_bind_all: bool = False
    trusted_proxies: list[str] = Field(default_factory=lambda: ["127.0.0.1", "::1"])
    bandwidth_mbps: Annotated[float, Field(ge=0, le=10_000)] = 0
    max_connections: Annotated[int, Field(ge=4, le=2000)] = 200
    keep_awake: bool = True

    @field_validator("custom_url", "link_address")
    @classmethod
    def _https_only(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        value = value.strip().rstrip("/")
        if not re.fullmatch(r"https://[A-Za-z0-9.-]+(:\d{1,5})?", value):
            raise ValueError("Enter an address such as https://photos.example.com, without a path.")
        return value.lower()

    @field_validator("lan_address")
    @classmethod
    def _address(cls, value: str | None) -> str | None:
        value = (value or "").strip().lower()
        if value and not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?", value):
            raise ValueError("Enter an address such as 192.168.1.20 or laptop.local, without http and port.")
        return value or None

    @field_validator("tunnel_hostname")
    @classmethod
    def _hostname(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        value = value.strip().lower().removeprefix("https://").rstrip("/")
        if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", value):
            raise ValueError("Enter the public hostname of the tunnel, for example photos.example.com.")
        return value

    @field_validator("trusted_proxies")
    @classmethod
    def _networks(cls, value: list[str]) -> list[str]:
        out = []
        for item in value:
            network = ipaddress.ip_network(item.strip(), strict=False)
            if network.prefixlen == 0:
                raise ValueError("Trusting every address would let visitors forge their identity.")
            out.append(str(network))
        return out


class Privacy(Model):
    session_days: Annotated[int, Field(ge=1, le=365)] = 30
    audit_days: Annotated[int, Field(ge=7, le=3650)] = 365
    #: Map tiles from the internet reveal roughly where photos were taken, so they are opt-in.
    online_map: bool = False
    map_tiles_url: str = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"

    @field_validator("map_tiles_url")
    @classmethod
    def _tiles(cls, value: str) -> str:
        if not re.fullmatch(r"https://[A-Za-z0-9.-]+/[\w./{}@?=&-]*", value):
            raise ValueError("The map address must start with https:// and contain {z}, {x} and {y}.")
        if not all(part in value for part in ("{z}", "{x}", "{y}")):
            raise ValueError("The map address must contain {z}, {x} and {y}.")
        return value


class AppSettings(Model):
    setup_complete: bool = False
    paused: bool = False
    appearance: Appearance = Field(default_factory=Appearance)
    library: Library = Field(default_factory=Library)
    processing: Processing = Field(default_factory=Processing)
    hosting: Hosting = Field(default_factory=Hosting)
    privacy: Privacy = Field(default_factory=Privacy)


class EventPolicy(Model):
    """Everything that decides what participants of one event may see or do."""

    # Face matching. Off until the host confirms that the people involved were informed.
    face_matching: bool = False
    #: ``host``: every link between a participant and a person needs confirmation by the host.
    #: ``invited``: participants who used a personal invitation are linked automatically on a strong match.
    link_policy: Literal["host", "invited"] = "host"
    #: ``auto``: photos of a confirmed person appear at once when the match is strong. ``review``: never.
    media_policy: Literal["auto", "review"] = "auto"
    match_threshold: Annotated[float, Field(ge=0.45, le=0.9)] = 0.55
    review_threshold: Annotated[float, Field(ge=0.3, le=0.9)] = 0.42
    grouping_threshold: Annotated[float, Field(ge=0.4, le=0.9)] = 0.5
    #: Hide media that shows someone who opted out from everybody else.
    protect_opted_out: bool = True

    # Shared collections
    auto_publish: bool = False

    # Contributions
    contributions: bool = False
    contribution_approval: bool = True
    max_file_mb: Annotated[int, Field(ge=1, le=51_200)] = 2048
    participant_quota_mb: Annotated[int, Field(ge=1, le=1_048_576)] = 10_240

    # Downloads
    downloads: bool = True
    original_downloads: bool = True
    strip_metadata: bool = True

    # Lifetime
    access_expires_at: int | None = None
    #: Delete face data this many days after the event ends or is archived; None keeps it.
    biometric_days: Annotated[int, Field(ge=0, le=3650)] | None = 90
    keep_reference_images: bool = False

    #: Extra text from the host shown together with the privacy notice.
    host_notice: Annotated[str, Field(max_length=2000)] = ""
    contact: Annotated[str, Field(max_length=200)] = ""

    @model_validator(mode="after")
    def _ordered(self) -> EventPolicy:
        if self.review_threshold > self.match_threshold:
            raise ValueError("The review threshold cannot be higher than the automatic threshold.")
        return self


def merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in patch.items():
        out[key] = (
            merge(out[key], value) if isinstance(value, dict) and isinstance(out.get(key), dict) else value
        )
    return out


class SettingsStore:
    def __init__(self, db: Database) -> None:
        self._db = db
        self._lock = threading.Lock()
        self._current = self._load()

    def _load(self) -> AppSettings:
        raw = self._db.value("SELECT value FROM settings WHERE key = 'app'")
        if not raw:
            return AppSettings()
        stored = json.loads(raw)
        try:
            return AppSettings.model_validate(stored)
        except ValueError:
            # Keep every section that is still valid instead of losing all preferences.
            result = AppSettings()
            for key, value in stored.items():
                try:
                    result = AppSettings.model_validate({**result.model_dump(), key: value})
                except ValueError:
                    continue
            return result

    @property
    def current(self) -> AppSettings:
        return self._current

    def patch(self, patch: dict[str, Any]) -> AppSettings:
        with self._lock:
            try:
                updated = AppSettings.model_validate(merge(self._current.model_dump(), patch))
            except ValueError as exc:
                raise MementoError(validation_message(exc)) from exc
            self.put_raw("app", updated.model_dump_json())
            self._current = updated
            return updated

    def put_raw(self, key: str, value: str) -> None:
        self._db.execute(
            "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
            (key, value, now_ms()),
        )

    def get_raw(self, key: str) -> str | None:
        return self._db.value("SELECT value FROM settings WHERE key = ?", (key,))

    def delete_raw(self, key: str) -> None:
        self._db.execute("DELETE FROM settings WHERE key = ?", (key,))


def validation_message(exc: ValueError) -> str:
    errors = getattr(exc, "errors", None)
    if callable(errors):
        parts = []
        for item in errors():
            message = str(item["msg"]).removeprefix("Value error, ")
            field = ".".join(str(p) for p in item["loc"])
            parts.append(message if message.endswith(".") else f"{field}: {message}")
        return " ".join(parts)
    return str(exc)

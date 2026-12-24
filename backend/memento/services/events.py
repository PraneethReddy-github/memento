"""Events: the isolation boundary for media, people, participants and keys."""

from __future__ import annotations

import json
import shutil
from builtins import list as List
from datetime import date
from typing import TYPE_CHECKING, Any

from ..db import Row
from ..settings import EventPolicy, merge, validation_message
from ..util import MementoError, NotFound, new_id, now_ms

if TYPE_CHECKING:
    from ..app import App


def _is_date(value: str) -> bool:
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


_FIELDS = ("name", "description", "theme", "location", "start_date", "end_date")

DEFAULT_COLLECTIONS = (
    ("Landscapes", "landscapes", ["landscapes", "nature", "sunsets", "water"]),
    ("Wildlife", "wildlife", ["wildlife"]),
    ("Places", "places", ["architecture", "cityscapes", "night"]),
)


class Events:
    def __init__(self, app: App) -> None:
        self._app = app
        self._db = app.db

    def get(self, event_id: str) -> Row:
        row = self._db.one("SELECT * FROM events WHERE id = ?", (event_id,))
        if row is None:
            raise NotFound("This event does not exist.")
        return row

    def policy(self, event_id: str) -> EventPolicy:
        raw = self._db.value("SELECT policy FROM events WHERE id = ?", (event_id,))
        if raw is None:
            raise NotFound("This event does not exist.")
        return EventPolicy.model_validate_json(raw)

    def key(self, event_id: str) -> bytes:
        return self._app.keyring.event_key(event_id, self.get(event_id)["wrapped_key"])

    @staticmethod
    def _clean(values: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for field in _FIELDS:
            if field not in values:
                continue
            value = values[field]
            if field.endswith("_date"):
                if value and not _is_date(value):
                    raise MementoError("Dates must look like 2026-07-31.")
                out[field] = value or None
            else:
                out[field] = str(value or "").strip()
        if "name" in out and not 1 <= len(out["name"]) <= 120:
            raise MementoError("Give the event a name of up to 120 characters.")
        return out

    def create(self, values: dict[str, Any]) -> Row:
        data = self._clean({"name": "", **values})
        if data.get("start_date") and data.get("end_date") and data["end_date"] < data["start_date"]:
            raise MementoError("The event cannot end before it starts.")
        event_id, now = new_id(), now_ms()
        with self._db.write():
            self._db.insert(
                "events",
                {
                    "id": event_id,
                    **data,
                    "policy": EventPolicy().model_dump_json(),
                    "wrapped_key": self._app.keyring.new_event_key(event_id),
                    "created_at": now,
                    "updated_at": now,
                },
            )
            for position, (name, section, keys) in enumerate(DEFAULT_COLLECTIONS):
                self._db.insert(
                    "collections",
                    {
                        "id": new_id(),
                        "event_id": event_id,
                        "name": name,
                        "kind": "smart",
                        "section": section,
                        "rules": json.dumps({"categories": keys, "people": "none"}),
                        "position": position,
                        "created_at": now,
                        "updated_at": now,
                    },
                )
            self._app.audit.record("event.created", event_id=event_id)
        self._app.bus.publish("events")
        return self.get(event_id)

    def update(self, event_id: str, values: dict[str, Any]) -> Row:
        event = self.get(event_id)
        data = self._clean(values)
        merged = {**event, **data}
        if merged["start_date"] and merged["end_date"] and merged["end_date"] < merged["start_date"]:
            raise MementoError("The event cannot end before it starts.")
        if "cover_asset_id" in values:
            cover = values["cover_asset_id"]
            if cover and not self._db.value(
                "SELECT 1 FROM assets WHERE id = ? AND event_id = ?", (cover, event_id)
            ):
                raise NotFound("The cover image does not belong to this event.")
            data["cover_asset_id"] = cover
        self._db.update("events", event_id, {**data, "updated_at": now_ms()})
        self._app.bus.publish("events")
        return self.get(event_id)

    def set_policy(self, event_id: str, patch: dict[str, Any], *, acknowledged: bool = False) -> EventPolicy:
        before = self.policy(event_id)
        if patch.get("face_matching") and not before.face_matching and not acknowledged:
            raise MementoError(
                "Confirm that the people in this event were informed before turning on face matching.",
                code="acknowledgement_required",
            )
        try:
            after = EventPolicy.model_validate(merge(before.model_dump(), patch))
        except ValueError as exc:
            raise MementoError(validation_message(exc)) from exc
        self._db.update("events", event_id, {"policy": after.model_dump_json(), "updated_at": now_ms()})
        old, new = before.model_dump(), after.model_dump()
        changed = sorted(k for k in new if new[k] != old[k])
        if changed:
            self._app.audit.record("event.policy_changed", event_id=event_id, sensitive=True, fields=changed)
        if after.face_matching and not before.face_matching:
            self._app.library.requeue_analysis(event_id, "faces")
        if before.face_matching and not after.face_matching:
            self._app.people.purge_biometrics(event_id, reason="face matching was turned off")
        if {"media_policy", "match_threshold", "review_threshold", "link_policy"} & set(changed):
            self._app.people.sync_galleries(event_id)
            self._app.jobs.add_for_event("matching", event_id)
        if "auto_publish" in changed:
            self._app.jobs.add_for_event("collections", event_id)
        self._app.bus.publish("events", "people", "collections")
        return after

    def list(self) -> List[Row]:
        rows = self._db.all(
            """
            SELECT e.id, e.name, e.description, e.theme, e.location, e.start_date, e.end_date, e.status,
                   e.cover_asset_id, e.jobs_paused, e.created_at, e.updated_at, e.policy,
                   (SELECT COUNT(*) FROM assets a WHERE a.event_id = e.id AND a.trashed_at IS NULL
                      AND a.kind = 'photo') AS photos,
                   (SELECT COUNT(*) FROM assets a WHERE a.event_id = e.id AND a.trashed_at IS NULL
                      AND a.kind = 'video') AS videos,
                   (SELECT COALESCE(SUM(size), 0) FROM assets a WHERE a.event_id = e.id) AS bytes,
                   (SELECT COUNT(*) FROM participants p WHERE p.event_id = e.id AND p.status = 'active') AS participants,
                   (SELECT COUNT(*) FROM participants p WHERE p.event_id = e.id AND p.status = 'pending') AS waiting_participants,
                   (SELECT COUNT(*) FROM jobs j WHERE j.event_id = e.id AND j.state IN ('queued', 'running')) AS open_jobs
            FROM events e ORDER BY e.status, COALESCE(e.start_date, '') DESC, e.created_at DESC
            """
        )
        for row in rows:
            row["policy"] = EventPolicy.model_validate_json(row["policy"]).model_dump()
            row["cover_asset_id"] = row["cover_asset_id"] or self._default_cover(row["id"])
        return rows

    def _default_cover(self, event_id: str) -> str | None:
        """The best landscape photo without people, until the host chooses one."""
        return self._db.value(
            "SELECT id FROM assets WHERE event_id = ? AND kind = 'photo' AND status = 'ready' "
            "AND trashed_at IS NULL AND excluded = 0 AND approval = 'approved' "
            "ORDER BY featured DESC, (COALESCE(face_count, 0) = 0) DESC, (width >= height) DESC, quality DESC LIMIT 1",
            (event_id,),
        )

    def cover_suggestions(self, event_id: str, limit: int = 8) -> List[str]:
        """Sharp landscape-format photos, spread over different moments."""
        rows = self._db.all(
            "SELECT id, captured_at, quality FROM assets WHERE event_id = ? AND kind = 'photo' "
            "AND status = 'ready' AND trashed_at IS NULL AND excluded = 0 AND approval = 'approved' "
            "AND width >= height * 1.2 "
            "ORDER BY featured DESC, quality DESC LIMIT 200",
            (event_id,),
        )
        chosen: List[Row] = []
        for row in rows:
            if all(row["captured_at"][:13] != c["captured_at"][:13] for c in chosen):
                chosen.append(row)
            if len(chosen) == limit:
                break
        return [r["id"] for r in chosen] or [r["id"] for r in rows[:limit]]

    def storage(self, event_id: str) -> dict[str, int]:
        managed = self._db.value(
            "SELECT COALESCE(SUM(a.size), 0) FROM assets a JOIN asset_files f ON f.asset_id = a.id "
            "WHERE a.event_id = ? AND f.storage = 'managed'",
            (event_id,),
        )
        referenced = self._db.value(
            "SELECT COALESCE(SUM(a.size), 0) FROM assets a JOIN asset_files f ON f.asset_id = a.id "
            "WHERE a.event_id = ? AND f.storage = 'referenced'",
            (event_id,),
        )
        cache = self._db.value(
            "SELECT COALESCE(SUM(r.size), 0) FROM renditions r JOIN assets a ON a.id = r.asset_id WHERE a.event_id = ?",
            (event_id,),
        )
        downloads = self._db.value(
            "SELECT COALESCE(SUM(size), 0) FROM downloads WHERE event_id = ? AND state = 'ready'", (event_id,)
        )
        return {"managed": managed, "referenced": referenced, "cache": cache, "downloads": downloads}

    def set_archived(self, event_id: str, archived: bool) -> Row:
        self.get(event_id)
        now = now_ms()
        with self._db.write() as conn:
            self._db.update(
                "events",
                event_id,
                {
                    "status": "archived" if archived else "active",
                    "archived_at": now if archived else None,
                    "updated_at": now,
                },
            )
            if archived:
                conn.execute(
                    "UPDATE sessions SET revoked_at = ? WHERE revoked_at IS NULL AND participant_id IN "
                    "(SELECT id FROM participants WHERE event_id = ?)",
                    (now, event_id),
                )
                conn.execute("UPDATE watched_folders SET enabled = 0 WHERE event_id = ?", (event_id,))
            self._app.audit.record(
                "event.archived" if archived else "event.restored", event_id=event_id, sensitive=True
            )
        self._app.bus.publish("events")
        return self.get(event_id)

    def delete(self, event_id: str, confirm_name: str) -> None:
        """Irreversibly remove an event with all managed files. Referenced originals are left alone."""
        event = self.get(event_id)
        if confirm_name.strip() != event["name"]:
            raise MementoError("Type the exact name of the event to delete it.", code="confirmation_required")
        self._app.jobs.cancel_event_and_wait(event_id)
        assets = self._db.value("SELECT COUNT(*) FROM assets WHERE event_id = ?", (event_id,))
        with self._db.write():
            self._app.audit.record("event.deleted", event_id=event_id, sensitive=True, items=assets)
            # The wrapped key disappears with this row: leftover ciphertext can no longer be decrypted.
            self._db.execute("DELETE FROM events WHERE id = ?", (event_id,))
        self._app.keyring.forget_event(event_id)
        self._app.people.forget_event(event_id)
        self._app.search.forget_event(event_id)
        paths = self._app.paths
        for root in (paths.library, paths.cache, paths.uploads, paths.downloads, paths.secure):
            shutil.rmtree(root / event_id, ignore_errors=True)
        self._db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self._app.bus.publish("events", "assets", "people", "participants", "collections", "jobs")

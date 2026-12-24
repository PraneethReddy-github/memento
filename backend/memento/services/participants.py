"""Invitations, registration, consent and sessions of participants."""

from __future__ import annotations

import hmac
import re
import unicodedata
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import crypto
from ..db import Row
from ..util import (
    DAY_MS,
    Conflict,
    Forbidden,
    MementoError,
    NotFound,
    new_id,
    now_ms,
    unlink_quietly,
    write_private,
)
from . import notice

if TYPE_CHECKING:
    from ..app import App

MAX_REFERENCES = 5
DEVICE_LINK_MS = 15 * 60_000


class InvalidInvitation(MementoError):
    status = 404
    code = "invalid_invitation"


class PinRequired(MementoError):
    status = 403
    code = "pin_required"


def clean_name(value: str) -> str:
    text = unicodedata.normalize("NFC", value)
    text = "".join(c for c in text if unicodedata.category(c)[0] != "C")
    text = " ".join(text.split())[:80]
    if not text:
        raise MementoError("Enter your name.")
    return text


class Participants:
    def __init__(self, app: App) -> None:
        self._app = app
        self._db = app.db

    def notice(self, event_id: str) -> dict[str, Any]:
        """The privacy notice as it applies right now, including how participants are connected."""
        hosting = self._app.hosting
        mode = hosting.active_mode or self._app.settings.current.hosting.mode
        event = self._app.events.get(event_id)
        return notice.build(event["name"], self._app.events.policy(event_id), relayed=mode == "tunnel")

    # -- invitations -----------------------------------------------------------------------------

    def create_invitation(
        self,
        event_id: str,
        *,
        kind: str,
        label: str = "",
        pin: str | None = None,
        require_approval: bool = True,
        max_uses: int | None = None,
        expires_at: int | None = None,
        participant_id: str | None = None,
    ) -> Row:
        event = self._app.events.get(event_id)
        if event["status"] != "active":
            raise MementoError("Restore the event from the archive before inviting people.")
        if expires_at is not None and expires_at <= now_ms():
            raise MementoError("The expiry must be in the future.")
        if pin is not None and not re.fullmatch(r"\d{4,10}", pin):
            raise MementoError("The PIN must have 4 to 10 digits.")
        if kind == "individual":
            max_uses = 1
            label = clean_name(label)
        token = crypto.new_token(24)
        invitation_id = new_id()
        with self._db.write():
            self._db.insert(
                "invitations",
                {
                    "id": invitation_id,
                    "event_id": event_id,
                    "kind": kind,
                    "label": label.strip()[:80],
                    "participant_id": participant_id,
                    "token_hash": crypto.token_hash(token),
                    "token_sealed": self._app.keyring.seal(token, f"invitation:{invitation_id}"),
                    "pin_hash": crypto.pin_hash(pin) if pin else None,
                    "require_approval": int(require_approval),
                    "max_uses": max_uses,
                    "expires_at": expires_at,
                    "created_at": now_ms(),
                },
            )
            if kind != "device":
                self._app.audit.record(
                    "invitation.created", event_id=event_id, sensitive=True, kind=kind, label=label
                )
        self._app.bus.publish("invitations")
        return self.invitation(invitation_id)

    def invitation(self, invitation_id: str) -> Row:
        """Invitation including its link token; for the host only."""
        row = self._db.one("SELECT * FROM invitations WHERE id = ?", (invitation_id,))
        if row is None:
            raise NotFound("This invitation does not exist.")
        return self._present(row)

    def _present(self, row: Row) -> Row:
        sealed = row.pop("token_sealed")
        row.pop("token_hash")
        row["has_pin"] = row.pop("pin_hash") is not None
        row["token"] = self._app.keyring.open(sealed, f"invitation:{row['id']}") if sealed else None
        row["state"] = self._state(row)
        return row

    @staticmethod
    def _state(row: Row) -> str:
        if row["revoked_at"]:
            return "revoked"
        if row["expires_at"] and row["expires_at"] <= now_ms():
            return "expired"
        if row["max_uses"] is not None and row["uses"] >= row["max_uses"]:
            return "used"
        return "active"

    def invitations(self, event_id: str) -> list[Row]:
        rows = self._db.all(
            "SELECT * FROM invitations WHERE event_id = ? AND kind != 'device' ORDER BY created_at DESC",
            (event_id,),
        )
        return [self._present(r) for r in rows]

    def revoke_invitation(self, invitation_id: str) -> None:
        row = self._db.one("SELECT * FROM invitations WHERE id = ?", (invitation_id,))
        if row is None:
            raise NotFound("This invitation does not exist.")
        with self._db.write():
            self._db.update("invitations", invitation_id, {"revoked_at": now_ms(), "token_sealed": None})
            self._app.audit.record(
                "invitation.revoked", event_id=row["event_id"], sensitive=True, label=row["label"]
            )
        self._app.bus.publish("invitations")

    def find_invitation(self, token: str) -> Row:
        """Look up a usable invitation. All failures look the same from outside."""
        row = self._db.one("SELECT * FROM invitations WHERE token_hash = ?", (crypto.token_hash(token),))
        if row is None or self._state(row) != "active":
            raise InvalidInvitation(
                "This invitation link is invalid or has expired. Ask the host for a new one."
            )
        event = self._app.events.get(row["event_id"])
        policy = self._app.events.policy(row["event_id"])
        if event["status"] != "active" or (policy.access_expires_at and policy.access_expires_at <= now_ms()):
            raise InvalidInvitation("Access to this event has ended.", code="event_closed")
        return row

    # -- joining ---------------------------------------------------------------------------------

    def join(
        self, token: str, name: str, pin: str | None, notice_sha: str, user_agent: str
    ) -> tuple[Row, str, str]:
        """Create a participant from an invitation. Returns ``(participant, session token, csrf token)``.

        Identity comes from the invitation and, unless the host waived it, from the host's approval.
        No photo is involved at this point.
        """
        invitation = self.find_invitation(token)
        if invitation["kind"] == "device":
            return self._join_device(invitation, user_agent)
        if invitation["pin_hash"]:
            if not pin:
                raise PinRequired("Enter the event PIN.")
            if not crypto.pin_matches(pin, invitation["pin_hash"]):
                raise PinRequired("This PIN is not correct.", code="pin_wrong")
        event_id = invitation["event_id"]
        text = self.notice(event_id)
        if not hmac.compare_digest(text["sha256"], notice_sha):
            raise Conflict("The privacy notice was updated. Please read it again.", code="notice_changed")
        now, participant_id = now_ms(), new_id()
        with self._db.write() as conn:
            used = conn.execute(
                "UPDATE invitations SET uses = uses + 1 WHERE id = ? AND revoked_at IS NULL "
                "AND (max_uses IS NULL OR uses < max_uses) AND (expires_at IS NULL OR expires_at > ?)",
                (invitation["id"], now),
            ).rowcount
            if not used:
                raise InvalidInvitation("This invitation was already used.")
            active = not invitation["require_approval"]
            self._db.insert(
                "participants",
                {
                    "id": participant_id,
                    "event_id": event_id,
                    "display_name": clean_name(name),
                    "status": "active" if active else "pending",
                    "invitation_id": invitation["id"],
                    "created_at": now,
                    "approved_at": now if active else None,
                    "last_seen_at": now,
                },
            )
            person = self.get(participant_id)
            self._record_consent(person, "privacy_notice", True, text)
            self._app.audit.record(
                "participant.joined",
                actor="participant",
                event_id=event_id,
                participant=person,
                invitation=invitation["kind"],
            )
            session, csrf = self._open_session(person, user_agent)
        self._app.bus.publish("participants", "invitations", "events")
        return person, session, csrf

    def _join_device(self, invitation: Row, user_agent: str) -> tuple[Row, str, str]:
        with self._db.write() as conn:
            if not conn.execute(
                "UPDATE invitations SET uses = uses + 1, token_sealed = NULL WHERE id = ? AND uses < max_uses",
                (invitation["id"],),
            ).rowcount:
                raise InvalidInvitation("This link was already used.")
            person = self.get(invitation["participant_id"])
            if person["status"] == "blocked":
                raise Forbidden("Your access to this event was removed.")
            session, csrf = self._open_session(person, user_agent)
            self._app.audit.record(
                "participant.device_added",
                actor="participant",
                event_id=person["event_id"],
                participant=person,
                sensitive=True,
            )
        return person, session, csrf

    def device_link(self, participant_id: str) -> Row:
        """One-time link that signs the same participant in on another device."""
        person = self.get(participant_id)
        return self.create_invitation(
            person["event_id"],
            kind="device",
            max_uses=1,
            require_approval=False,
            expires_at=now_ms() + DEVICE_LINK_MS,
            participant_id=participant_id,
        )

    # -- sessions --------------------------------------------------------------------------------

    def _open_session(self, person: Row, user_agent: str) -> tuple[str, str]:
        token, csrf, now = crypto.new_token(32), crypto.new_token(18), now_ms()
        days = self._app.settings.current.privacy.session_days
        self._db.insert(
            "sessions",
            {
                "id": new_id(),
                "participant_id": person["id"],
                "token_hash": crypto.token_hash(token),
                "csrf_token": csrf,
                "user_agent": user_agent[:160],
                "created_at": now,
                "last_seen_at": now,
                "expires_at": now + days * DAY_MS,
            },
        )
        return token, csrf

    def session(self, token: str) -> tuple[Row, Row] | None:
        """``(session, participant)`` for a valid cookie. Every request passes through here."""
        now = now_ms()
        session = self._db.one(
            "SELECT * FROM sessions WHERE token_hash = ? AND revoked_at IS NULL AND expires_at > ?",
            (crypto.token_hash(token), now),
        )
        if session is None:
            return None
        person = self._db.one(
            "SELECT p.*, e.status AS event_status, e.name AS event_name FROM participants p JOIN events e ON e.id = p.event_id "
            "WHERE p.id = ? AND p.status != 'blocked' AND (p.expires_at IS NULL OR p.expires_at > ?)",
            (session["participant_id"], now),
        )
        if person is None or person["event_status"] != "active":
            return None
        policy = self._app.events.policy(person["event_id"])
        if policy.access_expires_at and policy.access_expires_at <= now:
            return None
        if now - session["last_seen_at"] > 60_000:
            with self._db.write():
                self._db.update("sessions", session["id"], {"last_seen_at": now})
                self._db.update("participants", person["id"], {"last_seen_at": now})
        return session, person

    def sign_out(self, session_id: str) -> None:
        self._db.update("sessions", session_id, {"revoked_at": now_ms()})

    # -- participants ----------------------------------------------------------------------------

    def get(self, participant_id: str) -> Row:
        row = self._db.one("SELECT * FROM participants WHERE id = ?", (participant_id,))
        if row is None:
            raise NotFound("This participant does not exist.")
        return row

    def _rows(self, where: str, *params: Any) -> list[Row]:
        return self._db.all(
            "SELECT p.*, e.name AS event_name, i.kind AS invitation_kind, i.label AS invitation_label, "
            "(SELECT COUNT(*) FROM participant_assets pa WHERE pa.participant_id = p.id AND pa.state = 'approved') AS personal_items, "
            "(SELECT COUNT(*) FROM participant_assets pa WHERE pa.participant_id = p.id AND pa.state = 'pending') AS pending_items, "
            "(SELECT COUNT(*) FROM assets a WHERE a.contributor_id = p.id AND a.trashed_at IS NULL) AS contributed, "
            "(SELECT COUNT(*) FROM sessions s WHERE s.participant_id = p.id AND s.revoked_at IS NULL AND s.expires_at > ?) AS devices, "
            "(SELECT c.cover_face_id FROM participant_clusters pc JOIN clusters c ON c.id = pc.cluster_id "
            " WHERE pc.participant_id = p.id AND pc.state = 'approved' ORDER BY c.face_count DESC LIMIT 1) AS cover_face_id, "
            "(SELECT granted FROM consents c WHERE c.participant_id = p.id AND c.purpose = 'face_matching' AND c.withdrawn_at IS NULL "
            " ORDER BY c.created_at DESC LIMIT 1) AS face_consent "
            "FROM participants p JOIN events e ON e.id = p.event_id LEFT JOIN invitations i ON i.id = p.invitation_id "
            f"WHERE {where} ORDER BY (p.status = 'pending') DESC, p.display_name COLLATE NOCASE",
            (now_ms(), *params),
        )

    def list(self, event_id: str | None) -> list[Row]:
        return self._rows("? IS NULL OR p.event_id = ?", event_id, event_id)

    def detail(self, participant_id: str) -> Row:
        self.get(participant_id)
        person = self._rows("p.id = ?", participant_id)[0]
        person["links"] = self._db.all(
            "SELECT pc.cluster_id, pc.similarity, pc.state, pc.decided_by, c.cover_face_id, c.asset_count, c.face_count "
            "FROM participant_clusters pc JOIN clusters c ON c.id = pc.cluster_id WHERE pc.participant_id = ? "
            "ORDER BY pc.state, pc.similarity DESC",
            (participant_id,),
        )
        person["consents"] = self._db.all(
            "SELECT purpose, granted, notice_version, created_at, withdrawn_at FROM consents WHERE participant_id = ? ORDER BY created_at DESC",
            (participant_id,),
        )
        person["references"] = self._db.all(
            "SELECT id, source, quality, created_at, file IS NOT NULL AS has_image FROM reference_images WHERE participant_id = ?",
            (participant_id,),
        )
        person["sessions"] = self._db.all(
            "SELECT id, user_agent, created_at, last_seen_at FROM sessions WHERE participant_id = ? AND revoked_at IS NULL "
            "AND expires_at > ? ORDER BY last_seen_at DESC",
            (participant_id, now_ms()),
        )
        return person

    def add_manual(self, event_id: str, name: str) -> Row:
        """A participant created by the host, for people who get a device link in person."""
        now, participant_id = now_ms(), new_id()
        self._app.events.get(event_id)
        with self._db.write():
            self._db.insert(
                "participants",
                {
                    "id": participant_id,
                    "event_id": event_id,
                    "display_name": clean_name(name),
                    "status": "active",
                    "created_at": now,
                    "approved_at": now,
                },
            )
            person = self.get(participant_id)
            self._app.audit.record("participant.added", event_id=event_id, participant=person)
        self._app.bus.publish("participants", "events")
        return person

    def set_status(self, participant_id: str, status: str) -> Row:
        person = self.get(participant_id)
        now = now_ms()
        with self._db.write() as conn:
            values: dict[str, Any] = {"status": status}
            if status == "active" and not person["approved_at"]:
                values["approved_at"] = now
            self._db.update("participants", participant_id, values)
            if status == "blocked":
                conn.execute(
                    "UPDATE sessions SET revoked_at = ? WHERE participant_id = ? AND revoked_at IS NULL",
                    (now, participant_id),
                )
            self._app.audit.record(
                f"participant.{status}", event_id=person["event_id"], participant=person, sensitive=True
            )
        if status == "active" and person["registration"] == "face":
            self.request_matching(person["event_id"], participant_id)
        self._app.bus.publish("participants", "events")
        return self.get(participant_id)

    def update(
        self, participant_id: str, *, name: str | None = None, note: str | None = None, expires_at: Any = ...
    ) -> Row:
        values: dict[str, Any] = {}
        if name is not None:
            values["display_name"] = clean_name(name)
        if note is not None:
            values["note"] = note[:1000]
        if expires_at is not ...:
            values["expires_at"] = expires_at
        self.get(participant_id)
        self._db.update("participants", participant_id, values)
        self._app.bus.publish("participants")
        return self.get(participant_id)

    def revoke_sessions(self, participant_id: str) -> int:
        person = self.get(participant_id)
        count = self._db.execute(
            "UPDATE sessions SET revoked_at = ? WHERE participant_id = ? AND revoked_at IS NULL",
            (now_ms(), participant_id),
        )
        self._app.audit.record(
            "participant.signed_out", event_id=person["event_id"], participant=person, devices=count
        )
        self._app.bus.publish("participants")
        return count

    def delete(self, participant_id: str, *, actor: str = "host", delete_uploads: bool = False) -> None:
        """Remove a participant with consent records, face data, sessions, favourites and downloads."""
        person = self.get(participant_id)
        event_id = person["event_id"]
        self._app.people.forget_participant_faces(participant_id)
        uploads = self._db.column("SELECT id FROM assets WHERE contributor_id = ?", (participant_id,))
        self._app.uploads.discard_open(participant_id)
        self._app.downloads.discard(participant_id)
        with self._db.write() as conn:
            if delete_uploads and uploads:
                self._app.library.trash(uploads)
            conn.execute(
                "UPDATE assets SET contributor_name = NULL WHERE contributor_id = ?", (participant_id,)
            )
            conn.execute("DELETE FROM participants WHERE id = ?", (participant_id,))
            conn.execute("UPDATE audit_log SET actor_name = NULL WHERE actor_id = ?", (participant_id,))
            self._app.audit.record("participant.deleted", actor=actor, event_id=event_id, sensitive=True)
        if delete_uploads and uploads:
            self._app.library.purge(uploads)
        self._app.bus.publish("participants", "people", "events")

    # -- consent and reference photos ------------------------------------------------------------

    def _record_consent(self, person: Row, purpose: str, granted: bool, text: dict[str, Any]) -> None:
        self._db.insert(
            "consents",
            {
                "id": new_id(),
                "event_id": person["event_id"],
                "participant_id": person["id"],
                "purpose": purpose,
                "granted": int(granted),
                "notice_version": text["version"],
                "notice_sha256": text["sha256"],
                "created_at": now_ms(),
            },
        )

    def has_face_consent(self, participant_id: str) -> bool:
        return bool(
            self._db.value(
                "SELECT granted FROM consents WHERE participant_id = ? AND purpose = 'face_matching' "
                "AND withdrawn_at IS NULL ORDER BY created_at DESC, rowid DESC LIMIT 1",
                (participant_id,),
            )
        )

    def set_face_consent(self, participant_id: str, granted: bool, notice_sha: str) -> Row:
        person = self.get(participant_id)
        policy = self._app.events.policy(person["event_id"])
        text = self.notice(person["event_id"])
        if granted and not policy.face_matching:
            raise MementoError("The host has not enabled face matching for this event.")
        if granted and not hmac.compare_digest(text["sha256"], notice_sha):
            raise Conflict("The privacy notice was updated. Please read it again.", code="notice_changed")
        with self._db.write():
            self._record_consent(person, "face_matching", granted, text)
            self._db.update(
                "participants",
                participant_id,
                {"registration": "face" if granted else "manual", "match_state": "none"},
            )
            self._app.audit.record(
                "consent.granted" if granted else "consent.declined",
                actor="participant",
                event_id=person["event_id"],
                participant=person,
                sensitive=True,
                notice=text["version"],
            )
        self._app.bus.publish("participants")
        return self.get(participant_id)

    def withdraw_consent(self, participant_id: str, *, actor: str = "participant") -> int:
        person = self.get(participant_id)
        with self._db.write() as conn:
            conn.execute(
                "UPDATE consents SET withdrawn_at = ? WHERE participant_id = ? AND purpose = 'face_matching' AND withdrawn_at IS NULL",
                (now_ms(), participant_id),
            )
            self._db.update("participants", participant_id, {"registration": "manual", "match_state": "none"})
        removed = self._app.people.forget_participant_faces(participant_id)
        self._app.audit.record(
            "consent.withdrawn",
            actor=actor,
            event_id=person["event_id"],
            participant=person,
            sensitive=True,
            faces_erased=removed,
        )
        return removed

    def add_reference(self, participant_id: str, file: Path, source: str) -> dict[str, Any]:
        """Check a reference photo and keep only the encrypted face crop and its embedding."""
        person = self.get(participant_id)
        if person["registration"] != "face" or not self.has_face_consent(participant_id):
            raise Forbidden(
                "Agree to face matching before adding a photo of your face.", code="consent_required"
            )
        event_id = person["event_id"]
        count = self._db.value(
            "SELECT COUNT(*) FROM reference_images WHERE participant_id = ?", (participant_id,)
        )
        if count >= MAX_REFERENCES:
            raise MementoError(f"You already added {MAX_REFERENCES} photos. Remove one first.")
        self._app.models.require("faces")
        result = self._app.jobs.pools["interactive"].run("reference", {"path": str(file)}, timeout=60)
        if not result["ok"]:
            return result
        key = self._app.events.key(event_id)
        reference_id = new_id()
        name = f"{reference_id}.enc"
        target = self._app.paths.secure / event_id / name
        write_private(target, crypto.encrypt(key, result["image"], f"reference-image:{reference_id}"))
        try:
            self._db.insert(
                "reference_images",
                {
                    "id": reference_id,
                    "participant_id": participant_id,
                    "event_id": event_id,
                    "source": source,
                    "file": name,
                    "quality": result["quality"],
                    "model": result["model"],
                    "vector": crypto.encrypt(key, result["vector"], f"reference:{reference_id}"),
                    "created_at": now_ms(),
                },
            )
        except BaseException:
            unlink_quietly(target)
            raise
        self._app.audit.record(
            "reference.added",
            actor="participant",
            event_id=event_id,
            participant=person,
            sensitive=True,
            source=source,
        )
        self.request_matching(event_id, participant_id)
        self._app.bus.publish("participants")
        return {"ok": True, "id": reference_id, "quality": result["quality"]}

    def request_matching(self, event_id: str, participant_id: str) -> None:
        self._app.jobs.add(
            "matching",
            event_id=event_id,
            payload={"participant_id": participant_id},
            dedupe=f"matching:{event_id}:{participant_id}",
        )

    def reference_image(self, reference_id: str, participant_id: str | None = None) -> bytes:
        row = self._db.one("SELECT * FROM reference_images WHERE id = ?", (reference_id,))
        if row is None or row["file"] is None or (participant_id and row["participant_id"] != participant_id):
            raise NotFound("This photo is no longer stored.")
        path = self._app.paths.secure / row["event_id"] / row["file"]
        if not path.is_file():
            raise NotFound("This photo is no longer stored.")
        return crypto.decrypt(
            self._app.events.key(row["event_id"]), path.read_bytes(), f"reference-image:{reference_id}"
        )

    def remove_reference(self, participant_id: str, reference_id: str) -> None:
        row = self._db.one(
            "SELECT * FROM reference_images WHERE id = ? AND participant_id = ?",
            (reference_id, participant_id),
        )
        if row is None:
            raise NotFound("This photo is no longer stored.")
        self._db.execute("DELETE FROM reference_images WHERE id = ?", (reference_id,))
        if row["file"]:
            unlink_quietly(self._app.paths.secure / row["event_id"] / row["file"])
        self._app.bus.publish("participants")

    def drop_reference_files(self, participant_id: str) -> None:
        """Delete the pictures but keep the embeddings needed to recognise later uploads."""
        for row in self._db.all(
            "SELECT id, event_id, file FROM reference_images WHERE participant_id = ? AND file IS NOT NULL",
            (participant_id,),
        ):
            unlink_quietly(self._app.paths.secure / row["event_id"] / row["file"])
            self._db.update("reference_images", row["id"], {"file": None})

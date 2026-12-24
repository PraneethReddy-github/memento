"""Face groups, consenting participants and the links between them.

A face match only ever *proposes*. What a participant can see is decided by ``participant_clusters`` and
``participant_assets`` rows in state ``approved``, which come from the host or from a policy the host chose.
"""

from __future__ import annotations

import threading
from builtins import list as List
from typing import TYPE_CHECKING, Any

import numpy as np

from .. import crypto
from ..db import Row, chunked, marks
from ..ml import clustering
from ..ml.faces import EMBEDDING_DIM, EMBEDDING_MODEL
from ..util import Conflict, MementoError, NotFound, new_id, now_ms, unlink_quietly

if TYPE_CHECKING:
    from ..app import App


PERSON = (
    "SELECT c.*, p.id AS participant_id, p.display_name AS participant_name, pc.similarity AS link_similarity, "
    "(SELECT COUNT(*) FROM participant_clusters x WHERE x.cluster_id = c.id AND x.state = 'pending') AS proposals "
    "FROM clusters c LEFT JOIN participant_clusters pc ON pc.cluster_id = c.id AND pc.state = 'approved' "
    "LEFT JOIN participants p ON p.id = pc.participant_id"
)


class People:
    def __init__(self, app: App) -> None:
        self._app = app
        self._db = app.db
        self._locks: dict[str, threading.RLock] = {}
        self._guard = threading.Lock()

    def lock(self, event_id: str) -> threading.RLock:
        """Grouping, merging and splitting of one event never overlap."""
        with self._guard:
            return self._locks.setdefault(event_id, threading.RLock())

    def forget_event(self, event_id: str) -> None:
        with self._guard:
            self._locks.pop(event_id, None)

    # -- encrypted vectors -----------------------------------------------------------------------

    @staticmethod
    def _decode(key: bytes, face_id: str, blob: bytes) -> np.ndarray:
        return np.frombuffer(crypto.decrypt(key, blob, f"face:{face_id}"), np.float32)

    def _vectors(self, event_id: str, face_ids: List[str]) -> np.ndarray:
        key = self._app.events.key(event_id)
        found: dict[str, np.ndarray] = {}
        for part in chunked(face_ids):
            for row in self._db.all(
                f"SELECT face_id, vector FROM face_embeddings WHERE event_id = ? AND model = ? AND face_id IN ({marks(part)})",
                (event_id, EMBEDDING_MODEL, *part),
            ):
                found[row["face_id"]] = self._decode(key, row["face_id"], row["vector"])
        empty = np.zeros(EMBEDDING_DIM, np.float32)
        return (
            np.stack([found.get(f, empty) for f in face_ids])
            if face_ids
            else np.empty((0, EMBEDDING_DIM), np.float32)
        )

    # -- storing analysis results ----------------------------------------------------------------

    def store_faces(self, asset: Row, found: dict[str, Any]) -> int:
        """Replace the automatically found faces of one item. Returns the number of distinct people seen."""
        event_id, asset_id = asset["event_id"], asset["id"]
        key = self._app.events.key(event_id)
        now = now_ms()
        tracks = found.get("tracks")
        groups: List[tuple[int | None, List[dict[str, Any]], List[tuple[int, int, int]]]]
        if tracks is None:
            groups = [(None, [face], []) for face in found["faces"]]
        else:
            groups = [(i, t["faces"], t["spans"]) for i, t in enumerate(tracks)]
        with self._db.write() as conn:
            if not conn.execute("SELECT 1 FROM assets WHERE id = ?", (asset_id,)).fetchone():
                raise NotFound("This item was deleted.")
            conn.execute("DELETE FROM faces WHERE asset_id = ?", (asset_id,))
            for track, faces, spans in groups:
                first_id = None
                for face in faces:
                    face_id = new_id()
                    first_id = first_id or face_id
                    self._db.insert(
                        "faces",
                        {
                            "id": face_id,
                            "event_id": event_id,
                            "asset_id": asset_id,
                            **{k: face[k] for k in ("x", "y", "w", "h", "score", "quality", "frame_ms")},
                            "track": track,
                            "created_at": now,
                        },
                    )
                    self._db.insert(
                        "face_embeddings",
                        {
                            "face_id": face_id,
                            "event_id": event_id,
                            "model": found["model"],
                            "vector": crypto.encrypt(key, face["vector"], f"face:{face_id}"),
                        },
                    )
                    self._db.insert(
                        "face_crops",
                        {"face_id": face_id, "image": crypto.encrypt(key, face["crop"], f"crop:{face_id}")},
                    )
                for start, end, samples in spans:
                    conn.execute(
                        "INSERT INTO video_appearances (asset_id, face_id, start_ms, end_ms, samples) VALUES (?,?,?,?,?)",
                        (asset_id, first_id, start, end, samples),
                    )
            conn.execute("UPDATE assets SET face_count = ? WHERE id = ?", (len(groups), asset_id))
        return len(groups)

    def crop(self, face_id: str) -> bytes:
        row = self._db.one(
            "SELECT c.image, f.event_id FROM face_crops c JOIN faces f ON f.id = c.face_id WHERE c.face_id = ?",
            (face_id,),
        )
        if row is None:
            raise NotFound("This face does not exist.")
        return crypto.decrypt(self._app.events.key(row["event_id"]), row["image"], f"crop:{face_id}")

    # -- grouping --------------------------------------------------------------------------------

    def group_event(self, event_id: str, *, rebuild: bool = False) -> Row:
        """Assign new faces to known people, then form new groups from what is left."""
        with self.lock(event_id):
            policy = self._app.events.policy(event_id)
            if not policy.face_matching:
                return {"assigned": 0, "created": 0}
            if rebuild:
                self._reset_automatic(event_id)
            rows = self._db.all(
                "SELECT f.id, f.asset_id, f.cluster_id, f.quality, f.track, f.frame_ms FROM faces f "
                "JOIN assets a ON a.id = f.asset_id JOIN face_embeddings e ON e.face_id = f.id "
                "WHERE f.event_id = ? AND f.ignored = 0 AND a.trashed_at IS NULL ORDER BY f.cluster_id, f.id",
                (event_id,),
            )
            known = [r for r in rows if r["cluster_id"]]
            fresh = [r for r in rows if not r["cluster_id"]]
            if not fresh:
                self.refresh_counts(event_id)
                return {"assigned": 0, "created": 0}
            fresh_vectors = self._vectors(event_id, [r["id"] for r in fresh])
            assigned = 0
            leftover = list(range(len(fresh)))
            if known:
                known_vectors = self._vectors(event_id, [r["id"] for r in known])
                cluster_ids = list(dict.fromkeys(r["cluster_id"] for r in known))
                index = {c: i for i, c in enumerate(cluster_ids)}
                owner = np.array([index[r["cluster_id"]] for r in known])
                in_photo: dict[str, set[int]] = {}
                for r in known:
                    if r["frame_ms"] is None:
                        in_photo.setdefault(r["asset_id"], set()).add(index[r["cluster_id"]])
                rejected: dict[str, set[int]] = {}
                for r in self._db.all(
                    "SELECT x.face_id, x.cluster_id FROM face_rejections x JOIN faces f ON f.id = x.face_id "
                    "WHERE f.event_id = ?",
                    (event_id,),
                ):
                    if r["cluster_id"] in index:
                        rejected.setdefault(r["face_id"], set()).add(index[r["cluster_id"]])
                blocked = [
                    rejected.get(r["id"], set())
                    | (in_photo.get(r["asset_id"], set()) if r["frame_ms"] is None else set())
                    for r in fresh
                ]
                photos = [r["asset_id"] if r["frame_ms"] is None else None for r in fresh]
                matches = clustering.assign(
                    fresh_vectors, photos, known_vectors, owner, blocked, policy.grouping_threshold
                )
                with self._db.write() as conn:
                    for i, (person, similarity) in enumerate(matches):
                        if person < 0:
                            continue
                        assigned += conn.execute(
                            "UPDATE faces SET cluster_id = ?, assigned_by = 'auto', similarity = ? "
                            "WHERE id = ? AND cluster_id IS NULL",
                            (cluster_ids[person], round(similarity, 4), fresh[i]["id"]),
                        ).rowcount
                leftover = [i for i, (person, _) in enumerate(matches) if person < 0]
            created = self._create_groups(event_id, fresh, fresh_vectors, leftover, policy.grouping_threshold)
            self.refresh_counts(event_id)
        self._app.bus.publish("people", "assets")
        return {"assigned": assigned, "created": created}

    def _create_groups(
        self, event_id: str, fresh: List[Row], vectors: np.ndarray, chosen: List[int], threshold: float
    ) -> int:
        if not chosen:
            return 0
        subset = vectors[chosen]
        labels = clustering.group(
            subset,
            [fresh[i]["asset_id"] if fresh[i]["frame_ms"] is None else None for i in chosen],
            np.array([fresh[i]["quality"] for i in chosen]),
            threshold,
            [
                f"{fresh[i]['asset_id']}:{fresh[i]['track']}" if fresh[i]["track"] is not None else None
                for i in chosen
            ],
        )
        now, created = now_ms(), 0
        with self._db.write() as conn:
            for label in range(int(labels.max(initial=-1)) + 1):
                members = np.flatnonzero(labels == label)
                centre = clustering.unit(subset[members].sum(0))
                cluster_id = new_id()
                self._db.insert(
                    "clusters", {"id": cluster_id, "event_id": event_id, "created_at": now, "updated_at": now}
                )
                for m in members:
                    conn.execute(
                        "UPDATE faces SET cluster_id = ?, assigned_by = 'auto', similarity = ? "
                        "WHERE id = ? AND cluster_id IS NULL",
                        (cluster_id, round(float(subset[m] @ centre), 4), fresh[chosen[m]]["id"]),
                    )
                created += 1
        return created

    def _reset_automatic(self, event_id: str) -> None:
        """Forget automatic assignments except in groups that somebody already reviewed or linked."""
        self._db.execute(
            "UPDATE faces SET cluster_id = NULL, assigned_by = NULL, similarity = NULL WHERE event_id = ? "
            "AND assigned_by = 'auto' AND cluster_id NOT IN "
            "(SELECT cluster_id FROM participant_clusters WHERE state = 'approved' "
            " UNION SELECT id FROM clusters WHERE event_id = ? AND state != 'anonymous' "
            " UNION SELECT cluster_id FROM face_rejections UNION SELECT a FROM cluster_distinct "
            " UNION SELECT b FROM cluster_distinct)",
            (event_id, event_id),
        )

    def refresh_counts(self, event_id: str) -> None:
        """Recompute group statistics, drop empty groups and update galleries that depend on them."""
        now = now_ms()
        with self._db.write() as conn:
            conn.execute(
                "UPDATE faces SET cluster_id = NULL, assigned_by = NULL WHERE event_id = ? AND ignored = 1 AND cluster_id IS NOT NULL",
                (event_id,),
            )
            conn.execute(
                """
                UPDATE clusters SET
                  face_count = (SELECT COUNT(*) FROM faces f WHERE f.cluster_id = clusters.id),
                  asset_count = (SELECT COUNT(DISTINCT f.asset_id) FROM faces f JOIN assets a ON a.id = f.asset_id
                                 WHERE f.cluster_id = clusters.id AND a.trashed_at IS NULL),
                  cohesion = (SELECT AVG(f.similarity) FROM faces f WHERE f.cluster_id = clusters.id),
                  cover_face_id = COALESCE(
                    (SELECT f.id FROM faces f WHERE f.id = clusters.cover_face_id AND f.cluster_id = clusters.id),
                    (SELECT f.id FROM faces f WHERE f.cluster_id = clusters.id ORDER BY f.quality DESC LIMIT 1)),
                  updated_at = ?
                WHERE event_id = ?
                """,
                (now, event_id),
            )
            conn.execute("DELETE FROM clusters WHERE event_id = ? AND face_count = 0", (event_id,))
        self.sync_galleries(event_id)

    def after_faces_removed(self, event_id: str) -> None:
        with self.lock(event_id):
            self.refresh_counts(event_id)

    # -- galleries -------------------------------------------------------------------------------

    def sync_galleries(self, event_id: str) -> None:
        """Bring ``participant_assets`` in line with approved links. Decisions by the host are kept."""
        policy = self._app.events.policy(event_id)
        now = now_ms()
        auto = policy.media_policy == "auto"
        with self._db.write() as conn:
            conn.execute("DROP TABLE IF EXISTS temp.wanted")
            conn.execute(
                """
                CREATE TEMP TABLE wanted AS
                SELECT pc.participant_id, f.asset_id,
                       MAX(CASE WHEN f.assigned_by = 'host' THEN 1.0
                                WHEN c.face_count > 1 THEN COALESCE(f.similarity, 0)
                                ELSE COALESCE(pc.similarity, f.similarity, 0) END) AS similarity
                FROM participant_clusters pc
                JOIN clusters c ON c.id = pc.cluster_id AND c.event_id = ?
                JOIN participants p ON p.id = pc.participant_id AND p.registration = 'face'
                JOIN faces f ON f.cluster_id = c.id AND f.ignored = 0
                WHERE pc.state = 'approved' AND c.state = 'anonymous'
                GROUP BY pc.participant_id, f.asset_id
                """,
                (event_id,),
            )
            conn.execute("CREATE UNIQUE INDEX temp.wanted_key ON wanted(participant_id, asset_id)")
            conn.execute(
                """
                DELETE FROM participant_assets WHERE source = 'face' AND state != 'rejected'
                AND participant_id IN (SELECT id FROM participants WHERE event_id = ?)
                AND NOT EXISTS (SELECT 1 FROM wanted w WHERE w.participant_id = participant_assets.participant_id
                                AND w.asset_id = participant_assets.asset_id)
                """,
                (event_id,),
            )
            conn.execute(
                """
                INSERT INTO participant_assets (participant_id, asset_id, source, state, similarity, decided_by, created_at)
                SELECT participant_id, asset_id, 'face',
                       CASE WHEN ? AND similarity >= ? THEN 'approved' ELSE 'pending' END,
                       similarity, CASE WHEN ? AND similarity >= ? THEN 'policy' END, ?
                FROM wanted WHERE true
                ON CONFLICT (participant_id, asset_id) DO UPDATE SET
                  state = excluded.state, similarity = excluded.similarity, decided_by = excluded.decided_by
                WHERE participant_assets.source = 'face' AND COALESCE(participant_assets.decided_by, '') != 'host'
                """,
                (auto, policy.match_threshold, auto, policy.match_threshold, now),
            )
            conn.execute("DROP TABLE temp.wanted")
            hold = policy.protect_opted_out
            conn.execute(
                """
                UPDATE assets SET privacy_hold = CASE WHEN ? AND (EXISTS (
                    SELECT 1 FROM faces f JOIN clusters c ON c.id = f.cluster_id
                    WHERE f.asset_id = assets.id AND f.ignored = 0 AND c.state = 'opted_out')
                  -- After a new analysis the faces are not grouped yet; the hold stays until they are.
                  OR (privacy_hold = 1 AND EXISTS (SELECT 1 FROM faces f WHERE f.asset_id = assets.id
                    AND f.ignored = 0 AND f.cluster_id IS NULL))) THEN 1 ELSE 0 END
                WHERE event_id = ? AND face_count > 0 AND privacy_hold != 2
                """,
                (hold, event_id),
            )
            self._refresh_match_states(event_id)
        self._app.bus.publish("participants")

    def _refresh_match_states(self, event_id: str) -> None:
        self._db.execute(
            """
            UPDATE participants SET match_state = CASE
              WHEN registration != 'face' THEN 'none'
              WHEN EXISTS (SELECT 1 FROM participant_clusters pc WHERE pc.participant_id = participants.id AND pc.state = 'approved') THEN 'linked'
              WHEN EXISTS (SELECT 1 FROM participant_clusters pc WHERE pc.participant_id = participants.id AND pc.state = 'pending') THEN 'review'
              WHEN match_state IN ('waiting', 'no_match') THEN match_state ELSE 'waiting' END
            WHERE event_id = ?
            """,
            (event_id,),
        )

    # -- matching participants -------------------------------------------------------------------

    def match_event(self, event_id: str, participant_id: str | None = None) -> int:
        """Propose groups for participants with active consent. Returns the number of new proposals."""
        policy = self._app.events.policy(event_id)
        if not policy.face_matching:
            return 0
        proposals = 0
        with self.lock(event_id):
            people = self._db.all(
                "SELECT p.*, i.kind AS invitation_kind FROM participants p LEFT JOIN invitations i ON i.id = p.invitation_id "
                "WHERE p.event_id = ? AND p.registration = 'face' AND p.status != 'blocked' AND (? IS NULL OR p.id = ?)",
                (event_id, participant_id, participant_id),
            )
            if not people:
                return 0
            rows = self._db.all(
                "SELECT f.id, f.cluster_id FROM faces f JOIN clusters c ON c.id = f.cluster_id "
                "WHERE f.event_id = ? AND f.ignored = 0 AND f.quality >= 0.3 AND c.state = 'anonymous' "
                "ORDER BY f.cluster_id",
                (event_id,),
            )
            vectors = self._vectors(event_id, [r["id"] for r in rows])
            spans: dict[str, slice] = {}
            for i, r in enumerate(rows):
                start = spans[r["cluster_id"]].start if r["cluster_id"] in spans else i
                spans[r["cluster_id"]] = slice(start, i + 1)
            owners = {
                r["cluster_id"]: r["participant_id"]
                for r in self._db.all(
                    "SELECT pc.cluster_id, pc.participant_id FROM participant_clusters pc "
                    "JOIN clusters c ON c.id = pc.cluster_id WHERE c.event_id = ? AND pc.state = 'approved'",
                    (event_id,),
                )
            }
            for person in people:
                refs = self._reference_vectors(event_id, person["id"])
                if refs is None:
                    continue
                scores = {c: clustering.person_score(refs, vectors[s]) for c, s in spans.items()}
                proposals += self._propose(person, scores, owners, policy)
        self.sync_galleries(event_id)
        self._app.bus.publish("people", "participants")
        return proposals

    def _propose(self, person: Row, scores: dict[str, float], owners: dict[str, str], policy: Any) -> int:
        ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
        candidates = [(c, s) for c, s in ranked if s >= policy.review_threshold][:6]
        # Groups far behind the best one are other people who merely look similar.
        candidates = [(c, s) for c, s in candidates if s >= candidates[0][1] - 0.2]
        trusted = (
            policy.link_policy == "invited"
            and person["invitation_kind"] == "individual"
            and person["status"] == "active"
        )
        now, new = now_ms(), 0
        with self._db.write() as conn:
            known = {
                r["cluster_id"]: r["state"]
                for r in conn.execute(
                    "SELECT cluster_id, state FROM participant_clusters WHERE participant_id = ?",
                    (person["id"],),
                )
            }
            keep = {c for c, _ in candidates}
            for cluster_id, state in known.items():
                if state == "pending" and cluster_id not in keep:
                    conn.execute(
                        "DELETE FROM participant_clusters WHERE participant_id = ? AND cluster_id = ?",
                        (person["id"], cluster_id),
                    )
            for cluster_id, score in candidates:
                state = known.get(cluster_id)
                if state in ("approved", "rejected"):
                    conn.execute(
                        "UPDATE participant_clusters SET similarity = ? WHERE participant_id = ? AND cluster_id = ?",
                        (round(score, 4), person["id"], cluster_id),
                    )
                    continue
                # Never automatic when somebody else already is this person: that is what an impostor looks like.
                accept = trusted and score >= policy.match_threshold + 0.05 and cluster_id not in owners
                conn.execute(
                    "INSERT INTO participant_clusters (participant_id, cluster_id, similarity, state, decided_by, created_at, decided_at) "
                    "VALUES (?,?,?,?,?,?,?) ON CONFLICT DO UPDATE SET similarity = excluded.similarity, state = excluded.state, "
                    "decided_by = excluded.decided_by, decided_at = excluded.decided_at",
                    (
                        person["id"],
                        cluster_id,
                        round(score, 4),
                        "approved" if accept else "pending",
                        "policy" if accept else None,
                        now,
                        now if accept else None,
                    ),
                )
                if accept:
                    owners[cluster_id] = person["id"]
                    self._app.audit.record(
                        "match.linked_by_policy",
                        actor="system",
                        event_id=person["event_id"],
                        participant=person,
                        sensitive=True,
                        similarity=round(score, 3),
                    )
                new += state is None
            if not candidates and not any(s == "approved" for s in known.values()):
                conn.execute(
                    "UPDATE participants SET match_state = ? WHERE id = ?",
                    ("no_match" if scores else "waiting", person["id"]),
                )
        return new

    def _reference_vectors(self, event_id: str, participant_id: str) -> np.ndarray | None:
        rows = self._db.all(
            "SELECT id, vector FROM reference_images WHERE participant_id = ? AND model = ?",
            (participant_id, EMBEDDING_MODEL),
        )
        if not rows:
            return None
        key = self._app.events.key(event_id)
        return np.stack(
            [
                np.frombuffer(crypto.decrypt(key, r["vector"], f"reference:{r['id']}"), np.float32)
                for r in rows
            ]
        )

    def decide_link(self, participant_id: str, cluster_id: str, approve: bool) -> None:
        """The host confirms or rejects that a participant is the person in a group."""
        person = self._app.participants.get(participant_id)
        cluster = self.get(cluster_id)
        if cluster["event_id"] != person["event_id"]:
            raise NotFound("This person belongs to another event.")
        with self.lock(person["event_id"]):
            if approve:
                if person["registration"] != "face":
                    raise MementoError(f"{person['display_name']} has not agreed to face matching.")
                if cluster["state"] == "opted_out":
                    raise MementoError("This person opted out. Undo that first.")
                owner = self._db.one(
                    "SELECT p.id, p.display_name FROM participant_clusters pc JOIN participants p ON p.id = pc.participant_id "
                    "WHERE pc.cluster_id = ? AND pc.state = 'approved' AND p.id != ?",
                    (cluster_id, participant_id),
                )
                if owner:
                    raise Conflict(
                        f"This person is already linked to {owner['display_name']}. Unlink them first."
                    )
            now = now_ms()
            self._db.execute(
                "INSERT INTO participant_clusters (participant_id, cluster_id, state, decided_by, created_at, decided_at) "
                "VALUES (?,?,?,'host',?,?) ON CONFLICT DO UPDATE SET state = excluded.state, decided_by = 'host', decided_at = excluded.decided_at",
                (participant_id, cluster_id, "approved" if approve else "rejected", now, now),
            )
            self._app.audit.record(
                "match.confirmed" if approve else "match.rejected",
                event_id=person["event_id"],
                participant=person,
                sensitive=True,
            )
            if approve and not self._app.events.policy(person["event_id"]).keep_reference_images:
                self._app.participants.drop_reference_files(participant_id)
            self.sync_galleries(person["event_id"])
        self._app.bus.publish("people", "participants")

    def unlink(self, participant_id: str, cluster_id: str) -> None:
        person = self._app.participants.get(participant_id)
        self._db.execute(
            "DELETE FROM participant_clusters WHERE participant_id = ? AND cluster_id = ?",
            (participant_id, cluster_id),
        )
        self._app.audit.record(
            "match.unlinked", event_id=person["event_id"], participant=person, sensitive=True
        )
        self.sync_galleries(person["event_id"])
        self._app.bus.publish("people", "participants")

    # -- review of single items ------------------------------------------------------------------

    def decide_items(self, participant_id: str, asset_ids: List[str], state: str) -> int:
        """Approve or reject items in one participant's gallery; also used for manual assignment."""
        person = self._app.participants.get(participant_id)
        now, count = now_ms(), 0
        with self._db.write() as conn:
            for part in chunked(asset_ids):
                valid = self._db.column(
                    f"SELECT id FROM assets WHERE event_id = ? AND id IN ({marks(part)})",
                    (person["event_id"], *part),
                )
                for asset_id in valid:
                    count += conn.execute(
                        "INSERT INTO participant_assets (participant_id, asset_id, source, state, decided_by, created_at) "
                        "VALUES (?,?,'manual',?,'host',?) ON CONFLICT DO UPDATE SET state = excluded.state, decided_by = 'host'",
                        (participant_id, asset_id, state, now),
                    ).rowcount
            self._app.audit.record(
                "gallery.items_approved" if state == "approved" else "gallery.items_rejected",
                event_id=person["event_id"],
                participant=person,
                items=count,
            )
        self._app.bus.publish("participants", "people")
        return count

    # -- host corrections ------------------------------------------------------------------------

    def get(self, cluster_id: str) -> Row:
        row = self._db.one("SELECT * FROM clusters WHERE id = ?", (cluster_id,))
        if row is None:
            raise NotFound("This person no longer exists.")
        return row

    def detail(self, cluster_id: str) -> Row:
        self.get(cluster_id)
        row = self._db.one(f"{PERSON} WHERE c.id = ?", (cluster_id,))
        assert row is not None
        return row

    def list(self, event_id: str, *, state: str = "anonymous", offset: int = 0, limit: int = 100) -> Row:
        params = (event_id, state)
        total = self._db.value("SELECT COUNT(*) FROM clusters WHERE event_id = ? AND state = ?", params)
        rows = self._db.all(
            f"{PERSON} WHERE c.event_id = ? AND c.state = ? "
            "ORDER BY (p.id IS NOT NULL) DESC, c.asset_count DESC, c.id LIMIT ? OFFSET ?",
            (*params, limit, offset),
        )
        unassigned = self._db.value(
            "SELECT COUNT(*) FROM faces WHERE event_id = ? AND cluster_id IS NULL AND ignored = 0",
            (event_id,),
        )
        counts = self._db.all(
            "SELECT state, COUNT(*) AS n FROM clusters WHERE event_id = ? GROUP BY state", (event_id,)
        )
        return {
            "total": total,
            "people": rows,
            "unassigned_faces": unassigned,
            "counts": {r["state"]: r["n"] for r in counts},
        }

    def faces(self, cluster_id: str, offset: int, limit: int, order: str = "similarity") -> Row:
        self.get(cluster_id)
        total = self._db.value("SELECT COUNT(*) FROM faces WHERE cluster_id = ?", (cluster_id,))
        # Least similar first: mistakes surface at the top of the review list.
        sort = "f.similarity ASC, f.quality" if order == "doubtful" else "f.quality DESC, f.id"
        rows = self._db.all(
            "SELECT f.id, f.asset_id, f.similarity, f.quality, f.frame_ms, f.assigned_by, a.captured_at FROM faces f "
            f"JOIN assets a ON a.id = f.asset_id WHERE f.cluster_id = ? ORDER BY {sort} LIMIT ? OFFSET ?",
            (cluster_id, limit, offset),
        )
        return {"total": total, "faces": rows}

    def unassigned(self, event_id: str, offset: int, limit: int) -> Row:
        clause = "f.event_id = ? AND f.cluster_id IS NULL AND f.ignored = 0"
        return {
            "total": self._db.value(f"SELECT COUNT(*) FROM faces f WHERE {clause}", (event_id,)),
            "faces": self._db.all(
                "SELECT f.id, f.asset_id, f.similarity, f.quality, f.frame_ms, f.assigned_by, a.captured_at FROM faces f "
                f"JOIN assets a ON a.id = f.asset_id WHERE {clause} ORDER BY f.quality DESC, f.id LIMIT ? OFFSET ?",
                (event_id, limit, offset),
            ),
        }

    def merge(self, target_id: str, source_ids: List[str]) -> Row:
        target = self.get(target_id)
        event_id = target["event_id"]
        with self.lock(event_id), self._db.write() as conn:
            for source_id in source_ids:
                source = self.get(source_id)
                if source_id == target_id:
                    continue
                if source["event_id"] != event_id:
                    raise NotFound("People of different events cannot be merged.")
                owners = {
                    r["participant_id"]
                    for r in conn.execute(
                        "SELECT participant_id FROM participant_clusters WHERE cluster_id IN (?, ?) AND state = 'approved'",
                        (target_id, source_id),
                    )
                }
                if len(owners) > 1:
                    raise Conflict(
                        "Both people are linked to different participants. Unlink one of them first."
                    )
                conn.execute(
                    "UPDATE faces SET cluster_id = ?, assigned_by = 'host' WHERE cluster_id = ?",
                    (target_id, source_id),
                )
                for link in conn.execute(
                    "SELECT * FROM participant_clusters WHERE cluster_id = ? AND state = 'approved'",
                    (source_id,),
                ).fetchall():
                    conn.execute("DELETE FROM participant_clusters WHERE cluster_id = ?", (source_id,))
                    conn.execute(
                        "INSERT INTO participant_clusters VALUES (?,?,?,'approved','host',?,?) ON CONFLICT DO UPDATE SET "
                        "state = 'approved', decided_by = 'host', decided_at = excluded.decided_at",
                        (link["participant_id"], target_id, link["similarity"], link["created_at"], now_ms()),
                    )
                if source["state"] == "opted_out":
                    conn.execute("UPDATE clusters SET state = 'opted_out' WHERE id = ?", (target_id,))
                conn.execute("DELETE FROM clusters WHERE id = ?", (source_id,))
            self._recompute_similarity(event_id, target_id)
            self._app.audit.record(
                "people.merged", event_id=event_id, sensitive=True, groups=len(source_ids) + 1
            )
            self.refresh_counts(event_id)
        self._app.bus.publish("people", "participants", "assets")
        return self.get(target_id)

    def _recompute_similarity(self, event_id: str, cluster_id: str) -> None:
        ids = self._db.column("SELECT id FROM faces WHERE cluster_id = ?", (cluster_id,))
        if not ids:
            return
        vectors = self._vectors(event_id, ids)
        centre = clustering.unit(vectors.sum(0))
        self._db.many(
            "UPDATE faces SET similarity = ? WHERE id = ?",
            [(round(float(v @ centre), 4), i) for v, i in zip(vectors, ids, strict=True)],
        )

    def _faces_of(self, face_ids: List[str]) -> tuple[str, List[str]]:
        rows = self._db.all(f"SELECT id, event_id FROM faces WHERE id IN ({marks(face_ids)})", face_ids)
        events = {r["event_id"] for r in rows}
        if len(events) != 1:
            raise NotFound("Choose faces of one event.")
        return events.pop(), [r["id"] for r in rows]

    def move_faces(self, face_ids: List[str], target: str | None) -> str:
        """Split faces off into a new person (``target`` None) or move them to an existing one."""
        event_id, ids = self._faces_of(face_ids)
        with self.lock(event_id), self._db.write() as conn:
            now = now_ms()
            if target is None:
                target = new_id()
                self._db.insert(
                    "clusters", {"id": target, "event_id": event_id, "created_at": now, "updated_at": now}
                )
            elif self.get(target)["event_id"] != event_id:
                raise NotFound("This person belongs to another event.")
            previous = set()
            for face_id in ids:
                old = conn.execute("SELECT cluster_id FROM faces WHERE id = ?", (face_id,)).fetchone()[
                    "cluster_id"
                ]
                if old and old != target:
                    previous.add(old)
                    conn.execute("INSERT OR IGNORE INTO face_rejections VALUES (?, ?)", (face_id, old))
                conn.execute(
                    "DELETE FROM face_rejections WHERE face_id = ? AND cluster_id = ?", (face_id, target)
                )
                conn.execute(
                    "UPDATE faces SET cluster_id = ?, assigned_by = 'host', ignored = 0 WHERE id = ?",
                    (target, face_id),
                )
            for cluster_id in previous:
                pair = tuple(sorted((target, cluster_id)))
                conn.execute("INSERT OR IGNORE INTO cluster_distinct VALUES (?, ?)", pair)
            for cluster_id in {target, *previous}:
                self._recompute_similarity(event_id, cluster_id)
            self._app.audit.record("people.faces_moved", event_id=event_id, sensitive=True, faces=len(ids))
            self.refresh_counts(event_id)
        self._app.bus.publish("people", "participants", "assets")
        return target

    def ignore_faces(self, face_ids: List[str]) -> None:
        """Mark false detections and bystanders so that they are not grouped again."""
        event_id, ids = self._faces_of(face_ids)
        with self.lock(event_id), self._db.write() as conn:
            conn.execute(
                f"UPDATE faces SET ignored = 1, cluster_id = NULL, assigned_by = NULL WHERE id IN ({marks(ids)})",
                ids,
            )
            self.refresh_counts(event_id)
        self._app.bus.publish("people", "assets")

    def set_state(self, cluster_id: str, state: str) -> None:
        cluster = self.get(cluster_id)
        with self._db.write() as conn:
            conn.execute(
                "UPDATE clusters SET state = ?, updated_at = ? WHERE id = ?", (state, now_ms(), cluster_id)
            )
            if state == "opted_out":
                conn.execute("DELETE FROM participant_clusters WHERE cluster_id = ?", (cluster_id,))
            elif cluster["state"] == "opted_out":
                conn.execute(
                    "UPDATE assets SET privacy_hold = 0 WHERE privacy_hold = 1 "
                    "AND id IN (SELECT asset_id FROM faces WHERE cluster_id = ?)",
                    (cluster_id,),
                )
            self._app.audit.record(
                "people.opted_out" if state == "opted_out" else "people.visibility_changed",
                event_id=cluster["event_id"],
                sensitive=True,
                state=state,
            )
            self.sync_galleries(cluster["event_id"])
        self._app.bus.publish("people", "assets", "participants")

    def set_cover(self, cluster_id: str, face_id: str) -> None:
        if not self._db.value("SELECT 1 FROM faces WHERE id = ? AND cluster_id = ?", (face_id, cluster_id)):
            raise NotFound("This face belongs to another person.")
        self._db.update("clusters", cluster_id, {"cover_face_id": face_id})
        self._app.bus.publish("people")

    def merge_suggestions(self, event_id: str, limit: int = 12) -> List[Row]:
        """Pairs of groups that look alike. The host decides; nothing is merged automatically."""
        policy = self._app.events.policy(event_id)
        rows = self._db.all(
            "SELECT f.id, f.cluster_id, f.asset_id, f.frame_ms FROM faces f JOIN clusters c ON c.id = f.cluster_id "
            "WHERE f.event_id = ? AND c.state = 'anonymous' AND f.quality >= 0.45 ORDER BY f.cluster_id",
            (event_id,),
        )
        if not rows:
            return []
        vectors = self._vectors(event_id, [r["id"] for r in rows])
        ids = list(dict.fromkeys(r["cluster_id"] for r in rows))
        index = {c: i for i, c in enumerate(ids)}
        owner = np.array([index[r["cluster_id"]] for r in rows])
        starts = np.flatnonzero(np.r_[True, owner[1:] != owner[:-1]])
        centres = clustering.unit(np.add.reduceat(vectors, starts, 0))
        photos: List[set[str]] = [set() for _ in ids]
        for r in rows:
            if r["frame_ms"] is None:
                photos[index[r["cluster_id"]]].add(r["asset_id"])
        distinct = {(r["a"], r["b"]) for r in self._db.all("SELECT a, b FROM cluster_distinct")}
        out = []
        for start in range(0, len(ids), 1024):
            sims = centres[start : start + 1024] @ centres.T
            for row, col in np.argwhere(sims >= policy.review_threshold + 0.02):
                a, b = start + int(row), int(col)
                if a >= b or photos[a] & photos[b] or tuple(sorted((ids[a], ids[b]))) in distinct:
                    continue
                out.append({"a": ids[a], "b": ids[b], "similarity": round(float(sims[row, col]), 3)})
        out.sort(key=lambda s: s["similarity"], reverse=True)
        covers = {
            r["id"]: r
            for r in self._db.all(
                "SELECT id, cover_face_id, asset_count FROM clusters WHERE event_id = ?", (event_id,)
            )
        }
        return [{**s, "a": covers[s["a"]], "b": covers[s["b"]]} for s in out[:limit]]

    def mark_distinct(self, a: str, b: str) -> None:
        if self.get(a)["event_id"] != self.get(b)["event_id"]:
            raise NotFound("Choose people of one event.")
        first, second = sorted((a, b))
        self._db.execute("INSERT OR IGNORE INTO cluster_distinct VALUES (?, ?)", (first, second))
        self._app.bus.publish("people")

    def review_queue(self, event_id: str | None) -> Row:
        """Everything about identities that waits for a decision by the host."""
        links = self._db.all(
            "SELECT pc.participant_id, pc.cluster_id, pc.similarity, p.display_name, p.event_id, p.status, e.name AS event_name, "
            "c.cover_face_id, c.asset_count, c.face_count, i.kind AS invitation_kind, o.display_name AS owner_name, "
            "(SELECT r.id FROM reference_images r WHERE r.participant_id = p.id AND r.file IS NOT NULL ORDER BY r.created_at LIMIT 1) AS reference_id "
            "FROM participant_clusters pc JOIN participants p ON p.id = pc.participant_id JOIN clusters c ON c.id = pc.cluster_id "
            "JOIN events e ON e.id = p.event_id LEFT JOIN invitations i ON i.id = p.invitation_id "
            "LEFT JOIN participant_clusters oc ON oc.cluster_id = c.id AND oc.state = 'approved' "
            "LEFT JOIN participants o ON o.id = oc.participant_id "
            "WHERE pc.state = 'pending' AND (? IS NULL OR p.event_id = ?) ORDER BY p.display_name, pc.similarity DESC",
            (event_id, event_id),
        )
        items = self._db.all(
            "SELECT pa.participant_id, p.display_name, p.event_id, e.name AS event_name, COUNT(*) AS items "
            "FROM participant_assets pa JOIN participants p ON p.id = pa.participant_id "
            "JOIN events e ON e.id = p.event_id JOIN assets a ON a.id = pa.asset_id "
            "WHERE pa.state = 'pending' AND a.trashed_at IS NULL AND (? IS NULL OR p.event_id = ?) GROUP BY pa.participant_id",
            (event_id, event_id),
        )
        return {"links": links, "items": items}

    # -- deletion --------------------------------------------------------------------------------

    def forget_participant_faces(self, participant_id: str) -> int:
        """Withdraw consent: erase references, links and the stored embeddings of the linked faces."""
        person = self._app.participants.get(participant_id)
        event_id = person["event_id"]
        self._app.participants.drop_reference_files(participant_id)
        with self.lock(event_id), self._db.write() as conn:
            clusters = self._db.column(
                "SELECT cluster_id FROM participant_clusters WHERE participant_id = ? AND state = 'approved'",
                (participant_id,),
            )
            removed = 0
            for cluster_id in clusters:
                faces = "SELECT id FROM faces WHERE cluster_id = ?"
                removed += conn.execute(
                    f"DELETE FROM face_embeddings WHERE face_id IN ({faces})", (cluster_id,)
                ).rowcount
                conn.execute(f"DELETE FROM face_crops WHERE face_id IN ({faces})", (cluster_id,))
                conn.execute(
                    "UPDATE faces SET ignored = 1, cluster_id = NULL, assigned_by = NULL, similarity = NULL WHERE cluster_id = ?",
                    (cluster_id,),
                )
            conn.execute("DELETE FROM participant_clusters WHERE participant_id = ?", (participant_id,))
            conn.execute("DELETE FROM reference_images WHERE participant_id = ?", (participant_id,))
            conn.execute(
                "DELETE FROM participant_assets WHERE participant_id = ? AND source = 'face'",
                (participant_id,),
            )
            self.refresh_counts(event_id)
        self._checkpoint()
        self._app.bus.publish("people", "participants", "assets")
        return removed

    def purge_biometrics(self, event_id: str, reason: str) -> int:
        """Erase all face data of an event but keep media, manual assignments and shared collections."""
        with self.lock(event_id):
            files = self._db.column(
                "SELECT file FROM reference_images WHERE event_id = ? AND file IS NOT NULL", (event_id,)
            )
            with self._db.write() as conn:
                # Without face data an opt-out can no longer be derived, so existing holds become permanent.
                conn.execute(
                    "UPDATE assets SET privacy_hold = 2 WHERE event_id = ? AND privacy_hold = 1", (event_id,)
                )
                removed = conn.execute("DELETE FROM faces WHERE event_id = ?", (event_id,)).rowcount
                conn.execute("DELETE FROM reference_images WHERE event_id = ?", (event_id,))
                conn.execute("DELETE FROM clusters WHERE event_id = ?", (event_id,))
                conn.execute(
                    "DELETE FROM analysis_state WHERE stage = 'faces' AND asset_id IN (SELECT id FROM assets WHERE event_id = ?)",
                    (event_id,),
                )
                conn.execute(
                    "UPDATE participants SET registration = 'manual', match_state = 'none' WHERE event_id = ? AND registration = 'face'",
                    (event_id,),
                )
                # Nobody loses access to photos they already received; only the face data goes.
                conn.execute(
                    "UPDATE participant_assets SET source = 'manual' WHERE source = 'face' AND state = 'approved' "
                    "AND participant_id IN (SELECT id FROM participants WHERE event_id = ?)",
                    (event_id,),
                )
                conn.execute(
                    "DELETE FROM participant_assets WHERE source = 'face' AND participant_id IN (SELECT id FROM participants WHERE event_id = ?)",
                    (event_id,),
                )
                conn.execute("UPDATE events SET biometrics_purged_at = ? WHERE id = ?", (now_ms(), event_id))
                self._app.audit.record(
                    "biometrics.deleted",
                    actor="system",
                    event_id=event_id,
                    sensitive=True,
                    faces=removed,
                    reason=reason,
                )
            for name in files:
                unlink_quietly(self._app.paths.secure / event_id / name)
        self._checkpoint()
        self._app.bus.publish("people", "participants", "assets", "events")
        return removed

    def _checkpoint(self) -> None:
        """Move deletions into the main file so that no copy of the data stays behind in the write-ahead log."""
        self._db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")

"""Scene categories, collections and similar-photo groups."""

from __future__ import annotations

import hashlib
import json
from builtins import list as List
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal

import numpy as np
from pydantic import Field

from ..db import Row, chunked, marks
from ..ml import categories as builtin
from ..ml.clip import CLIP_DIM, CLIP_MODEL
from ..settings import Model, validation_message
from ..util import Conflict, MementoError, NotFound, new_id, now_ms

if TYPE_CHECKING:
    from ..app import App


class Rules(Model):
    """Filter of a smart collection. Conditions are combined with AND, listed categories with OR."""

    categories: List[str] = Field(default_factory=list, max_length=50)
    people: Literal["none", "any", "group"] | None = None
    kind: Literal["photo", "video"] | None = None
    country: str | None = Field(default=None, max_length=120)
    city: str | None = Field(default=None, max_length=120)
    date_from: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    date_to: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    tag: str | None = Field(default=None, max_length=60)
    min_quality: float | None = Field(default=None, ge=0, le=1)
    featured: bool | None = None
    query: str | None = Field(default=None, max_length=200)

    def is_empty(self) -> bool:
        return not any(v not in (None, [], "") for v in self.model_dump().values())


class Categories:
    def __init__(self, app: App) -> None:
        self._app = app
        self._db = app.db
        self._cache: tuple[List[Row], List[np.ndarray], np.ndarray] | None = None

    def seed(self) -> None:
        """Create or complete the built-in categories; names chosen by the host are kept."""
        with self._db.write():
            for position, c in enumerate(builtin.BUILTIN):
                self._db.insert(
                    "categories",
                    {
                        "id": new_id(),
                        "key": c.key,
                        "name": c.name,
                        "builtin": 1,
                        "source": c.source,
                        "prompts": json.dumps(c.prompts),
                        "threshold": 0.6,
                        "position": position,
                        "created_at": now_ms(),
                    },
                    or_ignore=True,
                )

    def list(self) -> List[Row]:
        rows = self._db.all(
            "SELECT c.id, c.key, c.name, c.builtin, c.source, c.prompts, c.threshold, c.enabled, c.position, "
            "(SELECT COUNT(*) FROM asset_categories ac JOIN assets a ON a.id = ac.asset_id "
            " WHERE ac.category_id = c.id AND ac.active = 1 AND a.trashed_at IS NULL) AS items FROM categories c ORDER BY c.position"
        )
        for row in rows:
            row["prompts"] = json.loads(row["prompts"])
        return rows

    def get(self, category_id: str) -> Row:
        row = self._db.one("SELECT * FROM categories WHERE id = ?", (category_id,))
        if row is None:
            raise NotFound("This category does not exist.")
        return row

    def _encode(self, prompts: List[str]) -> bytes:
        return self._app.search.encode([f"a photo of {p}" for p in prompts]).astype(np.float32).tobytes()

    @staticmethod
    def _prompts(values: List[str]) -> List[str]:
        out = [" ".join(v.split())[:120] for v in values if v.strip()]
        if not 1 <= len(out) <= 12:
            raise MementoError("Describe the category with one to twelve short phrases.")
        return out

    def create(self, name: str, prompts: List[str]) -> Row:
        name = " ".join(name.split())[:60]
        if not name:
            raise MementoError("Enter a name for the category.")
        if self._db.value("SELECT 1 FROM categories WHERE name = ? COLLATE NOCASE", (name,)):
            raise Conflict("A category with this name already exists.")
        phrases = self._prompts(prompts)
        vectors = self._encode(phrases)
        category_id = new_id()
        self._db.insert(
            "categories",
            {
                "id": category_id,
                "name": name,
                "prompts": json.dumps(phrases),
                "vectors": vectors,
                "position": (self._db.value("SELECT MAX(position) FROM categories") or 0) + 1,
                "created_at": now_ms(),
            },
        )
        self.changed()
        return self.get(category_id)

    def update(self, category_id: str, values: dict[str, Any]) -> Row:
        row = self.get(category_id)
        out: dict[str, Any] = {}
        if values.get("name"):
            out["name"] = " ".join(values["name"].split())[:60]
        if values.get("threshold") is not None:
            out["threshold"] = min(0.99, max(0.05, float(values["threshold"])))
        if values.get("enabled") is not None:
            out["enabled"] = int(values["enabled"])
        if values.get("prompts") is not None:
            if row["builtin"]:
                raise MementoError("The description of built-in categories cannot be changed.")
            phrases = self._prompts(values["prompts"])
            out["prompts"], out["vectors"] = json.dumps(phrases), self._encode(phrases)
        self._db.update("categories", category_id, out)
        if set(out) - {"name"}:
            self.changed()
        self._app.bus.publish("categories", "assets")
        return self.get(category_id)

    def delete(self, category_id: str) -> None:
        if self.get(category_id)["builtin"]:
            raise MementoError("Built-in categories can be turned off but not deleted.")
        self._db.execute("DELETE FROM categories WHERE id = ?", (category_id,))
        self._cache = None
        self._app.bus.publish("categories", "assets")

    def changed(self) -> None:
        """Re-evaluate stored image vectors; the images themselves are not analysed again."""
        self._cache = None
        self._app.jobs.add("categories", dedupe="categories", delay_ms=300)
        self._app.bus.publish("categories")

    def _vectors(self) -> tuple[List[Row], List[np.ndarray], np.ndarray]:
        if self._cache is None:
            shipped = builtin.builtin_vectors()
            rows, vectors = [], []
            for row in self._db.all(
                "SELECT * FROM categories WHERE enabled = 1 AND source = 'clip' ORDER BY position"
            ):
                if row["builtin"] and row["key"] in shipped:
                    vectors.append(shipped[row["key"]])
                elif row["vectors"]:
                    vectors.append(np.frombuffer(row["vectors"], np.float32).reshape(-1, CLIP_DIM))
                else:
                    continue
                rows.append(row)
            self._cache = rows, vectors, shipped["background"]
        return self._cache

    def apply_vectors(self, items: List[tuple[str, bytes]]) -> None:
        """Store categories for ``(asset id, float16 vector)`` pairs without touching the host's corrections."""
        rows, vectors, background = self._vectors()
        if not items or not rows:
            return
        images = np.stack([np.frombuffer(v, np.float16).astype(np.float32) for _, v in items])
        scores = builtin.category_scores(images, vectors, background)
        with self._db.write() as conn:
            for part in chunked([i for i, _ in items]):
                conn.execute(
                    f"DELETE FROM asset_categories WHERE source = 'auto' AND asset_id IN ({marks(part)}) "
                    "AND category_id IN (SELECT id FROM categories WHERE source = 'clip')",
                    part,
                )
            conn.executemany(
                "INSERT OR IGNORE INTO asset_categories (asset_id, category_id, score, source, active) VALUES (?, ?, ?, 'auto', 1)",
                [
                    (items[i][0], rows[j]["id"], round(float(scores[i, j]), 4))
                    for i in range(len(items))
                    for j in range(len(rows))
                    if scores[i, j] >= rows[j]["threshold"]
                ],
            )

    def apply_faces(self, asset_id: str, count: int, largest: float) -> None:
        """Portraits and group photos follow from the detected faces; ``largest`` is relative to the height."""
        keys = []
        if count >= 3:
            keys.append("groups")
        elif 1 <= count <= 2 and largest >= 0.16:
            keys.append("portraits")
        with self._db.write() as conn:
            conn.execute(
                "DELETE FROM asset_categories WHERE asset_id = ? AND source = 'auto' "
                "AND category_id IN (SELECT id FROM categories WHERE source = 'faces')",
                (asset_id,),
            )
            for key in keys:
                conn.execute(
                    "INSERT OR IGNORE INTO asset_categories SELECT ?, id, NULL, 'auto', 1 FROM categories WHERE key = ? AND enabled = 1",
                    (asset_id, key),
                )

    def reapply_all(self, check: Any, progress: Any) -> None:
        total = self._db.value("SELECT COUNT(*) FROM asset_embeddings WHERE model = ?", (CLIP_MODEL,)) or 0
        last, done = "", 0
        while True:
            check()
            rows = self._db.all(
                "SELECT asset_id, vector FROM asset_embeddings WHERE model = ? AND asset_id > ? ORDER BY asset_id LIMIT 1000",
                (CLIP_MODEL, last),
            )
            if not rows:
                break
            self.apply_vectors([(r["asset_id"], r["vector"]) for r in rows])
            last, done = rows[-1]["asset_id"], done + len(rows)
            progress(done / max(1, total))
        with self._db.write() as conn:
            conn.execute(
                "DELETE FROM asset_categories WHERE source = 'auto' AND category_id IN (SELECT id FROM categories WHERE enabled = 0)"
            )
        for event_id in self._db.column("SELECT id FROM events WHERE status = 'active'"):
            self._app.jobs.add_for_event("collections", event_id)
        self._app.bus.publish("assets", "categories")

    def set_for_assets(self, asset_ids: List[str], category_id: str, active: bool) -> int:
        """Manual correction; it survives later analysis."""
        self.get(category_id)
        with self._db.write() as conn:
            conn.executemany(
                "INSERT INTO asset_categories (asset_id, category_id, source, active) VALUES (?, ?, 'host', ?) "
                "ON CONFLICT DO UPDATE SET source = 'host', active = excluded.active",
                [(a, category_id, int(active)) for a in asset_ids],
            )
            events = set()
            for part in chunked(asset_ids):
                events |= {
                    r["event_id"]
                    for r in conn.execute(
                        f"SELECT DISTINCT event_id FROM assets WHERE id IN ({marks(part)})", part
                    )
                }
        for event_id in events:
            self._app.jobs.add_for_event("collections", event_id, delay_ms=1000)
        self._app.bus.publish("assets", "categories")
        return len(asset_ids)


class Collections:
    def __init__(self, app: App) -> None:
        self._app = app
        self._db = app.db

    @staticmethod
    def _rules(value: dict[str, Any] | None) -> Rules:
        try:
            return Rules.model_validate(value or {})
        except ValueError as exc:
            raise MementoError(validation_message(exc)) from exc

    def get(self, collection_id: str) -> Row:
        row = self._db.one("SELECT * FROM collections WHERE id = ?", (collection_id,))
        if row is None:
            raise NotFound("This collection does not exist.")
        row["rules"] = json.loads(row["rules"])
        return row

    def list(self, event_id: str | None) -> List[Row]:
        live = "a.trashed_at IS NULL"
        rows = self._db.all(
            f"SELECT c.*, e.name AS event_name, "
            f"(SELECT COUNT(*) FROM collection_assets ca JOIN assets a ON a.id = ca.asset_id WHERE ca.collection_id = c.id AND ca.state = 'approved' AND {live}) AS approved, "
            f"(SELECT COUNT(*) FROM collection_assets ca JOIN assets a ON a.id = ca.asset_id WHERE ca.collection_id = c.id AND ca.state = 'suggested' AND {live}) AS suggested, "
            f"COALESCE(c.cover_asset_id, (SELECT ca.asset_id FROM collection_assets ca JOIN assets a ON a.id = ca.asset_id "
            f" WHERE ca.collection_id = c.id AND ca.state != 'rejected' AND {live} ORDER BY (ca.state = 'approved') DESC, a.quality DESC LIMIT 1)) AS cover, "
            f"(SELECT json_group_array(participant_id) FROM collection_participants cp WHERE cp.collection_id = c.id) AS participants "
            f"FROM collections c JOIN events e ON e.id = c.event_id WHERE ? IS NULL OR c.event_id = ? ORDER BY e.created_at DESC, c.position, c.name",
            (event_id, event_id),
        )
        for row in rows:
            row["rules"] = json.loads(row["rules"])
            row["participants"] = json.loads(row["participants"])
        return rows

    def create(
        self, event_id: str, name: str, kind: str, rules: dict[str, Any] | None, description: str = ""
    ) -> Row:
        self._app.events.get(event_id)
        name = " ".join(name.split())[:120]
        if not name:
            raise MementoError("Enter a name for the collection.")
        parsed = self._rules(rules)
        if kind == "smart" and parsed.is_empty():
            raise MementoError("Choose at least one condition for a smart collection.")
        collection_id, now = new_id(), now_ms()
        self._db.insert(
            "collections",
            {
                "id": collection_id,
                "event_id": event_id,
                "name": name,
                "description": description[:500],
                "kind": kind,
                "rules": parsed.model_dump_json(exclude_none=True) if kind == "smart" else "{}",
                "position": (
                    self._db.value("SELECT MAX(position) FROM collections WHERE event_id = ?", (event_id,))
                    or 0
                )
                + 1,
                "created_at": now,
                "updated_at": now,
            },
        )
        if kind == "smart":
            self.refresh(collection_id)
        self._app.bus.publish("collections")
        return self.get(collection_id)

    def update(self, collection_id: str, values: dict[str, Any]) -> Row:
        before = self.get(collection_id)
        out: dict[str, Any] = {}
        if values.get("name"):
            out["name"] = " ".join(values["name"].split())[:120]
        if values.get("description") is not None:
            out["description"] = values["description"][:500]
        if values.get("visibility"):
            out["visibility"] = values["visibility"]
        if values.get("auto_publish") is not None:
            out["auto_publish"] = int(values["auto_publish"])
        if "cover_asset_id" in values:
            out["cover_asset_id"] = values["cover_asset_id"]
        if values.get("rules") is not None and before["kind"] == "smart":
            rules = self._rules(values["rules"])
            if rules.is_empty():
                raise MementoError("Choose at least one condition for a smart collection.")
            out["rules"] = rules.model_dump_json(exclude_none=True)
        with self._db.write() as conn:
            self._db.update("collections", collection_id, {**out, "updated_at": now_ms()})
            if values.get("participants") is not None:
                conn.execute("DELETE FROM collection_participants WHERE collection_id = ?", (collection_id,))
                conn.executemany(
                    "INSERT INTO collection_participants SELECT ?, id FROM participants WHERE id = ? AND event_id = ?",
                    [(collection_id, p, before["event_id"]) for p in set(values["participants"])],
                )
            if "visibility" in out and out["visibility"] != before["visibility"]:
                self._app.audit.record(
                    "collection.visibility_changed",
                    event_id=before["event_id"],
                    sensitive=True,
                    name=before["name"],
                    visibility=out["visibility"],
                )
        if before["kind"] == "smart" and ({"rules", "auto_publish", "visibility"} & set(out)):
            self.refresh(collection_id)
        self._app.bus.publish("collections")
        return self.get(collection_id)

    def delete(self, collection_id: str) -> None:
        row = self.get(collection_id)
        self._db.execute("DELETE FROM collections WHERE id = ?", (collection_id,))
        self._app.audit.record("collection.deleted", event_id=row["event_id"], name=row["name"])
        self._app.bus.publish("collections")

    def set_items(self, collection_id: str, asset_ids: List[str], state: str) -> int:
        """Host decision about items: ``approved``, ``rejected`` (never suggest again) or ``removed``."""
        row = self.get(collection_id)
        now, count = now_ms(), 0
        with self._db.write() as conn:
            for part in chunked(asset_ids):
                if state == "removed":
                    count += conn.execute(
                        f"DELETE FROM collection_assets WHERE collection_id = ? AND asset_id IN ({marks(part)})",
                        (collection_id, *part),
                    ).rowcount
                    continue
                count += conn.execute(
                    f"INSERT INTO collection_assets (collection_id, asset_id, state, source, added_at) "
                    f"SELECT ?, id, ?, 'host', ? FROM assets WHERE event_id = ? AND id IN ({marks(part)}) "
                    "ON CONFLICT DO UPDATE SET state = excluded.state, source = 'host'",
                    (collection_id, state, now, row["event_id"], *part),
                ).rowcount
            if state == "approved" and row["visibility"] != "private":
                self._app.audit.record(
                    "collection.items_shared", event_id=row["event_id"], name=row["name"], items=count
                )
        self._app.bus.publish("collections", "assets")
        return count

    def approve_suggestions(self, collection_id: str) -> int:
        self.get(collection_id)
        ids = self._db.column(
            "SELECT asset_id FROM collection_assets WHERE collection_id = ? AND state = 'suggested'",
            (collection_id,),
        )
        return self.set_items(collection_id, ids, "approved") if ids else 0

    # -- smart collections -----------------------------------------------------------------------

    def matching(self, event_id: str, rules: Rules) -> List[str]:
        where = [
            "a.event_id = ?",
            "a.trashed_at IS NULL",
            "a.status = 'ready'",
            "a.approval = 'approved'",
            "a.excluded = 0",
        ]
        params: List[Any] = [event_id]
        if rules.categories:
            keys = rules.categories
            where.append(
                "a.id IN (SELECT ac.asset_id FROM asset_categories ac JOIN categories c ON c.id = ac.category_id "
                f"WHERE ac.active = 1 AND (c.id IN ({marks(keys)}) OR c.key IN ({marks(keys)})))"
            )
            params += [*keys, *keys]
        if rules.people == "none":
            # NULL means "not analysed yet" and must not count as "nobody visible".
            where.append("a.face_count = 0")
        elif rules.people == "any":
            where.append("a.face_count > 0")
        elif rules.people == "group":
            where.append("a.face_count >= 3")
        for clause, value in (
            ("a.kind = ?", rules.kind),
            ("a.captured_at >= ?", rules.date_from),
            ("a.captured_at < ?", rules.date_to + "T24" if rules.date_to else None),
            ("a.quality >= ?", rules.min_quality),
            ("a.id IN (SELECT asset_id FROM asset_metadata WHERE country = ?)", rules.country),
            ("a.id IN (SELECT asset_id FROM asset_metadata WHERE city = ?)", rules.city),
            (
                "a.id IN (SELECT t.asset_id FROM asset_tags t JOIN tags g ON g.id = t.tag_id WHERE g.name = ?)",
                rules.tag,
            ),
        ):
            if value is not None:
                where.append(clause)
                params.append(value)
        if rules.featured:
            where.append("a.featured = 1")
        ids = self._db.column(f"SELECT a.id FROM assets a WHERE {' AND '.join(where)}", params)
        if rules.query:
            if not self._app.search.available():
                return []
            found = {r["id"] for r in self._app.search.query(rules.query, event_id, limit=5000)}
            ids = [i for i in ids if i in found]
        return ids

    def refresh(self, collection_id: str) -> None:
        """Update suggestions. Items are only published without review when event and collection both allow it."""
        row = self.get(collection_id)
        if row["kind"] != "smart":
            return
        ids = self.matching(row["event_id"], self._rules(row["rules"]))
        policy = self._app.events.policy(row["event_id"])
        publish = policy.auto_publish and row["auto_publish"] and row["visibility"] != "private"
        state = "approved" if publish else "suggested"
        with self._db.write() as conn:
            conn.execute("DROP TABLE IF EXISTS temp.matched")
            conn.execute("CREATE TEMP TABLE matched (id TEXT PRIMARY KEY)")
            conn.executemany("INSERT INTO matched VALUES (?)", [(i,) for i in ids])
            # Everything added by the rule leaves again when it stops matching, for example because a face
            # was found later. Decisions by the host stay.
            conn.execute(
                "DELETE FROM collection_assets WHERE collection_id = ? AND source = 'rule' AND asset_id NOT IN (SELECT id FROM matched)",
                (collection_id,),
            )
            conn.execute(
                "INSERT INTO collection_assets (collection_id, asset_id, state, source, added_at) "
                "SELECT ?, id, ?, 'rule', ? FROM matched WHERE true ON CONFLICT DO UPDATE SET state = excluded.state "
                "WHERE collection_assets.source = 'rule'",
                (collection_id, state, now_ms()),
            )
            conn.execute("DROP TABLE matched")

    def refresh_event(self, event_id: str) -> None:
        for collection_id in self._db.column(
            "SELECT id FROM collections WHERE event_id = ? AND kind = 'smart'", (event_id,)
        ):
            self.refresh(collection_id)
        self._app.bus.publish("collections")


def _worth_keeping(member: Row) -> tuple[float, int, int]:
    """Quality only counts in clear steps; among equals the largest picture and then the least compressed file wins."""
    return round(member["quality"] or 0, 1), (member["width"] or 0) * (member["height"] or 0), member["size"]


class Similar:
    """Near-duplicates and bursts, found by perceptual hash and capture time."""

    DUPLICATE_BITS = 6
    BURST_BITS = 16
    BURST_GAP_S = 2.0

    def __init__(self, app: App) -> None:
        self._app = app
        self._db = app.db

    def rebuild(self, event_id: str) -> int:
        rows = self._db.all(
            "SELECT a.id, a.phash, a.captured_at, a.width, a.height, a.color, a.quality, a.size, a.captured_source, "
            "COALESCE(m.camera_model, '') AS camera FROM assets a LEFT JOIN asset_metadata m ON m.asset_id = a.id "
            "WHERE a.event_id = ? AND a.kind = 'photo' AND a.status = 'ready' AND a.trashed_at IS NULL "
            "AND a.phash IS NOT NULL ORDER BY a.captured_at, a.original_name",
            (event_id,),
        )
        bursts = self._bursts(rows)
        in_burst = {r["id"] for group in bursts for r in group}
        groups = [("burst", g) for g in bursts] + [("duplicate", g) for g in self._duplicates(rows, in_burst)]
        wanted = {}
        for kind, members in groups:
            signature = hashlib.sha256("|".join(sorted(m["id"] for m in members)).encode()).hexdigest()[:32]
            wanted[signature] = (kind, members)
        with self._db.write() as conn:
            existing = {
                r["signature"]: r["id"]
                for r in conn.execute("SELECT id, signature FROM stacks WHERE event_id = ?", (event_id,))
            }
            for signature, stack_id in existing.items():
                if signature not in wanted:
                    conn.execute("DELETE FROM stacks WHERE id = ? AND resolved = 0", (stack_id,))
            for signature, (kind, members) in wanted.items():
                if signature in existing:
                    continue
                stack_id = new_id()
                self._db.insert(
                    "stacks",
                    {"id": stack_id, "event_id": event_id, "kind": kind, "signature": signature},
                    or_ignore=True,
                )
                best = max(members, key=_worth_keeping)
                conn.executemany(
                    "INSERT OR IGNORE INTO stack_assets VALUES (?, ?, ?)",
                    [(stack_id, m["id"], int(m is best)) for m in members],
                )
        self._app.bus.publish("assets")
        return len(wanted)

    def _bursts(self, rows: List[Row]) -> List[List[Row]]:
        from ..media.images import hamming

        out: List[List[Row]] = []
        current: List[Row] = []
        by_camera: dict[str, List[Row]] = {}
        for row in rows:
            if row["captured_source"] == "exif":
                by_camera.setdefault(row["camera"], []).append(row)
        for shots in by_camera.values():
            current = []
            for row in shots:
                if current:
                    previous = current[-1]
                    gap = _seconds(row["captured_at"]) - _seconds(previous["captured_at"])
                    if (
                        gap <= self.BURST_GAP_S
                        and hamming(row["phash"], previous["phash"]) <= self.BURST_BITS
                    ):
                        current.append(row)
                        continue
                    if len(current) >= 3:
                        out.append(current)
                current = [row]
            if len(current) >= 3:
                out.append(current)
        return out

    def _duplicates(self, rows: List[Row], skip: set[str]) -> List[List[Row]]:
        items = [r for r in rows if r["id"] not in skip]
        if len(items) < 2:
            return []
        hashes = np.array([r["phash"] for r in items], np.int64).view(np.uint64)
        ratio = np.array([(r["width"] or 1) / (r["height"] or 1) for r in items], np.float32)
        color = np.array(
            [[int((r["color"] or "#808080")[i : i + 2], 16) for i in (1, 3, 5)] for r in items], np.float32
        )
        parent = list(range(len(items)))

        def find(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        for start in range(0, len(items), 1024):
            block = hashes[start : start + 1024, None]
            near = np.bitwise_count(block ^ hashes[None]) <= self.DUPLICATE_BITS
            for row, j in np.argwhere(near):
                i = start + int(row)
                j = int(j)
                # Flat images share hashes by accident; proportions and overall colour have to agree as well.
                if (
                    i < j
                    and abs(ratio[i] / ratio[j] - 1) < 0.03
                    and float(np.abs(color[i] - color[j]).max()) < 24
                ):
                    parent[find(j)] = find(i)
        groups: dict[int, List[Row]] = {}
        for i, row in enumerate(items):
            groups.setdefault(find(i), []).append(row)
        return [g for g in groups.values() if len(g) > 1]


def _seconds(stamp: str) -> float:
    return datetime.fromisoformat(stamp).timestamp()

"""What a participant may see. Every participant-facing media request goes through this module."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..db import Row, chunked, marks
from ..util import NotFound, now_ms
from .library import SHAPE, shape_layout

if TYPE_CHECKING:
    from ..app import App

#: Assets a participant was given: personal items, approved items of collections open to them, own uploads.
_GRANTED = """
    SELECT asset_id FROM participant_assets WHERE participant_id = :pid AND state = 'approved'
    UNION
    SELECT ca.asset_id FROM collection_assets ca JOIN collections c ON c.id = ca.collection_id
     WHERE c.event_id = :eid AND ca.state = 'approved' AND (c.visibility = 'shared' OR (c.visibility = 'restricted'
       AND EXISTS (SELECT 1 FROM collection_participants cp WHERE cp.collection_id = c.id AND cp.participant_id = :pid)))
    UNION
    SELECT id FROM assets WHERE contributor_id = :pid
"""

#: Conditions that override every grant.
VISIBLE = f"""
    a.event_id = :eid AND a.trashed_at IS NULL AND a.status = 'ready' AND a.excluded = 0
    AND ((a.contributor_id = :pid AND a.approval != 'rejected')
         OR (a.approval = 'approved' AND (a.privacy_hold = 0 OR a.hold_override = 1)))
    AND a.id IN ({_GRANTED})
"""

_PERSONAL = (
    "a.id IN (SELECT asset_id FROM participant_assets WHERE participant_id = :pid AND state = 'approved')"
)
_COLLECTION = (
    "a.id IN (SELECT ca.asset_id FROM collection_assets ca JOIN collections c ON c.id = ca.collection_id "
    "WHERE c.section = '{0}' AND c.event_id = :eid AND ca.state = 'approved' AND (c.visibility = 'shared' OR "
    "(c.visibility = 'restricted' AND EXISTS (SELECT 1 FROM collection_participants cp "
    "WHERE cp.collection_id = c.id AND cp.participant_id = :pid))))"
)

SECTIONS: dict[str, tuple[str, str]] = {
    "all": ("All my memories", "1=1"),
    "photos": ("Photos of me", f"a.kind = 'photo' AND {_PERSONAL}"),
    "videos": ("Videos of me", f"a.kind = 'video' AND {_PERSONAL}"),
    "group": ("Group memories featuring me", f"a.face_count >= 3 AND {_PERSONAL}"),
    "landscapes": ("Shared landscapes", _COLLECTION.format("landscapes")),
    "wildlife": ("Shared wildlife", _COLLECTION.format("wildlife")),
    "places": ("Shared places", _COLLECTION.format("places")),
    "favorites": ("Favorites", "a.id IN (SELECT asset_id FROM favorites WHERE participant_id = :pid)"),
    "recent": ("Recently added", "a.added_at >= :recent"),
    "featured": ("Highlights", "a.featured = 1"),
    "uploads": ("My uploads", "a.contributor_id = :pid"),
}

RECENT_MS = 3 * 86_400_000

_ITEM = (
    "a.id, a.kind, a.original_name AS name, a.size, a.captured_at, a.width, a.height, a.duration_ms, a.color, "
    "a.approval, EXISTS (SELECT 1 FROM favorites f WHERE f.participant_id = :pid AND f.asset_id = a.id) AS favorite"
)


class Gallery:
    def __init__(self, app: App) -> None:
        self._app = app
        self._db = app.db

    @staticmethod
    def _base(person: Row) -> dict[str, Any]:
        return {"pid": person["id"], "eid": person["event_id"], "recent": now_ms() - RECENT_MS}

    def _where(self, person: Row, f: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        params = self._base(person)
        clauses = [VISIBLE, SECTIONS[f.get("section") or "all"][1]]
        if f.get("collection_id"):
            clauses.append(
                "a.id IN (SELECT ca.asset_id FROM collection_assets ca JOIN collections c ON c.id = ca.collection_id "
                "WHERE c.id = :collection AND c.event_id = :eid AND ca.state = 'approved' AND (c.visibility = 'shared' "
                "OR (c.visibility = 'restricted' AND EXISTS (SELECT 1 FROM collection_participants cp "
                "WHERE cp.collection_id = c.id AND cp.participant_id = :pid))))"
            )
            params["collection"] = f["collection_id"]
        if f.get("kind"):
            clauses.append("a.kind = :kind")
            params["kind"] = f["kind"]
        if f.get("category_id"):
            clauses.append(
                "a.id IN (SELECT asset_id FROM asset_categories WHERE category_id = :category AND active = 1)"
            )
            params["category"] = f["category_id"]
        if f.get("date_from"):
            clauses.append("a.captured_at >= :date_from")
            params["date_from"] = f["date_from"]
        if f.get("date_to"):
            clauses.append("a.captured_at < :date_to")
            params["date_to"] = f["date_to"] + "T24"
        return " AND ".join(f"({c})" for c in clauses), params

    # -- the gate --------------------------------------------------------------------------------

    def authorize(self, person: Row, asset_id: str) -> Row:
        """Return the asset if this participant may see it now, otherwise behave as if it did not exist."""
        row = self._db.one(
            f"SELECT a.* FROM assets a WHERE a.id = :asset AND {VISIBLE}",
            {**self._base(person), "asset": asset_id},
        )
        if row is None:
            raise NotFound("This item is not available.")
        return row

    def authorized(self, person: Row, asset_ids: list[str]) -> list[str]:
        """The subset of ``asset_ids`` this participant may see, in timeline order."""
        found: list[Row] = []
        for part in chunked(list(dict.fromkeys(asset_ids))):
            names = {f"i{n}": v for n, v in enumerate(part)}
            keys = ",".join(f":{n}" for n in names)
            found += self._db.all(
                f"SELECT a.id, a.captured_at FROM assets a WHERE a.id IN ({keys}) AND {VISIBLE}",
                {**self._base(person), **names},
            )
        return [r["id"] for r in sorted(found, key=lambda r: (r["captured_at"], r["id"]))]

    # -- browsing --------------------------------------------------------------------------------

    def overview(self, person: Row) -> Row:
        params = self._base(person)
        sums = ", ".join(f"COALESCE(SUM({clause}), 0) AS n_{key}" for key, (_, clause) in SECTIONS.items())
        row = self._db.one(
            f"SELECT COUNT(*) AS items, COALESCE(SUM(a.size), 0) AS bytes, COALESCE(SUM(a.kind = 'video'), 0) AS videos, "
            f"{sums} FROM assets a WHERE {VISIBLE}",
            params,
        )
        assert row is not None
        collections = self._db.all(
            f"SELECT c.id, c.name, c.description, c.section, COUNT(a.id) AS items, "
            f"COALESCE(MAX(CASE WHEN a.id = c.cover_asset_id THEN a.id END), MIN(a.id)) AS cover "
            f"FROM collections c JOIN collection_assets ca ON ca.collection_id = c.id AND ca.state = 'approved' "
            f"JOIN assets a ON a.id = ca.asset_id WHERE c.event_id = :eid AND {VISIBLE} AND (c.visibility = 'shared' "
            f"OR (c.visibility = 'restricted' AND EXISTS (SELECT 1 FROM collection_participants cp "
            f"WHERE cp.collection_id = c.id AND cp.participant_id = :pid))) GROUP BY c.id ORDER BY c.position, c.name",
            params,
        )
        categories = self._db.all(
            f"SELECT c.id, c.name, COUNT(*) AS items FROM asset_categories ac JOIN categories c ON c.id = ac.category_id "
            f"JOIN assets a ON a.id = ac.asset_id WHERE ac.active = 1 AND {VISIBLE} GROUP BY c.id ORDER BY c.position",
            params,
        )
        return {
            "items": row["items"],
            "videos": row["videos"],
            "bytes": row["bytes"],
            "sections": [
                {"key": k, "title": title, "items": row[f"n_{k}"]} for k, (title, _) in SECTIONS.items()
            ],
            "collections": collections,
            "categories": categories,
        }

    def layout(self, person: Row, f: dict[str, Any]) -> dict[str, Any]:
        where, params = self._where(person, f)
        rows = self._db.all(
            f"SELECT {SHAPE} FROM assets a WHERE {where} ORDER BY a.captured_at DESC, a.id", params
        )
        return shape_layout(rows, by_day=True)

    def page(self, person: Row, f: dict[str, Any], offset: int, limit: int) -> list[Row]:
        where, params = self._where(person, f)
        return self._db.all(
            f"SELECT {_ITEM} FROM assets a WHERE {where} ORDER BY a.captured_at DESC, a.id LIMIT :limit OFFSET :offset",
            {**params, "limit": limit, "offset": offset},
        )

    def ids(self, person: Row, f: dict[str, Any]) -> list[str]:
        where, params = self._where(person, f)
        return self._db.column(
            f"SELECT a.id FROM assets a WHERE {where} ORDER BY a.captured_at DESC, a.id", params
        )

    def audience(self, asset: Row) -> list[Row]:
        """Active participants who can see this item now, by the very rule that guards their requests."""
        return self._db.all(
            "SELECT p.id, p.display_name FROM participants p WHERE p.event_id = :eid AND p.status = 'active' "
            f"AND EXISTS (SELECT 1 FROM assets a WHERE a.id = :asset AND {VISIBLE.replace(':pid', 'p.id')}) "
            "ORDER BY p.display_name COLLATE NOCASE",
            {"eid": asset["event_id"], "asset": asset["id"]},
        )

    def item(self, person: Row, asset_id: str) -> Row:
        self.authorize(person, asset_id)
        item = self._db.one(
            f"SELECT {_ITEM}, a.contributor_name, m.camera_model, m.city, m.country FROM assets a "
            "LEFT JOIN asset_metadata m ON m.asset_id = a.id WHERE a.id = :asset",
            {**self._base(person), "asset": asset_id},
        )
        assert item is not None
        if self._app.events.policy(person["event_id"]).strip_metadata:
            # The host chose not to share where and with what the media was taken.
            for field in ("camera_model", "city", "country"):
                item[field] = None
        item["personal"] = bool(
            self._db.value(
                "SELECT 1 FROM participant_assets WHERE participant_id = ? AND asset_id = ? AND state = 'approved'",
                (person["id"], asset_id),
            )
        )
        # Only the participant's own appearances; those of others are never disclosed.
        spans = self._db.all(
            "SELECT v.start_ms, v.end_ms FROM video_appearances v JOIN faces f ON f.id = v.face_id "
            "JOIN participant_clusters pc ON pc.cluster_id = f.cluster_id AND pc.state = 'approved' "
            "WHERE v.asset_id = ? AND pc.participant_id = ? AND f.ignored = 0 ORDER BY v.start_ms",
            (asset_id, person["id"]),
        )
        item["appearances"] = _merge_spans(spans) if item["personal"] else []
        return item

    def set_favorite(self, person: Row, asset_id: str, favorite: bool) -> None:
        self.authorize(person, asset_id)
        if favorite:
            self._db.execute(
                "INSERT OR IGNORE INTO favorites VALUES (?, ?, ?)", (person["id"], asset_id, now_ms())
            )
        else:
            self._db.execute(
                "DELETE FROM favorites WHERE participant_id = ? AND asset_id = ?", (person["id"], asset_id)
            )

    def totals(self, person: Row, asset_ids: list[str]) -> Row:
        ids = self.authorized(person, asset_ids)
        original = optimized = 0
        for part in chunked(ids):
            row = self._db.one(
                f"SELECT COALESCE(SUM(a.size), 0) AS original, COALESCE(SUM(COALESCE("
                f"(SELECT r.size FROM renditions r WHERE r.asset_id = a.id AND r.kind = CASE a.kind WHEN 'video' THEN 'proxy' ELSE 'preview' END), "
                f"a.size)), 0) AS optimized FROM assets a WHERE a.id IN ({marks(part)})",
                part,
            )
            assert row is not None
            original += row["original"]
            optimized += row["optimized"]
        return {"items": len(ids), "bytes": original, "optimized_bytes": optimized}


def _merge_spans(rows: list[Row]) -> list[Row]:
    out: list[Row] = []
    for row in rows:
        if out and row["start_ms"] <= out[-1]["end_ms"] + 1000:
            out[-1]["end_ms"] = max(out[-1]["end_ms"], row["end_ms"])
        else:
            out.append(dict(row))
    return out

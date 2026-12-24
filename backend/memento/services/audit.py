"""Append-only record of sensitive actions. Never stores tokens, embeddings or file paths."""

from __future__ import annotations

import json
from typing import Any

from ..db import Database, Row
from ..util import now_ms


class Audit:
    def __init__(self, db: Database) -> None:
        self._db = db

    def record(
        self,
        action: str,
        *,
        actor: str = "host",
        event_id: str | None = None,
        participant: Row | None = None,
        sensitive: bool = False,
        **detail: Any,
    ) -> None:
        name = self._db.value("SELECT name FROM events WHERE id = ?", (event_id,)) if event_id else None
        self._db.insert(
            "audit_log",
            {
                "at": now_ms(),
                "event_id": event_id,
                "event_name": name,
                "actor": actor,
                "actor_id": participant["id"] if participant else None,
                "actor_name": participant["display_name"] if participant else None,
                "action": action,
                "sensitive": int(sensitive),
                "detail": json.dumps(detail),
            },
        )

    def list(
        self,
        *,
        event_id: str | None = None,
        sensitive: bool | None = None,
        actor: str | None = None,
        before: int | None = None,
        limit: int = 100,
    ) -> list[Row]:
        where, params = ["1=1"], []
        for clause, value in (
            ("event_id = ?", event_id),
            ("sensitive = ?", None if sensitive is None else int(sensitive)),
            ("actor = ?", actor),
            ("id < ?", before),
        ):
            if value is not None:
                where.append(clause)
                params.append(value)
        rows = self._db.all(
            f"SELECT * FROM audit_log WHERE {' AND '.join(where)} ORDER BY id DESC LIMIT ?", (*params, limit)
        )
        for row in rows:
            row["detail"] = json.loads(row["detail"])
        return rows

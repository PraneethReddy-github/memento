"""Natural-language search over local CLIP embeddings."""

from __future__ import annotations

import threading
from collections import OrderedDict
from typing import TYPE_CHECKING

import numpy as np

from ..db import Row
from ..ml.clip import CLIP_DIM, CLIP_MODEL

if TYPE_CHECKING:
    from ..app import App

#: Similarities below this are unrelated to the query for ViT-B/32.
FLOOR = 0.2
MAX_CACHED_VECTORS = 200_000


class Search:
    def __init__(self, app: App) -> None:
        self._app = app
        self._db = app.db
        self._lock = threading.Lock()
        self._matrices: OrderedDict[str, tuple[int, list[str], np.ndarray]] = OrderedDict()
        self._texts: OrderedDict[str, np.ndarray] = OrderedDict()

    def available(self) -> bool:
        return self._app.models.has("search")

    def forget_event(self, event_id: str) -> None:
        with self._lock:
            self._matrices.pop(event_id, None)

    def encode(self, texts: list[str]) -> np.ndarray:
        """Text vectors, cached for repeated queries."""
        with self._lock:
            missing = [t for t in dict.fromkeys(texts) if t not in self._texts]
        if missing:
            self._app.models.require("search")
            raw = self._app.jobs.pools["interactive"].run("text", {"texts": missing}, timeout=90)
            vectors = np.frombuffer(raw, np.float32).reshape(-1, CLIP_DIM)
            with self._lock:
                for text, vector in zip(missing, vectors, strict=True):
                    self._texts[text] = vector
                while len(self._texts) > 500:
                    self._texts.popitem(last=False)
        with self._lock:
            return np.stack([self._texts[t] for t in texts])

    def matrix(self, event_id: str) -> tuple[list[str], np.ndarray]:
        """All image vectors of an event. Bounded: the least recently used events are dropped."""
        stamp = self._db.value(
            "SELECT COUNT(*) + COALESCE(MAX(rowid), 0) FROM asset_embeddings WHERE event_id = ?", (event_id,)
        )
        with self._lock:
            cached = self._matrices.get(event_id)
            if cached and cached[0] == stamp:
                self._matrices.move_to_end(event_id)
                return cached[1], cached[2]
        rows = self._db.all(
            "SELECT asset_id, vector FROM asset_embeddings WHERE event_id = ? AND model = ?",
            (event_id, CLIP_MODEL),
        )
        ids = [r["asset_id"] for r in rows]
        data = (
            np.stack([np.frombuffer(r["vector"], np.float16) for r in rows])
            if rows
            else np.empty((0, CLIP_DIM), np.float16)
        )
        with self._lock:
            self._matrices[event_id] = (stamp, ids, data)
            while (
                len(self._matrices) > 1
                and sum(len(m[1]) for m in self._matrices.values()) > MAX_CACHED_VECTORS
            ):
                self._matrices.popitem(last=False)
        return ids, data

    def query(self, text: str, event_id: str | None, limit: int = 300) -> list[Row]:
        """Items ordered by similarity to a description."""
        text = " ".join(text.split())[:200]
        prompts = [text, f"a photo of {text}"]
        vector = self.encode(prompts).mean(0)
        vector = vector / np.linalg.norm(vector)
        events = [event_id] if event_id else self._db.column("SELECT id FROM events")
        scored: list[tuple[float, str]] = []
        for event in events:
            ids, data = self.matrix(event)
            for start in range(0, len(ids), 8192):
                sims = data[start : start + 8192].astype(np.float32) @ vector
                for i in np.flatnonzero(sims >= FLOOR):
                    scored.append((float(sims[i]), ids[start + int(i)]))
        scored.sort(reverse=True)
        if scored:
            # Results far behind the best one only dilute the list.
            cut = scored[0][0] - 0.07
            scored = [s for s in scored if s[0] >= cut]
        return [{"id": asset_id, "similarity": round(score, 4)} for score, asset_id in scored[:limit]]

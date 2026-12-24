"""Shared fixtures.

Most tests run the real job handlers in this process, without worker processes, and use synthetic face vectors. That
keeps them fast and exact. Tests marked ``models`` use the real models and are skipped when these are not available;
set ``MEMENTO_TEST_MODELS`` to a folder with the model files to run them.
"""

from __future__ import annotations

import io
import os
import random
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image, ImageDraw
from starlette.testclient import TestClient

from memento.api.admin import create_admin_app
from memento.api.portal import create_portal_app
from memento.app import App
from memento.jobs import tasks
from memento.jobs.workers import TaskFailed
from memento.ml.faces import EMBEDDING_DIM, EMBEDDING_MODEL
from memento.util import MementoError

MEDIA = Path(__file__).parent / "media"
MODELS = Path(os.environ["MEMENTO_TEST_MODELS"]) if os.environ.get("MEMENTO_TEST_MODELS") else None
KEY = bytes(range(32))
LAN_HOST = "192.168.1.20:8420"

needs_models = pytest.mark.skipif(MODELS is None, reason="MEMENTO_TEST_MODELS is not set")


class InlinePool:
    """Stands in for a pool of worker processes and runs each task right here."""

    size = 1

    def __init__(self, models: Path) -> None:
        self.runtime = tasks.Runtime(models)

    def run(self, task: str, args: dict[str, Any], **_: Any) -> Any:
        try:
            return tasks.TASKS[task](self.runtime, lambda *a: None, **args)
        except FileNotFoundError as exc:
            raise TaskFailed("The file is no longer available.", code="missing_file") from exc
        except MementoError as exc:
            raise TaskFailed(exc.message, code=exc.code) from exc

    def close(self) -> None: ...

    def configure(self, *_: Any) -> None: ...

    def reap_idle(self) -> None: ...


def inline(core: App) -> App:
    pool = InlinePool(core.paths.models)
    core.jobs.pools = dict.fromkeys(core.jobs.pools, pool)  # type: ignore[arg-type]
    return core


def drain(core: App, limit: int = 2000) -> int:
    """Run all queued jobs, including the ones they create, until nothing is left."""
    done = 0
    while done < limit:
        core.db.execute("UPDATE jobs SET run_after = 0 WHERE state = 'queued'")
        claimed = next(
            (c for p in ("disk", "media", "analysis", "video", "logic") if (c := core.jobs._claim(p))), None
        )
        if claimed is None:
            return done
        core.jobs._execute(*claimed)
        done += 1
    raise AssertionError("The queue never became empty")


def jpeg(seed: int, size: tuple[int, int] = (320, 240), **save: Any) -> bytes:
    """A picture that differs clearly from every other seed."""
    rng = random.Random(seed)
    image = Image.new("RGB", size, tuple(rng.randrange(256) for _ in range(3)))
    draw = ImageDraw.Draw(image)
    for _ in range(14):
        x, y = rng.randrange(size[0]), rng.randrange(size[1])
        w, h = rng.randrange(20, size[0] // 2), rng.randrange(20, size[1] // 2)
        draw.rectangle((x, y, x + w, y + h), fill=tuple(rng.randrange(256) for _ in range(3)))
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=90, **save)
    return buffer.getvalue()


def make_video(path: Path, seconds: float = 2, *args: str, size: str = "320x180") -> Path:
    source = f"testsrc2=size={size}:rate=25:duration={seconds}"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", source, "-pix_fmt", "yuv420p", *args, str(path)],
        check=True,
    )
    return path


class Person:
    """A made-up face: a direction in embedding space. Pictures of it are small deviations."""

    def __init__(self, seed: int) -> None:
        self.rng = np.random.default_rng(seed)
        self.centre = self.rng.normal(size=EMBEDDING_DIM)
        self.centre /= np.linalg.norm(self.centre)

    def vector(self, similarity: float = 0.9) -> bytes:
        """A vector whose cosine similarity to the centre is exactly ``similarity``."""
        noise = self.rng.normal(size=EMBEDDING_DIM)
        noise -= (noise @ self.centre) * self.centre
        noise /= np.linalg.norm(noise)
        value = similarity * self.centre + (1 - similarity**2) ** 0.5 * noise
        return value.astype(np.float32).tobytes()


class World:
    """Short ways to set up events, media, people and participants."""

    def __init__(self, core: App, tmp: Path) -> None:
        self.core = core
        self.tmp = tmp
        self.counter = 0

    def event(self, name: str = "Summer trip", **policy: Any) -> str:
        event = self.core.events.create({"name": name})
        if policy:
            self.core.events.set_policy(event["id"], policy, acknowledged=True)
        return event["id"]

    def photo(self, event_id: str, *people: Person, similarity: float = 0.9, **options: Any) -> str:
        self.counter += 1
        path = self.tmp / f"source-{self.counter}.jpg"
        path.write_bytes(jpeg(self.counter))
        outcome, asset_id = self.core.library.ingest(event_id, path, mode="copy", source="host", **options)
        assert outcome == "added"
        assert asset_id
        drain(self.core)
        if people:
            self.faces(asset_id, *people, similarity=similarity)
        return asset_id

    def faces(self, asset_id: str, *people: Person, similarity: float = 0.9) -> None:
        found = {
            "model": EMBEDDING_MODEL,
            "faces": [
                {
                    **{"x": 0.1 + 0.2 * i, "y": 0.2, "w": 0.15, "h": 0.2, "score": 0.95, "quality": 0.9},
                    **{"frame_ms": None, "vector": p.vector(similarity), "crop": b"crop"},
                }
                for i, p in enumerate(people)
            ],
        }
        self.core.people.store_faces(self.core.library.get(asset_id), found)

    def group(self, event_id: str) -> None:
        self.core.people.group_event(event_id)

    def cluster_of(self, asset_id: str, index: int = 0) -> str:
        return self.core.db.column("SELECT cluster_id FROM faces WHERE asset_id = ? ORDER BY x", (asset_id,))[
            index
        ]

    def reference(self, participant_id: str, person: Person, similarity: float = 0.95) -> None:
        """Store a reference photo as the selfie check would, without needing a camera or a model."""
        core = self.core

        class Check:
            def run(self, *_: Any, **__: Any) -> dict[str, Any]:
                vector = person.vector(similarity)
                return {
                    "ok": True,
                    "image": b"face",
                    "vector": vector,
                    "quality": 0.9,
                    "model": EMBEDDING_MODEL,
                }

        before, required = core.jobs.pools["interactive"], core.models.require
        core.jobs.pools["interactive"] = Check()  # type: ignore[assignment]
        core.models.require = lambda pack: []  # type: ignore[method-assign]
        try:
            core.participants.add_reference(participant_id, self.tmp / "unused.jpg", "upload")
        finally:
            core.jobs.pools["interactive"] = before
            core.models.require = required  # type: ignore[method-assign]

    def join(self, event_id: str, name: str = "Alex", *, consent: bool = False, **invitation: Any) -> Guest:
        options = {"kind": "event", "require_approval": False, **invitation}
        token = self.core.participants.create_invitation(event_id, **options)["token"]
        guest = Guest(self.core)
        guest.join(token, name, options.get("pin"))
        if consent:
            guest.agree()
        return guest


class Guest:
    """A participant's browser."""

    def __init__(self, core: App, host: str = LAN_HOST, scheme: str = "http") -> None:
        self.core = core
        if not core.hosting._active:
            address, _, port = LAN_HOST.partition(":")
            core.hosting._active = {
                **core.settings.current.hosting.model_dump(),
                "mode": "lan",
                "port": int(port),
            }
            core.hosting._address = address
        self.http = TestClient(
            create_portal_app(core), base_url=f"{scheme}://{host}", raise_server_exceptions=False
        )
        self.id = ""
        self.token = ""

    def __call__(self, method: str, url: str, **options: Any) -> Any:
        return self.http.request(method, url, **options)

    def get(self, url: str, **options: Any) -> Any:
        return self.http.get(url, **options)

    def join(self, token: str, name: str = "Alex", pin: str | None = None) -> Any:
        info = self("POST", "/api/invitation", json={"token": token})
        sha = info.json().get("notice", {}).get("sha256")
        body = {"token": token, "name": name, "pin": pin, "notice_sha256": sha}
        response = self("POST", "/api/join", json=body)
        if response.status_code == 200:
            self.http.headers["x-csrf-token"] = response.json()["csrf"]
            self.id = self.me()["id"]
        return response

    def me(self) -> Any:
        return self.get("/api/me").json()

    def agree(self) -> Any:
        body = {"granted": True, "notice_sha256": self.me()["notice"]["sha256"]}
        response = self("POST", "/api/consent", json=body)
        assert response.status_code == 200, response.text
        return response

    def items(self, **query: Any) -> set[str]:
        response = self.get("/api/gallery/ids", params=query)
        assert response.status_code == 200, response.text
        return set(response.json())

    def row(self) -> Any:
        return self.core.participants.get(self.id)

    def upload(self, name: str, data: bytes, chunk: int = 1_000_000) -> Any:
        created = self("POST", "/api/uploads", json={"filename": name, "size": len(data)})
        if created.status_code != 200:
            return created
        upload = created.json()["id"]
        for start in range(0, len(data), chunk):
            part = self("PUT", f"/api/uploads/{upload}?offset={start}", content=data[start : start + chunk])
            if part.status_code != 200:
                return part
        return self("POST", f"/api/uploads/{upload}/finish")


@pytest.fixture
def make_app(tmp_path: Path) -> Iterator[Callable[..., App]]:
    opened: list[App] = []

    def build(name: str = "data", *, key: bytes = KEY, models: Path | None = None) -> App:
        core = inline(App(tmp_path / name, master_key=key, models=models))
        opened.append(core)
        return core

    yield build
    for core in opened:
        core.stop()


@pytest.fixture
def core(make_app: Callable[..., App]) -> App:
    return make_app()


@pytest.fixture
def world(core: App, tmp_path: Path) -> World:
    source = tmp_path / "source"
    source.mkdir()
    return World(core, source)


@pytest.fixture
def admin(core: App) -> TestClient:
    return TestClient(
        create_admin_app(core, "secret", 5000),
        base_url="http://127.0.0.1:5000",
        headers={"authorization": "Bearer secret"},
        raise_server_exceptions=False,
    )

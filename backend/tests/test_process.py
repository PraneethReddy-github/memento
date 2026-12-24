"""The real backend process, started the way the desktop app starts it."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import psutil
import pytest

from .conftest import jpeg

BACKEND = Path(__file__).parents[1]


class Process:
    def __init__(self, data: Path) -> None:
        self.process = subprocess.Popen(
            [sys.executable, "-m", "memento", "--data", str(data)],
            cwd=BACKEND,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        assert self.process.stdin
        assert self.process.stdout
        hello = {"token": "t0ken", "master_key": None, "protection": "file"}
        self.process.stdin.write(json.dumps(hello) + "\n")
        self.process.stdin.flush()
        self.ready = json.loads(self.process.stdout.readline())
        self.http = httpx.Client(
            base_url=f"http://127.0.0.1:{self.ready.get('port', 1)}",
            headers={"authorization": "Bearer t0ken"},
            timeout=20,
            trust_env=False,
        )

    def __call__(self, method: str, url: str, **options: Any) -> Any:
        response = self.http.request(method, url, **options)
        response.raise_for_status()
        return response.json()


@pytest.fixture
def start(tmp_path: Path) -> Iterator[Any]:
    running: list[Process] = []

    def launch() -> Process:
        running.append(Process(tmp_path / "data"))
        return running[-1]

    yield launch
    for p in running:
        if p.process.poll() is None:
            p.process.kill()
        p.process.wait()


def wait_idle(backend: Process, seconds: float = 40) -> None:
    deadline = time.monotonic() + seconds
    while backend("GET", "/api/jobs")["summary"]["waiting"]:
        assert time.monotonic() < deadline, "jobs did not finish"
        time.sleep(0.2)


def test_a_killed_import_is_completed_after_the_restart(start: Any, tmp_path: Path) -> None:
    folder = tmp_path / "photos"
    folder.mkdir()
    for index in range(60):
        (folder / f"{index}.jpg").write_bytes(jpeg(index, (640, 480)))
    first = start()
    event = first("POST", "/api/events", json={"name": "Crash"})["id"]
    first("POST", f"/api/events/{event}/imports", json={"paths": [str(folder)]})
    deadline = time.monotonic() + 20
    while not first("POST", "/api/assets/totals", json={"event_id": event})["items"]:
        assert time.monotonic() < deadline
        time.sleep(0.01)
    family = psutil.Process(first.process.pid).children(recursive=True)
    first.process.kill()
    first.process.wait()
    _, alive = psutil.wait_procs(family, timeout=10)
    assert not alive, "workers must not outlive the backend"

    second = start()
    wait_idle(second)
    totals = second("POST", "/api/assets/totals", json={"event_id": event})
    assert totals["items"] == 60
    assert second("GET", "/api/overview")["assets"]["ready"] == 60
    assert not list((tmp_path / "data").rglob("*.part"))


def test_the_backend_ends_with_the_app(start: Any) -> None:
    backend = start()
    assert backend("GET", "/api/status")["key_protection"] == "file"
    backend.process.stdin.close()
    assert backend.process.wait(15) == 0


def test_a_second_instance_is_refused(start: Any) -> None:
    start()
    second = start()
    assert second.ready["event"] == "error"
    assert "already" in second.ready["message"]

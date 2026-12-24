"""The persistent queue: order, control, crashes and recovery."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from memento.app import App
from memento.jobs import queue as jobqueue
from memento.jobs.workers import Cancelled, WorkerConfig, WorkerCrashed, WorkerPool
from memento.util import MementoError

from .conftest import World, drain, jpeg


def states(core: App) -> dict[int, str]:
    return {r["id"]: r["state"] for r in core.db.all("SELECT id, state FROM jobs")}


@pytest.fixture
def probe(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Replaces the harmless ``similar`` job with one that records its runs."""
    ran: list[int] = []
    monkeypatch.setitem(jobqueue.HANDLERS, "similar", lambda ctx: ran.append(ctx.job["id"]))
    return ran


def test_priority_then_order_of_arrival(core: App, probe: list[int]) -> None:
    low = core.jobs.add("similar", priority=1)
    first = core.jobs.add("similar", priority=5)
    second = core.jobs.add("similar", priority=5)
    core.jobs.prioritise(50, ids=[second])
    drain(core)
    assert probe == [second, first, low]


def test_waiting_duplicates_are_merged(core: App, probe: list[int]) -> None:
    assert core.jobs.add("similar", dedupe="x") is not None
    assert core.jobs.add("similar", dedupe="x") is None
    drain(core)
    assert len(probe) == 1
    assert core.jobs.add("similar", dedupe="x") is not None


def test_pause_resume_and_cancel(core: App, probe: list[int]) -> None:
    a, b = core.jobs.add("similar"), core.jobs.add("similar")
    assert core.jobs.pause(True, ids=[a]) == 1
    core.jobs.cancel(ids=[b])
    drain(core)
    assert probe == []
    assert states(core) == {a: "paused", b: "cancelled"}
    core.jobs.pause(False, ids=[a])
    core.jobs.retry(ids=[b])
    drain(core)
    assert sorted(probe) == [a, b]


def test_control_is_limited_to_the_chosen_event(world: World, probe: list[int]) -> None:
    core = world.core
    first, other = world.event("First"), world.event("Other")
    mine = core.jobs.add("similar", event_id=first, dedupe="a")
    theirs = core.jobs.add("similar", event_id=other, dedupe="b")
    assert core.jobs.pause(True, kind="similar", event_id=first) == 1
    assert core.jobs.prioritise(10, kind="similar", event_id=other) == 1
    drain(core)
    assert probe == [theirs]
    assert states(core)[mine] == "paused"


def test_failed_jobs_stay_until_they_are_dismissed(core: App, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(ctx: jobqueue.JobContext) -> None:
        raise MementoError("No")

    monkeypatch.setitem(jobqueue.HANDLERS, "similar", broken)
    job = core.jobs.add("similar", max_attempts=1)
    drain(core)
    core.jobs.cancel(kind="similar")
    core.jobs.clear_finished()
    assert states(core)[job] == "failed"
    assert core.jobs.cancel(ids=[job]) == 1
    assert states(core)[job] == "cancelled"


def test_paused_events_do_not_block_others(world: World, probe: list[int]) -> None:
    core = world.core
    busy, free = world.event("Paused"), world.event("Free")
    core.db.update("events", busy, {"jobs_paused": 1})
    core.jobs.add("similar", event_id=busy, priority=90)
    mine = core.jobs.add("similar", event_id=free)
    drain(core)
    assert probe == [mine]


def test_failures_are_retried_and_then_reported(core: App, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    def broken(ctx: jobqueue.JobContext) -> None:
        calls.append(1)
        raise RuntimeError("boom")

    monkeypatch.setitem(jobqueue.HANDLERS, "similar", broken)
    job = core.jobs.add("similar", max_attempts=3)
    drain(core)
    row = core.db.one("SELECT * FROM jobs WHERE id = ?", (job,))
    assert (len(calls), row["state"]) == (3, "failed")
    assert "boom" in row["error"]
    monkeypatch.setitem(jobqueue.HANDLERS, "similar", lambda ctx: None)
    core.jobs.retry(ids=[job])
    drain(core)
    assert states(core)[job] == "done"


def test_interrupted_jobs_resume_after_a_crash(core: App, probe: list[int]) -> None:
    job = core.jobs.add("similar", dedupe="same")
    core.jobs._claim("logic")  # the process dies while this job is running
    assert states(core)[job] == "running"
    core.jobs._running.clear()
    assert core.jobs.recover() == 1
    drain(core)
    assert probe == [job]


def test_a_crashed_job_does_not_duplicate_its_successor(core: App, probe: list[int]) -> None:
    old = core.jobs.add("similar", dedupe="same")
    core.jobs._claim("logic")
    core.jobs._running.clear()
    new = core.jobs.add("similar", dedupe="same")
    core.jobs.recover()
    drain(core)
    assert probe == [new]
    assert states(core)[old] == "cancelled"


def test_the_queue_survives_a_restart(make_app: Callable[..., App], tmp_path: Path) -> None:
    core = make_app("again")
    (tmp_path / "s").mkdir()
    world = World(core, tmp_path / "s")
    event = world.event()
    path = tmp_path / "s" / "a.jpg"
    path.write_bytes(jpeg(1))
    core.library.start_import(event, [str(path)], "copy")
    core.jobs._claim("disk")  # interrupted in the middle
    core.stop()
    second = make_app("again")
    second.jobs.recover()
    drain(second)
    assert second.db.value("SELECT status FROM assets") == "ready"


def test_running_jobs_can_be_cancelled(core: App, monkeypatch: pytest.MonkeyPatch) -> None:
    entered = threading.Event()

    def slow(ctx: jobqueue.JobContext) -> None:
        entered.set()
        while True:
            ctx.check()
            time.sleep(0.01)

    monkeypatch.setitem(jobqueue.HANDLERS, "similar", slow)
    core.jobs.start()
    job = core.jobs.add("similar")
    assert entered.wait(5)
    core.jobs.cancel(ids=[job])
    deadline = time.monotonic() + 5
    while states(core)[job] != "cancelled" and time.monotonic() < deadline:
        time.sleep(0.02)
    assert states(core)[job] == "cancelled"


def test_events_can_be_deleted_while_work_is_running(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    core = world.core
    entered = threading.Event()

    def slow(ctx: jobqueue.JobContext) -> None:
        entered.set()
        while True:
            ctx.check()
            time.sleep(0.01)

    monkeypatch.setitem(jobqueue.HANDLERS, "similar", slow)
    event = world.event()
    core.jobs.start()
    core.jobs.add("similar", event_id=event)
    assert entered.wait(5)
    core.events.delete(event, "Summer trip")
    assert core.db.value("SELECT COUNT(*) FROM jobs") == 0


# -- worker processes --------------------------------------------------------------------------------------


@pytest.fixture
def pool(tmp_path: Path) -> object:
    pool = WorkerPool("test", 1, WorkerConfig(models=tmp_path, threads=1, low_priority=False))
    yield pool
    pool.close()


def test_a_crashing_worker_is_replaced(pool: WorkerPool, tmp_path: Path) -> None:
    with pytest.raises(WorkerCrashed):
        pool.run("_crash", {})
    path = tmp_path / "a.jpg"
    path.write_bytes(jpeg(1))
    result = pool.run("metadata", {"path": str(path), "name": "a.jpg", "kind": "photo"})
    assert (result["width"], result["height"]) == (320, 240)


def test_errors_and_cancellation_leave_the_worker_usable(pool: WorkerPool, tmp_path: Path) -> None:
    broken = tmp_path / "b.jpg"
    broken.write_bytes(jpeg(1)[:500])
    with pytest.raises(MementoError):
        pool.run("metadata", {"path": str(broken), "name": "b.jpg", "kind": "photo"})
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(Cancelled):
        pool.run("metadata", {"path": str(broken), "name": "b.jpg", "kind": "photo"}, cancel=cancel)
    path = tmp_path / "a.jpg"
    path.write_bytes(jpeg(1))
    assert pool.run("metadata", {"path": str(path), "name": "a.jpg", "kind": "photo"})["width"] == 320

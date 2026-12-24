"""Events, collections, categories, backups and the database."""

from __future__ import annotations

import io
import json
import sqlite3
import zipfile
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest
from starlette.testclient import TestClient

from memento.app import App, WrongKey
from memento.db import Database, SchemaError
from memento.util import MementoError

from .conftest import KEY, Guest, Person, World, drain, jpeg, make_video


def test_deleting_an_event_removes_every_trace(world: World) -> None:
    core = world.core
    event, other = world.event("Gone", face_matching=True, contributions=True), world.event("Stays")
    anna = Person(1)
    photo, kept = world.photo(event, anna), world.photo(other)
    world.group(event)
    guest = world.join(event, consent=True)
    world.reference(guest.id, anna)
    guest.upload("mine.jpg", jpeg(77))
    drain(core)
    core.people.decide_items(guest.id, [photo], "approved")
    guest("POST", "/api/downloads", json={"ids": [photo]})
    drain(core)
    with pytest.raises(MementoError, match="exact name"):
        core.events.delete(event, "gone")
    core.events.delete(event, "Gone")
    assert guest.get("/api/me").status_code == 401
    tables = core.db.column(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    )
    for table in tables:
        columns = {r["name"] for r in core.db.all(f"PRAGMA table_info({table})")}
        if "event_id" in columns and table != "audit_log":
            assert core.db.value(f"SELECT COUNT(*) FROM {table} WHERE event_id = ?", (event,)) == 0, table
    paths = core.paths
    for root in (paths.library, paths.cache, paths.uploads, paths.downloads, paths.secure):
        assert not (root / event).exists()
    assert core.library.resolve(kept).is_file()
    assert core.audit.list(limit=1)[0]["action"] == "event.deleted"


def test_archived_events_are_closed_for_participants_and_changes(world: World) -> None:
    event = world.event()
    guest = world.join(event)
    world.core.events.set_archived(event, True)
    assert guest.get("/api/gallery").status_code in (401, 403)
    with pytest.raises(MementoError, match="archive"):
        world.core.participants.create_invitation(event, kind="event")
    with pytest.raises(MementoError, match="archive"):
        world.core.library.start_import(event, ["/tmp"], "copy")
    world.core.events.set_archived(event, False)
    assert world.join(event).get("/api/gallery").status_code == 200


def test_event_dates_and_names_are_checked(core: App) -> None:
    for values in (
        {"name": ""},
        {"name": "x" * 200},
        {"name": "x", "start_date": "2024-13-01"},
        {"name": "x", "end_date": "2023-02-29"},
    ):
        with pytest.raises(MementoError):
            core.events.create(values)
    with pytest.raises(MementoError, match="before it starts"):
        core.events.create({"name": "x", "start_date": "2024-05-02", "end_date": "2024-05-01"})


# -- collections and categories ----------------------------------------------------------------------------


def label(world: World, asset: str, *keys: str) -> None:
    for key in keys:
        category = world.core.db.value("SELECT id FROM categories WHERE key = ?", (key,))
        world.core.categories.set_for_assets([asset], category, True)


def landscapes(world: World, event: str) -> dict:
    return next(c for c in world.core.collections.list(event) if c["section"] == "landscapes")


def test_landscapes_are_suggested_but_never_shared_on_their_own(world: World) -> None:
    event = world.event()
    photo, people, unknown = world.photo(event), world.photo(event), world.photo(event)
    for asset in (photo, people, unknown):
        label(world, asset, "landscapes")
    world.core.db.update("assets", photo, {"face_count": 0})
    world.core.db.update("assets", people, {"face_count": 2})
    # ``unknown`` was never analysed, so nobody can say that it shows no people.
    collection = landscapes(world, event)
    world.core.collections.update(collection["id"], {"visibility": "shared"})
    world.core.collections.refresh_event(event)
    rows = world.core.db.all(
        "SELECT asset_id, state FROM collection_assets WHERE collection_id = ?", (collection["id"],)
    )
    assert [(r["asset_id"], r["state"]) for r in rows] == [(photo, "suggested")]
    guest = world.join(event)
    assert guest.items() == set()
    world.core.collections.approve_suggestions(collection["id"])
    assert guest.items(section="landscapes") == {photo}


def test_automatic_sharing_needs_both_switches(world: World) -> None:
    event = world.event()
    photo = world.photo(event)
    label(world, photo, "landscapes")
    world.core.db.update("assets", photo, {"face_count": 0})
    collection = landscapes(world, event)["id"]
    guest = world.join(event)
    world.core.collections.update(collection, {"visibility": "shared", "auto_publish": True})
    world.core.collections.refresh_event(event)
    assert guest.items() == set()
    world.core.events.set_policy(event, {"auto_publish": True})
    world.core.collections.refresh_event(event)
    assert guest.items() == {photo}
    # A face found later withdraws it again.
    world.core.db.update("assets", photo, {"face_count": 1})
    world.core.collections.refresh_event(event)
    assert guest.items() == set()


def test_manual_category_corrections_are_kept(world: World) -> None:
    event = world.event()
    photo = world.photo(event)
    core = world.core
    category = core.db.value("SELECT id FROM categories WHERE key = 'food'")
    core.categories.set_for_assets([photo], category, True)
    noise = np.random.default_rng(0).normal(size=512)
    vector = (noise / np.linalg.norm(noise)).astype(np.float16).tobytes()
    core.categories.apply_vectors([(photo, vector)])
    active = core.db.value(
        "SELECT active FROM asset_categories WHERE asset_id = ? AND category_id = ?", (photo, category)
    )
    assert active == 1


def test_categories_can_be_renamed_and_custom_ones_need_the_search_model(world: World) -> None:
    core = world.core
    category = core.db.value("SELECT id FROM categories WHERE key = 'food'")
    core.categories.update(category, {"name": "Dinners"})
    core.categories.seed()
    assert core.categories.get(category)["name"] == "Dinners"
    with pytest.raises(MementoError):
        core.categories.delete(category)
    with pytest.raises(MementoError, match="missing"):
        core.categories.create("Dogs", ["a dog on a beach"])


# -- backup and restore ------------------------------------------------------------------------------------


def test_backup_and_restore_on_another_computer(make_app: Callable[..., App], tmp_path: Path) -> None:
    core = make_app("first")
    (tmp_path / "s").mkdir()
    world = World(core, tmp_path / "s")
    event = world.event("Reunion", face_matching=True)
    anna = Person(1)
    photo = world.photo(event, anna)
    world.group(event)
    guest = world.join(event, consent=True)
    world.reference(guest.id, anna)
    core.people.decide_link(guest.id, world.cluster_of(photo), True)
    invitation = core.participants.create_invitation(event, kind="event", require_approval=False)
    original = core.library.resolve(photo).read_bytes()
    target = tmp_path / "backup.memento"
    core.jobs.add(
        "backup",
        payload={"target": str(target), "include_media": True, "secret": core.keep_secret("correct horse")},
        max_attempts=1,
    )
    drain(core)
    assert target.is_file()
    # Without the passphrase the archive gives nothing away except the pictures themselves.
    raw = target.read_bytes()
    for secret in (b"Reunion", KEY, invitation["token"].encode()):
        assert secret not in raw

    second = make_app("second", key=bytes(32))
    assert second.backups.inspect(target)["includes_media"] is True
    with pytest.raises(MementoError, match="passphrase"):
        second.backups.stage_restore(target, "wrong horse")
    second.backups.stage_restore(target, "correct horse")
    second.stop()

    third = make_app("second", key=bytes(32))
    assert third.restored
    assert [e["name"] for e in third.events.list()] == ["Reunion"]
    assert third.library.resolve(photo).read_bytes() == original
    third.jobs.start = third.housekeeping.start = lambda: None  # type: ignore[method-assign]
    third.start()
    drain(third)
    assert third.library.rendition(photo, "thumb")
    back = Guest(third)
    back.http.cookies.update(dict(guest.http.cookies))
    assert back.get("/api/me").status_code == 401  # everybody signs in again
    assert back.join(invitation["token"], "New").status_code == 200
    old = third.participants.device_link(guest.id)
    phone = Guest(third)
    phone.join(old["token"])
    assert phone.items() == {photo}
    third.people.crop(third.db.value("SELECT id FROM faces"))  # event keys were transferred


def test_restore_keeps_the_key_file_of_the_desktop_app(make_app: Callable[..., App], tmp_path: Path) -> None:
    """The desktop app stores its keychain-wrapped key as secure/master.safe; losing it would lock the library."""
    key = bytes(range(32))
    app = make_app("safe", key=key)
    app.events.create({"name": "Kept"})
    wrapped = app.paths.secure / "master.safe"
    wrapped.write_bytes(b"wrapped by the keychain")
    target = tmp_path / "copy.memento"
    app.backups.create(target, "a long passphrase", False, lambda _: None, lambda: None)
    app.backups.stage_restore(target, "a long passphrase")
    app.stop()
    again = make_app("safe", key=key)
    assert again.restored
    assert wrapped.read_bytes() == b"wrapped by the keychain"
    assert [e["name"] for e in again.events.list()] == ["Kept"]


def test_damaged_backups_are_refused(core: App, tmp_path: Path) -> None:
    path = tmp_path / "x.memento"
    path.write_bytes(b"nonsense")
    with pytest.raises(MementoError, match="not a Memento backup"):
        core.backups.inspect(path)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("manifest.json", json.dumps({"format": 999}))
    with pytest.raises(MementoError, match="newer version"):
        core.backups.inspect(path)


def test_backup_archives_cannot_write_outside_their_folder(core: App, tmp_path: Path) -> None:
    source = tmp_path / "ok.memento"
    core.backups.create(source, "correct horse", True, lambda v: None, lambda: None)
    evil = tmp_path / "evil.memento"
    with zipfile.ZipFile(source) as old, zipfile.ZipFile(evil, "w") as new:
        for item in old.infolist():
            new.writestr(item.filename, old.read(item))
        new.writestr("library/../../../escaped.txt", b"x")
    with pytest.raises(MementoError):
        core.backups.stage_restore(evil, "correct horse")
    assert not list(tmp_path.rglob("escaped.txt"))
    assert not core.paths.staged_restore.exists()


# -- database ----------------------------------------------------------------------------------------------


def test_migrations_run_once_and_newer_databases_are_refused(tmp_path: Path) -> None:
    path = tmp_path / "m.db"
    db = Database(path)
    assert db.migrate() == [1]
    assert db.migrate() == []
    assert db.integrity_check()
    db.execute("INSERT INTO schema_migrations VALUES (999, 'future', 0)")
    db.close()
    with pytest.raises(SchemaError):
        Database(path).migrate()


def test_foreign_keys_are_enforced(core: App) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        core.db.insert("clusters", {"id": "a" * 20, "event_id": "b" * 20, "created_at": 0, "updated_at": 0})


def test_failed_transactions_leave_nothing_behind(core: App) -> None:
    with pytest.raises(RuntimeError), core.db.write():
        core.events.create({"name": "Half"})
        raise RuntimeError
    assert core.events.list() == []


def test_a_wrong_key_is_noticed_before_anything_is_written(make_app: Callable[..., App]) -> None:
    make_app("locked").stop()
    with pytest.raises(WrongKey):
        make_app("locked", key=bytes(32))
    make_app("locked").events.list()


# -- host API ----------------------------------------------------------------------------------------------


def test_every_read_endpoint_answers(world: World, admin: TestClient) -> None:
    event = world.event(face_matching=True)
    anna = Person(1)
    photo = world.photo(event, anna)
    world.core.library.ingest(event, make_video(world.tmp / "v.mp4", 1), mode="copy", source="host")
    drain(world.core)
    world.group(event)
    guest = world.join(event, consent=True)
    world.reference(guest.id, anna)
    drain(world.core)
    cluster = world.cluster_of(photo)
    face = world.core.db.value("SELECT id FROM faces")
    for url in (
        *("/api/status", "/api/overview", f"/api/overview?event_id={event}", "/api/settings", "/api/models"),
        *("/api/volumes", "/api/events", "/api/policy-defaults", f"/api/events/{event}/details"),
        *("/api/imports", "/api/watches", f"/api/assets/facets?event_id={event}", f"/api/assets/{photo}"),
        *("/api/stacks", f"/api/people?event_id={event}", f"/api/people/unassigned?event_id={event}"),
        *(f"/api/people/suggestions?event_id={event}", "/api/people/review", f"/api/people/{cluster}/faces"),
        *("/api/participants", f"/api/participants/{guest.id}", f"/api/events/{event}/invitations"),
        *(
            "/api/categories",
            "/api/collections",
            "/api/jobs?state=done",
            "/api/hosting",
            "/api/hosting/diagnose",
        ),
        *("/api/audit", "/api/backup/estimate", f"/media/{photo}/thumb", f"/media/{photo}/original"),
        *(f"/faces/{face}", "/now"),
    ):
        response = admin.get(url)
        assert response.status_code == 200, (url, response.text[:300])
    for url in ("totals", "map", "layout", "query", "ids"):
        assert admin.post(f"/api/assets/{url}", json={"event_id": event}).status_code == 200, url
    totals = admin.post("/api/assets/totals", json={"event_id": event}).json()
    assert (totals["items"], totals["videos"]) == (2, 1)
    overview = admin.get("/api/overview").json()
    assert (overview["assets"]["photos"], overview["assets"]["videos"]) == (1, 1)
    assert overview["review"]["links"] == 1


def test_original_files_are_served_unchanged_to_the_host(world: World, admin: TestClient) -> None:
    photo = world.photo(world.event())
    data = admin.get(f"/media/{photo}/original").content
    assert data == world.core.library.resolve(photo).read_bytes()
    assert io.BytesIO(data)

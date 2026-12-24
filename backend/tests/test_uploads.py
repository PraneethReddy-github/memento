"""Contributions by participants."""

from __future__ import annotations

import pytest

from memento.util import InsufficientSpace, now_ms

from .conftest import World, drain, jpeg


def test_uploads_are_off_by_default(world: World) -> None:
    guest = world.join(world.event())
    assert guest.upload("a.jpg", jpeg(1)).status_code == 403


def test_an_upload_waits_for_approval(world: World) -> None:
    event = world.event(contributions=True)
    guest, other = world.join(event, "Kim"), world.join(event, "Sam")
    done = guest.upload("holiday.jpg", jpeg(1))
    assert done.json()["state"] == "accepted", done.text
    drain(world.core)
    asset = world.core.library.page({"view": "any", "event_id": event}, 0, 10)[0]["id"]
    detail = world.core.library.detail(asset)
    assert (detail["approval"], detail["contributor_name"]) == ("pending", "Kim")
    assert guest.items() == {asset}  # contributors see their own files
    assert other.items() == set()
    collection = world.core.collections.create(event, "Shared", "manual", None, "")["id"]
    world.core.collections.update(collection, {"visibility": "shared"})
    world.core.collections.set_items(collection, [asset], "approved")
    assert other.items() == set()  # not approved yet, even inside a shared collection
    world.core.library.set_approval([asset], True)
    assert other.items() == {asset}
    world.core.library.set_approval([asset], False)
    assert guest.items() == other.items() == set()


def test_interrupted_uploads_continue_where_they_stopped(world: World) -> None:
    guest = world.join(world.event(contributions=True))
    data = jpeg(3, (900, 700))
    half = len(data) // 2
    upload = guest("POST", "/api/uploads", json={"filename": "a.jpg", "size": len(data)}).json()["id"]
    url = f"/api/uploads/{upload}"
    assert guest("PUT", f"{url}?offset=0", content=data[:half]).json()["received"] == half
    assert guest("POST", f"{url}/finish").status_code == 409  # incomplete
    repeated = guest("PUT", f"{url}?offset=0", content=data[:half])
    assert (repeated.status_code, repeated.json()["error"]["code"]) == (409, "wrong_offset")
    state = guest.get(url).json()
    assert state["received"] == half
    assert guest("PUT", f"{url}?offset={half}", content=data[half:]).json()["complete"]
    assert guest("POST", f"{url}/finish").json()["state"] == "accepted"
    assert guest("POST", f"{url}/finish").json()["state"] == "accepted"  # repeating is harmless
    stored = world.core.library.resolve(world.core.db.value("SELECT id FROM assets"))
    assert stored.read_bytes() == data


def test_uploads_belong_to_their_owner(world: World) -> None:
    event = world.event(contributions=True)
    guest, other = world.join(event), world.join(event)
    upload = guest("POST", "/api/uploads", json={"filename": "a.jpg", "size": 10}).json()["id"]
    assert other.get(f"/api/uploads/{upload}").status_code == 404
    assert other("PUT", f"/api/uploads/{upload}?offset=0", content=b"x").status_code == 404
    assert other("DELETE", f"/api/uploads/{upload}").status_code == 404


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("script.html", b"<script>alert(1)</script>"),
        ("photo.svg", b"<svg onload=alert(1)>"),
        ("program.exe", b"MZ" + bytes(100)),
        ("empty.jpg", b""),
    ],
)
def test_other_file_types_are_refused(world: World, name: str, data: bytes) -> None:
    guest = world.join(world.event(contributions=True))
    assert guest.upload(name, data).status_code in (400, 415)
    assert world.core.db.value("SELECT COUNT(*) FROM assets") == 0


def test_disguised_files_are_refused(world: World) -> None:
    guest = world.join(world.event(contributions=True))
    result = guest.upload("photo.jpg", b"<html><script>alert(1)</script></html>").json()
    assert result["state"] == "failed"
    assert world.core.db.value("SELECT COUNT(*) FROM assets") == 0
    assert not list(world.core.paths.uploads.rglob("*.part"))


def test_file_names_cannot_leave_the_library(world: World) -> None:
    event = world.event(contributions=True)
    guest = world.join(event)
    for index, name in enumerate(("../../evil.jpg", "C:\\Windows\\evil.jpg", "a/b\x00c.jpg", "CON.jpg")):
        assert guest.upload(name, jpeg(50 + index)).json()["state"] == "accepted"
    library = world.core.paths.library.resolve()
    for asset in world.core.db.column("SELECT id FROM assets"):
        path = world.core.library.resolve(asset).resolve()
        assert library / event in path.parents
        assert path.is_file()


def test_limits(world: World) -> None:
    event = world.event(contributions=True, max_file_mb=1, participant_quota_mb=1)
    guest = world.join(event)

    def announce(size: int) -> tuple[int, str]:
        response = guest("POST", "/api/uploads", json={"filename": "a.jpg", "size": size})
        return response.status_code, (response.json().get("error") or {}).get("code", "")

    assert announce(1_000_001) == (413, "too_large")
    assert announce(700_000)[0] == 200
    assert announce(700_000) == (413, "quota")
    upload = guest.get("/api/uploads").json()["items"][0]["id"]
    too_much = guest("PUT", f"/api/uploads/{upload}?offset=0", content=bytes(700_001))
    assert too_much.status_code == 413
    assert guest.get(f"/api/uploads/{upload}").json()["received"] == 0


def test_duplicates_are_recognised_without_revealing_the_other_item(world: World) -> None:
    event = world.event(contributions=True)
    guest, other = world.join(event), world.join(event)
    data = jpeg(9)
    guest.upload("one.jpg", data)
    result = other.upload("two.jpg", data).json()
    assert result["state"] == "duplicate"
    assert result.get("asset_id") is None
    assert world.core.db.value("SELECT COUNT(*) FROM assets") == 1


def test_uploads_stop_when_the_disk_is_full(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    event = world.event(contributions=True)
    guest = world.join(event)
    monkeypatch.setattr("memento.util.free_bytes", lambda path: 1000)
    response = guest("POST", "/api/uploads", json={"filename": "a.jpg", "size": 5000})
    assert response.status_code == InsufficientSpace.status
    assert "disk space" in response.json()["error"]["message"]


def test_abandoned_uploads_are_cleaned_up(world: World) -> None:
    guest = world.join(world.event(contributions=True))
    upload = guest("POST", "/api/uploads", json={"filename": "a.jpg", "size": 100}).json()["id"]
    world.core.db.execute("UPDATE uploads SET updated_at = ?", (now_ms() - 72 * 3_600_000,))
    world.core.housekeeping.clean()
    assert not list(world.core.paths.uploads.rglob("*.part"))
    assert guest.get(f"/api/uploads/{upload}").json().get("state") != "uploading"

"""Importing, duplicates, damaged and missing files, and the promise never to change originals."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from PIL import Image
from starlette.testclient import TestClient

from memento.app import App
from memento.media import video
from memento.util import InsufficientSpace, MementoError

from .conftest import MEDIA, World, drain, jpeg, make_video


def digest_tree(folder: Path) -> dict[str, tuple[str, int]]:
    return {
        str(p.relative_to(folder)): (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


@pytest.fixture
def card(tmp_path: Path) -> Path:
    """A folder like a memory card: nested, mixed formats, some of it broken."""
    root = tmp_path / "card"
    (root / "DCIM" / "100").mkdir(parents=True)
    (root / "Misc").mkdir()
    (root / "DCIM/100/one.jpg").write_bytes(jpeg(1))
    (root / "DCIM/100/two.JPG").write_bytes(jpeg(2))
    (root / "Misc/copy of one.jpg").write_bytes(jpeg(1))
    image = Image.open(MEDIA / "astronaut.jpg")
    for name in ("a.png", "a.webp", "a.tiff", "a.gif"):
        image.resize((200, 200)).save(root / "Misc" / name)
    make_video(root / "Misc/clip.mp4", 1)
    make_video(root / "Misc/old.avi", 1, "-c:v", "mpeg4", size="352x288")
    (root / "Misc/broken.jpg").write_bytes(jpeg(4)[:900])
    (root / "Misc/empty.png").write_bytes(b"")
    (root / "Misc/fake.jpg").write_bytes(b"this is not a picture")
    (root / "Misc/notes.txt").write_text("ignored")
    (root / "Misc/._one.jpg").write_bytes(b"macOS sidecar")
    return root


def run_import(world: World, event: str, folder: Path, mode: str = "copy") -> dict:
    import_id = world.core.library.start_import(event, [str(folder)], mode)
    drain(world.core)
    return next(i for i in world.core.library.imports(event) if i["id"] == import_id)


def names(world: World, **query: object) -> set[str]:
    rows = world.core.library.page({"view": "any", **query}, 0, 1000)
    return {world.core.library.get(r["id"])["original_name"] for r in rows}


@pytest.mark.parametrize("mode", ["copy", "reference"])
def test_import_covers_formats_and_reports_problems(world: World, card: Path, mode: str) -> None:
    before = digest_tree(card)
    event = world.event()
    result = run_import(world, event, card, mode)
    assert result["state"] == "done"
    assert (result["added"], result["duplicates"]) == (9, 1)
    core = world.core
    issues = core.db.column("SELECT path FROM import_issues")
    assert {Path(p).name for p in issues} == {"empty.png", "fake.jpg"}
    statuses = {r["original_name"]: r for r in core.db.all("SELECT * FROM assets")}
    assert statuses["broken.jpg"]["status"] == "error"
    assert statuses["broken.jpg"]["error"]
    ready = {n for n, r in statuses.items() if r["status"] == "ready"}
    assert len(ready) == 8
    for row in statuses.values():
        if row["status"] == "ready":
            for kind in ("thumb", "preview"):
                found = core.library.rendition(row["id"], kind)
                assert found
                assert found[0].stat().st_size > 0
    storage = set(core.db.column("SELECT storage FROM asset_files"))
    assert storage == ({"managed"} if mode == "copy" else {"referenced"})
    assert digest_tree(card) == before  # nothing on the card changed, not even a timestamp


def test_importing_again_adds_nothing(world: World, card: Path) -> None:
    event = world.event()
    run_import(world, event, card)
    count = world.core.db.value("SELECT COUNT(*) FROM assets")
    again = run_import(world, event, card)
    assert again["added"] == 0
    assert world.core.db.value("SELECT COUNT(*) FROM assets") == count


def test_events_have_separate_libraries(world: World, card: Path) -> None:
    first, second = world.event("One"), world.event("Two")
    run_import(world, first, card)
    assert run_import(world, second, card)["added"] == 9  # the same files are not "duplicates" elsewhere
    paths = world.core.db.all(
        "SELECT a.event_id, f.path FROM asset_files f JOIN assets a ON a.id = f.asset_id"
    )
    assert all(r["path"].startswith(r["event_id"]) for r in paths)


def test_exif_data_is_read(world: World) -> None:
    exif = Image.Exif()
    exif[0x010F], exif[0x0110] = "Example", "Model X"
    exif.get_ifd(0x8769)[0x9003] = "2024:05:06 07:08:09"
    gps = exif.get_ifd(0x8825)
    gps[1], gps[2], gps[3], gps[4] = "N", (46.0, 41.0, 10.7), "E", (7.0, 51.0, 47.5)
    path = world.tmp / "exif.jpg"
    path.write_bytes(jpeg(5, exif=exif))
    event = world.event()
    _, asset = world.core.library.ingest(event, path, mode="copy", source="host")
    drain(world.core)
    detail = world.core.library.detail(asset)
    assert detail["captured_at"].startswith("2024-05-06T07:08:09")
    meta = detail["metadata"]
    assert (meta["camera_model"], meta["country"]) == ("Model X", "Switzerland")
    assert meta["latitude"] == pytest.approx(46.6863, abs=1e-3)
    # What participants download carries neither place nor camera.
    guest = world.join(event)
    world.core.people.decide_items(guest.id, [asset], "approved")
    data = guest.get(f"/media/{asset}/download").content
    assert b"Model X" not in data
    (world.tmp / "shared.jpg").write_bytes(data)
    assert not Image.open(world.tmp / "shared.jpg").getexif().get_ifd(0x8825)
    assert Image.open(path).getexif()[0x0110] == "Model X"  # the original keeps it


def test_near_duplicates_are_grouped_and_can_be_cleaned_up(world: World) -> None:
    event = world.event()
    big = Image.open(MEDIA / "astronaut.jpg")
    originals = []
    for index, (size, quality) in enumerate([((512, 512), 95), ((400, 400), 60), ((300, 300), 80)]):
        path = world.tmp / f"near{index}.jpg"
        big.resize(size).save(path, quality=quality)
        originals.append(world.core.library.ingest(event, path, mode="copy", source="host")[1])
    other = world.photo(event)
    drain(world.core)
    stacks = world.core.library.stacks(event, "duplicate", 0, 10)["stacks"]
    assert len(stacks) == 1
    members = {a["id"] for a in stacks[0]["assets"]}
    assert members == set(originals)
    assert other not in members
    best = next(a["id"] for a in stacks[0]["assets"] if a["best"])
    assert world.core.library.resolve_stack(stacks[0]["id"], [best]) == 2
    assert world.core.library.ids({"view": "library", "event_id": event}) != []
    assert world.core.db.value("SELECT COUNT(*) FROM assets WHERE trashed_at IS NOT NULL") == 2


def test_a_disconnected_drive_is_noticed_and_comes_back(world: World, card: Path) -> None:
    event = world.event()
    run_import(world, event, card, "reference")
    core = world.core
    asset = core.db.value("SELECT id FROM assets WHERE original_name = 'one.jpg'")
    guest = world.join(event)
    core.people.decide_items(guest.id, [asset], "approved")
    away = card.with_name("unplugged")
    card.rename(away)
    assert core.library.check_files()["missing"] == 9
    assert guest.get(f"/media/{asset}/preview").status_code == 200  # previews keep working
    response = guest.get(f"/media/{asset}/download")
    assert response.status_code == 410
    assert str(card) not in response.text
    away.rename(card)
    assert core.library.check_files()["found"] == 9
    assert guest.get(f"/media/{asset}/download").status_code == 200


def test_deleting_never_touches_referenced_originals(world: World, card: Path) -> None:
    event = world.event()
    run_import(world, event, card, "reference")
    before = digest_tree(card)
    core = world.core
    ids = core.library.ids({"view": "any", "event_id": event})
    core.library.purge(ids)
    assert core.db.value("SELECT COUNT(*) FROM assets") == len(ids)  # only the trash can be emptied
    core.library.trash(ids)
    assert core.library.purge(ids) == len(ids)
    assert digest_tree(card) == before


def test_managed_originals_are_erased_with_the_trash(world: World) -> None:
    event = world.event()
    asset = world.photo(event)
    path = world.core.library.resolve(asset)
    world.core.library.trash([asset])
    assert path.is_file()
    world.core.library.trash([asset], restore=True)
    assert world.core.library.ids({"view": "library", "event_id": event}) == [asset]
    world.core.library.trash([asset])
    world.core.library.purge([asset])
    assert not path.exists()
    assert not list((world.core.paths.cache / event).rglob("*.webp"))


def test_import_stops_when_the_disk_is_full(
    world: World, card: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    event = world.event()
    monkeypatch.setattr("memento.util.free_bytes", lambda path: 1000)
    result = run_import(world, event, card)
    assert result["state"] == "failed"
    job = world.core.db.one("SELECT * FROM jobs WHERE kind = 'import'")
    assert job["state"] == "failed"
    assert "disk space" in job["error"]
    assert not list(world.core.paths.library.rglob("*.part"))
    with pytest.raises(InsufficientSpace):
        world.core.library.ingest(event, card / "DCIM/100/one.jpg", mode="copy", source="host")


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read everything")
def test_unreadable_files_are_reported(world: World, card: Path) -> None:
    (card / "DCIM/100/one.jpg").chmod(0)
    result = run_import(world, world.event(), card)
    assert result["failed"] >= 1


def test_memento_does_not_import_itself(world: World) -> None:
    event = world.event()
    with pytest.raises(MementoError, match="own data"):
        world.core.library.start_import(event, [str(world.core.paths.root)], "copy")


def test_watched_folders_import_new_files_once_they_are_complete(world: World, tmp_path: Path) -> None:
    folder = tmp_path / "inbox"
    folder.mkdir()
    (folder / "first.jpg").write_bytes(jpeg(1))
    event = world.event()
    core = world.core
    core.housekeeping.add_watch(event, str(folder), "copy")
    drain(core)
    assert names(world) == {"first.jpg"}
    data = jpeg(2)
    (folder / "second.jpg").write_bytes(data[: len(data) // 2])
    assert core.housekeeping.scan_watched() == 0  # seen for the first time
    (folder / "second.jpg").write_bytes(data)
    assert core.housekeeping.scan_watched() == 0  # still growing
    assert core.housekeeping.scan_watched() == 1
    drain(core)
    assert names(world) == {"first.jpg", "second.jpg"}
    assert core.housekeeping.scan_watched() == 0
    shutil.rmtree(folder)
    core.housekeeping.scan_watched()
    assert core.housekeeping.watches(event)[0]["available"] == 0


def test_filters_layout_and_pages_agree(world: World, admin: TestClient) -> None:
    event = world.event()
    photos = [world.photo(event) for _ in range(7)]
    world.core.library.update_many(photos[:3], {"captured_at": "2023-01-02T10:00:00"})
    world.core.library.update_many(photos[3:], {"captured_at": "2024-03-04T10:00:00"})
    world.core.library.tag(photos[:2], "Beach")
    layout = admin.post("/api/assets/layout", json={"event_id": event}).json()
    assert sum(g["count"] for g in layout["groups"]) == len(layout["ratios"]) == 7
    pages = [
        r["id"]
        for offset in (0, 3, 6)
        for r in admin.post(
            "/api/assets/query", json={"event_id": event, "offset": offset, "limit": 3}
        ).json()
    ]
    assert sorted(pages) == sorted(photos)
    assert pages == admin.post("/api/assets/ids", json={"event_id": event}).json()
    tag = admin.get("/api/assets/facets", params={"event_id": event}).json()["tags"][0]
    assert (tag["name"], tag["count"]) == ("Beach", 2)
    query = {"event_id": event, "tag_id": tag["id"]}
    assert set(admin.post("/api/assets/ids", json=query).json()) == set(photos[:2])
    query = {"event_id": event, "date_from": "2024-01-01", "date_to": "2024-12-31"}
    assert set(admin.post("/api/assets/ids", json=query).json()) == set(photos[3:])


def test_videos_get_a_poster_a_proxy_and_lose_their_location(world: World) -> None:
    path = make_video(world.tmp / "gps.mp4", 1, "-metadata", "location=+46.6863+007.8632/")
    assert video.probe(path).latitude == pytest.approx(46.6863)
    event = world.event()
    _, asset = world.core.library.ingest(event, path, mode="copy", source="host")
    drain(world.core)
    proxy = world.core.library.rendition(asset, "proxy")
    assert proxy
    assert video.probe(proxy[0]).latitude is None
    guest = world.join(event)
    world.core.people.decide_items(guest.id, [asset], "approved")
    (world.tmp / "shared.mp4").write_bytes(guest.get(f"/media/{asset}/download").content)
    assert video.probe(world.tmp / "shared.mp4").latitude is None


def test_clips_are_cut_from_videos_the_participant_may_see(world: World) -> None:
    path = make_video(world.tmp / "long.mp4", 6)
    event = world.event()
    _, asset = world.core.library.ingest(event, path, mode="copy", source="host")
    drain(world.core)
    guest = world.join(event)
    world.core.people.decide_items(guest.id, [asset], "approved")
    response = guest("POST", "/api/clips", json={"asset_id": asset, "start_ms": 1000, "end_ms": 3000})
    assert response.status_code == 200, response.text
    drain(world.core)
    clip = guest.get("/api/downloads").json()[0]
    assert clip["state"] == "ready"
    (world.tmp / "clip.mp4").write_bytes(guest.get(f"/media/downloads/{clip['id']}").content)
    assert video.probe(world.tmp / "clip.mp4").duration_ms == pytest.approx(2000, abs=150)


def test_exports_contain_originals_and_no_face_data(world: World, tmp_path: Path) -> None:
    from .conftest import Person

    event = world.event("Ski/Week: 2026", face_matching=True)
    asset = world.photo(event, Person(1))
    out = tmp_path / "out"
    out.mkdir()
    world.core.jobs.add("export", event_id=event, payload={"destination": str(out)}, max_attempts=1)
    drain(world.core)
    folder = next(out.iterdir())
    files = list(folder.rglob("*.jpg"))
    assert [p.read_bytes() for p in files] == [world.core.library.resolve(asset).read_bytes()]
    text = "".join(p.read_text() for p in folder.glob("*.json"))
    assert "vector" not in text
    assert "token" not in text
    assert json.loads(text)


def test_library_folder_cannot_move_while_in_use(world: World, admin: TestClient, tmp_path: Path) -> None:
    target = tmp_path / "other"
    assert admin.patch("/api/settings", json={"library": {"path": str(target)}}).status_code == 200
    assert world.core.paths.library == target
    world.photo(world.event())
    assert list(target.rglob("*.jpg"))
    response = admin.patch("/api/settings", json={"library": {"path": None}})
    assert response.status_code == 400


def test_the_library_survives_a_restart(make_app: Callable[..., App], tmp_path: Path) -> None:
    core = make_app("again")
    (tmp_path / "s").mkdir()
    world = World(core, tmp_path / "s")
    event = world.event(contributions=True)
    photo = world.photo(event)
    guest = world.join(event)
    core.people.decide_items(guest.id, [photo], "approved")
    cookies = dict(guest.http.cookies)
    core.stop()
    second = make_app("again")
    assert [e["name"] for e in second.events.list()] == ["Summer trip"]
    from .conftest import Guest

    back = Guest(second)
    back.http.cookies.update(cookies)
    assert back.items() == {photo}

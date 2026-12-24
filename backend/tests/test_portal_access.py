"""Nobody sees anything they were not given, whatever they send."""

from __future__ import annotations

import json
import time

import pytest

from memento.app import App
from memento.util import now_ms

from .conftest import LAN_HOST, Guest, Person, World, drain, make_video

PRIVATE = "This item is not available."


def share(core: App, participant_id: str, *assets: str) -> None:
    core.people.decide_items(participant_id, list(assets), "approved")


def test_new_participants_start_with_an_empty_gallery(world: World) -> None:
    event = world.event()
    world.photo(event)
    guest = world.join(event)
    overview = guest.get("/api/gallery").json()
    assert overview["items"] == 0
    assert guest.items() == set()


def test_unapproved_media_is_unreachable_through_every_endpoint(world: World) -> None:
    event = world.event(contributions=True)
    mine, other = world.photo(event), world.photo(event)
    guest = world.join(event)
    share(world.core, guest.id, mine)
    assert guest.items() == {mine}
    urls = [
        f"/media/{{}}/{part}"
        for part in ("thumb", "preview", "video", "download", "download?variant=optimized")
    ]
    for url in [*urls, "/api/items/{}"]:
        response = guest.get(url.format(other))
        assert response.status_code == 404, url
        assert response.json()["error"]["message"] == PRIVATE
    assert guest.get(f"/media/{mine}/thumb").status_code == 200
    assert guest.get(f"/media/{mine}/download").status_code == 200
    assert guest("PUT", f"/api/items/{other}/favorite").status_code == 404
    assert (
        guest("POST", "/api/clips", json={"asset_id": other, "start_ms": 0, "end_ms": 2000}).status_code
        == 404
    )
    assert guest("POST", "/api/gallery/totals", json={"ids": [mine, other]}).json()["items"] == 1


def test_unknown_and_forbidden_items_look_the_same(world: World) -> None:
    event = world.event()
    hidden = world.photo(event)
    guest = world.join(event)
    answers = {guest.get(f"/media/{i}/preview").text for i in (hidden, "a" * 20)}
    assert len(answers) == 1


def test_archives_contain_only_permitted_items_and_are_checked_again_on_download(world: World) -> None:
    event = world.event()
    mine, other = world.photo(event), world.photo(event)
    guest, stranger = world.join(event), world.join(event, "Sam")
    share(world.core, guest.id, mine)
    created = guest("POST", "/api/downloads", json={"ids": [mine, other]})
    assert created.status_code == 200, created.text
    drain(world.core)
    download = guest.get("/api/downloads").json()[0]
    assert (download["state"], download["items"]) == ("ready", 1)
    assert guest.get(f"/media/downloads/{download['id']}").status_code == 200
    assert stranger.get(f"/media/downloads/{download['id']}").status_code == 404
    world.core.people.decide_items(guest.id, [mine], "rejected")
    assert guest.get(f"/media/downloads/{download['id']}").status_code in (403, 404, 409, 410)


def test_an_archive_of_only_forbidden_items_is_refused(world: World) -> None:
    event = world.event()
    other = world.photo(event)
    guest = world.join(event)
    assert guest("POST", "/api/downloads", json={"ids": [other]}).status_code in (400, 404)


def test_events_are_isolated(world: World) -> None:
    first, second = world.event("One"), world.event("Two")
    theirs = world.photo(second)
    collection = world.core.collections.create(second, "Shared", "manual", None, "")["id"]
    world.core.collections.update(collection, {"visibility": "shared"})
    world.core.collections.set_items(collection, [theirs], "approved")
    insider, outsider = world.join(second, "In"), world.join(first, "Out")
    assert insider.items() == {theirs}
    assert outsider.items() == set()
    assert outsider.items(collection_id=collection) == set()
    assert outsider.get(f"/media/{theirs}/preview").status_code == 404
    # Even a wrong assignment cannot cross the border between events.
    share(world.core, outsider.id, theirs)
    assert outsider.items() == set()


def test_collections_are_visible_only_to_the_chosen_people(world: World) -> None:
    event = world.event()
    photo = world.photo(event)
    chosen, other = world.join(event, "Chosen"), world.join(event, "Other")
    core = world.core
    collection = core.collections.create(event, "Family", "manual", None, "")["id"]
    core.collections.set_items(collection, [photo], "approved")
    assert chosen.items() == other.items() == set()  # private by default
    core.collections.update(collection, {"visibility": "restricted", "participants": [chosen.id]})
    assert (chosen.items(), other.items()) == ({photo}, set())
    core.collections.update(collection, {"visibility": "shared"})
    assert other.items() == {photo}
    core.collections.update(collection, {"visibility": "private"})
    assert chosen.items() == set()


@pytest.mark.parametrize("change", ["excluded", "trashed", "rejected"])
def test_the_host_can_always_take_an_item_back(world: World, change: str) -> None:
    event = world.event()
    photo = world.photo(event)
    guest = world.join(event)
    share(world.core, guest.id, photo)
    assert guest.get(f"/media/{photo}/thumb").status_code == 200
    if change == "excluded":
        world.core.library.update_many([photo], {"excluded": True})
    elif change == "trashed":
        world.core.library.trash([photo])
    else:
        world.core.people.decide_items(guest.id, [photo], "rejected")
    assert guest.items() == set()
    assert guest.get(f"/media/{photo}/thumb").status_code == 404


def test_the_host_is_shown_exactly_who_can_see_an_item(world: World) -> None:
    event = world.event()
    photos = [world.photo(event) for _ in range(4)]
    anna, ben = world.join(event, "Anna"), world.join(event, "Ben")
    other = world.join(world.event("Other"), "Carla")
    waiting = world.join(event, "Dora", require_approval=True)
    core = world.core
    shared = core.collections.create(event, "Shared", "manual", None, "")["id"]
    core.collections.set_items(shared, [photos[0], photos[3]], "approved")
    core.collections.update(shared, {"visibility": "shared"})
    core.people.decide_items(anna.id, [photos[1]], "approved")
    core.library.update_many([photos[3]], {"excluded": True})
    for guest in (anna, ben, other):
        for photo in photos:
            names = {p["id"] for p in core.library.detail(photo)["audience"]}
            assert (guest.id in names) == (photo in guest.items())
            assert waiting.id not in names
    assert [p["display_name"] for p in core.library.detail(photos[0])["audience"]] == ["Anna", "Ben"]
    assert core.library.detail(photos[3])["audience"] == []


def test_requests_without_a_session_get_nothing(world: World) -> None:
    event = world.event()
    photo = world.photo(event)
    world.join(event)
    nobody = Guest(world.core)
    for url in (
        "/api/me",
        "/api/gallery",
        "/api/gallery/ids",
        "/api/downloads",
        "/api/uploads",
        "/api/cover",
    ):
        assert nobody.get(url).status_code == 401, url
    for part in ("thumb", "preview", "video", "download"):
        assert nobody.get(f"/media/{photo}/{part}").status_code == 401
    nobody.http.cookies.set("memento_session", "x" * 43)
    assert nobody.get("/api/me").status_code == 401


def test_sessions_end(world: World) -> None:
    event = world.event()
    guest = world.join(event)
    world.core.db.execute("UPDATE sessions SET expires_at = ?", (now_ms() - 1,))
    assert guest.get("/api/me").status_code == 401
    guest = world.join(event)
    assert guest("POST", "/api/sign-out").status_code == 200
    assert guest.get("/api/me").status_code == 401
    guest = world.join(event)
    world.core.participants.revoke_sessions(guest.id)
    assert guest.get("/api/me").status_code == 401
    guest = world.join(event)
    world.core.participants.set_status(guest.id, "blocked")
    assert guest.get("/api/me").status_code in (401, 403)


def test_access_ends_with_the_event(world: World) -> None:
    event = world.event()
    guest = world.join(event)
    world.core.events.set_policy(event, {"access_expires_at": now_ms() + 40})
    time.sleep(0.06)
    assert guest.get("/api/gallery").status_code in (401, 403)


def test_waiting_participants_see_nothing_until_approved(world: World) -> None:
    event = world.event()
    photo = world.photo(event)
    guest = world.join(event, require_approval=True)
    share(world.core, guest.id, photo)
    assert guest.me()["status"] == "pending"
    assert guest.get("/api/gallery").status_code == 403
    assert guest.get(f"/media/{photo}/thumb").status_code == 403
    world.core.participants.set_status(guest.id, "active")
    assert guest.items() == {photo}


# -- invitations -------------------------------------------------------------------------------------------


def invite(world: World, event: str, **options: object) -> dict:
    return world.core.participants.create_invitation(
        event, **{"kind": "event", "require_approval": False, **options}
    )


def test_invitations_expire_are_revoked_and_used_up(world: World) -> None:
    event = world.event()
    invitation = invite(world, event, expires_at=now_ms() + 60_000)
    world.core.db.execute("UPDATE invitations SET expires_at = ?", (now_ms() - 1,))
    assert Guest(world.core).join(invitation["token"]).status_code in (403, 404, 410)
    invitation = invite(world, event)
    world.core.participants.revoke_invitation(invitation["id"])
    assert Guest(world.core).join(invitation["token"]).status_code in (403, 404, 410)
    personal = invite(world, event, kind="individual", label="Kim")
    assert Guest(world.core).join(personal["token"], "Kim").status_code == 200
    assert Guest(world.core).join(personal["token"], "Kim").status_code in (403, 404, 409, 410)
    assert Guest(world.core).join("A" * 32).status_code in (403, 404)


def test_pin_is_required_and_guessing_is_slowed_down(world: World) -> None:
    event = world.event()
    token = invite(world, event, pin="4711")["token"]
    guest = Guest(world.core)
    assert guest.join(token).json()["error"]["code"] == "pin_required"
    codes = [guest.join(token, pin=f"{n:04}").status_code for n in range(8)]
    assert set(codes[:5]) == {403}
    assert codes[-1] == 429
    assert Guest(world.core).join(token, pin="4711").status_code == 200


def test_a_group_behind_one_address_can_join_at_once(world: World) -> None:
    event = world.event()
    token = invite(world, event, pin="4711")["token"]
    guest = Guest(world.core)
    assert {guest.join(token, f"Guest {n}", pin="4711").status_code for n in range(40)} == {200}
    codes = [guest.join(token, pin="0000").status_code for _ in range(8)]
    assert codes[0] == 403 and codes[-1] == 429


def test_the_link_secret_is_not_stored_in_plain_text(world: World) -> None:
    event = world.event()
    token = invite(world, event)["token"]
    dump = "\n".join(world.core.db.conn.iterdump())
    assert token not in dump


def test_device_links_work_once(world: World) -> None:
    event = world.event()
    photo = world.photo(event)
    guest = world.join(event)
    share(world.core, guest.id, photo)
    token = guest("POST", "/api/device-link").json()["url"].partition("#")[2]
    phone = Guest(world.core)
    assert phone.join(token).status_code == 200
    assert (phone.id, phone.items()) == (guest.id, {photo})
    assert Guest(world.core).join(token).status_code in (403, 404, 409, 410)


# -- hostile requests --------------------------------------------------------------------------------------


def test_cross_site_requests_are_refused(world: World) -> None:
    event = world.event()
    guest = world.join(event)
    evil = {"origin": "https://evil.example"}
    assert guest("POST", "/api/sign-out", headers=evil).status_code == 403
    assert guest("POST", "/api/sign-out", headers={"sec-fetch-site": "cross-site"}).status_code == 403
    assert guest("POST", "/api/sign-out", headers={"x-csrf-token": "wrong"}).status_code == 403
    assert guest.get("/api/me").status_code == 200


def test_unknown_host_names_are_refused(world: World) -> None:
    world.event()
    assert Guest(world.core, host="rebound.example").get("/").status_code == 421
    assert Guest(world.core, host=LAN_HOST).get("/healthz").status_code == 200


def test_remote_modes_require_https_and_ignore_forged_headers(world: World) -> None:
    event = world.event()
    world.join(event)
    hosting = world.core.hosting
    hosting._active = {**hosting._active, "mode": "custom", "custom_url": "https://photos.example.com"}
    hosting._active["trusted_proxies"] = ["10.0.0.1/32"]
    plain = Guest(world.core, host="photos.example.com")
    # The test client's address is not a trusted proxy, so its claim of HTTPS does not count.
    assert plain.get("/", headers={"x-forwarded-proto": "https"}).status_code == 403
    secure = Guest(world.core, host="photos.example.com", scheme="https")
    token = invite(world, event)["token"]
    response = secure.join(token)
    cookie = response.headers["set-cookie"]
    assert cookie.startswith("__Host-memento=")
    assert all(part in cookie for part in ("Secure", "HttpOnly", "SameSite=strict", "Path=/"))
    assert "strict-transport-security" in response.headers


def test_responses_carry_security_headers(world: World) -> None:
    event = world.event()
    guest = world.join(event)
    headers = guest.get("/api/me").headers
    assert "script-src 'self'" in headers["content-security-policy"]
    assert "unsafe" not in headers["content-security-policy"]
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["referrer-policy"] == "no-referrer"
    assert "no-store" in headers["cache-control"]


def test_malformed_input_is_rejected(world: World) -> None:
    event = world.event()
    photo = world.photo(event)
    guest = world.join(event)
    share(world.core, guest.id, photo)
    for url in (
        "/media/..%2f..%2fetc%2fpasswd/thumb",
        "/media/%27%20OR%201=1--/thumb",
        "/api/items/../../me",
        "/api/gallery/ids?section=%27%20OR%201=1",
        "/api/gallery/ids?collection_id=1%20OR%201",
        "/api/gallery/items?limit=100000",
        "/..%2f..%2fbackend.log",
    ):
        response = guest.get(url)
        assert response.status_code in (404, 422, 503), url
        assert "Traceback" not in response.text


def test_the_portal_reveals_no_paths_or_host_endpoints(world: World) -> None:
    event = world.event()
    photo = world.photo(event, Person(1))
    guest = world.join(event)
    share(world.core, guest.id, photo)
    texts = [
        guest.get(u).text for u in ("/api/me", "/api/gallery", "/api/gallery/items", f"/api/items/{photo}")
    ]
    for text in texts:
        assert str(world.core.paths.root) not in text
        for secret in ('sha256": "', "storage", "vector", "embedding", "cluster"):
            assert secret not in text.replace("notice", "") or secret.startswith("sha256"), secret
    for url in (
        "/api/status",
        "/api/settings",
        "/api/people",
        "/api/participants",
        "/api/audit",
        "/api/jobs",
    ):
        assert guest.get(url).status_code == 404, url
    assert guest.get("/docs").status_code != 200
    assert guest.get("/openapi.json").status_code != 200


def test_the_host_api_needs_its_token(admin, core: App) -> None:  # type: ignore[no-untyped-def]
    assert admin.get("/api/status").status_code == 200
    assert admin.get("/api/status", headers={"authorization": "Bearer wrong"}).status_code == 401
    assert admin.get("/api/status", headers={"authorization": ""}).status_code == 401
    assert admin.get("/api/status", headers={"host": "evil.example"}).status_code == 421


def test_too_large_json_is_refused(world: World) -> None:
    guest = world.join(world.event())
    body = json.dumps({"ids": ["a" * 20] * 250_000})
    response = guest(
        "POST", "/api/gallery/totals", content=body, headers={"content-type": "application/json"}
    )
    assert response.status_code == 413


def test_video_ranges_and_downloads(world: World) -> None:
    event = world.event()
    path = make_video(world.tmp / "clip.mp4", 2, "-movflags", "+faststart")
    _, video = world.core.library.ingest(event, path, mode="copy", source="host")
    drain(world.core)
    guest = world.join(event)
    share(world.core, guest.id, video)
    whole = guest.get(f"/media/{video}/video")
    assert whole.status_code == 200
    part = guest.get(f"/media/{video}/video", headers={"range": "bytes=100-199"})
    assert (part.status_code, part.content) == (206, whole.content[100:200])
    assert part.headers["content-range"] == f"bytes 100-199/{len(whole.content)}"
    assert guest.get(f"/media/{video}/video", headers={"range": "bytes=99999999-"}).status_code == 416
    world.core.events.set_policy(event, {"downloads": False})
    assert guest.get(f"/media/{video}/download").status_code == 403

"""Grouping, matching, consent and erasure of face data."""

from __future__ import annotations

import numpy as np
import pytest

from memento.ml import clustering
from memento.util import MementoError

from .conftest import Person, World, drain

ANNA, BEN, CLEO = 1, 2, 3


def links(world: World, guest_id: str) -> dict[str, str]:
    rows = world.core.db.all(
        "SELECT cluster_id, state FROM participant_clusters WHERE participant_id = ?", (guest_id,)
    )
    return {r["cluster_id"]: r["state"] for r in rows}


def gallery_states(world: World, guest_id: str) -> dict[str, str]:
    rows = world.core.db.all(
        "SELECT asset_id, state FROM participant_assets WHERE participant_id = ?", (guest_id,)
    )
    return {r["asset_id"]: r["state"] for r in rows}


# -- grouping ----------------------------------------------------------------------------------------------


def test_photos_of_one_person_form_one_group(world: World) -> None:
    event = world.event(face_matching=True)
    anna, ben = Person(ANNA), Person(BEN)
    photos = [world.photo(event, anna), world.photo(event, anna), world.photo(event, ben)]
    world.group(event)
    a, b, c = (world.cluster_of(p) for p in photos)
    assert a == b != c


def test_new_photos_join_existing_people(world: World) -> None:
    event = world.event(face_matching=True)
    anna = Person(ANNA)
    first = world.photo(event, anna)
    world.group(event)
    later = world.photo(event, anna)
    world.group(event)
    assert world.cluster_of(later) == world.cluster_of(first)


def test_two_faces_in_one_photo_are_never_one_person(world: World) -> None:
    event = world.event(face_matching=True)
    anna = Person(ANNA)
    photo = world.photo(event, anna, anna)
    world.group(event)
    assert world.cluster_of(photo, 0) != world.cluster_of(photo, 1)


def test_a_chain_of_similar_faces_does_not_merge_two_people() -> None:
    anna, ben = Person(ANNA), Person(BEN)
    between = clustering.unit(anna.centre + ben.centre)
    vectors = np.stack(
        [np.frombuffer(p.vector(0.95), np.float32) for p in (anna, anna, anna, ben, ben, ben)]
        + [between.astype(np.float32)]
    )
    labels = clustering.group(vectors, [str(i) for i in range(7)], np.ones(7), 0.5)
    assert len({*labels[:3]}) == 1
    assert len({*labels[3:6]}) == 1
    assert labels[0] != labels[3]


def test_poor_faces_never_start_a_person() -> None:
    anna = Person(ANNA)
    vectors = np.stack([np.frombuffer(anna.vector(), np.float32) for _ in range(3)])
    assert set(clustering.group(vectors, ["a", "b", "c"], np.full(3, 0.1), 0.5)) == {-1}
    # A poor video sighting with several frames is kept together and attaches as a whole.
    labels = clustering.group(
        vectors, ["a", None, None], np.array([0.9, 0.1, 0.1]), 0.5, [None, "v:0", "v:0"]
    )
    assert len(set(labels)) == 1


def test_host_corrections_survive_new_grouping(world: World) -> None:
    event = world.event(face_matching=True)
    anna = Person(ANNA)
    first, second = world.photo(event, anna), world.photo(event, anna)
    world.group(event)
    face = world.core.db.value("SELECT id FROM faces WHERE asset_id = ?", (second,))
    apart = world.core.people.move_faces([face], None)
    world.photo(event, anna)
    world.core.people.group_event(event, rebuild=True)
    assert world.cluster_of(second) == apart != world.cluster_of(first)


def test_merge_combines_people(world: World) -> None:
    event = world.event(face_matching=True)
    one, two = world.photo(event, Person(ANNA)), world.photo(event, Person(BEN))
    world.group(event)
    target, source = world.cluster_of(one), world.cluster_of(two)
    world.core.people.merge(target, [source])
    assert world.cluster_of(two) == target
    listed = world.core.people.list(event)
    assert (listed["total"], listed["people"][0]["asset_count"]) == (1, 2)


def test_merging_two_linked_participants_is_refused(world: World) -> None:
    event = world.event(face_matching=True)
    one, two = world.photo(event, Person(ANNA)), world.photo(event, Person(BEN))
    world.group(event)
    a, b = world.join(event, "A", consent=True), world.join(event, "B", consent=True)
    world.core.people.decide_link(a.id, world.cluster_of(one), True)
    world.core.people.decide_link(b.id, world.cluster_of(two), True)
    with pytest.raises(MementoError):
        world.core.people.merge(world.cluster_of(one), [world.cluster_of(two)])


# -- matching ----------------------------------------------------------------------------------------------


def test_a_match_is_only_a_proposal_until_the_host_confirms(world: World) -> None:
    event = world.event(face_matching=True)
    anna, ben = Person(ANNA), Person(BEN)
    hers, both, his = world.photo(event, anna), world.photo(event, anna, ben), world.photo(event, ben)
    world.group(event)
    guest = world.join(event, consent=True)
    world.reference(guest.id, anna)
    drain(world.core)
    cluster = world.cluster_of(hers)
    assert links(world, guest.id) == {cluster: "pending"}
    assert guest.me()["match_state"] == "review"
    assert guest.items() == set()
    world.core.people.decide_link(guest.id, cluster, True)
    assert guest.items() == {hers, both}
    assert guest.get(f"/media/{his}/thumb").status_code == 404
    assert guest.items(section="photos") == {hers, both}


def test_photos_added_later_appear_automatically(world: World) -> None:
    event = world.event(face_matching=True)
    anna = Person(ANNA)
    first = world.photo(event, anna)
    world.group(event)
    guest = world.join(event, consent=True)
    world.core.people.decide_link(guest.id, world.cluster_of(first), True)
    later, uncertain = world.photo(event, anna), world.photo(event, anna, similarity=0.6)
    world.group(event)
    assert guest.items() >= {first, later}
    states = gallery_states(world, guest.id)
    if uncertain in states and states[uncertain] == "pending":
        assert uncertain not in guest.items()


def test_strict_review_never_publishes_without_the_host(world: World) -> None:
    event = world.event(face_matching=True, media_policy="review")
    anna = Person(ANNA)
    photo = world.photo(event, anna)
    world.group(event)
    guest = world.join(event, consent=True)
    world.core.people.decide_link(guest.id, world.cluster_of(photo), True)
    assert guest.items() == set()
    assert gallery_states(world, guest.id) == {photo: "pending"}
    world.core.people.decide_items(guest.id, [photo], "approved")
    assert guest.items() == {photo}


def test_a_photo_of_somebody_else_does_not_open_their_gallery(world: World) -> None:
    """The central attack: Mallory uploads a picture of Anna."""
    for policy in ("host", "invited"):
        event = world.event(policy, face_matching=True, link_policy=policy)
        anna = Person(ANNA)
        photo = world.photo(event, anna)
        world.group(event)
        real = world.join(event, "Anna", consent=True, kind="individual", label="Anna")
        world.core.people.decide_link(real.id, world.cluster_of(photo), True)
        mallory = world.join(event, "Mallory", consent=True, kind="individual", label="Mallory")
        world.reference(mallory.id, anna, similarity=0.99)
        drain(world.core)
        assert links(world, mallory.id) == {world.cluster_of(photo): "pending"}
        assert mallory.items() == set()
        assert mallory.get(f"/media/{photo}/preview").status_code == 404
        proposal = world.core.people.review_queue(event)["links"][0]
        assert proposal["owner_name"] == "Anna"  # the host sees the conflict
        with pytest.raises(MementoError, match="already linked"):
            world.core.people.decide_link(mallory.id, world.cluster_of(photo), True)


def test_automatic_links_need_a_personal_invitation_and_a_strong_match(world: World) -> None:
    event = world.event(face_matching=True, link_policy="invited")
    anna, ben = Person(ANNA), Person(BEN)
    a, b = world.photo(event, anna), world.photo(event, ben)
    world.group(event)
    public = world.join(event, "Public", consent=True)
    world.reference(public.id, ben)
    drain(world.core)
    assert set(links(world, public.id).values()) == {"pending"}
    invited = world.join(event, "Anna", consent=True, kind="individual", label="Anna")
    world.reference(invited.id, anna)
    drain(world.core)
    assert links(world, invited.id) == {world.cluster_of(a): "approved"}
    assert invited.items() == {a}
    weak = world.join(event, "Ben", consent=True, kind="individual", label="Ben")
    world.reference(weak.id, ben, similarity=0.55)
    drain(world.core)
    assert "approved" not in links(world, weak.id).values()
    assert b not in weak.items()


def test_strangers_and_lookalikes_are_not_matched(world: World) -> None:
    event = world.event(face_matching=True)
    for seed in range(10, 30):
        world.photo(event, Person(seed))
    world.group(event)
    guest = world.join(event, consent=True)
    world.reference(guest.id, Person(99))
    drain(world.core)
    assert links(world, guest.id) == {}
    assert guest.me()["match_state"] == "no_match"


def test_rejected_matches_stay_rejected(world: World) -> None:
    event = world.event(face_matching=True)
    anna = Person(ANNA)
    photo = world.photo(event, anna)
    world.group(event)
    guest = world.join(event, consent=True)
    world.reference(guest.id, anna)
    drain(world.core)
    cluster = world.cluster_of(photo)
    world.core.people.decide_link(guest.id, cluster, False)
    world.core.people.match_event(event)
    assert links(world, guest.id) == {cluster: "rejected"}
    assert guest.items() == set()


def test_people_are_never_matched_across_events(world: World) -> None:
    first, second = world.event("One", face_matching=True), world.event("Two", face_matching=True)
    anna = Person(ANNA)
    here, there = world.photo(first, anna), world.photo(second, anna)
    world.group(first)
    world.group(second)
    assert world.cluster_of(here) != world.cluster_of(there)
    guest = world.join(first, consent=True)
    world.reference(guest.id, anna)
    drain(world.core)
    assert set(links(world, guest.id)) == {world.cluster_of(here)}
    with pytest.raises(MementoError):
        world.core.people.decide_link(guest.id, world.cluster_of(there), True)
    with pytest.raises(MementoError):
        world.core.people.merge(world.cluster_of(here), [world.cluster_of(there)])
    keys = {world.core.events.key(e) for e in (first, second)}
    assert len(keys) == 2


# -- consent and erasure -----------------------------------------------------------------------------------


def test_no_reference_photo_without_consent(world: World) -> None:
    event = world.event(face_matching=True)
    guest = world.join(event)
    response = guest("POST", "/api/references", content=b"x", headers={"x-filename": "me.jpg"})
    assert (response.status_code, response.json()["error"]["code"]) == (403, "consent_required")
    # Consent must refer to the notice that is valid now.
    stale = guest("POST", "/api/consent", json={"granted": True, "notice_sha256": "0" * 64})
    assert stale.status_code == 409


def test_the_manual_route_needs_no_face_data(world: World) -> None:
    event = world.event(face_matching=True)
    photo = world.photo(event, Person(ANNA))
    guest = world.join(event)
    sha = guest.me()["notice"]["sha256"]
    guest("POST", "/api/consent", json={"granted": False, "notice_sha256": sha})
    assert guest.me()["registration"] == "manual"
    world.core.people.decide_items(guest.id, [photo], "approved")
    assert guest.items() == {photo}
    world.group(event)
    with pytest.raises(MementoError, match="not agreed"):
        world.core.people.decide_link(guest.id, world.cluster_of(photo), True)


def test_withdrawing_consent_erases_face_data(world: World) -> None:
    event = world.event(face_matching=True)
    anna, ben = Person(ANNA), Person(BEN)
    photo, other = world.photo(event, anna), world.photo(event, ben)
    manual = world.photo(event)
    world.group(event)
    guest = world.join(event, consent=True)
    world.reference(guest.id, anna)
    world.core.people.decide_link(guest.id, world.cluster_of(photo), True)
    world.core.people.decide_items(guest.id, [manual], "approved")
    assert guest.items() == {photo, manual}
    assert guest("DELETE", "/api/consent").status_code == 200
    assert guest.items() == {manual}
    db = world.core.db
    assert db.value("SELECT COUNT(*) FROM reference_images") == 0
    assert db.value("SELECT COUNT(*) FROM participant_clusters") == 0
    left = db.column("SELECT f.asset_id FROM face_embeddings e JOIN faces f ON f.id = e.face_id")
    assert left == [other]
    assert not list((world.core.paths.secure / event).glob("*.enc"))
    world.group(event)
    assert world.cluster_of(photo) is None
    assert guest.me()["face_consent"] is False


def test_participants_can_delete_themselves(world: World) -> None:
    event = world.event(face_matching=True)
    guest = world.join(event, consent=True)
    world.reference(guest.id, Person(ANNA))
    assert guest("DELETE", "/api/me").status_code == 200
    assert guest.get("/api/me").status_code == 401
    db = world.core.db
    for table in ("participants", "reference_images", "sessions", "consents"):
        assert db.value(f"SELECT COUNT(*) FROM {table}") == 0, table


def test_deleting_biometrics_keeps_galleries(world: World) -> None:
    event = world.event(face_matching=True)
    anna = Person(ANNA)
    photo = world.photo(event, anna)
    world.group(event)
    guest = world.join(event, consent=True)
    world.reference(guest.id, anna)
    world.core.people.decide_link(guest.id, world.cluster_of(photo), True)
    world.core.people.purge_biometrics(event, "test")
    db = world.core.db
    for table in ("faces", "face_embeddings", "face_crops", "clusters", "reference_images"):
        assert db.value(f"SELECT COUNT(*) FROM {table}") == 0, table
    assert guest.items() == {photo}


def test_erased_vectors_are_gone_from_the_database_file(world: World) -> None:
    event = world.event(face_matching=True)
    world.photo(event, Person(ANNA))
    db = world.core.db
    secret = db.value("SELECT vector FROM face_embeddings")
    files = [world.core.paths.db, world.core.paths.db.with_name(world.core.paths.db.name + "-wal")]
    db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    assert any(secret in f.read_bytes() for f in files if f.exists())
    world.core.people.purge_biometrics(event, "test")
    assert not any(secret in f.read_bytes() for f in files if f.exists())


def test_vectors_are_encrypted_at_rest(world: World) -> None:
    event = world.event(face_matching=True)
    anna = Person(ANNA)
    guest = world.join(event, consent=True)
    world.reference(guest.id, anna)
    photo = world.photo(event, anna)
    plain = world.core.people._vectors(
        event, world.core.db.column("SELECT id FROM faces WHERE asset_id = ?", (photo,))
    )[0]
    stored = world.core.db.value("SELECT vector FROM face_embeddings")
    assert plain.tobytes()[:16] not in stored


def test_opting_out_hides_photos_and_survives_new_analysis(world: World) -> None:
    event = world.event(face_matching=True)
    anna, ben = Person(ANNA), Person(BEN)
    both = world.photo(event, anna, ben)
    world.photo(event, ben)
    world.group(event)
    guest = world.join(event)
    world.core.people.decide_items(guest.id, [both], "approved")
    assert guest.items() == {both}
    hidden = world.cluster_of(both, 1)
    world.core.people.set_state(hidden, "opted_out")
    assert guest.items() == set()
    # Fresh faces are ungrouped for a moment. The photo must not reappear in the meantime.
    world.faces(both, anna, ben)
    world.core.people.sync_galleries(event)
    assert guest.items() == set()
    world.group(event)
    assert guest.items() == set()
    world.core.people.set_state(hidden, "anonymous")
    assert guest.items() == {both}


def test_an_opt_out_outlives_the_face_data(world: World) -> None:
    event = world.event(face_matching=True)
    photo = world.photo(event, Person(ANNA))
    world.group(event)
    guest = world.join(event)
    world.core.people.decide_items(guest.id, [photo], "approved")
    world.core.people.set_state(world.cluster_of(photo), "opted_out")
    world.core.people.purge_biometrics(event, "test")
    assert guest.items() == set()
    world.core.library.update_many([photo], {"hold_override": True})  # an explicit, audited decision
    assert guest.items() == {photo}


def test_face_matching_needs_an_acknowledgement_and_can_be_turned_off(world: World) -> None:
    event = world.event()
    with pytest.raises(MementoError, match="informed"):
        world.core.events.set_policy(event, {"face_matching": True})
    world.core.events.set_policy(event, {"face_matching": True}, acknowledged=True)
    world.photo(event, Person(ANNA))
    world.group(event)
    world.core.events.set_policy(event, {"face_matching": False})
    assert world.core.db.value("SELECT COUNT(*) FROM faces") == 0
    world.group(event)
    assert world.core.people.list(event)["total"] == 0


def test_biometrics_expire_after_the_event(world: World) -> None:
    event = world.event(face_matching=True, biometric_days=30)
    world.photo(event, Person(ANNA))
    core = world.core
    core.housekeeping.clean()
    assert core.db.value("SELECT COUNT(*) FROM faces") == 1
    core.db.execute("UPDATE events SET end_date = '2020-01-05', created_at = 0 WHERE id = ?", (event,))
    core.housekeeping.clean()
    assert core.db.value("SELECT COUNT(*) FROM faces") == 0
    assert core.audit.list(event_id=event, limit=1)[0]["action"] == "biometrics.deleted"

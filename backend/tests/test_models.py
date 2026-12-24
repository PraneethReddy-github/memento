"""Model files, and the real detectors on a few licensed portraits."""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageEnhance
from starlette.testclient import TestClient

from memento.ml.models import PACKS, ModelStore
from memento.util import MementoError

from .conftest import MEDIA, MODELS, World, drain, needs_models


def test_missing_models_are_explained_and_do_not_stop_the_rest(world: World, admin: TestClient) -> None:
    event = world.event(face_matching=True)
    photo = world.photo(event)
    assert world.core.library.get(photo)["status"] == "ready"  # everything without a model still works
    assert not any(p["installed"] for p in admin.get("/api/models").json())
    guest = world.join(event, consent=True)
    data = (MEDIA / "portrait.jpg").read_bytes()
    response = guest("POST", "/api/references", content=data, headers={"x-filename": "me.jpg"})
    assert response.status_code >= 400
    assert "missing or damaged" in response.json()["error"]["message"]
    assert admin.post("/api/search", json={"text": "a dog"}).status_code >= 400


def test_damaged_models_are_not_used(tmp_path: Path) -> None:
    store = ModelStore(tmp_path)
    detector = PACKS[0].files[0]
    (tmp_path / detector.name).write_bytes(b"\0" * detector.size)
    assert not store.installed(detector)
    status = store.status()[0]
    assert status["files"][0]["damaged"] is True
    with pytest.raises(MementoError, match="damaged"):
        store.require("faces")


def test_a_download_with_a_wrong_checksum_is_discarded(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    store = ModelStore(tmp_path)
    detector = PACKS[0].files[0]

    def forged(url, part, size, progress, cancelled):  # type: ignore[no-untyped-def]
        part.write_bytes(b"\1" * size)

    monkeypatch.setattr(ModelStore, "_fetch", staticmethod(forged))
    with pytest.raises(MementoError, match="checksum"):
        store.download(detector, lambda *a: None, lambda: False)
    assert list(tmp_path.iterdir()) == []


# -- with real models --------------------------------------------------------------------------------------


def variants(folder: Path) -> dict[str, list[Path]]:
    """Three clearly different pictures of each of two people."""
    out: dict[str, list[Path]] = {}
    for person in ("astronaut", "portrait"):
        image = Image.open(MEDIA / f"{person}.jpg").convert("RGB")
        w, h = image.size
        pictures = [
            image,
            ImageEnhance.Brightness(image.crop((w // 12, 0, w, int(h * 0.8)))).enhance(0.7),
            image.transpose(Image.Transpose.FLIP_LEFT_RIGHT).resize((w * 3 // 4, h * 3 // 4)),
        ]
        for index, picture in enumerate(pictures):
            path = folder / f"{person}{index}.jpg"
            picture.save(path, quality=85)
            out.setdefault(person, []).append(path)
    return out


@pytest.fixture
def real(make_app, tmp_path: Path) -> World:  # type: ignore[no-untyped-def]
    source = tmp_path / "source"
    source.mkdir()
    return World(make_app("real", models=MODELS), source)


def add(world: World, event: str, path: Path) -> str:
    _, asset = world.core.library.ingest(event, path, mode="copy", source="host")
    assert asset
    return asset


@needs_models
def test_the_whole_way_from_photos_to_a_personal_gallery(real: World) -> None:
    core = real.core
    event = real.event(face_matching=True)
    pictures = variants(real.tmp)
    assets = {k: [add(real, event, p) for p in v] for k, v in pictures.items()}
    scenery = real.photo(event)
    drain(core)
    groups = {k: {real.cluster_of(a) for a in v} for k, v in assets.items()}
    assert all(len(g) == 1 for g in groups.values())
    assert groups["astronaut"] != groups["portrait"]
    assert core.library.get(scenery)["face_count"] == 0

    guest = real.join(event, consent=True)
    selfie = real.tmp / "selfie.jpg"
    Image.open(MEDIA / "astronaut.jpg").rotate(4, expand=True).save(selfie)
    response = guest("POST", "/api/references", content=selfie.read_bytes(), headers={"x-filename": "a.jpg"})
    assert response.json()["ok"], response.text
    drain(core)
    assert guest.items() == set()
    links = core.people.review_queue(event)["links"]
    assert [link["cluster_id"] for link in links] == [*groups["astronaut"]]
    core.people.decide_link(guest.id, links[0]["cluster_id"], True)
    assert guest.items() == set(assets["astronaut"])
    # The reference picture is deleted after the host has confirmed the match.
    assert not list((core.paths.secure / event).glob("*.enc"))


@needs_models
def test_reference_photos_get_useful_feedback(real: World) -> None:
    event = real.event(face_matching=True)
    guest = real.join(event, consent=True)

    def send(image: Image.Image) -> dict:
        path = real.tmp / "ref.jpg"
        image.convert("RGB").save(path, quality=90)
        headers = {"x-filename": "ref.jpg", "x-source": "camera"}
        return guest("POST", "/api/references", content=path.read_bytes(), headers=headers).json()

    portrait, other = (Image.open(MEDIA / f"{n}.jpg") for n in ("portrait", "astronaut"))
    together = Image.new("RGB", (portrait.width + other.width, max(portrait.height, other.height)))
    together.paste(portrait, (0, 0))
    together.paste(other, (portrait.width, 0))
    problems = {
        "nobody": send(Image.new("RGB", (640, 480), "gray")),
        "two": send(together),
        "tiny": send(portrait.resize((60, 75))),
    }
    for name, result in problems.items():
        assert result["ok"] is False, name
        assert result["advice"], name
    assert [r["reason"] for r in problems.values()] == ["no_face", "multiple_faces", "too_small"]
    assert send(portrait)["ok"] is True


@needs_models
def test_people_are_found_in_videos_with_times(real: World) -> None:
    source = real.tmp / "scene.mp4"
    subprocess.run(
        [
            *(
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-t",
                "4",
                "-i",
                "color=gray:size=640x640:rate=10",
            ),
            *("-loop", "1", "-t", "6", "-i", str(MEDIA / "portrait.jpg"), "-filter_complex"),
            "[1:v]scale=640:640:force_original_aspect_ratio=decrease,pad=640:640:-1:-1,setsar=1,fps=10[p];"
            "[0:v]setsar=1[g];[g][p]concat=n=2:v=1,format=yuv420p[v]",
            *("-map", "[v]", str(source)),
        ],
        check=True,
    )
    event = real.event(face_matching=True)
    video, photo = add(real, event, source), add(real, event, MEDIA / "portrait.jpg")
    drain(real.core)
    assert real.cluster_of(video) == real.cluster_of(photo)
    spans = real.core.db.all("SELECT start_ms, end_ms FROM video_appearances WHERE asset_id = ?", (video,))
    assert len(spans) == 1
    assert 2500 <= spans[0]["start_ms"] <= 6000  # half a sampling interval of tolerance
    assert spans[0]["end_ms"] >= 8000
    guest = real.join(event, consent=True)
    real.core.people.decide_link(guest.id, real.cluster_of(video), True)
    assert guest.items(section="videos") == {video}
    appearances = guest.get(f"/api/items/{video}").json()["appearances"]
    assert appearances[0]["start_ms"] == spans[0]["start_ms"]


@needs_models
def test_scenes_and_search(real: World) -> None:
    if not real.core.models.has("search") or not real.core.models.has("scenes"):
        pytest.skip("The optional models are not installed.")
    event = real.event()
    portrait = add(real, event, MEDIA / "astronaut.jpg")
    others = [real.photo(event) for _ in range(4)]
    drain(real.core)
    found = real.core.search.query("an astronaut in a space suit", event)
    assert found[0]["id"] == portrait
    assert set(others).isdisjoint({f["id"] for f in found[:1]})
    category = real.core.categories.create("Space", ["an astronaut", "a space shuttle"])
    drain(real.core)
    rows = real.core.db.column(
        "SELECT asset_id FROM asset_categories WHERE category_id = ? AND active = 1", (category["id"],)
    )
    assert rows == [portrait]


@needs_models
def test_turning_face_matching_off_leaves_only_counts(real: World) -> None:
    event = real.event()
    asset = add(real, event, MEDIA / "portrait.jpg")
    drain(real.core)
    assert real.core.library.get(asset)["face_count"] == 1
    assert real.core.db.value("SELECT COUNT(*) FROM faces") == 0
    assert real.core.db.value("SELECT COUNT(*) FROM face_embeddings") == 0


@needs_models
def test_our_detector_agrees_with_the_opencv_reference() -> None:
    cv2 = pytest.importorskip("cv2")
    from memento.ml.faces import FaceEngine

    assert MODELS
    detector_path = MODELS / PACKS[0].files[0].name
    recognizer_path = MODELS / PACKS[0].files[1].name
    engine = FaceEngine(detector_path, recognizer_path)
    reference = cv2.FaceRecognizerSF.create(str(recognizer_path), "")
    for name in ("astronaut", "portrait"):
        image = Image.open(MEDIA / f"{name}.jpg").convert("RGB")
        bgr = np.asarray(image)[:, :, ::-1].copy()
        yunet = cv2.FaceDetectorYN.create(str(detector_path), "", image.size, 0.75, 0.3)
        _, expected = yunet.detect(bgr)
        found = engine.analyse(image, 0.75)
        assert len(found) == len(expected) == 1
        box = np.array([found[0].x, found[0].y, found[0].w, found[0].h])
        assert np.abs(box - expected[0][:4]).max() < 0.06 * expected[0][2]
        theirs = reference.feature(reference.alignCrop(bgr, expected[0])).ravel()
        mine = found[0].embedding
        assert mine is not None
        cosine = float(mine @ theirs / np.linalg.norm(mine) / np.linalg.norm(theirs))
        assert cosine > 0.9

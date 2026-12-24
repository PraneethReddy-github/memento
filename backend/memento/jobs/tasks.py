"""Work that runs inside isolated worker processes.

Tasks receive plain values, read media and write renditions. They never open the database and never see
encryption keys, so a decoder crash caused by a damaged file cannot take the application down with it.
"""

from __future__ import annotations

import io
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from ..media import images, metadata, video
from ..ml.faces import EMBEDDING_MODEL, DetectedFace, FaceEngine
from ..ml.models import CLIP_IMAGE, CLIP_TEXT, CLIP_VOCAB, DETECTOR, RECOGNIZER
from ..util import MementoError

Progress = Callable[[float, str | None], None]


@dataclass
class Runtime:
    """Models stay loaded between tasks of the same process."""

    models: Path
    threads: int = 2
    accelerate: bool = False
    _cache: dict[str, Any] = field(default_factory=dict)

    def providers(self) -> list[str]:
        if not self.accelerate:
            return ["CPUExecutionProvider"]
        import onnxruntime as ort

        wanted = (
            "CUDAExecutionProvider",
            "DmlExecutionProvider",
            "CoreMLExecutionProvider",
            "OpenVINOExecutionProvider",
        )
        available = ort.get_available_providers()
        return [p for p in wanted if p in available] + ["CPUExecutionProvider"]

    def _get(self, key: str, build: Callable[[list[str]], Any]) -> Any:
        if key not in self._cache:
            providers = self.providers()
            try:
                self._cache[key] = build(providers)
            except Exception as exc:
                if providers == ["CPUExecutionProvider"]:
                    raise MementoError(
                        f"The model could not be started ({exc}).", code="model_failed"
                    ) from exc
                self._cache[key] = build(["CPUExecutionProvider"])
        return self._cache[key]

    def faces(self) -> FaceEngine:
        return self._get(
            "faces",
            lambda p: FaceEngine(self.models / DETECTOR.name, self.models / RECOGNIZER.name, p, self.threads),
        )

    def scenes(self) -> Any:
        from ..ml.clip import ImageEncoder

        return self._get("scenes", lambda p: ImageEncoder(self.models / CLIP_IMAGE.name, p, self.threads))

    def text(self) -> Any:
        from ..ml.clip import TextEncoder

        return self._get(
            "text",
            lambda _: TextEncoder(self.models / CLIP_TEXT.name, self.models / CLIP_VOCAB.name, self.threads),
        )


# -- Metadata and renditions -------------------------------------------------------------------------------


def read_metadata(rt: Runtime, progress: Progress, *, path: str, name: str, kind: str) -> dict[str, Any]:
    source = Path(path)
    if kind == "photo":
        return metadata.read_photo(source, name)
    info = asdict(video.probe(source))
    return {**info, "browser_compatible": video.VideoInfo(**info).browser_compatible}


def make_renditions(
    rt: Runtime, progress: Progress, *, path: str, name: str, kind: str, thumb: str, preview: str
) -> dict[str, Any]:
    source = Path(path)
    if kind == "photo":
        image = images.open_image(source, name, images.PREVIEW_EDGE)
    else:
        image = video.poster(source, video.probe(source), images.PREVIEW_EDGE)
    out: dict[str, Any] = {"stats": images.statistics(image), "files": {}}
    small = images.fit(image, images.THUMB_EDGE)
    for key, rendition, target, quality in (("preview", image, preview, 84), ("thumb", small, thumb, 78)):
        size = images.save_webp(rendition, Path(target), quality)
        out["files"][key] = {"width": rendition.width, "height": rendition.height, "size": size}
    return out


def make_proxy(
    rt: Runtime, progress: Progress, *, path: str, target: str, edge: int, encoder: str, threads: int
) -> dict[str, Any]:
    info = video.probe(Path(path))
    if encoder == "auto":
        found = video.working_hw_encoders()
        encoder = found[0] if found else "software"
    w, h = video.make_proxy(
        Path(path), info, Path(target), edge, encoder, threads, lambda value: progress(value, None)
    )
    return {"width": w, "height": h, "size": Path(target).stat().st_size}


def cut_clip(rt: Runtime, progress: Progress, *, path: str, target: str, start_ms: int, end_ms: int) -> dict:
    info = video.probe(Path(path))
    video.cut_clip(
        Path(path), info, Path(target), start_ms, end_ms, progress=lambda value: progress(value, None)
    )
    return {"size": Path(target).stat().st_size}


# -- Analysis ----------------------------------------------------------------------------------------------


def _crop_bytes(image: Image.Image, face: DetectedFace, edge: int = 160) -> bytes:
    side = max(face.w, face.h) * 1.5
    cx, cy = face.x + face.w / 2, face.y + face.h / 2
    box = (round(cx - side / 2), round(cy - side / 2), round(cx + side / 2), round(cy + side / 2))
    crop = image.crop(box).resize((edge, edge), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    crop.save(buffer, "WEBP", quality=80)
    return buffer.getvalue()


def _face_record(image: Image.Image, face: DetectedFace, frame_ms: int | None = None) -> dict[str, Any]:
    assert face.embedding is not None
    return {
        "x": face.x / image.width,
        "y": face.y / image.height,
        "w": face.w / image.width,
        "h": face.h / image.height,
        "score": round(face.score, 4),
        "quality": round(face.quality, 4),
        "frame_ms": frame_ms,
        "vector": face.embedding.astype(np.float32).tobytes(),
        "crop": _crop_bytes(image, face),
    }


def analyse_faces(
    rt: Runtime, progress: Progress, *, path: str, min_score: float, embed: bool
) -> dict[str, Any]:
    image = images.open_image(Path(path))
    if not embed:
        # Without consent-based matching only the number and size of faces is determined, never an identity.
        plain = [f for f in rt.faces().detect(image, min_score) if f.size >= 24]
        return {"model": None, "faces": [{"h": f.h / image.height} for f in plain]}
    found = rt.faces().analyse(image, min_score)
    return {"model": EMBEDDING_MODEL, "faces": [_face_record(image, f) for f in found]}


def embed_scene(rt: Runtime, progress: Progress, *, path: str) -> dict[str, Any]:
    vector = rt.scenes().encode([images.open_image(Path(path), max_edge=672)])[0]
    return {"vector": vector.astype(np.float16).tobytes()}


def embed_text(rt: Runtime, progress: Progress, *, texts: list[str]) -> bytes:
    return rt.text().encode(texts).astype(np.float32).tobytes()


class _Track:
    """Consecutive sightings of one face within a video."""

    def __init__(self, face: DetectedFace, stamp: int, record: dict[str, Any]) -> None:
        self.mean = np.array(face.embedding)
        self.count = 1
        self.best = [record]
        self.spans = [[stamp, stamp, 1]]

    @property
    def direction(self) -> np.ndarray:
        return self.mean / (np.linalg.norm(self.mean) + 1e-9)

    def add(self, face: DetectedFace, stamp: int, record: dict[str, Any], max_gap: int) -> None:
        assert face.embedding is not None
        self.mean += face.embedding
        self.count += 1
        span = self.spans[-1]
        if stamp - span[1] <= max_gap:
            span[1], span[2] = stamp, span[2] + 1
        else:
            self.spans.append([stamp, stamp, 1])
        self.best = sorted([*self.best, record], key=lambda r: r["quality"], reverse=True)[:3]


#: Same video, same clothes and lighting: repeated sightings are far more similar than two random photos.
_TRACK_SIMILARITY = 0.5


def analyse_video(
    rt: Runtime,
    progress: Progress,
    *,
    path: str,
    interval_ms: int,
    faces: bool,
    scenes: bool,
    min_score: float,
    embed: bool,
) -> dict[str, Any]:
    source = Path(path)
    info = video.probe(source)
    interval_ms = max(250, interval_ms, info.duration_ms // 900)
    tracks: list[_Track] = []
    vectors: list[np.ndarray] = []
    last_scene: np.ndarray | None = None
    samples = most_faces = 0
    for stamp, frame in video.sample_frames(source, info, interval_ms):
        samples += 1
        if faces and not embed:
            seen = [f for f in rt.faces().detect(frame, min_score) if f.size >= 32]
            most_faces = max(most_faces, len(seen))
        elif faces:
            used: set[int] = set()
            detections = rt.faces().analyse(frame, min_score, 32)
            for face in sorted(detections, key=lambda f: f.quality, reverse=True):
                record = _face_record(frame, face, stamp)
                scored = [
                    (float(t.direction @ face.embedding), i) for i, t in enumerate(tracks) if i not in used
                ]
                similarity, index = max(scored, default=(0.0, -1))
                if similarity >= _TRACK_SIMILARITY:
                    tracks[index].add(face, stamp, record, int(interval_ms * 2.6))
                    used.add(index)
                else:
                    tracks.append(_Track(face, stamp, record))
                    used.add(len(tracks) - 1)
        if scenes and len(vectors) < 24:
            # Nearly identical frames add nothing to the scene description.
            tiny = np.asarray(frame.convert("L").resize((16, 16)), np.float32)
            if last_scene is None or float(np.abs(tiny - last_scene).mean()) > 12:
                last_scene = tiny
                vectors.append(rt.scenes().encode([frame])[0])
        if info.duration_ms:
            progress(min(0.99, stamp / info.duration_ms), None)
    if not samples:
        raise images.UnreadableMedia("No frame of the video could be decoded.")
    result: dict[str, Any] = {
        "model": EMBEDDING_MODEL,
        "samples": samples,
        "most_faces": most_faces,
        "tracks": [],
    }
    for track in tracks:
        # Extend each sighting by half an interval: the person was not only visible at the sampled instant.
        pad = interval_ms // 2
        spans = [(max(0, a - pad), min(info.duration_ms, b + pad), n) for a, b, n in track.spans]
        result["tracks"].append({"faces": track.best, "spans": spans})
    if vectors:
        mean = np.mean(vectors, 0)
        result["vector"] = (mean / (np.linalg.norm(mean) + 1e-9)).astype(np.float16).tobytes()
    return result


# -- Reference photos --------------------------------------------------------------------------------------

REFERENCE_ADVICE = {
    "unreadable": "This file could not be opened as a photo. Try taking a new picture.",
    "no_face": "No face was found. Face the camera and make sure your whole face is visible.",
    "multiple_faces": "More than one face is visible. Use a photo that shows only you.",
    "too_small": "Your face is too small in the picture. Move closer to the camera.",
    "too_dark": "The picture is too dark. Turn towards a window or a lamp.",
    "too_bright": "The picture is overexposed. Avoid strong light behind or directly on you.",
    "blurry": "The picture is blurry. Hold the phone still and clean the lens.",
    "turned_away": "Your head is turned too far. Look straight at the camera.",
    "obscured": "Part of your face seems to be covered. Remove sunglasses, a mask or anything in front of it.",
}


def check_reference(rt: Runtime, progress: Progress, *, path: str) -> dict[str, Any]:
    """Validate a reference photo and return its embedding, or a reason why it is unsuitable."""

    def reject(reason: str) -> dict[str, Any]:
        return {"ok": False, "reason": reason, "advice": REFERENCE_ADVICE[reason]}

    try:
        image = images.open_image(Path(path), max_edge=1600)
    except images.UnreadableMedia:
        return reject("unreadable")
    engine = rt.faces()
    found = engine.detect(image, 0.6, tiles=False)
    if not found:
        # Some apps drop the orientation flag; try the other three directions.
        for turn in (Image.Transpose.ROTATE_90, Image.Transpose.ROTATE_270, Image.Transpose.ROTATE_180):
            turned = image.transpose(turn)
            found = engine.detect(turned, 0.75, tiles=False)
            if found:
                image = turned
                break
    if not found:
        return reject("no_face")
    found.sort(key=lambda f: f.w * f.h, reverse=True)
    face = found[0]
    if len(found) > 1 and found[1].size > face.size * 0.4:
        return reject("multiple_faces")
    engine.describe(image, face)
    if face.size < 80:
        return reject("too_small")
    if face.brightness < 45:
        return reject("too_dark")
    if face.brightness > 225:
        return reject("too_bright")
    if abs(face.yaw) > 0.6:
        return reject("turned_away")
    if face.sharpness < 25:
        return reject("blurry")
    if face.score < 0.78:
        return reject("obscured")
    buffer = io.BytesIO()
    side = max(face.w, face.h) * 2
    cx, cy = face.x + face.w / 2, face.y + face.h / 2
    box = (max(0, cx - side / 2), max(0, cy - side / 2), min(image.width, cx + side / 2), 0)
    crop = image.crop((round(box[0]), round(box[1]), round(box[2]), round(min(image.height, cy + side / 2))))
    # Only the face region is kept; the rest of the picture is discarded.
    images.fit(crop, 480).save(buffer, "WEBP", quality=85)
    assert face.embedding is not None
    return {
        "ok": True,
        "model": EMBEDDING_MODEL,
        "quality": round(face.quality, 3),
        "vector": face.embedding.astype(np.float32).tobytes(),
        "image": buffer.getvalue(),
    }


def capabilities(rt: Runtime, progress: Progress) -> dict[str, Any]:
    import onnxruntime as ort

    return {
        "providers": ort.get_available_providers(),
        "video_encoders": list(video.working_hw_encoders()),
        "ffmpeg": video.tool_version("ffmpeg"),
        "ffprobe": video.tool_version("ffprobe"),
        "onnxruntime": ort.__version__,
    }


def _crash(rt: Runtime, progress: Progress) -> None:
    """Used by the test suite to prove that a dying worker is replaced."""
    import os

    os._exit(3)


TASKS: dict[str, Callable[..., Any]] = {
    "metadata": read_metadata,
    "renditions": make_renditions,
    "proxy": make_proxy,
    "clip": cut_clip,
    "faces": analyse_faces,
    "scene": embed_scene,
    "text": embed_text,
    "video": analyse_video,
    "reference": check_reference,
    "capabilities": capabilities,
    "_crash": _crash,
}

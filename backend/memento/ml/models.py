"""Model manifest, verified download and offline import."""

from __future__ import annotations

import hashlib
import shutil
import threading
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ..util import MementoError, ensure_space, unlink_quietly


class ModelError(MementoError):
    status = 503
    code = "model_unavailable"


@dataclass(frozen=True, slots=True)
class ModelFile:
    name: str
    size: int
    sha256: str
    urls: tuple[str, ...]
    title: str
    license: str
    source: str


@dataclass(frozen=True, slots=True)
class ModelPack:
    key: str
    title: str
    purpose: str
    files: tuple[ModelFile, ...]

    @property
    def size(self) -> int:
        return sum(f.size for f in self.files)


_ZOO = "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models"
_CLIP = "https://clip-as-service.s3.us-east-2.amazonaws.com/models/onnx/ViT-B-32"

DETECTOR = ModelFile(
    "face_detection_yunet_2023mar.onnx",
    232_589,
    "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
    (f"{_ZOO}/face_detection_yunet/face_detection_yunet_2023mar.onnx",),
    "YuNet face detector",
    "MIT",
    "https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet",
)
RECOGNIZER = ModelFile(
    "face_recognition_sface_2021dec.onnx",
    38_696_353,
    "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79",
    (f"{_ZOO}/face_recognition_sface/face_recognition_sface_2021dec.onnx",),
    "SFace face embeddings",
    "Apache-2.0",
    "https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface",
)
CLIP_IMAGE = ModelFile(
    "clip_vit_b32_image.onnx",
    351_519_609,
    "78e896b2c7301d01eda84e280d7c7297299aa6f8bacc0f5f8fe5bd60d42d8aae",
    (f"{_CLIP}/visual.onnx",),
    "CLIP ViT-B/32 image encoder",
    "MIT",
    "https://github.com/openai/CLIP",
)
CLIP_TEXT = ModelFile(
    "clip_vit_b32_text.onnx",
    254_120_034,
    "55c85d8cbb096023781c1d13c557eb95d26034c111bd001b7360fdb7399eec68",
    (f"{_CLIP}/textual.onnx",),
    "CLIP ViT-B/32 text encoder",
    "MIT",
    "https://github.com/openai/CLIP",
)
CLIP_VOCAB = ModelFile(
    "clip_bpe_vocab_16e6.txt.gz",
    1_356_917,
    "924691ac288e54409236115652ad4aa250f48203de50a9e4722a6ecd48d6804a",
    ("https://raw.githubusercontent.com/openai/CLIP/main/clip/bpe_simple_vocab_16e6.txt.gz",),
    "CLIP tokenizer vocabulary",
    "MIT",
    "https://github.com/openai/CLIP",
)

PACKS: tuple[ModelPack, ...] = (
    ModelPack("faces", "People", "Finds and groups faces in photos and videos.", (DETECTOR, RECOGNIZER)),
    ModelPack("scenes", "Scenes", "Sorts media into categories such as landscapes or food.", (CLIP_IMAGE,)),
    ModelPack(
        "search",
        "Search",
        "Finds media from a description and powers custom categories.",
        (CLIP_TEXT, CLIP_VOCAB),
    ),
)


def file_sha256(path: Path, cancelled: Callable[[], bool] | None = None) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(4 * 1024 * 1024):
            if cancelled and cancelled():
                raise InterruptedError
            digest.update(chunk)
    return digest.hexdigest()


class ModelStore:
    """Files are only used after their SHA-256 matched the manifest once in this installation."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._verified: dict[str, tuple[int, int]] = {}
        self._lock = threading.Lock()

    def path(self, model: ModelFile) -> Path:
        return self.root / model.name

    def installed(self, model: ModelFile) -> bool:
        """Size check plus a full digest the first time a file is seen by this process."""
        path = self.path(model)
        try:
            stat = path.stat()
        except OSError:
            return False
        stamp = (stat.st_size, stat.st_mtime_ns)
        with self._lock:
            if self._verified.get(model.name) == stamp:
                return True
            if stat.st_size != model.size or file_sha256(path) != model.sha256:
                return False
            self._verified[model.name] = stamp
            return True

    def has(self, pack_key: str) -> bool:
        pack = next(p for p in PACKS if p.key == pack_key)
        return all(self.installed(f) for f in pack.files)

    def require(self, pack_key: str) -> list[Path]:
        pack = next(p for p in PACKS if p.key == pack_key)
        for model in pack.files:
            if not self.installed(model):
                raise ModelError(
                    f"The model “{model.title}” is missing or damaged. Install it in Settings › Models."
                )
        return [self.path(f) for f in pack.files]

    def status(self) -> list[dict]:
        out = []
        for pack in PACKS:
            files = [
                {
                    "name": f.name,
                    "title": f.title,
                    "size": f.size,
                    "license": f.license,
                    "source": f.source,
                    "sha256": f.sha256,
                    "installed": self.installed(f),
                    "damaged": self.path(f).exists() and not self.installed(f),
                }
                for f in pack.files
            ]
            out.append(
                {
                    "key": pack.key,
                    "title": pack.title,
                    "purpose": pack.purpose,
                    "size": pack.size,
                    "installed": all(f["installed"] for f in files),
                    "files": files,
                }
            )
        return out

    def import_folder(self, folder: Path) -> list[str]:
        """Copy matching model files from a folder, for computers without internet access."""
        wanted = {f.size: f for p in PACKS for f in p.files}
        found = []
        for candidate in folder.rglob("*"):
            model = wanted.get(candidate.stat().st_size) if candidate.is_file() else None
            if model is None or self.installed(model) or file_sha256(candidate) != model.sha256:
                continue
            ensure_space(self.root, model.size)
            tmp = self.path(model).with_suffix(".part")
            shutil.copyfile(candidate, tmp)
            tmp.replace(self.path(model))
            found.append(model.name)
        return found

    def download(
        self,
        model: ModelFile,
        progress: Callable[[int, int], None],
        cancelled: Callable[[], bool],
    ) -> None:
        """Resumable HTTPS download with a mandatory digest check before the file becomes visible."""
        if self.installed(model):
            return
        self.root.mkdir(parents=True, exist_ok=True)
        part = self.path(model).with_name(model.name + ".part")
        have = part.stat().st_size if part.exists() else 0
        if have > model.size:
            part.unlink()
            have = 0
        ensure_space(self.root, model.size - have)
        problem = "no download source is configured"
        for url in model.urls:
            if not url.startswith("https://"):
                continue
            try:
                self._fetch(url, part, model.size, progress, cancelled)
            except InterruptedError:
                raise
            except (urllib.error.URLError, OSError, TimeoutError) as exc:
                problem = str(getattr(exc, "reason", exc))
                continue
            if file_sha256(part, cancelled) == model.sha256:
                part.replace(self.path(model))
                return
            unlink_quietly(part)
            problem = "the downloaded file did not match its expected checksum"
        raise ModelError(f"“{model.title}” could not be downloaded: {problem}.")

    @staticmethod
    def _fetch(
        url: str,
        part: Path,
        size: int,
        progress: Callable[[int, int], None],
        cancelled: Callable[[], bool],
    ) -> None:
        have = part.stat().st_size if part.exists() else 0
        if have == size:
            return
        request = urllib.request.Request(url, headers={"User-Agent": "Memento"})  # noqa: S310
        if have:
            request.add_header("Range", f"bytes={have}-")
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
            resumed = response.status == 206
            done = have if resumed else 0
            with part.open("ab" if resumed else "wb") as out:
                while chunk := response.read(256 * 1024):
                    if cancelled():
                        raise InterruptedError
                    done += len(chunk)
                    if done > size:
                        raise OSError("the server sent more data than expected")
                    out.write(chunk)
                    progress(done, size)
        if done != size:
            raise OSError("the connection ended early")

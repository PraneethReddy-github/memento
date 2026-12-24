"""Face detection (YuNet) and embedding (SFace) on ONNX Runtime.

Both networks come from the OpenCV Zoo (MIT / Apache-2.0). Post-processing is implemented here so that
OpenCV itself is not a runtime dependency; ``tests/test_faces_reference.py`` checks parity against it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

NET_SIZE = 640
EMBEDDING_DIM = 128
EMBEDDING_MODEL = "sface-2021dec"

# Landmark template used to train SFace: right eye, left eye, nose tip, right / left mouth corner.
_TEMPLATE = np.array(
    [[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366], [41.5493, 92.3655], [70.7299, 92.2041]],
    dtype=np.float64,
)


@dataclass(slots=True)
class DetectedFace:
    """One face; coordinates are pixels in the analysed image."""

    x: float
    y: float
    w: float
    h: float
    score: float
    landmarks: np.ndarray
    quality: float = 0.0
    yaw: float = 0.0
    sharpness: float = 0.0
    brightness: float = 0.0
    embedding: np.ndarray | None = field(default=None, repr=False)

    @property
    def size(self) -> float:
        return min(self.w, self.h)


def make_session(path: Path, providers: list[str], threads: int) -> Any:
    import onnxruntime as ort

    opts = ort.SessionOptions()
    opts.intra_op_num_threads = max(1, threads)
    opts.inter_op_num_threads = 1
    opts.log_severity_level = 3
    # Thread spinning burns CPU between inferences, which matters on battery-powered laptops.
    opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
    return ort.InferenceSession(str(path), sess_options=opts, providers=providers)


def _nms(boxes: np.ndarray, scores: np.ndarray, iou_threshold: float) -> list[int]:
    x1, y1 = boxes[:, 0], boxes[:, 1]
    x2, y2 = x1 + boxes[:, 2], y1 + boxes[:, 3]
    areas = boxes[:, 2] * boxes[:, 3]
    order = scores.argsort()[::-1]
    keep: list[int] = []
    while order.size:
        i = int(order[0])
        keep.append(i)
        rest = order[1:]
        iw = np.minimum(x2[i], x2[rest]) - np.maximum(x1[i], x1[rest])
        ih = np.minimum(y2[i], y2[rest]) - np.maximum(y1[i], y1[rest])
        inter = np.clip(iw, 0, None) * np.clip(ih, 0, None)
        smaller = np.minimum(areas[i], areas[rest])
        iou = inter / (areas[i] + areas[rest] - inter)
        # The containment test removes partial faces that a tile boundary produced.
        order = rest[(iou <= iou_threshold) & (inter / smaller <= 0.7)]
    return keep


def similarity_transform(src: np.ndarray, dst: np.ndarray) -> np.ndarray:
    """Least-squares similarity transform (Umeyama) that maps ``src`` onto ``dst``; returns 2x3."""
    mu_s, mu_d = src.mean(0), dst.mean(0)
    s, d = src - mu_s, dst - mu_d
    cov = d.T @ s / len(src)
    u, sigma, vt = np.linalg.svd(cov)
    sign = np.ones(2)
    if np.linalg.det(u) * np.linalg.det(vt) < 0:
        sign[1] = -1
    rot = u @ np.diag(sign) @ vt
    scale = float((sigma * sign).sum() / s.var(0).sum())
    out = np.empty((2, 3))
    out[:, :2] = scale * rot
    out[:, 2] = mu_d - scale * rot @ mu_s
    return out


def align_face(image: Image.Image, landmarks: np.ndarray, size: int = 112) -> Image.Image:
    """Warp a face onto the SFace template. Large faces are box-reduced first to avoid aliasing."""
    m = similarity_transform(landmarks, _TEMPLATE * (size / 112))
    scale = float(np.hypot(m[0, 0], m[1, 0]))
    if scale < 0.5:
        factor = int(1 / scale)
        pad = 1.2 * size / scale
        cx, cy = landmarks.mean(0)
        box = (
            max(0, int(cx - pad)),
            max(0, int(cy - pad)),
            min(image.width, int(cx + pad)),
            min(image.height, int(cy + pad)),
        )
        crop = image.crop(box).reduce(factor)
        return align_face(crop, (landmarks - np.array(box[:2])) / factor, size)
    full = np.vstack([m, [0, 0, 1]])
    inv = np.linalg.inv(full)
    # PIL samples at pixel centres (+0.5); OpenCV and the training pipeline use integer coordinates.
    shift = inv[:2, :2] @ np.array([-0.5, -0.5]) + 0.5
    coeffs = (inv[0, 0], inv[0, 1], inv[0, 2] + shift[0], inv[1, 0], inv[1, 1], inv[1, 2] + shift[1])
    return image.transform((size, size), Image.Transform.AFFINE, coeffs, Image.Resampling.BILINEAR)


def laplacian_variance(gray: np.ndarray) -> float:
    g = gray.astype(np.float32)
    lap = g[:-2, 1:-1] + g[2:, 1:-1] + g[1:-1, :-2] + g[1:-1, 2:] - 4 * g[1:-1, 1:-1]
    return float(lap.var())


class FaceEngine:
    def __init__(
        self,
        detector: Path,
        recognizer: Path,
        providers: list[str] | None = None,
        threads: int = 2,
    ) -> None:
        providers = providers or ["CPUExecutionProvider"]
        self._det = make_session(detector, providers, threads)
        self._rec = make_session(recognizer, providers, threads)
        self._rec_input = self._rec.get_inputs()[0].name
        self._grids: dict[int, np.ndarray] = {}
        for stride in (8, 16, 32):
            n = NET_SIZE // stride
            rows, cols = np.divmod(np.arange(n * n), n)
            self._grids[stride] = np.stack([cols, rows], 1).astype(np.float32)

    # -- detection -------------------------------------------------------------------------------

    def _run_window(self, window: np.ndarray, min_score: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        blob = np.zeros((NET_SIZE, NET_SIZE, 3), np.float32)
        h, w = window.shape[:2]
        blob[:h, :w] = window[:, :, ::-1]  # the detector was trained on BGR
        outs = self._det.run(None, {"input": blob.transpose(2, 0, 1)[None]})
        boxes, scores, points = [], [], []
        for i, stride in enumerate((8, 16, 32)):
            cls, obj = outs[i][0, :, 0], outs[i + 3][0, :, 0]
            score = np.sqrt(np.clip(cls, 0, 1) * np.clip(obj, 0, 1))
            hit = np.flatnonzero(score >= min_score)
            if not hit.size:
                continue
            grid = self._grids[stride][hit]
            raw = outs[i + 6][0][hit]
            centre = (grid + raw[:, :2]) * stride
            wh = np.exp(raw[:, 2:]) * stride
            boxes.append(np.concatenate([centre - wh / 2, wh], 1))
            points.append((outs[i + 9][0][hit].reshape(-1, 5, 2) + grid[:, None]) * stride)
            scores.append(score[hit])
        if not boxes:
            return np.empty((0, 4)), np.empty(0), np.empty((0, 5, 2))
        return np.concatenate(boxes), np.concatenate(scores), np.concatenate(points)

    def detect(self, image: Image.Image, min_score: float = 0.7, tiles: bool = True) -> list[DetectedFace]:
        """Find faces with one full-frame pass plus overlapping tiles for small faces in large images."""
        long_edge = max(image.size)
        base = min(1.0, NET_SIZE / long_edge)
        windows: list[tuple[np.ndarray, float, float, float]] = []

        def scaled(scale: float) -> np.ndarray:
            if scale == 1.0:
                return np.asarray(image)
            size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
            return np.asarray(image.resize(size, Image.Resampling.BILINEAR, reducing_gap=2.0))

        windows.append((scaled(base)[:NET_SIZE, :NET_SIZE], base, 0, 0))
        if tiles and long_edge > NET_SIZE * 1.4:
            tile_scale = min(1.0, 1600 / long_edge)
            arr = scaled(tile_scale)
            step = NET_SIZE - 160
            ys = list(range(0, max(1, arr.shape[0] - 160), step))
            xs = list(range(0, max(1, arr.shape[1] - 160), step))
            for y in ys:
                for x in xs:
                    windows.append((arr[y : y + NET_SIZE, x : x + NET_SIZE], tile_scale, x, y))

        boxes, scores, points = [], [], []
        for index, (window, scale, ox, oy) in enumerate(windows):
            b, s, p = self._run_window(window, min_score)
            if not len(b):
                continue
            offset = np.array([ox, oy], np.float32)
            if index:
                # Faces cut by an inner tile edge are seen whole by a neighbouring window.
                wh_limit = np.array([window.shape[1], window.shape[0]])
                inner_right = ox + window.shape[1] < image.width * scale - 1
                inner_bottom = oy + window.shape[0] < image.height * scale - 1
                bad = ((b[:, 0] < 2) & (ox > 0)) | ((b[:, 1] < 2) & (oy > 0))
                bad |= (b[:, 0] + b[:, 2] > wh_limit[0] - 2) & inner_right
                bad |= (b[:, 1] + b[:, 3] > wh_limit[1] - 2) & inner_bottom
                b, s, p = b[~bad], s[~bad], p[~bad]
            boxes.append(np.concatenate([(b[:, :2] + offset) / scale, b[:, 2:] / scale], 1))
            points.append((p + offset) / scale)
            scores.append(s)
        if not boxes:
            return []
        all_boxes, all_scores, all_points = map(np.concatenate, (boxes, scores, points))
        faces = []
        for i in _nms(all_boxes, all_scores, 0.3):
            left, top, width, height = (float(v) for v in all_boxes[i])
            faces.append(
                DetectedFace(left, top, width, height, float(all_scores[i]), all_points[i].astype(np.float64))
            )
        return faces

    # -- embedding -------------------------------------------------------------------------------

    def describe(self, image: Image.Image, face: DetectedFace) -> None:
        """Fill in quality measurements and the L2-normalised embedding of ``face``."""
        aligned = align_face(image, face.landmarks)
        arr = np.asarray(aligned, np.float32)
        gray = np.asarray(aligned.convert("L"))
        face.sharpness = laplacian_variance(gray[16:96, 16:96])
        face.brightness = float(gray[16:96, 16:96].mean())
        face.yaw = estimate_yaw(face.landmarks)
        face.quality = quality_score(face)
        # Averaging with the mirrored crop makes the descriptor less sensitive to pose and side lighting.
        batch = [arr, arr[:, ::-1]]
        total = np.zeros(EMBEDDING_DIM, np.float32)
        for item in batch:
            out = self._rec.run(None, {self._rec_input: item.transpose(2, 0, 1)[None]})[0][0]
            total += out / (np.linalg.norm(out) + 1e-9)
        face.embedding = total / (np.linalg.norm(total) + 1e-9)

    def analyse(self, image: Image.Image, min_score: float = 0.7, min_size: int = 24) -> list[DetectedFace]:
        faces = [f for f in self.detect(image, min_score) if f.size >= min_size]
        for face in faces:
            self.describe(image, face)
        return faces


def estimate_yaw(landmarks: np.ndarray) -> float:
    """Rough head turn in [-1, 1] from the nose position between the eyes; 0 is frontal."""
    right_eye, left_eye, nose = landmarks[0], landmarks[1], landmarks[2]
    axis = left_eye - right_eye
    span = float(axis @ axis)
    if span < 1e-6:
        return 1.0
    t = float((nose - right_eye) @ axis) / span
    return float(np.clip((t - 0.5) * 2, -1, 1))


def quality_score(face: DetectedFace) -> float:
    """Suitability for recognition in [0, 1]; combines size, sharpness, pose, exposure and confidence."""
    size = np.clip((face.size - 20) / 80, 0, 1)
    sharp = np.clip(face.sharpness / 250, 0, 1) ** 0.5
    pose = np.clip(1.25 - abs(face.yaw), 0, 1)
    light = np.clip(1.4 - abs(face.brightness - 125) / 90, 0, 1)
    score = np.clip((face.score - 0.6) / 0.3, 0, 1)
    return float(np.prod([size, sharp, pose, light, score]) ** (1 / 5))

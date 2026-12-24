"""Decoding, thumbnails and pixel statistics for still images."""

from __future__ import annotations

import io
import math
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import numpy as np
from PIL import Image, ImageCms, ImageFile, ImageOps, UnidentifiedImageError

from ..ml.faces import laplacian_variance
from ..util import MementoError, unlink_quietly
from . import formats

Image.MAX_IMAGE_PIXELS = 400_000_000
ImageFile.LOAD_TRUNCATED_IMAGES = False

THUMB_EDGE = 512
PREVIEW_EDGE = 2048
_SRGB = ImageCms.createProfile("sRGB")
_heif_registered = False


class UnreadableMedia(MementoError):
    status = 422
    code = "unreadable_media"


def _register_heif() -> None:
    global _heif_registered
    if not _heif_registered:
        import pi_heif

        pi_heif.register_heif_opener(thumbnails=False)
        _heif_registered = True


def _to_srgb(image: Image.Image) -> Image.Image:
    """Convert to 8-bit sRGB, honouring an embedded profile such as Display P3 from phones."""
    if image.mode in ("I;16", "I;16L", "I;16B", "I", "F"):
        arr = np.asarray(image, np.float32)
        top = 65535.0 if arr.max() > 255 else 255.0
        image = Image.fromarray(np.clip(arr / top * 255, 0, 255).astype(np.uint8))
    profile = image.info.get("icc_profile")
    if image.mode in ("P", "LA", "PA") or (image.mode == "RGBA"):
        rgba = image.convert("RGBA")
        flat = Image.new("RGB", image.size, (255, 255, 255))
        flat.paste(rgba, mask=rgba.getchannel("A"))
        image = flat
    if profile and image.mode in ("RGB", "CMYK", "L"):
        try:
            source = ImageCms.ImageCmsProfile(io.BytesIO(profile))
            if "srgb" not in ImageCms.getProfileDescription(source).lower():
                converted = ImageCms.profileToProfile(image, source, _SRGB, outputMode="RGB")
                if converted is not None:
                    return converted
        except (ImageCms.PyCMSError, OSError, ValueError):
            pass  # a damaged profile must not make the photo unusable
    return image.convert("RGB")


def _open_raw(path: Path, max_edge: int | None) -> Image.Image:
    import rawpy

    try:
        with rawpy.imread(str(path)) as raw:
            try:
                thumb = raw.extract_thumb()
                if thumb.format == rawpy.ThumbFormat.JPEG:
                    embedded: Image.Image = Image.open(io.BytesIO(thumb.data))
                    # The camera's own rendering is faster and closer to what the photographer saw.
                    if max(embedded.size) >= min(max_edge or 10**9, 1600):
                        if embedded.getexif().get(0x0112, 1) == 1:
                            turn = {3: 180, 5: 90, 6: 270}.get(raw.sizes.flip)
                            landscape = embedded.width >= embedded.height
                            if turn and (turn == 180 or landscape):
                                embedded = embedded.rotate(turn, expand=True)
                        return ImageOps.exif_transpose(embedded)
            except (rawpy.LibRawError, UnidentifiedImageError, OSError):
                pass  # no usable embedded preview; develop the sensor data below
            half = max_edge is not None and max(raw.sizes.width, raw.sizes.height) / 2 >= max_edge
            return Image.fromarray(raw.postprocess(use_camera_wb=True, half_size=half, output_bps=8))
    except rawpy.LibRawError as exc:
        raise UnreadableMedia(f"RAW file could not be decoded ({exc}).") from exc


def open_image(path: Path, name: str | None = None, max_edge: int | None = None) -> Image.Image:
    """Decode ``path`` to an upright 8-bit sRGB image, at reduced size when ``max_edge`` allows it."""
    fmt = formats.detect(path, name)
    if fmt is None or fmt.kind != "photo":
        raise UnreadableMedia("The file is not a supported image.")
    try:
        if fmt.family == "raw":
            image = _open_raw(path, max_edge)
        else:
            if fmt.family == "heif":
                _register_heif()
            image = Image.open(path)
            if max_edge and image.format == "JPEG":
                image.draft("RGB", (max_edge, max_edge))
            image.load()
            image = ImageOps.exif_transpose(image)
        image = _to_srgb(image)
    except UnreadableMedia:
        raise
    except Image.DecompressionBombError as exc:
        raise UnreadableMedia("The image dimensions are too large to process safely.") from exc
    except (OSError, ValueError, SyntaxError, UnidentifiedImageError, RuntimeError, EOFError) as exc:
        raise UnreadableMedia(f"The image is damaged or incomplete ({exc}).") from exc
    if max_edge and max(image.size) > max_edge:
        image.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS, reducing_gap=3.0)
    return image


def fit(image: Image.Image, edge: int) -> Image.Image:
    if max(image.size) <= edge:
        return image.copy()
    scale = edge / max(image.size)
    size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
    return image.resize(size, Image.Resampling.LANCZOS, reducing_gap=3.0)


@contextmanager
def atomic_target(target: Path) -> Iterator[Path]:
    """Write to a sibling temporary file and rename, so readers never see a partial rendition."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.stem}.{os.getpid()}{target.suffix}")
    try:
        yield tmp
        tmp.replace(target)
    finally:
        unlink_quietly(tmp)


def save_webp(image: Image.Image, target: Path, quality: int) -> int:
    with atomic_target(target) as tmp:
        image.save(tmp, "WEBP", quality=quality, method=4)
    return target.stat().st_size


_DCT = np.array(
    [
        [
            math.cos(math.pi * (2 * x + 1) * u / 64) * (math.sqrt(1 / 32) if u == 0 else 0.25)
            for x in range(32)
        ]
        for u in range(8)
    ],
    np.float32,
)


def perceptual_hash(image: Image.Image) -> int:
    """64-bit DCT hash, returned as a signed integer for SQLite."""
    gray = np.asarray(image.convert("L").resize((32, 32), Image.Resampling.LANCZOS), np.float32)
    low = _DCT @ gray @ _DCT.T
    flat = low.ravel()
    bits = flat > np.median(flat[1:])
    value = int.from_bytes(np.packbits(bits).tobytes(), "big")
    return value - (1 << 64) if value >= 1 << 63 else value


def hamming(a: int, b: int) -> int:
    return ((a ^ b) & 0xFFFFFFFFFFFFFFFF).bit_count()


def statistics(image: Image.Image) -> dict[str, float | str | int]:
    """Sharpness, exposure and a combined technical quality score in [0, 1]."""
    small = fit(image, 640)
    gray = np.asarray(small.convert("L"))
    # The sharpest quarter of the tiles decides, so that shallow depth of field does not count as blur.
    rows, cols = max(1, gray.shape[0] // 80), max(1, gray.shape[1] // 80)
    tiles = [
        laplacian_variance(tile)
        for band in np.array_split(gray, rows, 0)
        for tile in np.array_split(band, cols, 1)
        if min(tile.shape) > 4
    ]
    top = sorted(tiles, reverse=True)[: max(1, len(tiles) // 4)]
    sharp = float(np.mean(top)) if top else 0.0
    brightness = float(gray.mean())
    clipped = float(((gray < 4) | (gray > 251)).mean())
    contrast = float(gray.std())
    parts = (
        min(1.0, sharp / 900) ** 0.5,
        min(1.0, contrast / 55),
        max(0.0, 1 - clipped * 2.5),
        max(0.15, 1 - abs(brightness - 118) / 150),
    )
    r, g, b = np.asarray(small.resize((1, 1), Image.Resampling.BOX))[0, 0]
    return {
        "sharpness": round(sharp, 2),
        "brightness": round(brightness, 1),
        "quality": round(float(np.prod(parts) ** (1 / len(parts))), 4),
        "color": f"#{r:02x}{g:02x}{b:02x}",
        "phash": perceptual_hash(small),
    }


#: Below this value the sharpest areas of a photo show no fine detail at the 640-pixel analysis size.
BLUR_LIMIT = 60.0

"""EXIF and container metadata, normalised to plain Python values."""

from __future__ import annotations

import io
import logging
import math
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import ExifTags, Image

from . import formats, images

logging.getLogger("exifread").setLevel(logging.CRITICAL)

_DATE = re.compile(r"^(\d{4})[:\-/](\d{2})[:\-/](\d{2})[ T](\d{2}):(\d{2}):(\d{2})")


def parse_exif_date(value: Any) -> str | None:
    match = _DATE.match(str(value or "").strip())
    if not match:
        return None
    try:
        stamp = datetime(*(int(g) for g in match.groups()))  # type: ignore[arg-type]
    except ValueError:
        return None
    if not 1900 <= stamp.year <= datetime.now().year + 1:
        return None
    return stamp.isoformat(timespec="seconds")


def _number(value: Any) -> float | None:
    try:
        out = float(value[0] if isinstance(value, tuple | list) else value)
    except (TypeError, ValueError, ZeroDivisionError, IndexError):
        return None
    return out if math.isfinite(out) else None


def _text(value: Any) -> str | None:
    if isinstance(value, bytes):
        value = value.decode("utf-8", "ignore")
    text = "".join(c for c in str(value or "") if c.isprintable()).strip()
    return text[:120] or None


def _exposure(seconds: float | None) -> str | None:
    if not seconds or seconds <= 0:
        return None
    return f"1/{round(1 / seconds)}" if seconds < 0.4 else f"{seconds:g}"


def _degrees(values: Any, ref: Any) -> float | None:
    try:
        d, m, s = (float(v) for v in values)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    result = d + m / 60 + s / 3600
    if isinstance(ref, bytes):
        ref = ref.decode("ascii", "ignore")
    if str(ref).strip().upper()[:1] in ("S", "W"):
        result = -result
    return result if math.isfinite(result) else None


def valid_gps(lat: float | None, lon: float | None) -> bool:
    if lat is None or lon is None:
        return False
    # Cameras without a fix write exactly 0,0.
    return -90 <= lat <= 90 and -180 <= lon <= 180 and (abs(lat) > 1e-6 or abs(lon) > 1e-6)


def _from_exif(exif: Image.Exif) -> dict[str, Any]:
    ifd = exif.get_ifd(ExifTags.IFD.Exif)
    gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
    lat = _degrees(gps.get(2), gps.get(1)) if gps else None
    lon = _degrees(gps.get(4), gps.get(3)) if gps else None
    altitude = _number(gps.get(6)) if gps else None
    if altitude is not None and gps.get(5) in (1, b"\x01"):
        altitude = -altitude
    iso = _number(ifd.get(0x8827))
    out: dict[str, Any] = {
        "captured_at": parse_exif_date(ifd.get(0x9003))
        or parse_exif_date(ifd.get(0x9004))
        or parse_exif_date(exif.get(0x0132)),
        "orientation": exif.get(0x0112),
        "camera_make": _text(exif.get(0x010F)),
        "camera_model": _text(exif.get(0x0110)),
        "lens": _text(ifd.get(0xA434)),
        "iso": int(iso) if iso else None,
        "aperture": _number(ifd.get(0x829D)),
        "exposure": _exposure(_number(ifd.get(0x829A))),
        "focal_length": _number(ifd.get(0x920A)),
    }
    if valid_gps(lat, lon):
        out.update(latitude=lat, longitude=lon, altitude=altitude)
    return out


def _from_exifread(path: Path) -> dict[str, Any]:
    """RAW files: Pillow cannot open most of them, ExifRead reads their TIFF structure."""
    import exifread

    def first(tag: str) -> Any:
        item = tags.get(tag)
        return item.values[0] if item is not None and getattr(item, "values", None) else None

    with path.open("rb") as handle:
        tags = exifread.process_file(handle, details=False)

    def number(tag: str) -> float | None:
        value = first(tag)
        if value is None:
            return None
        return _number(value.num / value.den if getattr(value, "den", 0) else value)

    def degrees(tag: str, ref: str) -> float | None:
        item = tags.get(tag)
        if item is None:
            return None
        try:
            parts = [v.num / v.den for v in item.values]
        except (AttributeError, ZeroDivisionError):
            return None
        return _degrees(parts, str(tags.get(ref, "")))

    iso = number("EXIF ISOSpeedRatings")
    lat, lon = (
        degrees("GPS GPSLatitude", "GPS GPSLatitudeRef"),
        degrees("GPS GPSLongitude", "GPS GPSLongitudeRef"),
    )
    out: dict[str, Any] = {
        "captured_at": parse_exif_date(tags.get("EXIF DateTimeOriginal") or tags.get("Image DateTime")),
        "orientation": first("Image Orientation"),
        "camera_make": _text(tags.get("Image Make")),
        "camera_model": _text(tags.get("Image Model")),
        "lens": _text(tags.get("EXIF LensModel")),
        "iso": int(iso) if iso else None,
        "aperture": number("EXIF FNumber"),
        "exposure": _exposure(number("EXIF ExposureTime")),
        "focal_length": number("EXIF FocalLength"),
    }
    if valid_gps(lat, lon):
        out.update(latitude=lat, longitude=lon, altitude=number("GPS GPSAltitude"))
    return out


def read_photo(path: Path, name: str) -> dict[str, Any]:
    """Metadata and upright dimensions of a photo. Raises UnreadableMedia for files that cannot be opened."""
    fmt = formats.detect(path, name)
    if fmt is None or fmt.kind != "photo":
        raise images.UnreadableMedia("The file is not a supported image, or its content is damaged.")
    if fmt.family == "raw":
        import rawpy

        try:
            with rawpy.imread(str(path)) as raw:
                width, height = raw.sizes.width, raw.sizes.height
                if raw.sizes.flip in (5, 6):
                    width, height = height, width
        except rawpy.LibRawError as exc:
            raise images.UnreadableMedia(f"RAW file could not be decoded ({exc}).") from exc
        meta = _from_exifread(path)
    else:
        if fmt.family == "heif":
            images._register_heif()
        try:
            with Image.open(path) as image:
                width, height = image.size
                try:
                    exif = image.getexif()
                    if not exif and image.info.get("exif"):
                        exif = Image.Exif()
                        exif.load(image.info["exif"])
                    meta = _from_exif(exif)
                except (OSError, ValueError, SyntaxError, KeyError, TypeError):
                    meta = {}  # damaged EXIF does not make the picture unusable
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
            raise images.UnreadableMedia(f"The image is damaged or incomplete ({exc}).") from exc
        orientation = meta.get("orientation")
        # HEIF decoders apply the rotation themselves and report the final size.
        if orientation in (5, 6, 7, 8) and fmt.family != "heif":
            width, height = height, width
    if not isinstance(meta.get("orientation"), int) or not 1 <= meta["orientation"] <= 8:
        meta["orientation"] = None
    return {**meta, "width": width, "height": height, "mime": fmt.mime}


# -- Lossless removal of metadata from shared copies -------------------------------------------------------


def _orientation_segment(orientation: int) -> bytes:
    exif = Image.Exif()
    exif[0x0112] = orientation
    body = exif.tobytes()
    if not body.startswith(b"Exif\x00\x00"):
        body = b"Exif\x00\x00" + body
    return b"\xff\xe1" + (len(body) + 2).to_bytes(2, "big") + body


def strip_jpeg(data: bytes) -> bytes:
    """Drop EXIF, GPS, XMP, IPTC and comments without re-encoding. Colour profile and rotation are kept."""
    if data[:2] != b"\xff\xd8":
        raise ValueError("not a JPEG file")
    orientation = 1
    try:
        with Image.open(io.BytesIO(data)) as image:
            orientation = int(image.getexif().get(0x0112, 1))
    except (OSError, ValueError, SyntaxError, TypeError):
        pass
    out = io.BytesIO()
    out.write(b"\xff\xd8")
    if 2 <= orientation <= 8:
        out.write(_orientation_segment(orientation))
    pos = 2
    while pos < len(data):
        if data[pos] != 0xFF:
            raise ValueError("invalid JPEG structure")
        marker = data[pos + 1]
        if marker == 0xFF:
            pos += 1
            continue
        if marker == 0xD9:
            out.write(b"\xff\xd9")
            break  # anything after the end marker (motion clips, depth maps) is dropped as well
        length = int.from_bytes(data[pos + 2 : pos + 4], "big")
        if length < 2 or pos + 2 + length > len(data):
            raise ValueError("truncated JPEG segment")
        segment = data[pos : pos + 2 + length]
        keep = not (0xE1 <= marker <= 0xEF or marker == 0xFE)
        keep |= marker == 0xE2 and segment[4:16] == b"ICC_PROFILE\x00"
        keep |= marker == 0xEE and segment[4:9] == b"Adobe"
        if keep:
            out.write(segment)
        pos += 2 + length
        if marker == 0xDA:
            start = pos
            while True:
                pos = data.find(b"\xff", pos)
                if pos < 0 or pos + 1 >= len(data):
                    out.write(data[start:])
                    return out.getvalue()
                following = data[pos + 1]
                if following == 0x00 or 0xD0 <= following <= 0xD7:
                    pos += 2
                elif following == 0xFF:
                    pos += 1
                else:
                    break
            out.write(data[start:pos])
    return out.getvalue()


def strip_png(data: bytes) -> bytes:
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("not a PNG file")
    out, pos = io.BytesIO(), 8
    out.write(data[:8])
    while pos + 12 <= len(data):
        length = int.from_bytes(data[pos : pos + 4], "big")
        kind = data[pos + 4 : pos + 8]
        end = pos + 12 + length
        if kind not in (b"tEXt", b"zTXt", b"iTXt", b"eXIf", b"tIME"):
            out.write(data[pos:end])
        pos = end
        if kind == b"IEND":
            break
    return out.getvalue()


def strip_webp(data: bytes) -> bytes:
    if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise ValueError("not a WebP file")
    chunks, pos = [], 12
    while pos + 8 <= len(data):
        kind, length = data[pos : pos + 4], int.from_bytes(data[pos + 4 : pos + 8], "little")
        end = pos + 8 + length + (length & 1)
        chunk = data[pos:end]
        if kind == b"VP8X":
            flags = chunk[8] & ~0x0C  # clear the EXIF and XMP bits
            chunk = chunk[:8] + bytes([flags]) + chunk[9:]
        if kind not in (b"EXIF", b"XMP "):
            chunks.append(chunk)
        pos = end
    body = b"WEBP" + b"".join(chunks)
    return b"RIFF" + len(body).to_bytes(4, "little") + body


STRIPPERS = {"jpeg": strip_jpeg, "png": strip_png, "webp": strip_webp}


def strip_photo(path: Path, name: str) -> tuple[bytes, str]:
    """A copy of the photo without private metadata, and its file extension.

    JPEG, PNG and WebP keep their exact image data. Other formats have no safe lossless path here, so a
    full-resolution, high-quality JPEG is produced instead.
    """
    fmt = formats.detect(path, name)
    stripper = STRIPPERS.get(fmt.family) if fmt else None
    if stripper:
        try:
            return stripper(path.read_bytes()), path.suffix.lower() if fmt else ".jpg"
        except (ValueError, IndexError):
            pass
    image = images.open_image(path, name)
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=95, subsampling=0)
    return buffer.getvalue(), ".jpg"

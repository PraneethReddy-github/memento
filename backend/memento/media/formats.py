"""Supported media types and content sniffing. A file is trusted for what its bytes are, not its name."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class Format:
    kind: str
    mime: str
    family: str
    #: Browsers can show the original directly.
    web: bool = False


_JPEG = Format("photo", "image/jpeg", "jpeg", True)
_TIFF = Format("photo", "image/tiff", "tiff")
_HEIF = Format("photo", "image/heic", "heif")
_MP4 = Format("video", "video/mp4", "isobmff")
_MOV = Format("video", "video/quicktime", "isobmff")
_MPEG = Format("video", "video/mpeg", "mpeg")


def _raw(mime: str) -> Format:
    return Format("photo", mime, "raw")


EXTENSIONS: dict[str, Format] = {
    ".jpg": _JPEG,
    ".jpeg": _JPEG,
    ".jpe": _JPEG,
    ".png": Format("photo", "image/png", "png", True),
    ".webp": Format("photo", "image/webp", "webp", True),
    ".gif": Format("photo", "image/gif", "gif", True),
    ".heic": _HEIF,
    ".heif": _HEIF,
    ".hif": _HEIF,
    ".tif": _TIFF,
    ".tiff": _TIFF,
    ".bmp": Format("photo", "image/bmp", "bmp"),
    ".avif": Format("photo", "image/avif", "avif", True),
    ".arw": _raw("image/x-sony-arw"),
    ".cr2": _raw("image/x-canon-cr2"),
    ".cr3": _raw("image/x-canon-cr3"),
    ".nef": _raw("image/x-nikon-nef"),
    ".dng": _raw("image/x-adobe-dng"),
    ".raf": _raw("image/x-fuji-raf"),
    ".orf": _raw("image/x-olympus-orf"),
    ".rw2": _raw("image/x-panasonic-rw2"),
    ".pef": _raw("image/x-pentax-pef"),
    ".srw": _raw("image/x-samsung-srw"),
    ".mp4": _MP4,
    ".m4v": _MP4,
    ".3gp": Format("video", "video/3gpp", "isobmff"),
    ".mov": _MOV,
    ".mkv": Format("video", "video/x-matroska", "matroska"),
    ".webm": Format("video", "video/webm", "matroska"),
    ".avi": Format("video", "video/x-msvideo", "avi"),
    ".mts": Format("video", "video/mp2t", "mpegts"),
    ".m2ts": Format("video", "video/mp2t", "mpegts"),
    ".mpg": _MPEG,
    ".mpeg": _MPEG,
    ".wmv": Format("video", "video/x-ms-wmv", "asf"),
}

_HEIF_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1"}

#: Files that cameras and operating systems create and that are never media.
IGNORED_NAMES = {"thumbs.db", ".ds_store", "desktop.ini"}
IGNORED_DIRS = {
    "@eadir",
    "$recycle.bin",
    "system volume information",
    ".trashes",
    ".spotlight-v100",
    ".fseventsd",
    "lost+found",
}


def lookup(name: str) -> Format | None:
    return EXTENSIONS.get(Path(name).suffix.lower())


def sniff_family(head: bytes) -> str | None:
    """Container family from the first bytes of a file, or None when unknown."""
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if head[:4] == b"RIFF":
        return {b"WEBP": "webp", b"AVI ": "avi"}.get(head[8:12])
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in (b"avif", b"avis"):
            return "avif"
        if brand == b"crx ":
            return "raw"
        return "heif" if brand in _HEIF_BRANDS else "isobmff"
    if head[4:8] in (b"moov", b"mdat", b"wide", b"free", b"skip", b"pnot"):
        return "isobmff"
    if head[:4] == b"\x1a\x45\xdf\xa3":
        return "matroska"
    if head[:4] in (b"II*\x00", b"MM\x00*"):
        return "tiff"
    if head[:4] in (b"IIRO", b"IIRS", b"IIU\x00", b"MMOR") or head.startswith(b"FUJIFILMCCD-RAW"):
        return "raw"
    if head[:2] == b"BM":
        return "bmp"
    if head[:4] in (b"\x00\x00\x01\xba", b"\x00\x00\x01\xb3"):
        return "mpeg"
    if head[:1] == b"\x47" or head[4:5] == b"\x47":
        return "mpegts"
    if head[:4] == b"\x30\x26\xb2\x75":
        return "asf"
    return None


def detect(path: Path, name: str | None = None) -> Format | None:
    """Return the format when extension and content agree well enough to decode the file safely.

    A mislabelled but supported file (for example a JPEG called ``.png``) is accepted as what it really is.
    """
    declared = lookup(name or path.name)
    if declared is None:
        return None
    with path.open("rb") as handle:
        family = sniff_family(handle.read(32))
    if family is None:
        return None
    if family == declared.family or (declared.family == "raw" and family in ("tiff", "raw")):
        return declared
    for fmt in EXTENSIONS.values():
        if fmt.family == family and fmt.family != "raw":
            return fmt
    return None

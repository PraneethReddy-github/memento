"""FFmpeg and FFprobe: probing, posters, sampled frames, proxies and clips."""

from __future__ import annotations

import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from functools import lru_cache, partial
from pathlib import Path
from typing import Any

from PIL import Image

from .images import UnreadableMedia, atomic_target
from .metadata import parse_exif_date, valid_gps

_NO_WINDOW: dict[str, Any] = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
#: Only read local files: a crafted playlist inside an upload must not make FFmpeg open URLs.
_SAFE_INPUT = ["-protocol_whitelist", "file,pipe"]


class ToolMissing(UnreadableMedia):
    status = 503
    code = "ffmpeg_missing"


@lru_cache
def tool(name: str) -> str:
    """Bundled binaries win over the system installation."""
    suffix = ".exe" if sys.platform == "win32" else ""
    folder = os.environ.get("MEMENTO_FFMPEG_DIR")
    if folder and (Path(folder) / f"{name}{suffix}").is_file():
        return str(Path(folder) / f"{name}{suffix}")
    found = shutil.which(name)
    if not found:
        raise ToolMissing(f"{name} was not found. Reinstall Memento or install FFmpeg.")
    return found


def tool_version(name: str) -> str | None:
    try:
        out = subprocess.run(
            [tool(name), "-version"], capture_output=True, text=True, timeout=15, **_NO_WINDOW
        )
        match = re.search(r"version (\S+)", out.stdout)
        return match[1] if match else None
    except (ToolMissing, OSError, subprocess.SubprocessError):
        return None


@dataclass(slots=True)
class VideoInfo:
    width: int
    height: int
    duration_ms: int
    container: str
    video_codec: str
    audio_codec: str | None
    pixel_format: str
    frame_rate: float
    bitrate: int
    rotation: int
    captured_at: str | None
    camera_make: str | None
    camera_model: str | None
    latitude: float | None
    longitude: float | None
    hdr: bool

    @property
    def browser_compatible(self) -> bool:
        """Plays in current Safari, Chrome and Firefox without conversion."""
        audio_ok = self.audio_codec in (None, "aac", "mp3")
        return (
            "mp4" in self.container
            and self.video_codec == "h264"
            and self.pixel_format in ("yuv420p", "yuvj420p")
            and audio_ok
        )


def _run(args: list[str], timeout: float) -> subprocess.CompletedProcess[bytes]:
    try:
        return subprocess.run(
            args, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL, **_NO_WINDOW
        )
    except subprocess.TimeoutExpired as exc:
        raise UnreadableMedia("The video took too long to read and was skipped.") from exc


def _last_line(stderr: bytes) -> str:
    lines = [line.strip() for line in stderr.decode("utf-8", "replace").splitlines() if line.strip()]
    # FFmpeg prefixes messages with the file name; never pass paths on.
    return re.sub(r"(/|[A-Za-z]:\\)\S+", "file", lines[-1])[:200] if lines else "unknown error"


def probe(path: Path) -> VideoInfo:
    out = _run(
        [
            tool("ffprobe"),
            "-v",
            "error",
            *_SAFE_INPUT,
            "-of",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ],
        60,
    )
    if out.returncode:
        raise UnreadableMedia(f"The video is damaged or unsupported ({_last_line(out.stderr)}).")
    data = json.loads(out.stdout or b"{}")
    streams, fmt = data.get("streams", []), data.get("format", {})
    video = next(
        (
            s
            for s in streams
            if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")
        ),
        None,
    )
    if video is None or not video.get("width"):
        raise UnreadableMedia("The file contains no video track.")
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    rotation = 0
    for side in video.get("side_data_list", []):
        if "rotation" in side:
            rotation = int(side["rotation"]) % 360
    rotation = rotation or int(video.get("tags", {}).get("rotate", 0) or 0) % 360
    width, height = int(video["width"]), int(video["height"])
    sar = video.get("sample_aspect_ratio", "1:1")
    if re.fullmatch(r"[1-9]\d*:[1-9]\d*", sar) and sar != "1:1":
        across, down = (int(v) for v in sar.split(":"))
        width = round(width * across / down)
    if rotation in (90, 270):
        width, height = height, width
    duration = float(fmt.get("duration") or video.get("duration") or 0)
    num, _, den = (video.get("avg_frame_rate") or "0/1").partition("/")
    tags = {k.lower(): v for k, v in {**video.get("tags", {}), **fmt.get("tags", {})}.items()}
    # The Apple tag holds local time; creation_time is UTC and only a fallback.
    captured = parse_exif_date(tags.get("com.apple.quicktime.creationdate")) or parse_exif_date(
        tags.get("creation_time")
    )
    lat = lon = None
    place = tags.get("com.apple.quicktime.location.iso6709") or tags.get("location") or ""
    match = re.match(r"([+-]\d+(?:\.\d+)?)([+-]\d+(?:\.\d+)?)", place)
    if match:
        lat, lon = float(match[1]), float(match[2])
        if not valid_gps(lat, lon):
            lat = lon = None
    return VideoInfo(
        width=width,
        height=height,
        duration_ms=int(duration * 1000),
        container=fmt.get("format_name", ""),
        video_codec=video.get("codec_name", "unknown"),
        audio_codec=audio.get("codec_name") if audio else None,
        pixel_format=video.get("pix_fmt", ""),
        frame_rate=float(num) / float(den) if float(den or 0) else 0.0,
        bitrate=int(fmt.get("bit_rate") or 0),
        rotation=rotation,
        captured_at=captured,
        camera_make=tags.get("com.apple.quicktime.make") or tags.get("make"),
        camera_model=tags.get("com.apple.quicktime.model") or tags.get("model"),
        latitude=lat,
        longitude=lon,
        hdr=video.get("color_transfer") in ("smpte2084", "arib-std-b67"),
    )


def _fit(info: VideoInfo, edge: int, even: bool = True) -> tuple[int, int]:
    scale = min(1.0, edge / max(info.width, info.height))
    w, h = info.width * scale, info.height * scale
    if even:
        return max(2, round(w / 2) * 2), max(2, round(h / 2) * 2)
    return max(1, round(w)), max(1, round(h))


def frame_at(path: Path, info: VideoInfo, ms: int, edge: int) -> Image.Image | None:
    """Decode one upright frame near ``ms``."""
    w, h = _fit(info, edge)
    out = _run(
        [
            *(
                tool("ffmpeg"),
                "-v",
                "error",
                "-nostdin",
                *_SAFE_INPUT,
                "-ss",
                f"{ms / 1000:.3f}",
                "-i",
                str(path),
            ),
            *("-map", "0:v:0", "-frames:v", "1", "-vf", f"scale={w}:{h}", "-f", "rawvideo"),
            *("-pix_fmt", "rgb24", "pipe:1"),
        ],
        90,
    )
    if len(out.stdout) < w * h * 3:
        return None
    return Image.frombytes("RGB", (w, h), out.stdout[: w * h * 3])


def poster(path: Path, info: VideoInfo, edge: int) -> Image.Image:
    """A representative frame: the best exposed and most detailed of a few candidates."""
    from .images import statistics

    best: tuple[float, Image.Image] | None = None
    for fraction in (0.12, 0.35, 0.6):
        frame = frame_at(path, info, int(info.duration_ms * fraction), edge)
        if frame is None:
            continue
        score = float(statistics(frame)["quality"])
        if best is None or score > best[0]:
            best = (score, frame)
        if score > 0.75:
            break
    if best is None:
        frame = frame_at(path, info, 0, edge)
        if frame is None:
            raise UnreadableMedia("No frame of the video could be decoded.")
        return frame
    return best[1]


_PTS = re.compile(rb"pts_time:\s*(-?[\d.]+)")


def _stream_frames(
    path: Path, info: VideoInfo, edge: int, vf: str, keyframes: bool
) -> Iterator[tuple[int, Image.Image]]:
    w, h = _fit(info, edge)
    args = [
        *(tool("ffmpeg"), "-hide_banner", "-nostats", "-v", "info", "-nostdin", *_SAFE_INPUT),
        *(["-skip_frame", "nokey"] if keyframes else []),
        *("-i", str(path), "-map", "0:v:0", "-an", "-sn", "-vf", f"{vf}scale={w}:{h},showinfo=checksum=0"),
        *("-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"),
    ]
    process = subprocess.Popen(
        args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, **_NO_WINDOW
    )
    assert process.stdout and process.stderr
    stamps: list[int] = []
    ready = threading.Condition()

    def read_log(stream: Any) -> None:
        for line in stream:
            if b"Parsed_showinfo" in line and (match := _PTS.search(line)):
                with ready:
                    stamps.append(int(float(match[1]) * 1000))
                    ready.notify()
        with ready:
            stamps.append(-1)
            ready.notify()

    reader = threading.Thread(target=read_log, args=(process.stderr,), daemon=True)
    reader.start()
    size, index = w * h * 3, 0
    try:
        while True:
            buffer = process.stdout.read(size)
            if len(buffer) < size:
                break
            with ready:
                ready.wait_for(partial(lambda wanted: len(stamps) > wanted, index), timeout=30)
                stamp = stamps[index] if len(stamps) > index else -1
            index += 1
            yield max(0, stamp), Image.frombytes("RGB", (w, h), buffer)
    finally:
        process.kill()
        process.wait()
        reader.join(timeout=5)
        process.stdout.close()
        process.stderr.close()


def sample_frames(
    path: Path, info: VideoInfo, interval_ms: int, edge: int = 1280, max_frames: int = 900
) -> Iterator[tuple[int, Image.Image]]:
    """Yield ``(timestamp_ms, frame)`` roughly every ``interval_ms``.

    Decoding key frames alone is many times cheaper than decoding everything, and phones and cameras write
    one every second or two. Only when key frames are much further apart than the requested interval is the
    whole stream decoded; that pass also picks up scene changes between two samples.
    """
    interval_ms = max(250, interval_ms, info.duration_ms // max_frames)
    first_gap = _keyframe_gap(path, info)
    step = interval_ms / 1000
    if first_gap is not None and first_gap <= max(2 * step, 2.5):
        last = -interval_ms
        for stamp, frame in _stream_frames(path, info, edge, "", keyframes=True):
            if stamp - last >= interval_ms * 0.9:
                last = stamp
                yield stamp, frame
        return
    select = f"select='isnan(prev_selected_t)+gte(t-prev_selected_t,{step:.3f})+gt(scene,0.4)',"
    for count, item in enumerate(_stream_frames(path, info, edge, select, keyframes=False)):
        if count >= max_frames * 2:
            return
        yield item


def _keyframe_gap(path: Path, info: VideoInfo) -> float | None:
    """Largest distance in seconds between key frames in the first minute."""
    out = _run(
        [
            *(tool("ffprobe"), "-v", "error", *_SAFE_INPUT, "-select_streams", "v:0", "-skip_frame", "nokey"),
            *(
                "-show_entries",
                "frame=best_effort_timestamp_time",
                "-read_intervals",
                "%+60",
                "-of",
                "csv=p=0",
            ),
            str(path),
        ],
        120,
    )
    times = []
    for line in out.stdout.decode("ascii", "ignore").split():
        try:
            times.append(float(line.strip(",")))
        except ValueError:
            continue
    if not times:
        return None
    times.append(min(60.0, info.duration_ms / 1000))
    return max(b - a for a, b in itertools.pairwise(times))


# -- Encoding ----------------------------------------------------------------------------------------------

_HW_ENCODERS = {
    "nvenc": ("h264_nvenc", []),
    "videotoolbox": ("h264_videotoolbox", []),
    "qsv": ("h264_qsv", []),
    "amf": ("h264_amf", []),
    "vaapi": ("h264_vaapi", ["-vaapi_device", "/dev/dri/renderD128"]),
}


def _encoder_args(name: str) -> tuple[list[str], str, list[str]]:
    """Global arguments, filter suffix and codec arguments for an encoder key."""
    if name == "software" or name not in _HW_ENCODERS:
        return [], "format=yuv420p", ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23"]
    codec, extra = _HW_ENCODERS[name]
    suffix = "format=nv12,hwupload" if name == "vaapi" else "format=yuv420p"
    return extra, suffix, ["-c:v", codec, "-b:v", "5M", "-maxrate", "8M", "-bufsize", "12M"]


@lru_cache
def working_hw_encoders() -> tuple[str, ...]:
    """Hardware encoders that really encode on this machine; being compiled in is not enough."""
    found = []
    for name in _HW_ENCODERS:
        extra, suffix, codec = _encoder_args(name)
        try:
            out = subprocess.run(
                [
                    *(tool("ffmpeg"), "-v", "error", "-nostdin", *extra, "-f", "lavfi", "-i"),
                    *("testsrc2=size=640x360:rate=30:duration=0.2", "-vf", suffix, *codec, "-f", "null", "-"),
                ],
                capture_output=True,
                timeout=20,
                **_NO_WINDOW,
            )
        except (OSError, subprocess.SubprocessError, ToolMissing):
            continue
        if out.returncode == 0:
            found.append(name)
    return tuple(found)


def _encode(args: list[str], total_ms: int, progress: Callable[[float], None] | None) -> None:
    process = subprocess.Popen(
        [tool("ffmpeg"), "-v", "error", "-nostdin", "-y", "-progress", "pipe:1", "-nostats", *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        stdin=subprocess.DEVNULL,
        **_NO_WINDOW,
    )
    assert process.stdout and process.stderr
    errors: list[bytes] = []
    drain = threading.Thread(target=lambda: errors.append(process.stderr.read()[-4000:]), daemon=True)  # type: ignore[union-attr]
    drain.start()
    try:
        for line in process.stdout:
            if progress and line.startswith(b"out_time_us=") and total_ms:
                try:
                    progress(min(0.99, int(line[12:]) / 1000 / total_ms))
                except ValueError:
                    continue
        process.wait()
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        drain.join(timeout=5)
        process.stdout.close()
        process.stderr.close()
    if process.returncode:
        raise UnreadableMedia(f"Video conversion failed ({_last_line(b''.join(errors))}).")


def make_proxy(
    path: Path,
    info: VideoInfo,
    target: Path,
    edge: int = 1280,
    encoder: str = "software",
    threads: int = 0,
    progress: Callable[[float], None] | None = None,
) -> tuple[int, int]:
    """Browser-compatible H.264/AAC MP4 without private metadata, playable while it downloads."""
    w, h = _fit(info, edge)
    direct = info.browser_compatible and max(info.width, info.height) <= edge and info.bitrate <= 8_000_000
    common = ["-map_metadata", "-1", "-map_chapters", "-1", "-movflags", "+faststart", "-f", "mp4"]
    with atomic_target(target) as tmp:
        if direct:
            args = [*_SAFE_INPUT, "-i", str(path), "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy", *common]
            try:
                _encode([*args, str(tmp)], info.duration_ms, progress)
                return info.width, info.height
            except UnreadableMedia:
                pass  # odd timestamps can make a plain remux fail; re-encoding repairs them
        for name in dict.fromkeys((encoder, "software")):
            extra, suffix, codec = _encoder_args(name)
            tonemap = "" if not info.hdr else "colorspace=all=bt709:iall=bt2020:fast=1,"
            args = [
                *(*extra, *_SAFE_INPUT, "-i", str(path), "-map", "0:v:0", "-map", "0:a:0?"),
                *("-vf", f"scale={w}:{h},{tonemap}{suffix}", *codec, "-fpsmax", "60"),
                *("-force_key_frames", "expr:gte(t,n_forced*2)"),
                *("-c:a", "aac", "-b:a", "128k", "-ac", "2"),
                *(["-threads", str(threads)] if threads else []),
                *common,
            ]
            try:
                _encode([*args, str(tmp)], info.duration_ms, progress)
                break
            except UnreadableMedia:
                if name == "software":
                    if not info.hdr:
                        raise
                    info.hdr = False  # retry once without colour conversion
                    return make_proxy(path, info, target, edge, "software", threads, progress)
    return w, h


def strip_video(path: Path, target: Path) -> None:
    """Copy all audio and video streams into a new container without global metadata such as GPS."""
    with atomic_target(target) as tmp:
        args = [*_SAFE_INPUT, "-i", str(path), "-map", "0:v:0", "-map", "0:a?", "-c", "copy"]
        extra = ["-movflags", "+faststart"] if target.suffix in (".mp4", ".mov", ".m4v") else []
        rest = ["-map_metadata", "-1", "-map_metadata:s", "-1", "-map_chapters", "-1", "-fflags", "+bitexact"]
        _encode([*args, *rest, *extra, str(tmp)], 0, None)


def cut_clip(
    path: Path,
    info: VideoInfo,
    target: Path,
    start_ms: int,
    end_ms: int,
    edge: int = 1920,
    progress: Callable[[float], None] | None = None,
) -> None:
    """Accurate re-encoded excerpt; the source file is only read."""
    w, h = _fit(info, edge)
    length = max(500, end_ms - start_ms)
    with atomic_target(target) as tmp:
        _encode(
            [
                *(
                    *_SAFE_INPUT,
                    "-ss",
                    f"{start_ms / 1000:.3f}",
                    "-i",
                    str(path),
                    "-t",
                    f"{length / 1000:.3f}",
                ),
                *("-map", "0:v:0", "-map", "0:a:0?", "-vf", f"scale={w}:{h},format=yuv420p"),
                *("-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "aac", "-b:a", "160k"),
                *("-map_metadata", "-1", "-movflags", "+faststart", "-f", "mp4", str(tmp)),
            ],
            length,
            progress,
        )

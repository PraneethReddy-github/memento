"""Creates the pictures and the video for the end-to-end tests. Everything is drawn, nothing shows a real person."""

import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

target = Path(sys.argv[1])
target.mkdir(parents=True, exist_ok=True)


def scene(n: int, size: tuple[int, int]) -> Image.Image:
    """A hilly horizon whose shape and colours depend on ``n``, so that no two are near duplicates."""
    width, height = size
    image = Image.new("RGB", size, (90 + n * 14, 150 + n * 7, 230 - n * 11))
    draw = ImageDraw.Draw(image)
    draw.ellipse(
        [width * n // 12, height // 12, width * n // 12 + height // 5, height // 12 + height // 5],
        fill="gold",
    )
    peaks = [(width * i // 4, height * (4 + (n * 7 + i * i * 5) % 5) // 10) for i in range(5)]
    draw.polygon([(0, height), *peaks, (width, height)], fill=(30 + n * 9, 110 - n * 6, 50 + n * 12))
    return image


for n in range(9):
    exif = Image.Exif()
    exif[0x9003] = f"2026:07:0{1 + n // 3} 1{n}:20:00"
    exif[0x0132] = exif[0x9003]
    exif.get_ifd(0x8769)[0x9003] = exif[0x9003]
    scene(n, [(1600, 1067), (1067, 1600), (1600, 900)][n % 3]).save(
        target / f"hill-{n}.jpg", exif=exif, quality=88
    )

(target / "broken.jpg").write_bytes(b"\xff\xd8\xff\xe0 this is not a picture")
(target / "notes.txt").write_text("not media")
subprocess.run(
    [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        "testsrc2=size=640x360:rate=25:duration=4",
        "-f",
        "lavfi",
    ]
    + [
        "-i",
        "sine=duration=4",
        "-pix_fmt",
        "yuv420p",
        "-c:v",
        "libx264",
        "-c:a",
        "aac",
        "-shortest",
        target / "clip.mp4",
    ],
    check=True,
)

extra = target.parent / "upload"
extra.mkdir(exist_ok=True)
scene(11, (1400, 1000)).save(extra / "from-a-guest.jpg", quality=95)

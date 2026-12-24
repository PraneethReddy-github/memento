"""File responses with ranges, validators and optional bandwidth shaping."""

from __future__ import annotations

import re
import urllib.parse
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

import anyio
from starlette.responses import HTMLResponse, Response

from ..util import NotFound

if TYPE_CHECKING:
    from ..services.hosting import Traffic

_RANGE = re.compile(r"bytes=(\d*)-(\d*)$")
CHUNK = 256 * 1024


def content_disposition(name: str, inline: bool = False) -> str:
    kind = "inline" if inline else "attachment"
    ascii_name = (
        name.encode("ascii", "replace").decode().replace("?", "_").replace('"', "_").replace("\\", "_")
    )
    return f"{kind}; filename=\"{ascii_name}\"; filename*=UTF-8''{urllib.parse.quote(name, safe='')}"


class MediaResponse(Response):
    """Streams one file. Supports a single byte range, which is what players and download managers send."""

    def __init__(
        self,
        path: Path,
        mime: str,
        *,
        download_name: str | None = None,
        cache_seconds: int = 0,
        traffic: Traffic | None = None,
    ) -> None:
        self.path = path
        self.mime = mime
        self.download_name = download_name
        self.cache_seconds = cache_seconds
        self.traffic = traffic
        self.background = None
        self.status_code = 200
        self.body = b""
        self.raw_headers = []

    async def __call__(
        self, scope: Any, receive: Callable[[], Awaitable[Any]], send: Callable[[Any], Awaitable[None]]
    ) -> None:
        stat = await anyio.to_thread.run_sync(self.path.stat)
        size = stat.st_size
        etag = f'"{stat.st_mtime_ns:x}-{size:x}"'
        request = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        headers = {
            "content-type": self.mime,
            "accept-ranges": "bytes",
            "etag": etag,
            "cache-control": f"private, max-age={self.cache_seconds}"
            if self.cache_seconds
            else "private, no-cache",
        }
        if self.download_name:
            headers["content-disposition"] = content_disposition(self.download_name)
        if request.get("if-none-match") == etag:
            await self._start(send, 304, headers)
            await send({"type": "http.response.body", "body": b""})
            return
        start, end, status = 0, size - 1, 200
        wanted = request.get("range")
        if wanted and request.get("if-range", etag) == etag:
            match = _RANGE.fullmatch(wanted.strip())
            if match and (match[1] or match[2]):
                if match[1]:
                    start = int(match[1])
                    end = min(int(match[2]), size - 1) if match[2] else size - 1
                else:
                    start = max(0, size - int(match[2]))
                if start >= size or start > end:
                    headers["content-range"] = f"bytes */{size}"
                    headers["content-length"] = "0"
                    await self._start(send, 416, headers)
                    await send({"type": "http.response.body", "body": b""})
                    return
                status = 206
                headers["content-range"] = f"bytes {start}-{end}/{size}"
        remaining = end - start + 1 if size else 0
        headers["content-length"] = str(remaining)
        await self._start(send, status, headers)
        if scope["method"] == "HEAD" or not remaining:
            await send({"type": "http.response.body", "body": b""})
            return
        if self.traffic:
            self.traffic.streams += 1
        try:
            async with await anyio.open_file(self.path, "rb") as handle:
                await handle.seek(start)
                while remaining > 0:
                    chunk = await handle.read(min(CHUNK, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                    if self.traffic:
                        delay = self.traffic.account(len(chunk))
                        if delay:
                            await anyio.sleep(delay)
                    await send({"type": "http.response.body", "body": chunk, "more_body": remaining > 0})
        finally:
            if self.traffic:
                self.traffic.streams -= 1

    @staticmethod
    async def _start(send: Callable[[Any], Awaitable[None]], status: int, headers: dict[str, str]) -> None:
        await send(
            {
                "type": "http.response.start",
                "status": status,
                "headers": [(k.encode("latin-1"), v.encode("latin-1")) for k, v in headers.items()],
            }
        )


def website(dist: Path | None, path: str) -> Response:
    """Static files of a web app; every unknown path returns the app itself."""
    if dist is None or not (dist / "index.html").is_file():
        return HTMLResponse("<p>The website is not installed.</p>", 503)
    if path:
        target = (dist / path).resolve()
        if dist.resolve() in target.parents and target.is_file():
            mime = _STATIC.get(target.suffix)
            if mime is None:
                raise NotFound("Not found.")
            return MediaResponse(target, mime, cache_seconds=31_536_000 if path.startswith("assets/") else 0)
    return MediaResponse(dist / "index.html", "text/html; charset=utf-8")


_STATIC = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".webp": "image/webp",
    ".woff2": "font/woff2",
    ".webmanifest": "application/manifest+json",
    ".json": "application/json",
    ".txt": "text/plain; charset=utf-8",
}

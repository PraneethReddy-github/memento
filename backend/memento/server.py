"""Memento without a desktop: the host opens it in a browser, behind a password.

The master key is stored encrypted with the host's password. After every start nothing can be read, and no
participant is let in, until the host has signed in once.

Environment
    MEMENTO_DATA        data folder
    MEMENTO_WEB         built host interface
    MEMENTO_PORTAL      built participant website
    MEMENTO_FOLDERS     folders the host may import from or write to, separated by colons
    MEMENTO_HOST_NAMES  names or addresses under which other devices open the host interface, separated by
                        commas. Switches it to HTTPS. Without it only this computer can sign in.
"""

from __future__ import annotations

import hmac
import ipaddress
import logging
import os
import re
import secrets
import signal
import threading
import time
import urllib.request
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated, Any

import uvicorn
from fastapi import FastAPI, Request, Response
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from . import crypto
from .api.admin import create_admin_app
from .api.errors import error, install
from .api.files import website
from .api.ratelimit import RateLimiter
from .app import App
from .paths import DataPaths
from .services import network
from .util import Conflict, Forbidden, MementoError, NotFound, write_private

log = logging.getLogger("memento.server")

PORT = 8480
SESSION_SECONDS = 7 * 86_400
#: Nobody is signed in yet when these requests are read, so they have to be small.
SMALL = 4096

_PRIVATE = re.compile(r"/(api|media|faces|references|tiles)/|/(now|log)$|/auth/(password|restart)$")
_CSP = "; ".join(
    (
        "default-src 'none'",
        "script-src 'self'",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' blob: data:",
        "media-src 'self'",
        "font-src 'self'",
        "connect-src 'self'",
        "base-uri 'none'",
        "form-action 'none'",
        "frame-ancestors 'none'",
    )
)
_HEADERS = {
    "content-security-policy": _CSP,
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
    "x-frame-options": "DENY",
    "cross-origin-resource-policy": "same-origin",
}

Password = Annotated[str, Field(min_length=10, max_length=200)]


class WrongPassword(MementoError):
    status = 403
    code = "wrong_password"


class SetupBody(BaseModel):
    code: Annotated[str, Field(max_length=100)]
    password: Password


class SignInBody(BaseModel):
    password: Annotated[str, Field(max_length=200)]


class PasswordBody(SignInBody):
    new_password: Password


class Server:
    """Owns the password, the sessions of the host and the running application."""

    def __init__(
        self,
        data: Path,
        *,
        web: Path | None = None,
        portal: Path | None = None,
        folders: list[Path] | None = None,
        names: list[str] | None = None,
        notices: Path | None = None,
    ) -> None:
        self.paths = DataPaths(data)
        self.paths.create()
        self.web, self.portal, self.notices = web, portal, notices
        self.folders = folders or []
        self.names = {"localhost", "127.0.0.1", *(n.lower() for n in names or [])}
        self.https = bool(names)
        self.core: App | None = None
        self.failure: str | None = None
        self._admin: Any = None
        self._token = secrets.token_urlsafe(32)
        self._master: bytes | None = None
        self._sessions: dict[str, float] = {}
        self._lock = threading.Lock()
        self._slot = self.paths.secure / "master.json"
        #: Printed to the log, so that only the person who runs the container can claim it.
        self.setup_code = None if self._slot.exists() else crypto.new_token(9)

    @property
    def state(self) -> str:
        if self.core:
            return "ready"
        return "new" if self.setup_code else "locked"

    # -- password --------------------------------------------------------------------------------

    def _unlock(self, password: str) -> bytes:
        try:
            return crypto.unlock_master(self._slot.read_text(), password)
        except crypto.KeyError_ as exc:
            raise WrongPassword("This password is not correct.") from exc

    def set_up(self, code: str, password: str) -> None:
        with self._lock:
            if self.setup_code is None:
                raise Conflict("A password was already chosen. Sign in with it.")
            if not hmac.compare_digest(code.strip().encode(), self.setup_code.encode()):
                raise WrongPassword("This setup code is not correct.", code="wrong_code")
            if self.paths.db.exists():
                raise Conflict(
                    "This data folder belongs to a library whose key is missing. Use an empty one and restore a backup."
                )
            master = os.urandom(32)
            write_private(self._slot, crypto.lock_master(master, password).encode())
            self.setup_code = None
            self._open(master)

    def sign_in(self, password: str) -> None:
        # One at a time: checking a password takes a lot of memory on purpose.
        with self._lock:
            if not self._slot.exists():
                raise Conflict("Choose a password first.")
            master = self._unlock(password)
            if self.core is None:
                self._open(master)

    def change_password(self, old: str, new: str) -> None:
        with self._lock:
            write_private(self._slot, crypto.lock_master(self._unlock(old), new).encode())
            self._sessions.clear()

    # -- sessions --------------------------------------------------------------------------------

    def new_session(self) -> str:
        now = time.time()
        self._sessions = {k: end for k, end in self._sessions.items() if end > now}
        token = crypto.new_token(32)
        self._sessions[crypto.token_hash(token)] = now + SESSION_SECONDS
        return token

    def signed_in(self, token: str | None) -> bool:
        return bool(token) and self._sessions.get(crypto.token_hash(token or ""), 0) > time.time()

    def end_session(self, token: str | None) -> None:
        self._sessions.pop(crypto.token_hash(token or ""), None)

    # -- application -----------------------------------------------------------------------------

    def _open(self, master: bytes) -> None:
        self.failure = None
        try:
            core = App(
                self.paths.root,
                master_key=master,
                key_protection="password",
                portal_dist=self.portal,
                folders=self.folders,
            )
            core.start()
        except Exception as exc:
            log.exception("Start failed")
            self.failure = exc.message if isinstance(exc, MementoError) else f"{type(exc).__name__}: {exc}"
            raise MementoError(self.failure, code="start_failed", status=500) from exc
        self._master, self.core, self._admin = master, core, create_admin_app(core, self._token, PORT)

    def restart(self) -> None:
        """A restored backup replaces the data while nothing is open."""
        with self._lock:
            master = self._master
            if self.core is None or master is None:
                raise Conflict("Sign in first.")
            self.stop()
            self._open(master)

    def stop(self) -> None:
        core, self.core, self._admin = self.core, None, None
        if core:
            core.stop()

    async def forward(self, scope: Any, receive: Any, send: Any) -> None:
        """Hand a request to the host API, which only accepts its own address and token."""
        admin = self._admin
        if admin is None:
            await error(503, "starting", "Memento is starting. Try again in a moment.")(scope, receive, send)
            return
        kept = [(k, v) for k, v in scope["headers"] if k not in (b"host", b"authorization", b"cookie")]
        own = [(b"host", f"127.0.0.1:{PORT}".encode()), (b"authorization", f"Bearer {self._token}".encode())]
        await admin({**scope, "headers": kept + own}, receive, send)


class Gate:
    """Checks every request before anything else sees it."""

    def __init__(self, app: Any, server: Server) -> None:
        self.app, self.server = app, server

    async def __call__(self, scope: Any, receive: Any, send: Callable[[Any], Awaitable[None]]) -> None:
        if scope["type"] != "http":
            return
        request = Request(scope)

        async def secured(message: Any) -> None:
            if message["type"] == "http.response.start":
                own = [(k.encode(), v.encode()) for k, v in _HEADERS.items()]
                message = {**message, "headers": [*message["headers"], *own]}
            await send(message)

        refusal = self._refusal(request)
        if refusal:
            await refusal(scope, receive, secured)
        elif re.match(r"/(api|media|faces|references)/|/now$", scope["path"]):
            await self.server.forward(scope, receive, secured)
        else:
            await self.app(scope, receive, secured)

    def _refusal(self, request: Request) -> Response | None:
        server, headers = self.server, request.headers
        if server.core and server.core.hosting.tailscale.running and _from_inside(request):
            # tailscaled hands connections of the host's own Tailscale network to every port in the container.
            return error(
                403,
                "not_here",
                "While you share through Tailscale, open Memento from the computer it runs on.",
            )
        # Not request.url.path: that one is made with the Host header, which the client chooses.
        private = _PRIVATE.match(request.scope["path"])
        host = headers.get("host", "").lower()
        # Only known names: a foreign website could otherwise point its own name at this computer.
        if host.rpartition(":")[0] not in server.names and host not in server.names:
            return error(421, "wrong_host", "Open Memento under the address it was set up for.")
        site = headers.get("sec-fetch-site", "same-origin")
        if request.method not in ("GET", "HEAD"):
            # Other programs on this computer share the cookies of "localhost", so the port has to match too.
            origin = f"{'https' if server.https else 'http'}://{host}"
            if headers.get("origin", "").lower() != origin or site != "same-origin":
                return error(403, "cross_origin", "Requests from other websites are not accepted.")
        elif private and site not in ("same-origin", "none"):
            return error(403, "cross_origin", "Requests from other websites are not accepted.")
        if private:
            if not server.signed_in(request.cookies.get(cookie(server))):
                return error(401, "signed_out", "Sign in again.")
        elif request.method != "GET" and not 0 <= _length(request) <= SMALL:
            return error(413, "too_large", "The request is too large.")
        return None


def _from_inside(request: Request) -> bool:
    try:
        return ipaddress.ip_address(request.client.host if request.client else "").is_loopback
    except ValueError:
        return False


def _length(request: Request) -> int:
    try:
        return int(request.headers["content-length"])
    except (KeyError, ValueError):
        return -1


def cookie(server: Server) -> str:
    return "__Host-memento-host" if server.https else "memento_host"


def create_web_app(server: Server) -> Gate:
    api = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    install(api)
    limits = RateLimiter()

    def attempt(request: Request, run: Callable[[], None]) -> None:
        client = request.client.host if request.client else ""
        limits.check("password", client, 8, 600, "Too many wrong passwords. Try again in a few minutes.")
        run()
        limits.refund("password", client)

    def remember(response: Response) -> dict[str, str]:
        response.set_cookie(
            cookie(server),
            server.new_session(),
            max_age=SESSION_SECONDS,
            httponly=True,
            secure=server.https,
            samesite="strict",
            path="/",
        )
        return {"state": server.state}

    @api.get("/auth/state")
    def state(request: Request) -> dict[str, Any]:
        if server.state == "ready" and not server.signed_in(request.cookies.get(cookie(server))):
            return {"state": "locked"}
        if server.failure:
            return {
                "state": "failed",
                "code": "start_failed",
                "message": server.failure,
                "log": "logs/backend.log",
            }
        return {"state": server.state}

    @api.post("/auth/setup")
    def set_up(body: SetupBody, request: Request, response: Response) -> dict[str, str]:
        attempt(request, lambda: server.set_up(body.code, body.password))
        return remember(response)

    @api.post("/auth/sign-in")
    def sign_in(body: SignInBody, request: Request, response: Response) -> dict[str, str]:
        attempt(request, lambda: server.sign_in(body.password))
        return remember(response)

    @api.post("/auth/sign-out")
    def sign_out(request: Request, response: Response) -> dict[str, bool]:
        server.end_session(request.cookies.get(cookie(server)))
        response.delete_cookie(
            cookie(server), path="/", secure=server.https, httponly=True, samesite="strict"
        )
        return {"ok": True}

    @api.post("/auth/password")
    def change(body: PasswordBody, request: Request, response: Response) -> dict[str, str]:
        attempt(request, lambda: server.change_password(body.password, body.new_password))
        return remember(response)

    @api.post("/auth/restart")
    def restart() -> dict[str, str]:
        server.restart()
        return {"state": server.state}

    @api.get("/log")
    def show_log() -> PlainTextResponse:
        text = (server.paths.logs / "backend.log").read_text("utf-8", "replace")
        return PlainTextResponse(text[-200_000:])

    @api.get("/licences")
    def licences() -> Response:
        if not server.notices or not server.notices.is_file():
            raise NotFound("The licence texts are not installed.")
        return FileResponse(server.notices, media_type="text/plain; charset=utf-8")

    @api.get("/tiles/{z}/{x}/{y}")
    async def tile(
        z: Annotated[int, Field(ge=0, le=22)], x: Annotated[int, Field(ge=0)], y: Annotated[int, Field(ge=0)]
    ) -> Response:
        """Online map tiles, only while the host has switched them on. Participants never reach this."""
        privacy = server.core.settings.current.privacy if server.core else None
        if privacy is None or not privacy.online_map:
            raise Forbidden("The online map is switched off.")
        address = privacy.map_tiles_url.replace("{z}", str(z)).replace("{x}", str(x)).replace("{y}", str(y))
        kind, content = await run_in_threadpool(_fetch_tile, address)
        return Response(content, media_type=kind, headers={"cache-control": "private, max-age=604800"})

    @api.get("/{path:path}")
    def web(path: str) -> Response:
        return website(server.web, path)

    return Gate(api, server)


def _fetch_tile(address: str) -> tuple[str, bytes]:
    request = urllib.request.Request(address, headers={"user-agent": "Memento/1.0 (photo library)"})  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=10) as answer:  # noqa: S310 - https only, see Privacy
            kind, content = answer.headers.get_content_type(), answer.read(2_000_000)
    except OSError as exc:
        raise MementoError("The map server does not answer.", status=502) from exc
    if not kind.startswith("image/"):
        raise MementoError("The map server did not send a map tile.", status=502)
    return kind, content


def main() -> int:
    from .__main__ import _configure_logging

    def folder(name: str) -> Path | None:
        return Path(os.environ[name]) if os.environ.get(name) else None

    data = folder("MEMENTO_DATA") or Path("/data")
    names = [n.strip() for n in os.environ.get("MEMENTO_HOST_NAMES", "").split(",") if n.strip()]
    _configure_logging(data / "logs", True)
    server = Server(
        data,
        web=folder("MEMENTO_WEB"),
        portal=folder("MEMENTO_PORTAL"),
        folders=[Path(p) for p in os.environ.get("MEMENTO_FOLDERS", "").split(":") if p],
        names=names,
        notices=folder("MEMENTO_NOTICES"),
    )
    options: dict[str, Any] = {}
    if server.https:
        cert, key, fingerprint = network.ensure_certificate(server.paths.secure / "host", names)
        options = {"ssl_certfile": str(cert), "ssl_keyfile": str(key)}
        print(f"Certificate fingerprint (SHA-256): {fingerprint}", flush=True)
    address = f"{'https' if server.https else 'http'}://{names[0] if names else 'localhost'}:{PORT}"
    if server.setup_code:
        print(f"\nOpen {address}/#setup={server.setup_code}\nto choose your password.\n", flush=True)
    else:
        print(f"\nOpen {address} and sign in. Sharing stays off until then.\n", flush=True)
    # The process is alone in its container, which decides what is published.
    config = uvicorn.Config(
        create_web_app(server),  # type: ignore[arg-type]
        host="0.0.0.0",  # noqa: S104
        port=PORT,
        log_level="warning",
        access_log=False,
        server_header=False,
        proxy_headers=False,
        limit_concurrency=100,
        h11_max_incomplete_event_size=32 * 1024,
        timeout_graceful_shutdown=5,
        ws="none",
        lifespan="off",
        **options,
    )
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        uvicorn.Server(config).run()
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""The participant server. This application is the only thing that is ever reachable from the network.

It is separate from the host API: host routes do not exist here, so no mistake in routing or middleware can
expose them. Every media route asks ``Gallery.authorize`` before it touches a file.
"""

# No postponed annotations here: FastAPI has to see the dependency aliases that are defined inside the factory.
import hmac
import ipaddress
import tempfile
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Literal

import segno
from fastapi import APIRouter, Depends, FastAPI, Header, Query, Request, Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from starlette.responses import HTMLResponse

from .. import __version__
from ..db import Row
from ..services.gallery import SECTIONS
from ..services.participants import PinRequired
from ..util import Forbidden, MementoError, NotFound, ensure_space, unlink_quietly
from .errors import error, install
from .files import MediaResponse, content_disposition
from .ratelimit import RateLimiter

if TYPE_CHECKING:
    from ..app import App

REFERENCE_LIMIT = 25 * 1024 * 1024
JSON_LIMIT = 4 * 1024 * 1024
#: Requests allowed per address before anybody is signed in. Guests in one Wi-Fi often share a public address.
GROUP = 200

CSP = "; ".join(
    [
        "default-src 'none'",
        "script-src 'self'",
        "style-src 'self'",
        "img-src 'self' blob: data:",
        "media-src 'self' blob:",
        "font-src 'self'",
        "connect-src 'self'",
        "manifest-src 'self'",
        "base-uri 'none'",
        "form-action 'none'",
        "frame-ancestors 'none'",
    ]
)

SECURITY_HEADERS = {
    "content-security-policy": CSP,
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
    "x-frame-options": "DENY",
    "cross-origin-resource-policy": "same-origin",
    "permissions-policy": "camera=(self), microphone=(), geolocation=(), payment=(), usb=()",
}


class Unauthorized(MementoError):
    status = 401
    code = "signed_out"


# -- transport middleware ----------------------------------------------------------------------------------


class Gate:
    """Host check, HTTPS requirement, client address, security headers and connection accounting."""

    def __init__(self, inner: Any, app: "App") -> None:
        self.inner = inner
        self.app = app

    def _client(self, scope: Any, headers: dict[str, str]) -> tuple[str, bool]:
        """``(address, https)``. Forwarding headers count only from trusted proxies."""
        peer = scope["client"][0] if scope.get("client") else "0.0.0.0"  # noqa: S104
        https = scope.get("scheme") == "https"
        try:
            address = ipaddress.ip_address(peer)
        except ValueError:
            return peer, https
        if not any(address in ipaddress.ip_network(n) for n in self.app.hosting.trusted_proxies()):
            return peer, https
        forwarded = headers.get("cf-connecting-ip") if self.app.hosting.active_mode == "tunnel" else None
        # The last entry was added by the proxy we trust; earlier ones can be forged by the visitor.
        forwarded = forwarded or headers.get("x-forwarded-for", "").rpartition(",")[2].strip()
        https = https or headers.get("x-forwarded-proto", "").rpartition(",")[2].strip().lower() == "https"
        try:
            return str(ipaddress.ip_address(forwarded)), https
        except ValueError:
            return peer, https

    async def __call__(self, scope: Any, receive: Any, send: Callable[[Any], Awaitable[None]]) -> None:
        if scope["type"] != "http":
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        hosting = self.app.hosting
        client, https = self._client(scope, headers)
        remote = hosting.requires_https()
        path = scope["path"]
        extra = dict(SECURITY_HEADERS)
        if path.startswith("/api/"):
            extra["cache-control"] = "no-store"
        if https:
            # Browsers ignore this one on plain connections and complain about it.
            extra["cross-origin-opener-policy"] = "same-origin"
        if remote:
            extra["strict-transport-security"] = "max-age=86400"

        async def send_secured(message: Any) -> None:
            if message["type"] == "http.response.start":
                present = {k.lower() for k, _ in message["headers"]}
                message["headers"] = [
                    *message["headers"],
                    *((k.encode(), v.encode()) for k, v in extra.items() if k.encode() not in present),
                ]
            await send(message)

        if path != "/healthz":
            allowed = hosting.allowed_hosts()
            if allowed is not None and headers.get("host", "").lower() not in allowed:
                await error(421, "wrong_host", "This address is not served here.")(
                    scope, receive, send_secured
                )
                return
            if remote and not https:
                await error(403, "https_required", "This event is only available over HTTPS.")(
                    scope, receive, send_secured
                )
                return
        scope.setdefault("state", {})
        scope["state"].update(client=client, https=https)
        hosting.traffic.active += 1
        try:
            await self.inner(scope, receive, send_secured)
        finally:
            hosting.traffic.active -= 1


# -- request bodies ----------------------------------------------------------------------------------------

Token = Annotated[str, Field(min_length=16, max_length=120, pattern=r"^[A-Za-z0-9_-]+$")]
Sha = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
AssetId = Annotated[str, Field(pattern=r"^[a-z2-7]{20}$")]


class InvitationBody(BaseModel):
    token: Token


class JoinBody(BaseModel):
    token: Token
    name: Annotated[str, Field(max_length=200)] = ""
    pin: Annotated[str, Field(max_length=10)] | None = None
    notice_sha256: Sha | None = None


class ConsentBody(BaseModel):
    granted: bool
    notice_sha256: Sha


class Filter(BaseModel):
    section: str = "all"
    collection_id: AssetId | None = None
    category_id: AssetId | None = None
    kind: Literal["photo", "video"] | None = None
    date_from: Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")] | None = None
    date_to: Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")] | None = None


class IdsBody(BaseModel):
    ids: Annotated[list[AssetId], Field(max_length=100_000)]


class DownloadBody(IdsBody):
    variant: Literal["original", "optimized"] = "original"


class ClipBody(BaseModel):
    asset_id: AssetId
    start_ms: Annotated[int, Field(ge=0)]
    end_ms: Annotated[int, Field(ge=0)]


class UploadBody(BaseModel):
    filename: Annotated[str, Field(min_length=1, max_length=400)]
    size: Annotated[int, Field(ge=0)]
    last_modified: int | None = None


def _filter(
    section: str = "all",
    collection_id: Annotated[str | None, Query(pattern=r"^[a-z2-7]{20}$")] = None,
    category_id: Annotated[str | None, Query(pattern=r"^[a-z2-7]{20}$")] = None,
    kind: Literal["photo", "video"] | None = None,
    date_from: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}-\d{2}$")] = None,
    date_to: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}-\d{2}$")] = None,
) -> dict[str, Any]:
    if section not in SECTIONS:
        raise NotFound("This section does not exist.")
    return {
        "section": section,
        "collection_id": collection_id,
        "category_id": category_id,
        "kind": kind,
        "date_from": date_from,
        "date_to": date_to,
    }


def create_portal_app(core: "App") -> FastAPI:
    api = FastAPI(title="Memento", version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
    install(api)
    limits = RateLimiter()

    # -- identity --------------------------------------------------------------------------------

    def cookie_name(request: Request) -> str:
        return "__Host-memento" if request.state.https else "memento_session"

    def same_origin(request: Request) -> None:
        origin = request.headers.get("origin")
        host = request.headers.get("host", "")
        if origin and origin.partition("://")[2].lower() != host.lower():
            raise Forbidden("Requests from other websites are not accepted.", code="cross_origin")
        if request.headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
            raise Forbidden("Requests from other websites are not accepted.", code="cross_origin")

    def current(request: Request) -> Row:
        """The signed-in participant. Unsafe methods additionally need the session's CSRF token."""
        token = request.cookies.get(cookie_name(request))
        found = core.participants.session(token) if token else None
        if found is None:
            raise Unauthorized("Your access has ended. Open your invitation link again.")
        session, person = found
        if request.method not in ("GET", "HEAD"):
            same_origin(request)
            sent = request.headers.get("x-csrf-token", "")
            if not hmac.compare_digest(sent.encode(), session["csrf_token"].encode()):
                raise Forbidden("This page is out of date. Reload it and try again.", code="csrf")
        limits.check("api", session["id"], 1500, 60)
        core.hosting.traffic.seen(person["id"])
        request.state.session = session
        return person

    def active(person: Annotated[Row, Depends(current)]) -> Row:
        if person["status"] != "active":
            raise Forbidden("The host still has to approve you.", code="awaiting_approval")
        return person

    Person = Annotated[Row, Depends(current)]
    Active = Annotated[Row, Depends(active)]

    async def limited_json(request: Request) -> None:
        if int(request.headers.get("content-length") or 0) > JSON_LIMIT:
            raise MementoError("The request is too large.", code="too_large", status=413)

    routes = APIRouter(prefix="/api", dependencies=[Depends(limited_json)])

    # -- joining ---------------------------------------------------------------------------------

    @api.get("/healthz")
    def health() -> dict[str, str]:
        return {"instance": core.hosting.instance}

    def event_card(event_id: str) -> dict[str, Any]:
        event = core.events.get(event_id)
        return {
            k: event[k] for k in ("name", "description", "theme", "location", "start_date", "end_date")
        } | {"has_cover": bool(event["cover_asset_id"])}

    @routes.post("/invitation", dependencies=[Depends(same_origin)])
    def open_invitation(body: InvitationBody, request: Request) -> dict[str, Any]:
        limits.check("invitation", request.state.client, GROUP, 60)
        invitation = core.participants.find_invitation(body.token)
        if invitation["kind"] == "device":
            person = core.participants.get(invitation["participant_id"])
            return {
                "kind": "device",
                "name": person["display_name"],
                "event": event_card(invitation["event_id"]),
            }
        policy = core.events.policy(invitation["event_id"])
        event = event_card(invitation["event_id"])
        return {
            "kind": invitation["kind"],
            "name": invitation["label"] if invitation["kind"] == "individual" else "",
            "needs_pin": invitation["pin_hash"] is not None,
            "needs_approval": bool(invitation["require_approval"]),
            "expires_at": invitation["expires_at"],
            "face_matching": policy.face_matching,
            "event": event,
            "notice": core.participants.notice(invitation["event_id"]),
        }

    def cover_response(event_id: str) -> Response:
        # Only a cover the host picked deliberately is shown before somebody is admitted.
        cover = core.events.get(event_id)["cover_asset_id"]
        found = core.library.rendition(cover, "preview") if cover else None
        if not found:
            raise NotFound("This event has no cover.")
        return MediaResponse(found[0], "image/webp", cache_seconds=600, traffic=core.hosting.traffic)

    @routes.get("/invitation/cover")
    def invitation_cover(request: Request, x_invitation: Annotated[str, Header(max_length=120)]) -> Response:
        limits.check("invitation", request.state.client, GROUP, 60)
        return cover_response(core.participants.find_invitation(x_invitation)["event_id"])

    @routes.post("/join", dependencies=[Depends(same_origin)])
    def join(body: JoinBody, request: Request, response: Response) -> dict[str, Any]:
        client = request.state.client
        limits.check("join", client, GROUP, 300, "Too many attempts. Wait a few minutes and try again.")
        guesses = [("pin", client), ("pin-invitation", body.token[:16])] if body.pin else []
        if guesses:
            # Slows down PIN guessing per address and, against distributed attempts, per invitation.
            message = "Too many wrong PINs. Try again in a few minutes."
            limits.check(*guesses[0], 6, 900, message)
            limits.check(*guesses[1], 40, 3600, message)
        try:
            person, token, csrf = core.participants.join(
                body.token,
                body.name,
                body.pin,
                body.notice_sha256 or "",
                request.headers.get("user-agent", ""),
            )
        except PinRequired:
            guesses = []
            raise
        finally:
            # Only wrong PINs count, so that a group behind one address can join together.
            for guess in guesses:
                limits.refund(*guess)
        response.set_cookie(
            cookie_name(request),
            token,
            max_age=core.settings.current.privacy.session_days * 86_400,
            httponly=True,
            secure=request.state.https,
            samesite="strict",
            path="/",
        )
        return {"status": person["status"], "csrf": csrf}

    # -- profile and consent ---------------------------------------------------------------------

    @routes.get("/me")
    def me(person: Person, request: Request) -> dict[str, Any]:
        policy = core.events.policy(person["event_id"])
        event = event_card(person["event_id"])
        references = core.db.all(
            "SELECT id, source, quality, created_at, file IS NOT NULL AS has_image FROM reference_images WHERE participant_id = ?",
            (person["id"],),
        )
        return {
            "id": person["id"],
            "name": person["display_name"],
            "status": person["status"],
            "registration": person["registration"],
            "match_state": person["match_state"],
            "face_consent": core.participants.has_face_consent(person["id"]),
            "references": references,
            "csrf": request.state.session["csrf_token"],
            "event": event,
            "notice": core.participants.notice(person["event_id"]),
            "features": {
                "face_matching": policy.face_matching,
                "contributions": policy.contributions,
                "contribution_approval": policy.contribution_approval,
                "max_file_bytes": policy.max_file_mb * 1_000_000,
                "quota_bytes": policy.participant_quota_mb * 1_000_000,
                "downloads": policy.downloads,
                "original_downloads": policy.original_downloads,
                "strip_metadata": policy.strip_metadata,
                "video_interval_ms": core.settings.current.processing.video_interval_ms,
            },
        }

    @routes.get("/cover")
    def cover(person: Person) -> Response:
        return cover_response(person["event_id"])

    @routes.post("/consent")
    def consent(body: ConsentBody, person: Person) -> dict[str, Any]:
        updated = core.participants.set_face_consent(person["id"], body.granted, body.notice_sha256)
        return {"registration": updated["registration"]}

    @routes.delete("/consent")
    def withdraw(person: Person) -> dict[str, Any]:
        core.participants.withdraw_consent(person["id"])
        return {"registration": "manual"}

    @routes.post("/references")
    async def add_reference(
        request: Request,
        person: Person,
        x_source: Annotated[Literal["camera", "upload"], Header()] = "upload",
    ) -> dict[str, Any]:
        limits.check(
            "reference", person["id"], 12, 600, "Too many photos in a short time. Wait a few minutes."
        )
        folder = core.paths.uploads / person["event_id"]
        await run_in_threadpool(folder.mkdir, parents=True, exist_ok=True)
        await run_in_threadpool(ensure_space, folder, REFERENCE_LIMIT)
        name = Path(request.headers.get("x-filename", "photo.jpg")).suffix.lower()[:6] or ".jpg"
        with tempfile.NamedTemporaryFile(
            dir=folder, prefix="reference-", suffix=name, delete=False
        ) as handle:
            path = Path(handle.name)
            try:
                total = 0
                async for chunk in request.stream():
                    total += len(chunk)
                    if total > REFERENCE_LIMIT:
                        raise MementoError(
                            "This photo is too large. Use one below 25 MB.", code="too_large", status=413
                        )
                    handle.write(chunk)
                handle.close()
                return await run_in_threadpool(core.participants.add_reference, person["id"], path, x_source)
            finally:
                handle.close()
                # The uploaded picture itself is never kept.
                await run_in_threadpool(unlink_quietly, path)

    @routes.get("/references/{reference_id}")
    def reference(reference_id: AssetId, person: Person) -> Response:
        return Response(
            core.participants.reference_image(reference_id, person["id"]),
            media_type="image/webp",
            headers={"cache-control": "no-store"},
        )

    @routes.delete("/references/{reference_id}")
    def remove_reference(reference_id: AssetId, person: Person) -> dict[str, bool]:
        core.participants.remove_reference(person["id"], reference_id)
        return {"ok": True}

    @routes.post("/device-link")
    def device_link(person: Active, request: Request) -> dict[str, Any]:
        limits.check("device", person["id"], 6, 900)
        invitation = core.participants.device_link(person["id"])
        origin = ("https://" if request.state.https else "http://") + request.headers.get("host", "")
        url = f"{origin}/join#{invitation['token']}"
        return {
            "url": url,
            "expires_at": invitation["expires_at"],
            "qr": segno.make(url, error="m", micro=False).svg_data_uri(
                scale=8, border=3, dark="#111", light="#fff"
            ),
        }

    @routes.post("/sign-out")
    def sign_out(person: Person, request: Request, response: Response) -> dict[str, bool]:
        core.participants.sign_out(request.state.session["id"])
        response.delete_cookie(cookie_name(request), path="/")
        return {"ok": True}

    @routes.delete("/me")
    def delete_me(
        person: Person, request: Request, response: Response, uploads: bool = False
    ) -> dict[str, bool]:
        core.participants.delete(person["id"], actor="participant", delete_uploads=uploads)
        response.delete_cookie(cookie_name(request), path="/")
        return {"ok": True}

    # -- gallery ---------------------------------------------------------------------------------

    Filters = Annotated[dict[str, Any], Depends(_filter)]

    @routes.get("/gallery")
    def overview(person: Active) -> dict[str, Any]:
        return core.gallery.overview(person)

    @routes.get("/gallery/layout")
    def layout(person: Active, f: Filters) -> dict[str, Any]:
        return core.gallery.layout(person, f)

    @routes.get("/gallery/items")
    def items(
        person: Active,
        f: Filters,
        offset: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=500)] = 200,
    ) -> list[Row]:
        return core.gallery.page(person, f, offset, limit)

    @routes.get("/gallery/ids")
    def ids(person: Active, f: Filters) -> list[str]:
        return core.gallery.ids(person, f)

    @routes.post("/gallery/totals")
    def totals(body: IdsBody, person: Active) -> Row:
        return core.gallery.totals(person, body.ids)

    @routes.get("/items/{asset_id}")
    def item(asset_id: AssetId, person: Active) -> Row:
        return core.gallery.item(person, asset_id)

    @routes.put("/items/{asset_id}/favorite")
    def favorite(asset_id: AssetId, person: Active) -> dict[str, bool]:
        core.gallery.set_favorite(person, asset_id, True)
        return {"favorite": True}

    @routes.delete("/items/{asset_id}/favorite")
    def unfavorite(asset_id: AssetId, person: Active) -> dict[str, bool]:
        core.gallery.set_favorite(person, asset_id, False)
        return {"favorite": False}

    # -- downloads -------------------------------------------------------------------------------

    @routes.get("/downloads")
    def downloads(person: Active) -> list[Row]:
        return core.downloads.list(person)

    @routes.post("/downloads")
    def request_download(body: DownloadBody, person: Active) -> Row:
        limits.check("download", person["id"], 20, 3600)
        return core.downloads.request_zip(person, body.ids, body.variant)

    @routes.post("/clips")
    def request_clip(body: ClipBody, person: Active) -> Row:
        limits.check("download", person["id"], 20, 3600)
        return core.downloads.request_clip(person, body.asset_id, body.start_ms, body.end_ms)

    @routes.delete("/downloads/{download_id}")
    def remove_download(download_id: AssetId, person: Active) -> dict[str, bool]:
        core.downloads.remove(person, download_id)
        return {"ok": True}

    # -- uploads ---------------------------------------------------------------------------------

    @routes.get("/uploads")
    def uploads(person: Active) -> dict[str, Any]:
        return {"items": core.uploads.list(person), "used_bytes": core.uploads.used_bytes(person["id"])}

    @routes.post("/uploads")
    def create_upload(body: UploadBody, person: Active) -> Row:
        limits.check("upload", person["id"], 1200, 3600)
        return core.uploads.create(person, body.filename, body.size, body.last_modified)

    @routes.get("/uploads/{upload_id}")
    def upload(upload_id: AssetId, person: Active) -> Row:
        return core.uploads.get(person, upload_id)

    @api.put("/api/uploads/{upload_id}")
    async def append(
        upload_id: AssetId, request: Request, offset: Annotated[int, Query(ge=0)], person: Active
    ) -> Row:
        return await core.uploads.append(person, upload_id, offset, request.stream())

    @routes.post("/uploads/{upload_id}/finish")
    def finish(upload_id: AssetId, person: Active) -> Row:
        return core.uploads.finish(person, upload_id)

    @routes.delete("/uploads/{upload_id}")
    def cancel(upload_id: AssetId, person: Active) -> dict[str, bool]:
        core.uploads.cancel(person, upload_id)
        return {"ok": True}

    api.include_router(routes)

    # -- media -----------------------------------------------------------------------------------

    traffic = core.hosting.traffic

    @api.get("/media/{asset_id}/thumb")
    def thumb(asset_id: AssetId, person: Active) -> Response:
        core.gallery.authorize(person, asset_id)
        found = core.library.rendition(asset_id, "thumb")
        if not found:
            raise NotFound("The preview is not ready yet.")
        return MediaResponse(found[0], "image/webp", cache_seconds=600, traffic=traffic)

    @api.get("/media/{asset_id}/preview")
    def preview(asset_id: AssetId, person: Active) -> Response:
        core.gallery.authorize(person, asset_id)
        found = core.library.rendition(asset_id, "preview")
        if not found:
            raise NotFound("The preview is not ready yet.")
        return MediaResponse(found[0], "image/webp", cache_seconds=600, traffic=traffic)

    @api.get("/media/{asset_id}/video")
    def stream(asset_id: AssetId, person: Active) -> Response:
        asset = core.gallery.authorize(person, asset_id)
        if asset["kind"] != "video":
            raise NotFound("This item is not a video.")
        proxy = core.library.rendition(asset_id, "proxy")
        if proxy:
            return MediaResponse(proxy[0], "video/mp4", cache_seconds=600, traffic=traffic)
        if core.events.policy(person["event_id"]).strip_metadata:
            raise MementoError("This video is still being prepared.", code="preparing", status=425)
        return MediaResponse(
            core.library.resolve(asset_id), asset["mime"], cache_seconds=600, traffic=traffic
        )

    @api.get("/media/{asset_id}/download")
    def download(
        asset_id: AssetId, person: Active, variant: Literal["original", "optimized"] = "original"
    ) -> Response:
        core.downloads.check_allowed(person, variant)
        asset = core.gallery.authorize(person, asset_id)
        policy = core.events.policy(person["event_id"])
        scratch = core.paths.downloads / person["event_id"] / "single"
        scratch.mkdir(parents=True, exist_ok=True)
        cached = scratch / f"{asset_id}{Path(asset['original_name']).suffix.lower()}"
        if variant == "original" and asset["kind"] == "video" and policy.strip_metadata and cached.is_file():
            return MediaResponse(cached, asset["mime"], download_name=asset["original_name"], traffic=traffic)
        content, name = core.downloads.shared_file(asset, variant, policy.strip_metadata, scratch)
        if isinstance(content, bytes):
            traffic.account(len(content))
            return Response(
                content,
                media_type="application/octet-stream",
                headers={
                    "content-disposition": content_disposition(name),
                    "cache-control": "private, no-cache",
                },
            )
        return MediaResponse(content, "application/octet-stream", download_name=name, traffic=traffic)

    @api.get("/media/downloads/{download_id}")
    def download_archive(download_id: AssetId, person: Active) -> Response:
        path, row = core.downloads.open(person, download_id)
        mime = "application/zip" if row["kind"] == "zip" else "video/mp4"
        return MediaResponse(path, mime, download_name=row["filename"], traffic=traffic)

    # -- web app ---------------------------------------------------------------------------------

    dist = core.portal_dist

    @api.get("/{path:path}", include_in_schema=False)
    def web(path: str) -> Response:
        """Static files of the web app; every unknown path returns the app itself."""
        if path.startswith(("api/", "media/")):
            raise NotFound("Not found.")
        if dist is None or not (dist / "index.html").is_file():
            return HTMLResponse("<p>The participant website is not installed.</p>", 503)
        if path:
            target = (dist / path).resolve()
            if dist.resolve() in target.parents and target.is_file():
                mime = _STATIC.get(target.suffix)
                if mime is None:
                    raise NotFound("Not found.")
                return MediaResponse(
                    target, mime, cache_seconds=31_536_000 if path.startswith("assets/") else 0
                )
        return MediaResponse(dist / "index.html", "text/html; charset=utf-8")

    api.add_middleware(Gate, app=core)
    return api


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

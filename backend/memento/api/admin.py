"""Host API used by the desktop app. Bound to 127.0.0.1 and protected by a per-launch bearer token."""

from __future__ import annotations

import hmac
import json
import queue
import shutil
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Literal

import anyio
import psutil
import segno
from fastapi import APIRouter, FastAPI, Query, Request, Response
from fastapi import Path as PathParam
from pydantic import BaseModel, ConfigDict, Field
from starlette.responses import StreamingResponse

from .. import __version__
from ..db import Row
from ..media import formats, video
from ..ml import models as model_store
from ..settings import EventPolicy
from ..util import Forbidden, MementoError, NotFound, free_bytes, now_ms, safe_filename
from .errors import error, install
from .files import MediaResponse

if TYPE_CHECKING:
    from ..app import App

Ids = Annotated[list[str], Field(min_length=1, max_length=200_000)]


class EventBody(BaseModel):
    name: str | None = None
    description: str | None = None
    theme: str | None = None
    location: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    cover_asset_id: str | None = None


class PolicyBody(BaseModel):
    policy: dict[str, Any]
    acknowledged: bool = False


class DeleteEventBody(BaseModel):
    confirm_name: str


class PathBody(BaseModel):
    path: str


class ImportBody(BaseModel):
    paths: list[str]
    mode: Literal["copy", "reference"] = "copy"


class WatchBody(BaseModel):
    path: str
    mode: Literal["copy", "reference"] = "copy"


class AssetQuery(BaseModel):
    # An ignored filter would silently widen what a bulk action applies to.
    model_config = ConfigDict(extra="forbid")

    event_id: str | None = None
    view: Literal[
        "library",
        "trash",
        "contributions",
        "pending",
        "problems",
        "excluded",
        "blurry",
        "featured",
        "best",
        "unclassified",
        "any",
    ] = "library"
    kind: Literal["photo", "video"] | None = None
    category_id: str | None = None
    collection_id: str | None = None
    collection_state: Literal["approved", "suggested", "rejected"] | None = None
    cluster_id: str | None = None
    participant_id: str | None = None
    participant_state: Literal["approved", "pending", "rejected"] | None = None
    contributor_id: str | None = None
    tag_id: str | None = None
    date_from: str | None = None
    date_to: str | None = None
    country: str | None = None
    city: str | None = None
    people: Literal["none", "any", "group"] | None = None
    text: str | None = None
    bounds: list[float] | None = None
    sort: Literal["captured", "captured_asc", "added", "name", "size", "quality"] = "captured"


class PageBody(AssetQuery):
    offset: Annotated[int, Field(ge=0)] = 0
    limit: Annotated[int, Field(ge=1, le=1000)] = 200


class IdsPageBody(AssetQuery):
    offset: Annotated[int, Field(ge=0)] = 0
    limit: Annotated[int, Field(ge=1, le=200_000)] = 200_000


class IdsBody(BaseModel):
    ids: Ids


class AssetEditBody(IdsBody):
    featured: bool | None = None
    excluded: bool | None = None
    hold_override: bool | None = None
    captured_at: str | None = None


class ApprovalBody(IdsBody):
    approved: bool


class TagBody(IdsBody):
    name: str
    remove: bool = False


class CategoryItemsBody(IdsBody):
    category_id: str
    active: bool


class CollectionItemsBody(IdsBody):
    state: Literal["approved", "rejected", "removed"]


class ParticipantItemsBody(IdsBody):
    participant_id: str
    state: Literal["approved", "rejected"]


class SearchBody(BaseModel):
    text: Annotated[str, Field(min_length=1, max_length=200)]
    event_id: str | None = None


class StackBody(BaseModel):
    keep: list[str] | None = None


class MergeBody(BaseModel):
    target: str
    sources: Annotated[list[str], Field(min_length=1, max_length=200)]


class FacesBody(BaseModel):
    face_ids: Annotated[list[str], Field(min_length=1, max_length=5000)]
    target: str | None = None


class PersonStateBody(BaseModel):
    state: Literal["anonymous", "hidden", "opted_out"]


class PairBody(BaseModel):
    a: str
    b: str


class LinkBody(BaseModel):
    participant_id: str
    cluster_id: str
    decision: Literal["approve", "reject", "unlink"]


class ParticipantBody(BaseModel):
    name: str | None = None
    note: str | None = None
    expires_at: int | None = None
    clear_expiry: bool = False


class NewParticipantBody(BaseModel):
    name: str


class StatusBody(BaseModel):
    status: Literal["active", "blocked"]


class InvitationBody(BaseModel):
    kind: Literal["event", "individual"]
    label: str = ""
    pin: str | None = None
    require_approval: bool = True
    max_uses: Annotated[int, Field(ge=1, le=100_000)] | None = None
    expires_at: int | None = None


class CategoryBody(BaseModel):
    name: str | None = None
    prompts: list[str] | None = None
    threshold: float | None = None
    enabled: bool | None = None


class CollectionBody(BaseModel):
    name: str | None = None
    description: str | None = None
    kind: Literal["manual", "smart"] = "manual"
    rules: dict[str, Any] | None = None
    visibility: Literal["private", "shared", "restricted"] | None = None
    auto_publish: bool | None = None
    cover_asset_id: str | None = None
    participants: list[str] | None = None


class JobActionBody(BaseModel):
    action: Literal["pause", "resume", "cancel", "retry", "raise", "lower"]
    ids: list[int] | None = None
    kind: str | None = None
    event_id: str | None = None


class TokenBody(BaseModel):
    token: str | None = None


class BackupBody(BaseModel):
    folder: str
    passphrase: Annotated[str, Field(min_length=8, max_length=200)]
    include_media: bool = True


class RestoreBody(BaseModel):
    path: str
    passphrase: str


FileKey = Annotated[str, PathParam(pattern=r"^[0-9a-f]{32}$")]


def create_admin_app(core: App, token: str, port: int) -> FastAPI:
    api = FastAPI(
        title="Memento host API", version=__version__, docs_url=None, redoc_url=None, openapi_url=None
    )
    install(api)
    expected = f"Bearer {token}".encode()
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    @api.middleware("http")
    async def guard(request: Request, call_next: Any) -> Response:
        """Token and host check: other local programs and web pages cannot use this API."""
        if request.headers.get("host") not in hosts:
            return error(421, "wrong_host", "Wrong host.")
        if not hmac.compare_digest(request.headers.get("authorization", "").encode(), expected):
            return error(401, "unauthorized", "Missing or wrong token.")
        return await call_next(request)

    r = APIRouter(prefix="/api")

    # -- application -----------------------------------------------------------------------------

    @r.get("/status")
    def status() -> dict[str, Any]:
        return {
            "version": __version__,
            "platform": sys.platform,
            "data_folder": str(core.paths.root),
            "library_folder": str(core.paths.library),
            "key_protection": core.keyring.protection,
            "restored": core.restored,
            "ffmpeg": video.tool_version("ffmpeg"),
            "ffprobe": video.tool_version("ffprobe"),
            "free_bytes": free_bytes(core.paths.root),
            "library_free_bytes": free_bytes(core.paths.library),
            "setup_complete": core.settings.current.setup_complete,
            "last_backup": json.loads(core.settings.get_raw("last_backup") or "null"),
        }

    @r.get("/stream")
    async def stream(request: Request) -> StreamingResponse:
        """Change topics as server-sent events; several changes within 300 ms arrive as one message."""
        subscription = core.bus.subscribe()

        async def generate() -> AsyncIterator[str]:
            try:
                yield 'data: ["*"]\n\n'
                quiet = 0.0
                while not core.stopping and not await request.is_disconnected():
                    topics: set[str] = set()
                    while True:
                        try:
                            topics.add(subscription.get_nowait())
                        except queue.Empty:
                            break
                    if topics:
                        quiet = 0.0
                        yield f"data: {json.dumps(sorted(topics))}\n\n"
                    else:
                        quiet += 0.3
                        if quiet >= 15:
                            quiet = 0.0
                            yield ": alive\n\n"
                    await anyio.sleep(0.3)
            finally:
                core.bus.unsubscribe(subscription)

        return StreamingResponse(
            generate(), media_type="text/event-stream", headers={"cache-control": "no-store"}
        )

    @r.get("/capabilities")
    def capabilities() -> dict[str, Any]:
        return core.jobs.pools["interactive"].run("capabilities", {}, timeout=150)

    @r.get("/overview")
    def overview(event_id: str | None = None) -> dict[str, Any]:
        scope = (event_id, event_id)
        assets = core.db.one(
            "SELECT COALESCE(SUM(kind = 'photo'), 0) AS photos, COALESCE(SUM(kind = 'video'), 0) AS videos, "
            "COALESCE(SUM(status = 'ready'), 0) AS ready, COALESCE(SUM(status = 'error'), 0) AS errors, "
            "COALESCE(SUM(missing), 0) AS missing, COALESCE(SUM(approval = 'pending'), 0) AS waiting_uploads "
            "FROM assets WHERE trashed_at IS NULL AND (? IS NULL OR event_id = ?)",
            scope,
        )
        people = core.db.one(
            "SELECT COALESCE(SUM(status = 'active'), 0) AS active, COALESCE(SUM(status = 'pending'), 0) AS pending "
            "FROM participants WHERE ? IS NULL OR event_id = ?",
            scope,
        )
        storage = core.db.one(
            "SELECT COALESCE(SUM(CASE WHEN f.storage = 'managed' THEN a.size END), 0) AS managed, "
            "COALESCE(SUM(CASE WHEN f.storage = 'referenced' THEN a.size END), 0) AS referenced "
            "FROM assets a JOIN asset_files f ON f.asset_id = a.id WHERE ? IS NULL OR a.event_id = ?",
            scope,
        )
        assert storage is not None
        storage["previews"] = core.db.value(
            "SELECT COALESCE(SUM(r.size), 0) FROM renditions r JOIN assets a ON a.id = r.asset_id WHERE ? IS NULL OR a.event_id = ?",
            scope,
        )
        storage["models"] = sum(p.stat().st_size for p in core.paths.models.glob("*") if p.is_file())
        storage["free"] = free_bytes(core.paths.library)
        return {
            "assets": assets,
            "participants": people,
            "clusters": core.db.value(
                "SELECT COUNT(*) FROM clusters WHERE state = 'anonymous' AND (? IS NULL OR event_id = ?)",
                scope,
            ),
            "review": {
                "links": core.db.value(
                    "SELECT COUNT(DISTINCT pc.participant_id) FROM participant_clusters pc JOIN participants p ON p.id = pc.participant_id "
                    "WHERE pc.state = 'pending' AND (? IS NULL OR p.event_id = ?)",
                    scope,
                ),
                "suggestions": core.db.value(
                    "SELECT COUNT(*) FROM collection_assets ca JOIN collections c ON c.id = ca.collection_id JOIN assets a ON a.id = ca.asset_id "
                    "WHERE ca.state = 'suggested' AND a.trashed_at IS NULL AND (? IS NULL OR c.event_id = ?)",
                    scope,
                ),
            },
            "storage": storage,
            "jobs": core.jobs.summary(),
            "hosting": {
                k: v
                for k, v in core.hosting.status().items()
                if k in ("running", "mode", "url", "ready", "traffic")
            },
            "activity": core.audit.list(event_id=event_id, limit=12),
        }

    @r.get("/settings")
    def settings() -> dict[str, Any]:
        return core.settings.current.model_dump()

    @r.patch("/settings")
    def update_settings(patch: dict[str, Any]) -> dict[str, Any]:
        before = core.settings.current
        new_library = patch.get("library", {}).get("path", before.library.path)
        if new_library != before.library.path:
            if core.db.value("SELECT 1 FROM asset_files WHERE storage = 'managed' LIMIT 1"):
                raise MementoError(
                    "The library folder can only be changed while it is empty. Use a backup to move a library."
                )
            if new_library:
                folder = core.folder(new_library)
                try:
                    folder.mkdir(parents=True, exist_ok=True)
                    probe = folder / ".memento-write-test"
                    probe.write_bytes(b"")
                    probe.unlink()
                except OSError as exc:
                    raise MementoError("Memento cannot write to this folder. Choose another one.") from exc
        after = core.settings.patch(patch)
        core.paths.library_override = Path(after.library.path) if after.library.path else None
        if after.processing != before.processing:
            core.jobs.reconfigure()
            if after.processing.faces and not before.processing.faces:
                core.library.requeue_analysis(None, "faces")
            if after.processing.scenes and not before.processing.scenes:
                core.library.requeue_analysis(None, "scenes")
        if after.hosting.bandwidth_mbps != before.hosting.bandwidth_mbps:
            core.hosting.traffic.set_limit(after.hosting.bandwidth_mbps)
        core.bus.publish("settings", "jobs", "hosting")
        return after.model_dump()

    @r.get("/models")
    def models() -> list[dict[str, Any]]:
        active = {
            json.loads(j["payload"])["pack"]: j
            for j in core.db.all("SELECT * FROM jobs WHERE kind = 'models' ORDER BY id")
        }
        running = {j["id"]: j for j in core.jobs.running()}
        packs = core.models.status()
        for pack in packs:
            job = active.get(pack["key"])
            pack["job"] = (
                {
                    "id": job["id"],
                    "state": job["state"],
                    "error": job["error"],
                    "progress": running.get(job["id"], {}).get("progress"),
                }
                if job and not pack["installed"]
                else None
            )
        return packs

    @r.post("/models/{pack}/install")
    def install_models(pack: str) -> dict[str, Any]:
        if pack not in {p.key for p in model_store.PACKS}:
            raise NotFound("Unknown model pack.")
        job = core.jobs.add("models", payload={"pack": pack}, dedupe=f"models:{pack}")
        return {"job": job}

    @r.post("/models/import")
    def import_models(body: PathBody) -> dict[str, Any]:
        found = core.models.import_folder(core.folder(body.path))
        if not found:
            raise MementoError("The folder contains no matching model files.")
        for key in ("faces", "scenes"):
            if core.models.has(key):
                core.library.requeue_analysis(None, key)  # type: ignore[arg-type]
        core.bus.publish("models")
        return {"imported": found}

    @r.get("/folders")
    def folders(
        path: str | None = None, files: Literal["none", "media", "backup"] = "none"
    ) -> dict[str, Any]:
        """Contents of the folders shared with a container. The desktop app uses the dialogs of the system."""
        if path is None:
            found = core.folders or []
            return {
                "path": None,
                "parent": None,
                "folders": [str(f) for f in found if f.is_dir()],
                "files": [],
            }
        if core.folders is None:
            raise Forbidden("Only available in a container.")
        folder = core.folder(path)
        inner, shown = [], []
        try:
            for item in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
                if item.name.startswith("."):
                    continue
                if item.is_dir():
                    inner.append(str(item))
                elif (files == "media" and formats.lookup(item.name)) or (
                    files == "backup" and item.suffix == ".memento"
                ):
                    shown.append(str(item))
        except OSError as exc:
            raise MementoError("This folder cannot be read.") from exc
        return {
            "path": str(folder),
            "parent": None if folder in core.folders else str(folder.parent),
            "folders": inner[:2000],
            "files": shown[:2000],
        }

    @r.get("/volumes")
    def volumes() -> list[dict[str, Any]]:
        """External drives and memory cards; a DCIM folder marks camera media."""
        out: list[dict[str, Any]] = []
        if core.folders is not None:
            return out
        for part in psutil.disk_partitions(all=False):
            mount = Path(part.mountpoint)
            external = "removable" in part.opts or any(
                str(mount).startswith(p) for p in ("/media/", "/run/media/", "/Volumes/", "/mnt/")
            )
            if not external:
                continue
            try:
                usage = shutil.disk_usage(mount)
                camera = (mount / "DCIM").is_dir()
            except OSError:
                continue
            out.append(
                {
                    "path": str(mount / "DCIM" if camera else mount),
                    "name": mount.name or str(mount),
                    "camera": camera,
                    "total": usage.total,
                    "used": usage.used,
                }
            )
        return out

    # -- events ----------------------------------------------------------------------------------

    @r.get("/events")
    def events() -> list[Row]:
        return core.events.list()

    @r.post("/events")
    def create_event(body: EventBody) -> dict[str, Any]:
        return {"id": core.events.create(body.model_dump(exclude_none=True))["id"]}

    @r.patch("/events/{event_id}")
    def update_event(event_id: str, body: EventBody) -> dict[str, bool]:
        core.events.update(event_id, body.model_dump(exclude_unset=True))
        return {"ok": True}

    @r.patch("/events/{event_id}/policy")
    def update_policy(event_id: str, body: PolicyBody) -> dict[str, Any]:
        return core.events.set_policy(event_id, body.policy, acknowledged=body.acknowledged).model_dump()

    @r.get("/policy-defaults")
    def policy_defaults() -> dict[str, Any]:
        return EventPolicy().model_dump()

    @r.get("/events/{event_id}/details")
    def event_details(event_id: str) -> dict[str, Any]:
        event = core.events.get(event_id)
        return {
            "storage": core.events.storage(event_id),
            "cover_suggestions": core.events.cover_suggestions(event_id),
            "biometrics_due": core.housekeeping.deadline(event),
            "biometrics_purged_at": event["biometrics_purged_at"],
            "faces": core.db.value("SELECT COUNT(*) FROM faces WHERE event_id = ?", (event_id,)),
        }

    @r.post("/events/{event_id}/archive")
    def archive(event_id: str) -> dict[str, bool]:
        core.events.set_archived(event_id, True)
        return {"ok": True}

    @r.post("/events/{event_id}/restore")
    def unarchive(event_id: str) -> dict[str, bool]:
        core.events.set_archived(event_id, False)
        return {"ok": True}

    @r.post("/events/{event_id}/export")
    def export(event_id: str, body: PathBody) -> dict[str, Any]:
        destination = core.folder(body.path)
        if not destination.is_dir():
            raise MementoError("Choose an existing folder.")
        core.events.get(event_id)
        job = core.jobs.add(
            "export",
            event_id=event_id,
            payload={"destination": str(destination)},
            max_attempts=1,
            dedupe=f"export:{event_id}",
        )
        return {"job": job}

    @r.post("/events/{event_id}/jobs-paused")
    def pause_event(event_id: str, paused: bool) -> dict[str, bool]:
        core.db.update("events", event_id, {"jobs_paused": int(paused)})
        core.bus.publish("events", "jobs")
        return {"ok": True}

    @r.delete("/events/{event_id}/biometrics")
    def purge_biometrics(event_id: str) -> dict[str, int]:
        core.events.get(event_id)
        return {"faces": core.people.purge_biometrics(event_id, reason="requested by the host")}

    @r.delete("/events/{event_id}")
    def delete_event(event_id: str, body: DeleteEventBody) -> dict[str, bool]:
        core.events.delete(event_id, body.confirm_name)
        return {"ok": True}

    # -- imports ---------------------------------------------------------------------------------

    @r.post("/events/{event_id}/imports")
    def start_import(event_id: str, body: ImportBody) -> dict[str, str]:
        return {"id": core.library.start_import(event_id, body.paths, body.mode)}

    @r.get("/events/{event_id}/files/{key}")
    def sent_bytes(event_id: str, key: FileKey) -> dict[str, int]:
        return {"received": core.uploads.host_received(event_id, key)}

    @r.put("/events/{event_id}/files/{key}")
    async def send_file(
        event_id: str,
        key: FileKey,
        request: Request,
        name: Annotated[str, Query(max_length=300)],
        size: Annotated[int, Query(gt=0)],
        offset: Annotated[int, Query(ge=0)],
        modified: int | None = None,
    ) -> dict[str, Any]:
        """Media the host sends from a browser, in pieces. The answer to the last piece says what became of it."""
        return await core.uploads.host_append(event_id, key, name, size, modified, offset, request.stream())

    @r.get("/imports")
    def imports(event_id: str | None = None) -> list[Row]:
        return core.library.imports(event_id)

    @r.get("/imports/{import_id}/issues")
    def import_issues(import_id: str) -> list[Row]:
        return core.db.all(
            "SELECT path, reason FROM import_issues WHERE import_id = ? ORDER BY id LIMIT 2000", (import_id,)
        )

    @r.get("/watches")
    def watches(event_id: str | None = None) -> list[Row]:
        return core.housekeeping.watches(event_id)

    @r.post("/events/{event_id}/watches")
    def add_watch(event_id: str, body: WatchBody) -> dict[str, str]:
        return {"id": core.housekeeping.add_watch(event_id, body.path, body.mode)}

    @r.delete("/watches/{watch_id}")
    def remove_watch(watch_id: str) -> dict[str, bool]:
        core.housekeeping.remove_watch(watch_id)
        return {"ok": True}

    # -- media -----------------------------------------------------------------------------------

    @r.post("/assets/query")
    def page(body: PageBody) -> list[Row]:
        return core.library.page(body.model_dump(), body.offset, body.limit)

    @r.post("/assets/layout")
    def layout(body: AssetQuery) -> dict[str, Any]:
        return core.library.layout(body.model_dump())

    @r.post("/assets/ids")
    def ids(body: IdsPageBody) -> list[str]:
        return core.library.ids(body.model_dump(), body.offset, body.limit)

    @r.post("/assets/totals")
    def totals(body: AssetQuery) -> Row:
        return core.library.totals(body.model_dump())

    @r.post("/assets/map")
    def map_points(body: AssetQuery) -> list[list[Any]]:
        return core.library.map_points(body.model_dump())

    @r.get("/assets/facets")
    def facets(event_id: str | None = None) -> Row:
        return core.library.facets(event_id)

    @r.patch("/assets")
    def edit(body: AssetEditBody) -> dict[str, int]:
        return {"count": core.library.update_many(body.ids, body.model_dump(exclude={"ids"}))}

    @r.post("/assets/trash")
    def trash(body: IdsBody) -> dict[str, int]:
        return {"count": core.library.trash(body.ids)}

    @r.post("/assets/restore")
    def restore(body: IdsBody) -> dict[str, int]:
        return {"count": core.library.trash(body.ids, restore=True)}

    @r.post("/assets/purge")
    def purge(body: IdsBody) -> dict[str, int]:
        return {"count": core.library.purge(body.ids)}

    @r.post("/assets/approval")
    def approval(body: ApprovalBody) -> dict[str, int]:
        return {"count": core.library.set_approval(body.ids, body.approved)}

    @r.post("/assets/tags")
    def tags(body: TagBody) -> dict[str, bool]:
        core.library.tag(body.ids, body.name, body.remove)
        return {"ok": True}

    @r.post("/assets/categories")
    def asset_categories(body: CategoryItemsBody) -> dict[str, int]:
        return {"count": core.categories.set_for_assets(body.ids, body.category_id, body.active)}

    @r.post("/assets/participants")
    def asset_participants(body: ParticipantItemsBody) -> dict[str, int]:
        return {"count": core.people.decide_items(body.participant_id, body.ids, body.state)}

    @r.post("/assets/reanalyse")
    def reanalyse(body: IdsBody) -> dict[str, int]:
        """Run every step again for the chosen items, for example after a damaged file was replaced."""
        count = 0
        for asset_id in body.ids:
            asset = core.library.get(asset_id)
            core.db.execute("DELETE FROM analysis_state WHERE asset_id = ?", (asset_id,))
            core.db.execute("DELETE FROM renditions WHERE asset_id = ? AND kind = 'proxy'", (asset_id,))
            count += core.jobs.add_for_asset("metadata", asset, priority=55) is not None
        return {"count": count}

    @r.post("/assets/check-files")
    def check_files(event_id: str | None = None) -> Row:
        return core.library.check_files(event_id)

    @r.get("/assets/{asset_id}")
    def asset(asset_id: str) -> Row:
        return core.library.detail(asset_id)

    @r.post("/search")
    def search(body: SearchBody) -> list[Row]:
        found = core.search.query(body.text, body.event_id)
        order = {f["id"]: f["similarity"] for f in found}
        if not order:
            return []
        rows = core.library.page({"view": "library", "ids": list(order)}, 0, len(order))
        for row in rows:
            row["similarity"] = order[row["id"]]
        return sorted(rows, key=lambda x: x["similarity"], reverse=True)

    @r.get("/stacks")
    def stacks(
        event_id: str | None = None,
        kind: Literal["duplicate", "burst"] | None = None,
        offset: int = 0,
        limit: int = 30,
    ) -> Row:
        return core.library.stacks(event_id, kind, offset, min(limit, 100))

    @r.post("/stacks/{stack_id}/resolve")
    def resolve(stack_id: str, body: StackBody) -> dict[str, int]:
        return {"trashed": core.library.resolve_stack(stack_id, body.keep)}

    # -- people ----------------------------------------------------------------------------------

    @r.get("/people")
    def people(event_id: str, state: str = "anonymous", offset: int = 0, limit: int = 200) -> Row:
        return core.people.list(event_id, state=state, offset=offset, limit=min(limit, 500))

    @r.get("/people/unassigned")
    def unassigned(event_id: str, offset: int = 0, limit: int = 200) -> Row:
        return core.people.unassigned(event_id, offset, min(limit, 500))

    @r.get("/people/suggestions")
    def suggestions(event_id: str) -> list[Row]:
        return core.people.merge_suggestions(event_id)

    @r.get("/people/review")
    def review(event_id: str | None = None) -> Row:
        return core.people.review_queue(event_id)

    @r.get("/people/{cluster_id}")
    def person(cluster_id: str) -> Row:
        return core.people.detail(cluster_id)

    @r.get("/people/{cluster_id}/faces")
    def faces(
        cluster_id: str,
        offset: int = 0,
        limit: int = 200,
        order: Literal["similarity", "doubtful"] = "similarity",
    ) -> Row:
        return core.people.faces(cluster_id, offset, min(limit, 500), order)

    @r.post("/people/merge")
    def merge(body: MergeBody) -> dict[str, str]:
        return {"id": core.people.merge(body.target, body.sources)["id"]}

    @r.post("/people/distinct")
    def distinct(body: PairBody) -> dict[str, bool]:
        core.people.mark_distinct(body.a, body.b)
        return {"ok": True}

    @r.post("/people/move-faces")
    def move_faces(body: FacesBody) -> dict[str, str]:
        return {"id": core.people.move_faces(body.face_ids, body.target)}

    @r.post("/people/ignore-faces")
    def ignore_faces(body: FacesBody) -> dict[str, bool]:
        core.people.ignore_faces(body.face_ids)
        return {"ok": True}

    @r.post("/people/regroup")
    def regroup(event_id: str) -> dict[str, Any]:
        core.events.get(event_id)
        return {"job": core.jobs.add("grouping", event_id=event_id, payload={"rebuild": True}, priority=30)}

    @r.post("/people/links")
    def link(body: LinkBody) -> dict[str, bool]:
        if body.decision == "unlink":
            core.people.unlink(body.participant_id, body.cluster_id)
        else:
            core.people.decide_link(body.participant_id, body.cluster_id, body.decision == "approve")
        return {"ok": True}

    @r.post("/people/{cluster_id}/state")
    def person_state(cluster_id: str, body: PersonStateBody) -> dict[str, bool]:
        core.people.set_state(cluster_id, body.state)
        return {"ok": True}

    @r.post("/people/{cluster_id}/cover")
    def person_cover(cluster_id: str, face_id: str) -> dict[str, bool]:
        core.people.set_cover(cluster_id, face_id)
        return {"ok": True}

    # -- participants ----------------------------------------------------------------------------

    @r.get("/participants")
    def participants(event_id: str | None = None) -> list[Row]:
        return core.participants.list(event_id)

    @r.post("/events/{event_id}/participants")
    def add_participant(event_id: str, body: NewParticipantBody) -> dict[str, str]:
        return {"id": core.participants.add_manual(event_id, body.name)["id"]}

    @r.get("/participants/{participant_id}")
    def participant(participant_id: str) -> Row:
        return core.participants.detail(participant_id)

    @r.patch("/participants/{participant_id}")
    def edit_participant(participant_id: str, body: ParticipantBody) -> dict[str, bool]:
        expiry: dict[str, Any] = {}
        if body.clear_expiry:
            expiry = {"expires_at": None}
        elif body.expires_at is not None:
            expiry = {"expires_at": body.expires_at}
        core.participants.update(participant_id, name=body.name, note=body.note, **expiry)
        return {"ok": True}

    @r.post("/participants/{participant_id}/status")
    def participant_status(participant_id: str, body: StatusBody) -> dict[str, bool]:
        core.participants.set_status(participant_id, body.status)
        return {"ok": True}

    @r.post("/participants/{participant_id}/sign-out")
    def sign_out(participant_id: str) -> dict[str, int]:
        return {"devices": core.participants.revoke_sessions(participant_id)}

    @r.post("/participants/{participant_id}/device-link")
    def device_link(participant_id: str) -> Row:
        invitation = core.participants.device_link(participant_id)
        return {
            "id": invitation["id"],
            "url": core.hosting.link(invitation["token"]),
            "expires_at": invitation["expires_at"],
        }

    @r.post("/participants/{participant_id}/withdraw-consent")
    def withdraw(participant_id: str) -> dict[str, int]:
        return {"faces": core.participants.withdraw_consent(participant_id, actor="host")}

    @r.delete("/participants/{participant_id}")
    def delete_participant(participant_id: str, uploads: bool = False) -> dict[str, bool]:
        core.participants.delete(participant_id, delete_uploads=uploads)
        return {"ok": True}

    @r.get("/events/{event_id}/invitations")
    def invitations(event_id: str) -> list[Row]:
        rows = core.participants.invitations(event_id)
        for row in rows:
            row["url"] = (
                core.hosting.link(row["token"]) if row["token"] and row["state"] == "active" else None
            )
            del row["token"]
        return rows

    @r.post("/events/{event_id}/invitations")
    def create_invitation(event_id: str, body: InvitationBody) -> dict[str, Any]:
        row = core.participants.create_invitation(event_id, **body.model_dump())
        return {"id": row["id"], "url": core.hosting.link(row["token"])}

    @r.delete("/invitations/{invitation_id}")
    def revoke_invitation(invitation_id: str) -> dict[str, bool]:
        core.participants.revoke_invitation(invitation_id)
        return {"ok": True}

    @r.get("/invitations/{invitation_id}/qr")
    def qr(invitation_id: str, kind: Literal["svg", "png"] = "svg") -> Response:
        invitation = core.participants.invitation(invitation_id)
        url = core.hosting.link(invitation["token"]) if invitation["token"] else None
        if not url:
            raise MementoError("Set up sharing first, so that the link has an address.")
        import io

        code = segno.make(url, error="m", micro=False)
        buffer = io.BytesIO()
        if kind == "png":
            code.save(buffer, kind="png", scale=16, border=4)
            return Response(buffer.getvalue(), media_type="image/png")
        code.save(
            buffer,
            kind="svg",
            border=2,
            xmldecl=False,
            svgclass=None,
            lineclass=None,
            omitsize=True,
            dark="#000",
            light="#fff",
        )
        return Response(buffer.getvalue(), media_type="image/svg+xml", headers={"cache-control": "no-store"})

    # -- categories and collections --------------------------------------------------------------

    @r.get("/categories")
    def categories() -> list[Row]:
        return core.categories.list()

    @r.post("/categories")
    def create_category(body: CategoryBody) -> dict[str, str]:
        return {"id": core.categories.create(body.name or "", body.prompts or [])["id"]}

    @r.patch("/categories/{category_id}")
    def update_category(category_id: str, body: CategoryBody) -> dict[str, bool]:
        core.categories.update(category_id, body.model_dump(exclude_unset=True))
        return {"ok": True}

    @r.delete("/categories/{category_id}")
    def delete_category(category_id: str) -> dict[str, bool]:
        core.categories.delete(category_id)
        return {"ok": True}

    @r.get("/collections")
    def collections(event_id: str | None = None) -> list[Row]:
        return core.collections.list(event_id)

    @r.post("/events/{event_id}/collections")
    def create_collection(event_id: str, body: CollectionBody) -> dict[str, str]:
        row = core.collections.create(
            event_id, body.name or "", body.kind, body.rules, body.description or ""
        )
        return {"id": row["id"]}

    @r.patch("/collections/{collection_id}")
    def update_collection(collection_id: str, body: CollectionBody) -> dict[str, bool]:
        core.collections.update(collection_id, body.model_dump(exclude_unset=True, exclude={"kind"}))
        return {"ok": True}

    @r.delete("/collections/{collection_id}")
    def delete_collection(collection_id: str) -> dict[str, bool]:
        core.collections.delete(collection_id)
        return {"ok": True}

    @r.post("/collections/{collection_id}/items")
    def collection_items(collection_id: str, body: CollectionItemsBody) -> dict[str, int]:
        return {"count": core.collections.set_items(collection_id, body.ids, body.state)}

    @r.post("/collections/{collection_id}/approve-all")
    def approve_all(collection_id: str) -> dict[str, int]:
        return {"count": core.collections.approve_suggestions(collection_id)}

    # -- jobs ------------------------------------------------------------------------------------

    @r.get("/jobs")
    def jobs(
        state: Literal["open", "failed", "done"] = "open",
        kind: str | None = None,
        event_id: str | None = None,
        offset: int = 0,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
    ) -> dict[str, Any]:
        states = {
            "open": "('queued', 'running', 'paused')",
            "failed": "('failed')",
            "done": "('done', 'cancelled')",
        }[state]
        where = f"j.state IN {states} AND (? IS NULL OR j.kind = ?) AND (? IS NULL OR j.event_id = ?)"
        params = (kind, kind, event_id, event_id)
        order = (
            "(j.state = 'running') DESC, j.priority DESC, j.id" if state == "open" else "j.finished_at DESC"
        )
        rows = core.db.all(
            "SELECT j.id, j.kind, j.state, j.priority, j.attempts, j.max_attempts, j.message, j.error, j.created_at, j.started_at, "
            "j.finished_at, j.event_id, j.asset_id, e.name AS event_name, a.original_name AS asset_name FROM jobs j "
            "LEFT JOIN events e ON e.id = j.event_id LEFT JOIN assets a ON a.id = j.asset_id "
            f"WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?",
            (*params, limit, offset),
        )
        running = {j["id"]: j for j in core.jobs.running()}
        for row in rows:
            live = running.get(row["id"])
            row["progress"] = live["progress"] if live else None
            row["message"] = (live["message"] if live else None) or row["message"]
        return {
            "total": core.db.value(f"SELECT COUNT(*) FROM jobs j WHERE {where}", params),
            "jobs": rows,
            "summary": core.jobs.summary(),
        }

    @r.post("/jobs/action")
    def job_action(body: JobActionBody) -> dict[str, int]:
        scope: dict[str, Any] = {"ids": body.ids, "kind": body.kind, "event_id": body.event_id}
        if body.action == "cancel":
            count = core.jobs.cancel(**scope)
        elif body.action == "retry":
            count = core.jobs.retry(**scope)
        elif body.action in ("pause", "resume"):
            count = core.jobs.pause(body.action == "pause", **scope)
        else:
            count = core.jobs.prioritise(10 if body.action == "raise" else -10, **scope)
        return {"count": count}

    @r.post("/jobs/paused")
    def pause_all(paused: bool) -> dict[str, bool]:
        core.settings.patch({"paused": paused})
        core.jobs._wake.set()
        core.bus.publish("jobs", "settings")
        return {"paused": paused}

    @r.delete("/jobs/finished")
    def clear_jobs() -> dict[str, int]:
        return {"count": core.jobs.clear_finished()}

    # -- hosting ---------------------------------------------------------------------------------

    @r.get("/hosting")
    def hosting() -> dict[str, Any]:
        return core.hosting.status()

    @r.post("/hosting/start")
    def start_hosting() -> dict[str, Any]:
        return core.hosting.start()

    @r.post("/hosting/stop")
    def stop_hosting() -> dict[str, Any]:
        return core.hosting.stop()

    @r.get("/hosting/diagnose")
    def diagnose() -> list[dict[str, Any]]:
        return core.hosting.diagnose()

    @r.post("/hosting/tunnel/install")
    def install_tunnel() -> dict[str, bool]:
        core.hosting.tunnel.install()
        core.audit.record("hosting.cloudflared_installed", sensitive=True)
        return {"ok": True}

    @r.put("/hosting/tunnel/token")
    def tunnel_token(body: TokenBody) -> dict[str, bool]:
        core.hosting.set_tunnel_token(body.token)
        core.bus.publish("hosting")
        return {"ok": True}

    # -- audit and backups -----------------------------------------------------------------------

    @r.get("/audit")
    def audit(
        event_id: str | None = None,
        sensitive: bool | None = None,
        actor: Literal["host", "participant", "system"] | None = None,
        before: int | None = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 100,
    ) -> list[Row]:
        return core.audit.list(
            event_id=event_id, sensitive=sensitive, actor=actor, before=before, limit=limit
        )

    @r.get("/backup/estimate")
    def estimate() -> dict[str, int]:
        return core.backups.estimate()

    @r.post("/backup")
    def backup(body: BackupBody) -> dict[str, Any]:
        from datetime import datetime

        folder = core.folder(body.folder)
        if not folder.is_dir():
            raise MementoError("Choose an existing folder.")
        target = folder / safe_filename(f"Memento backup {datetime.now():%Y-%m-%d %H%M}.memento")
        job = core.jobs.add(
            "backup",
            payload={
                "target": str(target),
                "include_media": body.include_media,
                "secret": core.keep_secret(body.passphrase),
            },
            max_attempts=1,
        )
        return {"job": job, "target": str(target)}

    @r.post("/backup/inspect")
    def inspect_backup(body: PathBody) -> dict[str, Any]:
        return core.backups.inspect(core.folder(body.path))

    @r.post("/backup/restore")
    def restore_backup(body: RestoreBody) -> dict[str, bool]:
        core.backups.stage_restore(core.folder(body.path), body.passphrase)
        return {"restart_required": True}

    api.include_router(r)

    # -- files -----------------------------------------------------------------------------------

    @api.get("/media/{asset_id}/{kind}")
    def media(asset_id: str, kind: Literal["thumb", "preview", "video", "original"]) -> Response:
        if kind in ("thumb", "preview"):
            found = core.library.rendition(asset_id, kind)
            if not found:
                raise NotFound("The preview is not ready yet.")
            return MediaResponse(found[0], "image/webp", cache_seconds=3600)
        item = core.library.get(asset_id)
        if kind == "video" and (proxy := core.library.rendition(asset_id, "proxy")):
            return MediaResponse(proxy[0], "video/mp4", cache_seconds=3600)
        return MediaResponse(core.library.resolve(asset_id), item["mime"])

    @api.get("/faces/{face_id}")
    def face(face_id: str) -> Response:
        return Response(
            core.people.crop(face_id),
            media_type="image/webp",
            headers={"cache-control": "private, max-age=600"},
        )

    @api.get("/references/{reference_id}")
    def reference(reference_id: str) -> Response:
        return Response(
            core.participants.reference_image(reference_id),
            media_type="image/webp",
            headers={"cache-control": "no-store"},
        )

    @api.get("/now")
    def clock() -> dict[str, int]:
        return {"now": now_ms()}

    return api

"""What each kind of job does: call a worker, then store the result in one transaction."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Literal

from ..media.geo import nearest_place
from ..ml import models as model_store
from ..ml.clip import CLIP_MODEL
from ..ml.faces import EMBEDDING_MODEL
from ..services.library import MissingFile, walk_media
from ..util import InsufficientSpace, MementoError, NotFound, ensure_space, now_ms
from .queue import Discard, JobContext, handler
from .workers import Cancelled, TaskFailed

MIN_FACE_SCORE = 0.75
#: Version markers in ``analysis_state``; a different marker means the stage has to run again.
FACES_FULL = EMBEDDING_MODEL
FACES_COUNT = "count-only"


def _asset(ctx: JobContext) -> dict:
    asset = ctx.app.library.get(ctx.asset_id)
    if asset["trashed_at"]:
        raise Discard
    return asset


def _faces_version(ctx: JobContext, event_id: str) -> str | None:
    settings = ctx.app.settings.current.processing
    if not settings.faces or not ctx.app.models.has("faces"):
        return None
    return FACES_FULL if ctx.app.events.policy(event_id).face_matching else FACES_COUNT


# -- importing ---------------------------------------------------------------------------------------------


@handler("import")
def run_import(ctx: JobContext) -> None:
    import_id = ctx.payload["import_id"]
    row = ctx.db.one("SELECT * FROM imports WHERE id = ?", (import_id,))
    if row is None:
        raise Discard
    counts = {"found": 0, "added": 0, "duplicates": 0, "skipped": 0, "failed": 0, "bytes": 0}
    ctx.db.execute("DELETE FROM import_issues WHERE import_id = ?", (import_id,))
    ctx.db.update("imports", import_id, {"state": "running", **counts})

    def problem(path: str, reason: str) -> None:
        counts["failed"] += 1
        ctx.db.insert("import_issues", {"import_id": import_id, "path": path, "reason": reason})

    own = frozenset({ctx.app.paths.root.resolve(), ctx.app.paths.library.resolve()})
    paths = [Path(p) for p in json.loads(row["paths"])]
    # A quick count first gives an honest progress bar; it reads names only.
    total = sum(1 for _ in walk_media(paths, lambda *_: None, own))
    ctx.db.update("imports", import_id, {"found": total})
    counts["found"] = total
    saved = time.monotonic()
    state = "done"
    try:
        for index, path in enumerate(walk_media(paths, problem, own)):
            ctx.check()
            ctx.progress((index + 1) / max(1, total), path.name)
            try:
                size = path.stat().st_size
                outcome, _ = ctx.app.library.ingest(
                    row["event_id"], path, mode=row["mode"], source=row["source"], cancelled=ctx.cancel.is_set
                )
            except InterruptedError as exc:
                raise Cancelled from exc
            except InsufficientSpace:
                raise
            except PermissionError:
                problem(str(path), "No permission to read this file.")
                continue
            except (OSError, MementoError) as exc:
                reason = (
                    exc.message
                    if isinstance(exc, MementoError)
                    else (exc.strerror or "The file could not be read.")
                )
                problem(str(path), reason)
                continue
            if outcome == "added":
                counts["added"] += 1
                counts["bytes"] += size
            elif outcome == "duplicate":
                counts["duplicates"] += 1
            elif outcome == "known":
                counts["skipped"] += 1
            else:
                problem(str(path), "The content is damaged or not a supported photo or video.")
            if time.monotonic() - saved > 0.7:
                saved = time.monotonic()
                ctx.db.update("imports", import_id, counts)
                ctx.app.bus.publish("imports", "assets")
    except Cancelled:
        state = "running" if ctx.app.stopping else "cancelled"
        raise
    except BaseException:
        state = "failed"
        raise
    finally:
        done = None if state == "running" else now_ms()
        ctx.db.update("imports", import_id, {**counts, "state": state, "finished_at": done})
        ctx.app.bus.publish("imports", "assets", "events")


# -- per item ----------------------------------------------------------------------------------------------


@handler("metadata")
def run_metadata(ctx: JobContext) -> None:
    asset = _asset(ctx)
    path = ctx.app.library.resolve(asset["id"])
    try:
        meta = ctx.work(
            "media", "metadata", 300, path=str(path), name=asset["original_name"], kind=asset["kind"]
        )
    except TaskFailed as exc:
        ctx.db.update("assets", asset["id"], {"status": "error", "error": exc.message})
        ctx.app.bus.publish("assets")
        raise
    place = None
    if meta.get("latitude") is not None and ctx.app.settings.current.processing.places:
        place = nearest_place(meta["latitude"], meta["longitude"])
    columns = (
        *(
            "orientation",
            "camera_make",
            "camera_model",
            "lens",
            "iso",
            "aperture",
            "exposure",
            "focal_length",
        ),
        *("latitude", "longitude", "altitude", "container", "video_codec", "audio_codec", "pixel_format"),
        *("frame_rate", "bitrate", "rotation"),
    )
    values = {c: meta.get(c) for c in columns}
    if place:
        values["city"], values["country"] = place
    update = {
        "width": meta["width"],
        "height": meta["height"],
        "duration_ms": meta.get("duration_ms"),
        "missing": 0,
        "error": None,
    }
    if meta.get("mime"):
        update["mime"] = meta["mime"]
    if meta.get("captured_at") and asset["captured_source"] != "host":
        update["captured_at"] = meta["captured_at"]
        update["captured_source"] = "exif" if asset["kind"] == "photo" else "container"
    with ctx.db.write() as conn:
        conn.execute("DELETE FROM asset_metadata WHERE asset_id = ?", (asset["id"],))
        ctx.db.insert("asset_metadata", {"asset_id": asset["id"], **values})
        ctx.db.update("assets", asset["id"], update)
        ctx.app.jobs.add_for_asset("renditions", asset)


@handler("renditions")
def run_renditions(ctx: JobContext) -> None:
    asset = _asset(ctx)
    path = ctx.app.library.resolve(asset["id"])
    ensure_space(ctx.app.paths.cache, 8_000_000)
    thumb, thumb_rel = ctx.app.library.rendition_target(asset, "thumb")
    preview, preview_rel = ctx.app.library.rendition_target(asset, "preview")
    try:
        out = ctx.work(
            *("media", "renditions", 600),
            path=str(path),
            name=asset["original_name"],
            kind=asset["kind"],
            thumb=str(thumb),
            preview=str(preview),
        )
    except TaskFailed as exc:
        ctx.db.update("assets", asset["id"], {"status": "error", "error": exc.message})
        ctx.app.bus.publish("assets")
        raise
    stats = out["stats"]
    settings = ctx.app.settings.current.processing
    with ctx.db.write() as conn:
        if not conn.execute("SELECT 1 FROM assets WHERE id = ?", (asset["id"],)).fetchone():
            thumb.unlink(missing_ok=True)
            preview.unlink(missing_ok=True)
            raise Discard
        for kind, relative in (("thumb", thumb_rel), ("preview", preview_rel)):
            conn.execute(
                "INSERT OR REPLACE INTO renditions VALUES (?, ?, ?, 'image/webp', ?, ?, ?, ?)",
                (
                    asset["id"],
                    kind,
                    relative,
                    *(out["files"][kind][k] for k in ("width", "height", "size")),
                    now_ms(),
                ),
            )
        ctx.db.update("assets", asset["id"], {**stats, "status": "ready", "error": None})
        if asset["kind"] == "video":
            if settings.videos:
                ctx.app.jobs.add_for_asset("video", asset)
            ctx.app.jobs.add_for_asset("proxy", asset)
        else:
            if _faces_version(ctx, asset["event_id"]):
                ctx.app.jobs.add_for_asset("faces", asset)
            if settings.scenes and ctx.app.models.has("scenes"):
                ctx.app.jobs.add_for_asset("scenes", asset)
            if settings.similar:
                ctx.app.jobs.add_for_event("similar", asset["event_id"], delay_ms=8000)
        ctx.app.jobs.add_for_event("collections", asset["event_id"], delay_ms=4000)
    ctx.app.bus.publish("assets")


@handler("faces")
def run_faces(ctx: JobContext) -> None:
    asset = _asset(ctx)
    version = _faces_version(ctx, asset["event_id"])
    if version is None or ctx.app.library.analysed(asset["id"], "faces", version):
        raise Discard
    source = ctx.app.library.analysis_source(asset)
    found = ctx.work(
        "analysis", "faces", 300, path=str(source), min_score=MIN_FACE_SCORE, embed=version == FACES_FULL
    )
    ctx.app.categories.apply_faces(
        asset["id"], len(found["faces"]), max((f["h"] for f in found["faces"]), default=0)
    )
    if version == FACES_FULL:
        # The setting may have been turned off while the worker was busy; then nothing biometric is stored.
        if _faces_version(ctx, asset["event_id"]) != FACES_FULL:
            raise Discard
        ctx.app.people.store_faces(asset, found)
        ctx.app.jobs.add_for_event("grouping", asset["event_id"], delay_ms=2500)
    else:
        ctx.db.update("assets", asset["id"], {"face_count": len(found["faces"])})
    ctx.app.library.mark_analysed(asset["id"], "faces", version)
    ctx.app.jobs.add_for_event("collections", asset["event_id"], delay_ms=4000)


@handler("scenes")
def run_scenes(ctx: JobContext) -> None:
    asset = _asset(ctx)
    if ctx.app.library.analysed(asset["id"], "scenes", CLIP_MODEL):
        raise Discard
    ctx.app.models.require("scenes")
    result = ctx.work("analysis", "scene", 300, path=str(ctx.app.library.analysis_source(asset)))
    _store_scene(ctx, asset, result["vector"])


def _store_scene(ctx: JobContext, asset: dict, vector: bytes) -> None:
    ctx.db.execute(
        "INSERT OR REPLACE INTO asset_embeddings (asset_id, event_id, model, vector) VALUES (?, ?, ?, ?)",
        (asset["id"], asset["event_id"], CLIP_MODEL, vector),
    )
    ctx.app.categories.apply_vectors([(asset["id"], vector)])
    ctx.app.library.mark_analysed(asset["id"], "scenes", CLIP_MODEL)
    ctx.app.jobs.add_for_event("collections", asset["event_id"], delay_ms=4000)


@handler("video")
def run_video(ctx: JobContext) -> None:
    asset = _asset(ctx)
    settings = ctx.app.settings.current.processing
    library = ctx.app.library
    version = _faces_version(ctx, asset["event_id"])
    faces = version is not None and not library.analysed(asset["id"], "faces", version)
    scenes = (
        settings.scenes
        and ctx.app.models.has("scenes")
        and not library.analysed(asset["id"], "scenes", CLIP_MODEL)
    )
    if not settings.videos or not (faces or scenes):
        raise Discard
    result = ctx.work(
        *("analysis", "video", 6 * 3600),
        path=str(library.resolve(asset["id"])),
        interval_ms=settings.video_interval_ms,
        faces=faces,
        scenes=scenes,
        min_score=MIN_FACE_SCORE,
        embed=version == FACES_FULL,
    )
    if faces:
        if version == FACES_FULL:
            if _faces_version(ctx, asset["event_id"]) != FACES_FULL:
                raise Discard
            ctx.app.people.store_faces(asset, result)
            ctx.app.jobs.add_for_event("grouping", asset["event_id"], delay_ms=2500)
        else:
            ctx.db.update("assets", asset["id"], {"face_count": result["most_faces"]})
        library.mark_analysed(asset["id"], "faces", version or FACES_COUNT)
    if scenes and "vector" in result:
        _store_scene(ctx, asset, result["vector"])
    ctx.app.jobs.add_for_event("collections", asset["event_id"], delay_ms=4000)
    ctx.app.bus.publish("assets")


@handler("proxy")
def run_proxy(ctx: JobContext) -> None:
    asset = _asset(ctx)
    settings = ctx.app.settings.current.processing
    if settings.proxy_policy == "never" and not ctx.payload.get("force"):
        raise Discard
    if ctx.app.library.rendition(asset["id"], "proxy"):
        raise Discard
    meta = ctx.db.one("SELECT * FROM asset_metadata WHERE asset_id = ?", (asset["id"],))
    if meta is None:
        raise Discard
    strip = ctx.app.events.policy(asset["event_id"]).strip_metadata
    playable = (
        "mp4" in (meta["container"] or "")
        and meta["video_codec"] == "h264"
        and meta["pixel_format"] in ("yuv420p", "yuvj420p")
        and meta["audio_codec"] in (None, "aac", "mp3")
        and (meta["bitrate"] or 0) <= 12_000_000
    )
    # Originals can carry the recording location, so they are only streamed when metadata may be shared.
    if settings.proxy_policy == "needed" and playable and not strip and not ctx.payload.get("force"):
        raise Discard
    source = ctx.app.library.resolve(asset["id"])
    ensure_space(ctx.app.paths.cache, min(asset["size"], 2_000_000_000))
    target, relative = ctx.app.library.rendition_target(asset, "proxy")
    out = ctx.work(
        *("video", "proxy", 12 * 3600),
        path=str(source),
        target=str(target),
        edge=settings.proxy_edge,
        encoder="auto" if settings.hardware_acceleration else "software",
        threads=settings.analysis_threads,
    )
    ctx.db.execute(
        "INSERT OR REPLACE INTO renditions VALUES (?, 'proxy', ?, 'video/mp4', ?, ?, ?, ?)",
        (asset["id"], relative, out["width"], out["height"], out["size"], now_ms()),
    )
    ctx.app.bus.publish("assets")


# -- per event ---------------------------------------------------------------------------------------------


@handler("grouping")
def run_grouping(ctx: JobContext) -> None:
    result = ctx.app.people.group_event(ctx.event_id, rebuild=bool(ctx.payload.get("rebuild")))
    if result["assigned"] or result["created"]:
        ctx.app.jobs.add_for_event("matching", ctx.event_id)


@handler("matching")
def run_matching(ctx: JobContext) -> None:
    ctx.app.people.match_event(ctx.event_id, ctx.payload.get("participant_id"))


@handler("similar")
def run_similar(ctx: JobContext) -> None:
    ctx.app.similar.rebuild(ctx.event_id)


@handler("collections")
def run_collections(ctx: JobContext) -> None:
    ctx.app.collections.refresh_event(ctx.event_id)


@handler("categories")
def run_categories(ctx: JobContext) -> None:
    ctx.app.categories.reapply_all(ctx.check, ctx.progress)


# -- files -------------------------------------------------------------------------------------------------


@handler("archive")
def run_archive(ctx: JobContext) -> None:
    download_id = ctx.payload["download_id"]
    try:
        ctx.app.downloads.build_zip(download_id, ctx.progress, ctx.check)
    except (Cancelled, NotFound):
        raise
    except MementoError as exc:
        ctx.app.downloads.fail(download_id, exc.message)
        raise TaskFailed(exc.message) from exc
    except OSError as exc:
        ctx.app.downloads.fail(download_id, "The archive could not be written.")
        raise TaskFailed(f"The archive could not be written ({exc.strerror}).") from exc


@handler("clip")
def run_clip(ctx: JobContext) -> None:
    download_id = ctx.payload["download_id"]
    row = ctx.db.one("SELECT * FROM downloads WHERE id = ?", (download_id,))
    asset_id = ctx.db.value("SELECT asset_id FROM download_assets WHERE download_id = ?", (download_id,))
    if row is None or asset_id is None:
        raise Discard
    try:
        try:
            source = ctx.app.library.resolve(asset_id)
        except MissingFile:
            proxy = ctx.app.library.rendition(asset_id, "proxy")
            if proxy is None:
                raise
            source = proxy[0]
        out = ctx.work(
            *("video", "clip", 1800),
            path=str(source),
            target=str(ctx.app.downloads.file(row)),
            start_ms=ctx.payload["start_ms"],
            end_ms=ctx.payload["end_ms"],
        )
    except MementoError as exc:
        ctx.app.downloads.fail(download_id, exc.message)
        raise TaskFailed(exc.message) from exc
    ctx.app.downloads.finish_clip(download_id, out["size"])


@handler("export")
def run_export(ctx: JobContext) -> None:
    out = ctx.app.backups.export_event(
        ctx.event_id, Path(ctx.payload["destination"]), ctx.progress, ctx.check
    )
    ctx.db.update("jobs", ctx.job["id"], {"message": f"{out['items']} items exported to {out['folder']}"})


@handler("backup")
def run_backup(ctx: JobContext) -> None:
    passphrase = ctx.app.take_secret(ctx.payload["secret"])
    if passphrase is None:
        raise TaskFailed("The backup was interrupted. Start it again.")
    size = ctx.app.backups.create(
        Path(ctx.payload["target"]), passphrase, ctx.payload["include_media"], ctx.progress, ctx.check
    )
    ctx.db.update(
        "jobs",
        ctx.job["id"],
        {"message": f"Backup of {size / 1e9:.2f} GB written to {ctx.payload['target']}"},
    )


@handler("models")
def run_models(ctx: JobContext) -> None:
    pack = next(p for p in model_store.PACKS if p.key == ctx.payload["pack"])
    done = 0
    for model in pack.files:

        def report(current: int, total: int, base: int = done, title: str = model.title) -> None:
            ctx.progress((base + current) / pack.size, title)

        try:
            ctx.app.models.download(model, report, ctx.cancel.is_set)
        except InterruptedError as exc:
            raise Cancelled from exc
        done += model.size
    ctx.app.audit.record("models.installed", actor="system", pack=pack.key)
    stage: Literal["faces", "scenes"]
    for stage in ("faces", "scenes"):
        if pack.key == stage:
            ctx.app.library.requeue_analysis(None, stage)
    if pack.key == "search":
        ctx.app.categories.changed()
    ctx.app.bus.publish("models", "assets")

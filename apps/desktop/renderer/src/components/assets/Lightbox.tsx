import { cx, format, Spinner } from "@memento/ui";
import {
  ChevronLeft,
  ChevronRight,
  EyeOff,
  Info,
  MoreHorizontal,
  Star,
  Trash2,
  X,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState, type PointerEvent } from "react";
import type { Asset, AssetDetail, Face } from "../../lib/types";
import { usePreferences } from "../../lib/store";
import { IconButton, Menu } from "../menu";
import { useAssetActions, type AssetActions } from "./actions";
import { Details } from "./Inspector";
import { useDetail } from "./useDetail";

interface Props {
  index: number;
  total: number;
  get: (index: number) => Asset | undefined;
  onRange: (first: number, last: number) => void;
  onIndex: (index: number) => void;
  onClose: () => void;
  actions: AssetActions;
}

const BROWSER_IMAGES = ["image/jpeg", "image/png", "image/webp", "image/gif", "image/avif", "image/bmp"];

/** Full-window viewer for photos and videos. */
export function Lightbox({ index, total, get, onRange, onIndex, onClose, actions }: Props) {
  const asset = get(index);
  const { inspector, set } = usePreferences();
  const [zoomed, setZoomed] = useState(false);
  const [face, setFace] = useState<Face | null>(null);
  const root = useRef<HTMLDivElement>(null);
  const video = useRef<HTMLVideoElement>(null);
  const { data: detail } = useDetail(asset?.id);

  useEffect(() => {
    onRange(Math.max(0, index - 1), Math.min(total - 1, index + 1));
  }, [index, total, onRange]);
  useEffect(() => {
    root.current?.focus();
  }, []);
  useEffect(() => {
    // The neighbours are decoded ahead so that paging feels instant.
    for (const at of [index + 1, index - 1]) {
      const near = get(at);
      if (near?.status === "ready") new Image().src = `/media/${near.id}/preview`;
    }
  }, [index, get]);

  const go = useCallback(
    (step: 1 | -1) => {
      const to = index + step;
      if (to < 0 || to >= total) return;
      setZoomed(false);
      setFace(null);
      onIndex(to);
    },
    [index, total, onIndex],
  );

  // The list became shorter, for example because the last item was moved to the trash.
  useEffect(() => {
    if (total === 0) onClose();
    else if (index >= total) onIndex(total - 1);
  }, [index, total, onIndex, onClose]);

  return (
    <div
      ref={root}
      role="dialog"
      aria-modal="true"
      aria-label={asset?.original_name ?? "Viewer"}
      tabIndex={-1}
      data-theme="dark"
      onKeyDown={(e) => {
        if (e.target instanceof HTMLInputElement) return;
        const key = e.key;
        if (key === "Escape") onClose();
        else if (key === "ArrowRight") go(1);
        else if (key === "ArrowLeft") go(-1);
        else if (key === "i") set({ inspector: !inspector });
        else if (key === "z") setZoomed((z) => !z);
        else if (key === " " && video.current) {
          if (video.current.paused) void video.current.play();
          else video.current.pause();
        } else if (asset && key === "f") actions.featured([asset.id], !asset.featured);
        else if (asset && key === "h") actions.excluded([asset.id], !asset.excluded);
        else if (asset && key === "Delete") actions.trash([asset.id]);
        else return;
        e.preventDefault();
        e.stopPropagation();
      }}
      className="fixed inset-0 z-40 flex animate-fade bg-[oklch(0.13_0.003_255)] text-ink outline-none"
    >
      <div className="flex min-w-0 flex-1 flex-col">
        <header
          className={cx("drag flex h-12 shrink-0 items-center gap-1 pl-3 pr-2", !inspector && "window-controls-right")}
        >
          <span className={cx("no-drag flex items-center gap-1", window.memento.platform === "darwin" && "pl-16")}>
            <IconButton label="Close (Esc)" icon={<X />} onClick={onClose} />
          </span>
          <div className="min-w-0 px-2">
            <p className="truncate font-semibold leading-tight">{asset?.original_name}</p>
            <p className="truncate text-xs leading-tight text-ink-3">
              {asset && format.taken(asset.captured_at)}
              <span className="tabular-nums">
                {"  ·  "}
                {format.count(index + 1)} of {format.count(total)}
              </span>
            </p>
          </div>
          <div className="flex-1 self-stretch" />
          {asset && (
            <div className="no-drag flex items-center gap-1">
              {asset.kind === "photo" && (
                <IconButton
                  label={zoomed ? "Fit to window (Z)" : "Zoom in (Z)"}
                  icon={zoomed ? <ZoomOut /> : <ZoomIn />}
                  onClick={() => setZoomed(!zoomed)}
                />
              )}
              <IconButton
                label={asset.featured ? "Remove highlight (F)" : "Highlight (F)"}
                icon={<Star fill={asset.featured ? "currentColor" : "none"} />}
                active={Boolean(asset.featured)}
                onClick={() => actions.featured([asset.id], !asset.featured)}
              />
              <IconButton
                label={asset.excluded ? "Allow sharing again (H)" : "Hide from participants (H)"}
                icon={<EyeOff />}
                active={Boolean(asset.excluded)}
                onClick={() => actions.excluded([asset.id], !asset.excluded)}
              />
              <IconButton label="Move to trash (Del)" icon={<Trash2 />} onClick={() => actions.trash([asset.id])} />
              <IconButton
                label="Details (I)"
                icon={<Info />}
                active={inspector}
                onClick={() => set({ inspector: !inspector })}
              />
              <Menu entries={actions.menu([asset.id], asset)} align="end">
                <button
                  type="button"
                  aria-label="More actions"
                  className="grid size-8 place-items-center rounded-md text-ink-2 hover:bg-hover hover:text-ink"
                >
                  <MoreHorizontal className="size-4" />
                </button>
              </Menu>
            </div>
          )}
        </header>
        <div className="relative min-h-0 flex-1">
          {!asset ? (
            <div className="grid size-full place-items-center text-ink-3">
              <Spinner className="size-6" />
            </div>
          ) : asset.status !== "ready" ? (
            <p className="grid size-full place-items-center px-10 text-center text-ink-2">
              {asset.status === "error" ? asset.error : "The preview is still being created."}
            </p>
          ) : asset.kind === "video" ? (
            <VideoView key={asset.id} asset={asset} detail={detail} ref={video} />
          ) : (
            <PhotoView key={asset.id} asset={asset} zoomed={zoomed} onZoom={setZoomed} face={face} />
          )}
          {index > 0 && <Pager side="left" onClick={() => go(-1)} />}
          {index < total - 1 && <Pager side="right" onClick={() => go(1)} />}
        </div>
      </div>
      {inspector && asset && (
        <aside aria-label="Details" className="w-80 shrink-0 overflow-y-auto border-l border-line bg-panel pt-12">
          <Details
            key={asset.id}
            id={asset.id}
            onFace={setFace}
            {...(asset.kind === "video"
              ? {
                  onSeek: (ms: number) => {
                    if (!video.current) return;
                    video.current.currentTime = ms / 1000;
                    void video.current.play();
                  },
                }
              : {})}
          />
        </aside>
      )}
    </div>
  );
}

function Pager({ side, onClick }: { side: "left" | "right"; onClick: () => void }) {
  return (
    <button
      type="button"
      tabIndex={-1}
      aria-label={side === "left" ? "Previous" : "Next"}
      onClick={onClick}
      className={cx(
        "group absolute inset-y-16 grid w-16 place-items-center text-white/70 hover:text-white",
        side === "left" ? "left-0" : "right-0",
      )}
    >
      <span className="grid size-10 place-items-center rounded-full bg-black/35 opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100">
        {side === "left" ? <ChevronLeft className="size-5" /> : <ChevronRight className="size-5" />}
      </span>
    </button>
  );
}

interface Transform {
  scale: number;
  x: number;
  y: number;
}

function PhotoView({
  asset,
  zoomed,
  onZoom,
  face,
}: {
  asset: Asset;
  zoomed: boolean;
  onZoom: (zoomed: boolean) => void;
  face: Face | null;
}) {
  const frame = useRef<HTMLDivElement>(null);
  const [t, setT] = useState<Transform>({ scale: 1, x: 0, y: 0 });
  const [sharp, setSharp] = useState(false);
  const drag = useRef<{ x: number; y: number; moved: boolean } | null>(null);
  const ratio = (asset.width ?? 1) / (asset.height ?? 1);
  const canUseOriginal = BROWSER_IMAGES.includes(asset.mime) && !asset.missing;

  // The toolbar button and the key toggle between the whole picture and a close look at its centre.
  const [before, setBefore] = useState(zoomed);
  if (before !== zoomed) {
    setBefore(zoomed);
    if (zoomed && t.scale === 1) setT({ scale: 3, x: 0, y: 0 });
    if (!zoomed && t.scale !== 1) setT({ scale: 1, x: 0, y: 0 });
  }

  const apply = (next: Transform): void => {
    const box = frame.current!.getBoundingClientRect();
    const limitX = (box.width * (next.scale - 1)) / 2;
    const limitY = (box.height * (next.scale - 1)) / 2;
    setT({
      scale: next.scale,
      x: Math.min(limitX, Math.max(-limitX, next.x)),
      y: Math.min(limitY, Math.max(-limitY, next.y)),
    });
    if (next.scale > 1 !== zoomed) onZoom(next.scale > 1);
  };

  const zoomAt = (clientX: number, clientY: number, scale: number): void => {
    const box = frame.current!.getBoundingClientRect();
    const next = Math.min(8, Math.max(1, scale));
    if (next === 1) return apply({ scale: 1, x: 0, y: 0 });
    const cx0 = clientX - (box.left + box.width / 2);
    const cy0 = clientY - (box.top + box.height / 2);
    const k = next / t.scale;
    apply({ scale: next, x: cx0 - (cx0 - t.x) * k, y: cy0 - (cy0 - t.y) * k });
  };

  const onPointerDown = (e: PointerEvent): void => {
    drag.current = { x: e.clientX, y: e.clientY, moved: false };
    e.currentTarget.setPointerCapture(e.pointerId);
  };
  const onPointerMove = (e: PointerEvent): void => {
    const d = drag.current;
    if (!d) return;
    const dx = e.clientX - d.x;
    const dy = e.clientY - d.y;
    if (!d.moved && Math.hypot(dx, dy) < 4) return;
    drag.current = { x: e.clientX, y: e.clientY, moved: true };
    if (t.scale > 1) apply({ ...t, x: t.x + dx, y: t.y + dy });
  };
  const onPointerUp = (e: PointerEvent): void => {
    if (drag.current && !drag.current.moved) zoomAt(e.clientX, e.clientY, t.scale > 1 ? 1 : 3);
    drag.current = null;
  };

  return (
    <div
      ref={frame}
      onWheel={(e) => zoomAt(e.clientX, e.clientY, t.scale * Math.exp(-e.deltaY / 300))}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      className={cx(
        "absolute inset-0 overflow-hidden",
        t.scale > 1 ? "cursor-grab active:cursor-grabbing" : "cursor-zoom-in",
      )}
    >
      <div
        className="grid size-full place-items-center p-4"
        style={{ transform: `translate(${t.x}px, ${t.y}px) scale(${t.scale})` }}
      >
        <div
          className="relative max-h-full max-w-full"
          style={{
            aspectRatio: ratio,
            width: `min(100%, ${ratio} * (100vh - 5rem))`,
            backgroundColor: asset.color ?? undefined,
          }}
        >
          <img
            src={`/media/${asset.id}/preview`}
            alt=""
            draggable={false}
            className="absolute inset-0 size-full object-contain"
          />
          {t.scale > 1 && canUseOriginal && (
            <img
              src={`/media/${asset.id}/original`}
              alt=""
              draggable={false}
              onLoad={() => setSharp(true)}
              className={cx("absolute inset-0 size-full object-contain", !sharp && "opacity-0")}
            />
          )}
          {face && (
            <span
              className="absolute rounded-md border-2 border-white shadow-[0_1px_4px_oklch(0_0_0/0.6)]"
              style={{
                left: `${face.x * 100}%`,
                top: `${face.y * 100}%`,
                width: `${face.w * 100}%`,
                height: `${face.h * 100}%`,
              }}
            />
          )}
        </div>
      </div>
    </div>
  );
}

function VideoView({
  asset,
  detail,
  ref,
}: {
  asset: Asset;
  detail: AssetDetail | undefined;
  ref: React.RefObject<HTMLVideoElement | null>;
}) {
  const [failed, setFailed] = useState(false);
  const [time, setTime] = useState(0);
  const duration = asset.duration_ms ?? 0;
  const spans = detail?.appearances ?? [];
  if (failed)
    return (
      <div className="relative size-full">
        <img src={`/media/${asset.id}/preview`} alt="" className="size-full object-contain opacity-40" />
        <p className="absolute inset-0 grid place-items-center px-10 text-center">
          This format cannot be played yet. A playable copy is created in the processing queue.
        </p>
      </div>
    );
  return (
    <div className="flex size-full flex-col px-4 pb-4">
      <video
        ref={ref}
        src={`/media/${asset.id}/video`}
        poster={`/media/${asset.id}/preview`}
        controls
        autoPlay
        onError={() => setFailed(true)}
        onTimeUpdate={(e) => setTime(e.currentTarget.currentTime * 1000)}
        className="min-h-0 w-full flex-1 bg-transparent object-contain"
      />
      {spans.length > 0 && duration > 0 && (
        <div className="mx-auto mt-3 w-full max-w-3xl">
          <div className="relative h-6" aria-label="When people appear">
            <span className="absolute inset-x-0 top-1/2 h-1 -translate-y-1/2 rounded-full bg-press" />
            {spans.map((s) => (
              <button
                key={`${s.face_id}${s.start_ms}`}
                type="button"
                aria-label={`Appearance at ${format.clock(s.start_ms)}`}
                title={`${format.clock(s.start_ms)}–${format.clock(s.end_ms)}`}
                onClick={() => {
                  if (!ref.current) return;
                  ref.current.currentTime = s.start_ms / 1000;
                  void ref.current.play();
                }}
                className="absolute top-1/2 h-2 min-w-2 -translate-y-1/2 rounded-full bg-accent hover:h-3"
                style={{
                  left: `${(s.start_ms / duration) * 100}%`,
                  width: `${((s.end_ms - s.start_ms) / duration) * 100}%`,
                }}
              />
            ))}
            <span
              className="pointer-events-none absolute top-1/2 h-4 w-0.5 -translate-x-1/2 -translate-y-1/2 bg-white"
              style={{ left: `${Math.min(100, (time / duration) * 100)}%` }}
            />
          </div>
          <p className="text-xs text-ink-3">Marks show where faces were found. Click one to jump there.</p>
        </div>
      )}
    </div>
  );
}

const nothing = (): void => undefined;

/** The viewer for one item outside of a list. */
export function SingleItem({ id, eventId, onClose }: { id: string; eventId: string | null; onClose: () => void }) {
  const { data } = useDetail(id);
  const actions = useAssetActions(eventId);
  const get = useCallback((index: number) => (index === 0 ? data : undefined), [data]);
  return (
    <>
      <Lightbox index={0} total={1} get={get} onRange={nothing} onIndex={nothing} onClose={onClose} actions={actions} />
      {actions.dialogs}
    </>
  );
}

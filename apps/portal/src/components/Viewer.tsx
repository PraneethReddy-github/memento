import { Button, cx, format, Spinner } from "@memento/ui";
import { useQuery } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight, Download, Heart, Info, Scissors, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type PointerEvent, type ReactNode, type RefObject } from "react";
import { useNavigate } from "react-router";
import { get as fetchJson, post, queryClient, useAction } from "../lib/api";
import { useFavorite } from "../lib/favorites";
import type { Download as Prepared, Item, ItemDetail, Me } from "../lib/types";
import { DownloadSheet } from "./DownloadSheet";
import { Sheet } from "./Sheet";

interface Props {
  index: number;
  total: number;
  get: (index: number) => Item | undefined;
  onRange: (first: number, last: number) => void;
  onIndex: (index: number) => void;
  onClose: () => void;
  me: Me;
}

interface Zoom {
  index: number;
  scale: number;
  x: number;
  y: number;
}

interface Gesture {
  mode: "undecided" | "page" | "close" | "pan" | "pinch";
  x: number;
  y: number;
  at: number;
  /** Zoom, distance and centre of two fingers when they touched down. */
  zoom: Zoom;
  distance: number;
}

const GAP = 20;
const MAX_SCALE = 6;

/** Full-screen viewer: swipe to page, pull down to close, pinch or double-tap to zoom. */
export function Viewer({ index, total, get, onRange, onIndex, onClose, me }: Props) {
  const item = get(index);
  const root = useRef<HTMLDialogElement>(null);
  const stage = useRef<HTMLDivElement>(null);
  const video = useRef<HTMLVideoElement>(null);
  const pointers = useRef(new Map<number, { x: number; y: number }>());
  const gesture = useRef<Gesture | null>(null);
  const lastTap = useRef({ at: 0, timer: 0 });
  const [drag, setDrag] = useState({ x: 0, y: 0, active: false });
  const [kept, setZoom] = useState<Zoom>({ index, scale: 1, x: 0, y: 0 });
  const [bare, setBare] = useState(false);
  const [sheet, setSheet] = useState<"info" | "download" | null>(null);
  const favorite = useFavorite();
  // Paging always starts with the whole picture.
  const zoom = kept.index === index ? kept : { index, scale: 1, x: 0, y: 0 };

  const detail = useQuery({
    queryKey: ["item", item?.id],
    queryFn: () => fetchJson<ItemDetail>(`/api/items/${item!.id}`),
    enabled: Boolean(item),
  });

  useEffect(() => {
    const dialog = root.current;
    if (dialog && !dialog.open) dialog.showModal();
    document.documentElement.style.overflow = "hidden";
    return () => {
      document.documentElement.style.overflow = "";
      dialog?.close();
    };
  }, []);
  useEffect(() => {
    onRange(Math.max(0, index - 1), Math.min(total - 1, index + 1));
  }, [index, total, onRange]);

  const go = useCallback(
    (step: number) => {
      const to = index + step;
      if (to >= 0 && to < total) onIndex(to);
    },
    [index, total, onIndex],
  );

  const applyZoom = (next: Zoom): void => {
    const box = stage.current!.getBoundingClientRect();
    const limitX = (box.width * (next.scale - 1)) / 2;
    const limitY = (box.height * (next.scale - 1)) / 2;
    setZoom({
      index,
      scale: next.scale,
      x: Math.min(limitX, Math.max(-limitX, next.x)),
      y: Math.min(limitY, Math.max(-limitY, next.y)),
    });
  };
  const zoomAt = (from: Zoom, x: number, y: number, scale: number): void => {
    const box = stage.current!.getBoundingClientRect();
    const next = Math.min(MAX_SCALE, Math.max(1, scale));
    if (next === 1) return applyZoom({ index, scale: 1, x: 0, y: 0 });
    const left = x - (box.left + box.width / 2);
    const top = y - (box.top + box.height / 2);
    const k = next / from.scale;
    applyZoom({ index, scale: next, x: left - (left - from.x) * k, y: top - (top - from.y) * k });
  };

  const fingers = (): { x: number; y: number; distance: number } => {
    const [a, b] = [...pointers.current.values()];
    if (!a || !b) return { x: a?.x ?? 0, y: a?.y ?? 0, distance: 0 };
    return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, distance: Math.hypot(a.x - b.x, a.y - b.y) };
  };
  const begin = (mode: Gesture["mode"], at: number): void => {
    const { x, y, distance } = fingers();
    gesture.current = { mode, x, y, at, zoom, distance };
  };

  const onPointerDown = (e: PointerEvent): void => {
    if (e.button !== 0) return;
    if (e.target instanceof HTMLVideoElement) {
      // The lower part of a video belongs to its own controls.
      const box = e.target.getBoundingClientRect();
      if (e.clientY > box.bottom - 84) return;
    } else stage.current!.setPointerCapture(e.pointerId);
    pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pointers.current.size === 2 && item?.kind === "photo") {
      setDrag({ x: 0, y: 0, active: false });
      begin("pinch", e.timeStamp);
    } else if (pointers.current.size === 1) begin(zoom.scale > 1 ? "pan" : "undecided", e.timeStamp);
  };
  const onPointerMove = (e: PointerEvent): void => {
    const g = gesture.current;
    if (!g || !pointers.current.has(e.pointerId)) return;
    pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    const { x, y, distance } = fingers();
    const dx = x - g.x;
    const dy = y - g.y;
    if (g.mode === "pinch") zoomAt(g.zoom, x, y, (g.zoom.scale * distance) / (g.distance || 1));
    else if (g.mode === "pan") applyZoom({ ...g.zoom, x: g.zoom.x + dx, y: g.zoom.y + dy });
    else {
      if (g.mode === "undecided" && Math.hypot(dx, dy) > 8) g.mode = Math.abs(dx) > Math.abs(dy) ? "page" : "close";
      if (g.mode === "page") {
        // The first and last picture resist instead of leaving.
        const end = (dx > 0 && index === 0) || (dx < 0 && index === total - 1);
        setDrag({ x: end ? dx / 4 : dx, y: 0, active: true });
      } else if (g.mode === "close") setDrag({ x: 0, y: Math.max(0, dy), active: true });
    }
  };
  const onPointerUp = (e: PointerEvent): void => {
    const g = gesture.current;
    if (!pointers.current.delete(e.pointerId) || !g) return;
    if (pointers.current.size) {
      if (g.mode === "pinch") begin("pan", e.timeStamp);
      return;
    }
    gesture.current = null;
    setDrag({ x: 0, y: 0, active: false });
    if (e.type === "pointercancel") return;
    const dx = e.clientX - g.x;
    const dy = e.clientY - g.y;
    const speed = Math.abs(g.mode === "page" ? dx : dy) / Math.max(1, e.timeStamp - g.at);
    if (g.mode === "page" && (Math.abs(dx) > window.innerWidth / 4 || (speed > 0.4 && Math.abs(dx) > 24)))
      go(dx < 0 ? 1 : -1);
    else if (g.mode === "close" && (dy > 140 || (speed > 0.6 && dy > 40))) onClose();
    else if (Math.hypot(dx, dy) < 8 && g.mode !== "pinch" && item?.kind === "photo")
      tap(e.clientX, e.clientY, e.timeStamp);
  };
  const tap = (x: number, y: number, now: number): void => {
    window.clearTimeout(lastTap.current.timer);
    if (now - lastTap.current.at < 280) {
      lastTap.current.at = 0;
      zoomAt(zoom, x, y, zoom.scale > 1 ? 1 : 2.5);
      return;
    }
    lastTap.current = { at: now, timer: window.setTimeout(() => setBare((b) => !b), 290) };
  };

  const slides = [index - 1, index, index + 1].filter((i) => i >= 0 && i < total);
  const chrome = cx("transition-opacity duration-200", bare && "pointer-events-none opacity-0");
  return (
    <dialog
      ref={root}
      aria-label={item ? `${item.kind === "video" ? "Video" : "Photo"} ${index + 1} of ${total}` : "Viewer"}
      data-theme="dark"
      onCancel={(e) => {
        e.preventDefault();
        if (!sheet) onClose();
      }}
      onKeyDown={(e) => {
        if (sheet) return;
        if (e.key === "ArrowRight") go(1);
        else if (e.key === "ArrowLeft") go(-1);
        else if (e.key === "f" && item) favorite.mutate({ ids: [item.id], favorite: !item.favorite });
        else if (e.key === "i") setSheet("info");
        else return;
        e.preventDefault();
      }}
      className="m-0 h-dvh max-h-none w-screen max-w-none animate-fade overflow-hidden bg-transparent p-0 text-ink outline-none backdrop:bg-transparent"
    >
      <div
        className="absolute inset-0 bg-[oklch(0.13_0.003_255)]"
        style={{ opacity: 1 - Math.min(0.6, drag.y / 500) }}
        aria-hidden
      />
      <div
        ref={stage}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerCancel={onPointerUp}
        onWheel={(e) => {
          if (item?.kind === "photo") zoomAt(zoom, e.clientX, e.clientY, zoom.scale * Math.exp(-e.deltaY / 300));
        }}
        className="absolute inset-0 touch-none overflow-hidden"
      >
        {slides.map((i) => (
          <div
            // Keyed by position: when the index changes, each slide moves on from where the finger left it.
            key={i}
            aria-hidden={i !== index}
            className={cx("absolute inset-0", !drag.active && "transition-transform duration-250 ease-out")}
            style={{
              transform: `translate3d(calc(${(i - index) * 100}% + ${(i - index) * GAP + drag.x}px), ${i === index ? drag.y : 0}px, 0)`,
            }}
          >
            <Slide
              item={get(i)}
              current={i === index}
              zoom={i === index ? zoom : null}
              smooth={!drag.active}
              video={video}
            />
          </div>
        ))}
      </div>

      <header
        className={cx(
          "absolute inset-x-0 top-0 flex items-center gap-1 bg-linear-to-b from-black/60 to-transparent px-2 pb-6 pt-[calc(0.5rem+env(safe-area-inset-top))] text-white",
          chrome,
        )}
      >
        <Tool label="Close" icon={<X />} onClick={onClose} />
        <div className="min-w-0 flex-1 px-1">
          <p className="truncate font-medium leading-tight">{item && format.taken(item.captured_at)}</p>
          <p className="text-sm tabular-nums leading-tight text-white/75">
            {format.count(index + 1)} of {format.count(total)}
          </p>
        </div>
        {item && (
          <>
            <Tool
              label={item.favorite ? "Remove from favorites" : "Add to favorites"}
              pressed={Boolean(item.favorite)}
              icon={<Heart fill={item.favorite ? "currentColor" : "none"} />}
              onClick={() => favorite.mutate({ ids: [item.id], favorite: !item.favorite })}
            />
            {me.features.downloads && (
              <Tool label="Download" icon={<Download />} onClick={() => setSheet("download")} />
            )}
            <Tool label="Details" icon={<Info />} onClick={() => setSheet("info")} />
          </>
        )}
      </header>

      {index > 0 && <Pager side="left" onClick={() => go(-1)} />}
      {index < total - 1 && <Pager side="right" onClick={() => go(1)} />}

      {item?.kind === "video" && detail.data && detail.data.appearances.length > 0 && (
        <Appearances item={detail.data} me={me} video={video} />
      )}
      {sheet === "download" && item && <DownloadSheet ids={[item.id]} me={me} onClose={() => setSheet(null)} />}
      {sheet === "info" && item && <Details item={detail.data} onClose={() => setSheet(null)} />}
    </dialog>
  );
}

function Tool({
  label,
  icon,
  pressed,
  onClick,
}: {
  label: string;
  icon: ReactNode;
  pressed?: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      aria-pressed={pressed}
      title={label}
      onClick={onClick}
      className="grid size-11 shrink-0 place-items-center rounded-full hover:bg-white/15 [&_svg]:size-6 [&_svg]:stroke-[1.8]"
    >
      {icon}
    </button>
  );
}

/** Only for a mouse; on touch screens swiping does the same. */
function Pager({ side, onClick }: { side: "left" | "right"; onClick: () => void }) {
  return (
    <button
      type="button"
      aria-label={side === "left" ? "Previous" : "Next"}
      onClick={onClick}
      className={cx(
        "absolute top-1/2 hidden size-12 -translate-y-1/2 place-items-center rounded-full bg-black/40 text-white hover:bg-black/65 pointer-fine:grid",
        side === "left" ? "left-4" : "right-4",
      )}
    >
      {side === "left" ? <ChevronLeft className="size-6" /> : <ChevronRight className="size-6" />}
    </button>
  );
}

function Slide({
  item,
  current,
  zoom,
  smooth,
  video,
}: {
  item: Item | undefined;
  current: boolean;
  zoom: Zoom | null;
  smooth: boolean;
  video: RefObject<HTMLVideoElement | null>;
}) {
  const [loaded, setLoaded] = useState(false);
  if (!item)
    return (
      <div className="grid size-full place-items-center text-white">
        <Spinner className="size-7" />
      </div>
    );
  if (item.kind === "video" && current) return <Movie key={item.id} item={item} video={video} />;
  return (
    <div
      className={cx("relative size-full", smooth && "transition-transform duration-150")}
      style={zoom ? { transform: `translate(${zoom.x}px, ${zoom.y}px) scale(${zoom.scale})` } : undefined}
    >
      {!loaded && (
        <img
          src={`/media/${item.id}/thumb`}
          alt=""
          draggable={false}
          className="absolute inset-0 size-full object-contain"
        />
      )}
      <img
        src={`/media/${item.id}/preview`}
        alt={current ? `Taken ${format.taken(item.captured_at)}` : ""}
        draggable={false}
        onLoad={() => setLoaded(true)}
        className="absolute inset-0 size-full object-contain"
      />
    </div>
  );
}

function Movie({ item, video }: { item: Item; video: RefObject<HTMLVideoElement | null> }) {
  const [problem, setProblem] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const explain = async (): Promise<void> => {
    try {
      const answer = await fetch(`/media/${item.id}/video`, { headers: { range: "bytes=0-0" } });
      setProblem(
        answer.status === 425
          ? "This video is still being prepared on the organiser’s computer. Try again in a few minutes."
          : answer.ok
            ? "Your browser cannot play this video. You can download it instead."
            : "This video is not available right now.",
      );
    } catch {
      setProblem("The connection was lost.");
    }
  };
  if (problem)
    return (
      <div className="grid size-full place-content-center justify-items-center gap-5 px-8 text-center text-white">
        <p className="max-w-sm">{problem}</p>
        <Button
          size="lg"
          onClick={() => {
            setProblem(null);
            setAttempt(attempt + 1);
          }}
        >
          Try again
        </Button>
      </div>
    );
  return (
    <video
      key={attempt}
      ref={video}
      src={`/media/${item.id}/video`}
      poster={`/media/${item.id}/preview`}
      controls
      controlsList="nodownload"
      playsInline
      autoPlay
      onError={() => void explain()}
      className="size-full bg-transparent object-contain pb-[calc(4.5rem+env(safe-area-inset-bottom))] pt-16"
    />
  );
}

/** Moments in which this participant was recognised, with the option to keep one as a clip. */
function Appearances({ item, me, video }: { item: ItemDetail; me: Me; video: RefObject<HTMLVideoElement | null> }) {
  const navigate = useNavigate();
  const [chosen, setChosen] = useState<number | null>(null);
  const clip = useAction(
    (span: { start_ms: number; end_ms: number }) =>
      post<Prepared>("/api/clips", {
        asset_id: item.id,
        // A little time around the moment, because it was found by looking at single frames.
        start_ms: Math.max(0, span.start_ms - 1000),
        end_ms: Math.min(item.duration_ms ?? span.end_ms, span.end_ms + 1000),
      }),
    {
      onSuccess: () => {
        void queryClient.invalidateQueries({ queryKey: ["downloads"] });
        void navigate("/downloads");
      },
    },
  );
  const span = chosen === null ? undefined : item.appearances[chosen];
  return (
    <div className="absolute inset-x-0 bottom-0 flex min-h-[4.5rem] items-center gap-2 bg-black/70 px-3 pb-[calc(0.5rem+env(safe-area-inset-bottom))] pt-2 text-white">
      <span className="shrink-0 pl-1 text-[15px]">You appear</span>
      <div className="no-scrollbar flex min-w-0 flex-1 gap-1.5 overflow-x-auto">
        {item.appearances.map((a, i) => (
          <button
            key={a.start_ms}
            type="button"
            aria-pressed={chosen === i}
            onClick={() => {
              setChosen(i);
              if (!video.current) return;
              video.current.currentTime = a.start_ms / 1000;
              void video.current.play();
            }}
            className={cx(
              "h-11 shrink-0 rounded-full px-4 font-medium tabular-nums",
              chosen === i ? "bg-white text-black" : "bg-white/15 hover:bg-white/25",
            )}
          >
            {format.clock(a.start_ms)}–{format.clock(a.end_ms)}
          </button>
        ))}
      </div>
      {me.features.downloads && span && (
        <button
          type="button"
          disabled={clip.isPending}
          onClick={() => clip.mutate(span)}
          className="flex h-11 shrink-0 items-center gap-2 rounded-full bg-accent px-4 font-semibold text-accent-ink disabled:opacity-60"
        >
          {clip.isPending ? <Spinner /> : <Scissors className="size-[18px]" aria-hidden />} Save clip
        </button>
      )}
    </div>
  );
}

function Details({ item, onClose }: { item: ItemDetail | undefined; onClose: () => void }) {
  const place = item && [item.city, item.country].filter(Boolean).join(", ");
  const rows: [string, ReactNode][] = item
    ? [
        ["Taken", format.taken(item.captured_at)],
        ...(place ? ([["Place", place]] as [string, string][]) : []),
        ...(item.camera_model ? ([["Camera", item.camera_model]] as [string, string][]) : []),
        ...(item.contributor_name ? ([["Shared by", item.contributor_name]] as [string, string][]) : []),
        ...(item.width && item.height ? ([["Size", `${item.width} × ${item.height}`]] as [string, string][]) : []),
        ["Original", format.bytes(item.size)],
        ["File", item.name],
        ["In your gallery", item.personal ? "Because you are in it" : "Because it was shared"],
      ]
    : [];
  return (
    <Sheet title="Details" onClose={onClose}>
      {item ? (
        <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-3 pb-3 pt-1">
          {rows.map(([name, value]) => (
            <div key={name} className="contents">
              <dt className="text-ink-3">{name}</dt>
              <dd className="min-w-0 [overflow-wrap:anywhere]">{value}</dd>
            </div>
          ))}
        </dl>
      ) : (
        <Spinner className="mx-auto my-6 size-6 text-ink-3" />
      )}
    </Sheet>
  );
}

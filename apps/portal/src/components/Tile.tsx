import { cx, format } from "@memento/ui";
import { Check, Clock, EyeOff, Heart, Play } from "lucide-react";
import { useRef, useState, type MouseEvent } from "react";
import type { Item } from "../lib/types";

const HOLD_MS = 420;

export function Tile({
  item,
  selected,
  onOpen,
  onSelect,
}: {
  item: Item | undefined;
  /** null outside of selection mode. */
  selected: boolean | null;
  onOpen: () => void;
  onSelect: (range: boolean) => void;
}) {
  const [failed, setFailed] = useState(false);
  const hold = useRef<{ timer: number; x: number; y: number; fired: boolean }>(undefined);
  if (!item) return <div className="size-full bg-press" />;

  const release = (): void => window.clearTimeout(hold.current?.timer);
  const click = (e: MouseEvent): void => {
    // The click that follows a long press already did its work.
    if (hold.current?.fired) {
      hold.current.fired = false;
      return;
    }
    if (selected !== null || e.shiftKey || e.metaKey || e.ctrlKey) onSelect(e.shiftKey);
    else onOpen();
  };
  const taken = format.taken(item.captured_at);
  return (
    <button
      type="button"
      aria-label={`${item.kind === "video" ? "Video" : "Photo"}, ${taken}`}
      aria-pressed={selected ?? undefined}
      onClick={click}
      onContextMenu={(e) => hold.current?.fired && e.preventDefault()}
      onPointerDown={(e) => {
        if (e.pointerType === "mouse") return;
        const timer = window.setTimeout(() => {
          hold.current!.fired = true;
          navigator.vibrate?.(8);
          onSelect(false);
        }, HOLD_MS);
        hold.current = { timer, x: e.clientX, y: e.clientY, fired: false };
      }}
      onPointerMove={(e) => {
        const h = hold.current;
        if (h && Math.hypot(e.clientX - h.x, e.clientY - h.y) > 10) release();
      }}
      onPointerUp={release}
      onPointerCancel={release}
      className="no-callout group relative block size-full overflow-hidden bg-press focus-visible:z-10"
      style={item.color ? { backgroundColor: item.color } : undefined}
    >
      {!failed && (
        <img
          src={`/media/${item.id}/thumb`}
          alt=""
          decoding="async"
          draggable={false}
          onError={() => setFailed(true)}
          className={cx(
            "size-full object-cover transition-transform duration-150",
            selected && "scale-[0.86] rounded-lg",
          )}
        />
      )}
      {failed && (
        <span className="absolute inset-0 grid place-items-center px-2 text-xs text-white">No preview yet</span>
      )}
      <span className="absolute bottom-1.5 right-1.5 flex items-center gap-1 text-white">
        {Boolean(item.favorite) && <Sign icon={<Heart fill="currentColor" />} label="Favorite" />}
        {item.approval === "pending" && <Sign icon={<Clock />} label="Waiting for the organiser" />}
        {item.approval === "rejected" && <Sign icon={<EyeOff />} label="Not accepted" />}
        {item.kind === "video" && (
          <span className="flex h-6 items-center gap-1 rounded bg-black/60 px-1.5 text-xs font-medium tabular-nums">
            <Play className="size-3" fill="currentColor" aria-hidden />
            {format.clock(item.duration_ms)}
          </span>
        )}
      </span>
      {selected !== null && (
        <span
          className={cx(
            "absolute left-1.5 top-1.5 grid size-6 place-items-center rounded-full border-2",
            selected ? "border-accent bg-accent text-accent-ink" : "border-white bg-black/30",
          )}
        >
          {selected && <Check className="size-4" strokeWidth={3} aria-hidden />}
        </span>
      )}
    </button>
  );
}

function Sign({ icon, label }: { icon: React.ReactNode; label: string }) {
  return (
    <span role="img" aria-label={label} className="grid size-6 place-items-center rounded bg-black/60 [&_svg]:size-3.5">
      {icon}
    </span>
  );
}

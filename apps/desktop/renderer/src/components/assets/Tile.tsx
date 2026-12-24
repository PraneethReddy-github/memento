import { cx, format } from "@memento/ui";
import { Check, CircleAlert, CloudOff, Clock, EyeOff, Film, ShieldAlert, Star } from "lucide-react";
import { memo, type MouseEvent } from "react";
import type { Asset } from "../../lib/types";

interface Props {
  asset: Asset | undefined;
  selected: boolean;
  focused: boolean;
  selecting: boolean;
  cover: boolean;
  onPress: (event: MouseEvent) => void;
  onToggle: (event: MouseEvent) => void;
  onOpen: () => void;
}

/** One picture in a grid. */
export const Tile = memo(function Tile({
  asset,
  selected,
  focused,
  selecting,
  cover,
  onPress,
  onToggle,
  onOpen,
}: Props) {
  if (!asset) return <div className="size-full rounded-[3px] bg-press" />;
  const muted = Boolean(asset.excluded) || (asset.privacy_hold > 0 && !asset.hold_override);
  return (
    <div
      className={cx("group relative size-full", focused && "z-10")}
      onClick={onPress}
      onDoubleClick={onOpen}
      aria-label={`${asset.original_name}${selected ? ", selected" : ""}`}
    >
      <div
        className={cx(
          "size-full overflow-hidden rounded-[3px] transition-transform duration-150 ease-out",
          selected && "scale-[0.93]",
        )}
        style={{ backgroundColor: asset.color ?? "var(--press)" }}
      >
        {asset.status === "ready" ? (
          <img
            src={`/media/${asset.id}/thumb`}
            alt=""
            loading="lazy"
            decoding="async"
            draggable={false}
            className={cx("size-full", cover ? "object-cover" : "object-contain", muted && "opacity-40")}
          />
        ) : (
          <Placeholder asset={asset} />
        )}
      </div>
      <span
        className={cx(
          "pointer-events-none absolute rounded-[3px] transition-all duration-150",
          selected ? "inset-[3.5%] ring-[3px] ring-accent" : "inset-0",
          focused && !selected && "ring-2 ring-accent",
        )}
      />
      <button
        type="button"
        tabIndex={-1}
        aria-label={selected ? "Deselect" : "Select"}
        onClick={onToggle}
        onDoubleClick={(e) => e.stopPropagation()}
        className={cx(
          "absolute left-1.5 top-1.5 grid size-5 place-items-center rounded-full border-2 transition-opacity [&_svg]:size-3 [&_svg]:stroke-[3.5]",
          selected
            ? "border-accent bg-accent text-accent-ink"
            : "border-white/90 bg-black/25 text-transparent group-hover:opacity-100",
          !selected && !selecting && "opacity-0",
        )}
      >
        <Check />
      </button>
      <span className="pointer-events-none absolute right-1.5 top-1.5 flex gap-1 [&_svg]:size-3.5">
        {Boolean(asset.featured) && <Mark label="Highlight" icon={<Star fill="currentColor" />} />}
        {Boolean(asset.excluded) && <Mark label="Hidden from participants" icon={<EyeOff />} />}
        {asset.privacy_hold > 0 && !asset.hold_override && (
          <Mark label="Held back because someone opted out" icon={<ShieldAlert />} />
        )}
        {asset.approval === "pending" && <Mark label="Waiting for approval" icon={<Clock />} />}
        {Boolean(asset.missing) && <Mark label="Original file not available" icon={<CloudOff />} />}
      </span>
      {asset.kind === "video" && (
        <span className="pointer-events-none absolute bottom-1.5 right-1.5 flex items-center gap-1 rounded bg-black/55 px-1.5 py-0.5 text-xs font-medium tabular-nums text-white">
          <Film className="size-3" /> {format.clock(asset.duration_ms)}
        </span>
      )}
    </div>
  );
});

function Mark({ label, icon }: { label: string; icon: React.ReactNode }) {
  return (
    <span title={label} className="grid size-5 place-items-center rounded bg-black/55 text-white">
      {icon}
    </span>
  );
}

export function Placeholder({ asset }: { asset: Asset }) {
  return (
    <div className="flex size-full flex-col items-center justify-center gap-1.5 bg-press p-2 text-center text-xs text-ink-2">
      {asset.status === "error" ? <CircleAlert className="size-5 text-bad" /> : <Clock className="size-5 text-ink-3" />}
      <span className="line-clamp-2 [overflow-wrap:anywhere]">
        {asset.status === "error" ? asset.original_name : "Creating preview"}
      </span>
    </div>
  );
}

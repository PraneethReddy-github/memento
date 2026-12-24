import { cx, format, type GridHeader, type Shapes } from "@memento/ui";
import { useMemo, useRef, useState } from "react";

interface Stop {
  month: string;
  index: number;
  at: number;
}

/** Timeline along the right edge: one stop per month, labelled by year, placed by its share of the library. */
export function Scrubber({
  shapes,
  current,
  onJump,
}: {
  shapes: Shapes;
  current: GridHeader | null;
  onJump: (index: number) => void;
}) {
  const bar = useRef<HTMLDivElement>(null);
  const [hover, setHover] = useState<number | null>(null);
  const total = shapes.ratios.length;
  const stops = useMemo(() => {
    const out: Stop[] = [];
    let index = 0;
    for (const group of shapes.groups) {
      const month = group.day?.slice(0, 7);
      if (month && out.at(-1)?.month !== month) out.push({ month, index, at: index / total });
      index += group.count;
    }
    return out;
  }, [shapes, total]);

  const indexAt = (y: number): number => {
    const box = bar.current!.getBoundingClientRect();
    return Math.min(total - 1, Math.max(0, Math.floor(((y - box.top) / box.height) * total)));
  };
  const stopAt = (index: number): Stop => stops.findLast((s) => s.index <= index) ?? stops[0]!;
  const shown = stopAt(hover ?? current?.first ?? 0);
  const position = (hover ?? current?.first ?? 0) / total;
  let labelled = -1;

  return (
    <div
      ref={bar}
      role="slider"
      tabIndex={0}
      aria-label="Jump to date"
      aria-orientation="vertical"
      aria-valuemin={0}
      aria-valuemax={stops.length - 1}
      aria-valuenow={stops.indexOf(shown)}
      aria-valuetext={format.month(shown.month)}
      onKeyDown={(e) => {
        const step = e.key === "ArrowDown" ? 1 : e.key === "ArrowUp" ? -1 : 0;
        const target = stops[stops.indexOf(shown) + step];
        if (step && target) {
          e.preventDefault();
          onJump(target.index);
        }
      }}
      onPointerDown={(e) => {
        e.currentTarget.setPointerCapture(e.pointerId);
        onJump(indexAt(e.clientY));
      }}
      onPointerMove={(e) => {
        const index = indexAt(e.clientY);
        setHover(index);
        if (e.buttons) onJump(index);
      }}
      onPointerLeave={() => setHover(null)}
      className="group absolute inset-y-3 right-0 w-11 touch-none"
    >
      {stops.map((stop) => {
        const newYear = stops.find((s) => s.month.slice(0, 4) === stop.month.slice(0, 4)) === stop;
        const label = newYear && stop.at - labelled > 0.045;
        if (label) labelled = stop.at;
        return (
          <span
            key={stop.month}
            className="pointer-events-none absolute right-3.5 flex items-center"
            style={{ top: `${stop.at * 100}%` }}
          >
            {label ? (
              <span className="-translate-y-1/2 text-[11px] tabular-nums text-ink-3">{stop.month.slice(0, 4)}</span>
            ) : (
              <span className="h-px w-1.5 bg-line-strong opacity-60 group-hover:opacity-100" />
            )}
          </span>
        );
      })}
      <span
        className={cx(
          "pointer-events-none absolute right-0.5 h-0.5 rounded-full bg-accent",
          hover === null ? "w-2.5" : "w-6",
        )}
        style={{ top: `${position * 100}%` }}
      />
      {hover !== null && (
        <span
          className="pointer-events-none absolute right-11 -translate-y-1/2 whitespace-nowrap rounded-md border border-line bg-raised px-2 py-1 text-xs font-medium shadow-pop"
          style={{ top: `${position * 100}%` }}
        >
          {format.month(shown.month)}
        </span>
      )}
    </div>
  );
}

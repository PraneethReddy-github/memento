import {
  memo,
  useCallback,
  useEffect,
  useImperativeHandle,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
  type Ref,
  type RefObject,
} from "react";
import { findAt, layoutGrid, rowOf, type GridHeader, type GridLayout, type Shapes } from "./layout";

export interface PhotoGridHandle {
  layout: () => GridLayout;
  scrollToIndex: (index: number, align?: "nearest" | "start") => void;
}

interface Props {
  shapes: Shapes;
  size: number;
  gap?: number;
  mode: "natural" | "square";
  headerHeight?: number;
  /** Scrolling element; the page itself when missing. */
  scroller?: RefObject<HTMLElement | null>;
  renderHeader?: (header: GridHeader) => ReactNode;
  renderItem: (index: number) => ReactNode;
  /** First and last mounted index, so that only their data is loaded. */
  onRange?: (first: number, last: number) => void;
  /** Reports the group at the top edge while scrolling. */
  onGroup?: (header: GridHeader | null) => void;
  handle?: Ref<PhotoGridHandle>;
  label: string;
}

const OVERSCAN = 700;

/** Mounts only what is near the viewport; every position is known from the shapes alone. */
export const PhotoGrid = memo(function PhotoGrid({
  shapes,
  size,
  gap = 4,
  mode,
  headerHeight = 44,
  scroller,
  renderHeader,
  renderItem,
  onRange,
  onGroup,
  handle,
  label,
}: Props) {
  const root = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [view, setView] = useState({ from: 0, to: 0, head: 0, headTo: 0 });
  const layout = useMemo(
    () => layoutGrid(shapes, { width, size, gap, mode, headerHeight }),
    [shapes, width, size, gap, mode, headerHeight],
  );
  const latest = useRef(layout);
  const anchor = useRef<{ index: number; offset: number } | null>(null);

  const viewport = useCallback(() => {
    const top = root.current?.getBoundingClientRect().top ?? 0;
    const frame = scroller?.current?.getBoundingClientRect();
    return { top: (frame?.top ?? 0) - top, height: frame?.height ?? window.innerHeight };
  }, [scroller]);

  const measure = useCallback(() => {
    const { rows, headers } = latest.current;
    const { top, height } = viewport();
    const from = findAt(rows, top - OVERSCAN);
    const to = findAt(rows, top + height + OVERSCAN);
    const head = findAt(headers, top - OVERSCAN);
    const headTo = findAt(headers, top + height + OVERSCAN);
    setView((v) => (v.from === from && v.to === to && v.head === head && v.headTo === headTo ? v : { from, to, head, headTo }));
    const row = rows[findAt(rows, top)];
    anchor.current = row && top > 0 ? { index: row.first, offset: top - row.top } : null;
    onGroup?.(headers[findAt(headers, top + 1)] ?? null);
  }, [viewport, onGroup]);

  useLayoutEffect(() => {
    const element = root.current;
    if (!element) return;
    setWidth(element.clientWidth);
    const observer = new ResizeObserver(() => setWidth(element.clientWidth));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const scrollBy = useCallback(
    (delta: number) => (scroller ? scroller.current : window)?.scrollBy({ top: delta, behavior: "instant" }),
    [scroller],
  );

  useLayoutEffect(() => {
    // Keep the same picture at the top when the size or the window changes.
    const before = latest.current;
    latest.current = layout;
    const at = anchor.current;
    if (at && before !== layout && layout.rows.length && before.total === layout.total) {
      const row = layout.rows[rowOf(layout, at.index)]!;
      const old = before.rows[rowOf(before, at.index)];
      const scale = old ? row.height / old.height : 1;
      scrollBy(row.top + at.offset * scale - viewport().top);
    }
    measure();
  }, [layout, measure, viewport, scrollBy]);

  useEffect(() => {
    const target: HTMLElement | Window | null = scroller ? scroller.current : window;
    let frame = 0;
    const onScroll = (): void => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(measure);
    };
    target?.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll);
    return () => {
      cancelAnimationFrame(frame);
      target?.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onScroll);
    };
  }, [scroller, measure]);

  useImperativeHandle(
    handle,
    () => ({
      layout: () => latest.current,
      scrollToIndex: (index, align = "nearest") => {
        const row = latest.current.rows[rowOf(latest.current, index)];
        if (!row) return;
        const { top, height } = viewport();
        const margin = headerHeight + 8;
        if (align === "start") scrollBy(row.top - headerHeight - top);
        else if (row.top - margin < top) scrollBy(row.top - margin - top);
        else if (row.top + row.height + 24 > top + height) scrollBy(row.top + row.height + 24 - top - height);
      },
    }),
    [viewport, scrollBy, headerHeight],
  );

  const rows = layout.rows.slice(view.from, view.to + 1);
  const first = rows[0]?.first ?? 0;
  const last = rows.length ? rows[rows.length - 1]!.first + rows[rows.length - 1]!.widths.length - 1 : -1;
  useEffect(() => {
    if (last >= first) onRange?.(first, last);
  }, [first, last, onRange]);

  return (
    <div
      ref={root}
      role="list"
      aria-label={label}
      className="relative w-full [overflow-anchor:none]"
      style={{ height: layout.height }}
    >
      {renderHeader &&
        layout.headers.slice(view.head, view.headTo + 1).map((header) => (
          <div
            key={`h${header.first}`}
            role="presentation"
            className="absolute inset-x-0 flex items-end pb-2"
            style={{ top: header.top, height: headerHeight }}
          >
            {renderHeader(header)}
          </div>
        ))}
      {rows.map((row) => {
        let x = 0;
        return row.widths.map((w, i) => {
          const style: CSSProperties = { top: row.top, left: x, width: w, height: row.height };
          x += w + gap;
          return (
            <div key={row.first + i} role="listitem" className="absolute" style={style}>
              {renderItem(row.first + i)}
            </div>
          );
        });
      })}
    </div>
  );
});

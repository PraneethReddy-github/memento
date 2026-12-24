import { cx, format, type PhotoGridHandle } from "@memento/ui";
import { Film, Image as ImageIcon } from "lucide-react";
import {
  useCallback,
  useEffect,
  useImperativeHandle,
  useState,
  type MouseEvent,
  type Ref,
  type RefObject,
} from "react";
import type { Asset } from "../../lib/types";
import { RightClick, type MenuEntry } from "../menu";
import type { Source } from "./source";

const ROW = 44;
const COLUMNS =
  "grid grid-cols-[2.75rem_minmax(10rem,3fr)_minmax(9rem,1.4fr)_7rem_5.5rem_minmax(6rem,1fr)] items-center gap-3 px-5";

interface Props {
  source: Source;
  scroller: RefObject<HTMLDivElement | null>;
  handle: Ref<PhotoGridHandle>;
  selected: ReadonlySet<string>;
  focus: number;
  onPress: (index: number, asset: Asset | undefined, event: MouseEvent) => void;
  onOpen: (index: number) => void;
  menuFor: (index: number) => () => MenuEntry[];
}

const NO_LAYOUT = { rows: [], headers: [], height: 0, total: 0 };

/** Dense table of the same items. */
export function AssetList({ source, scroller, handle, selected, focus, onPress, onOpen, menuFor }: Props) {
  const total = source.shapes.ratios.length;
  const [view, setView] = useState({ from: 0, to: 40 });
  const { onRange } = source;

  const measure = useCallback(() => {
    const box = scroller.current;
    if (!box) return;
    const from = Math.max(0, Math.floor(box.scrollTop / ROW) - 10);
    const to = Math.min(total - 1, Math.ceil((box.scrollTop + box.clientHeight) / ROW) + 10);
    setView((v) => (v.from === from && v.to === to ? v : { from, to }));
    onRange(from, Math.max(from, to));
  }, [scroller, total, onRange]);

  useEffect(() => {
    const box = scroller.current;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- the scroll position exists only after mounting
    measure();
    box?.addEventListener("scroll", measure, { passive: true });
    window.addEventListener("resize", measure);
    return () => {
      box?.removeEventListener("scroll", measure);
      window.removeEventListener("resize", measure);
    };
  }, [scroller, measure]);

  useImperativeHandle(handle, () => ({
    layout: () => NO_LAYOUT,
    scrollToIndex: (index) => {
      const box = scroller.current;
      if (!box) return;
      const top = index * ROW;
      if (top < box.scrollTop) box.scrollTop = top;
      else if (top + ROW * 2 > box.scrollTop + box.clientHeight) box.scrollTop = top + ROW * 2 - box.clientHeight;
    },
  }));

  const rows = Array.from({ length: Math.max(0, view.to - view.from + 1) }, (_, i) => view.from + i);
  return (
    <div role="table" aria-label="Media" aria-rowcount={total}>
      <div
        role="row"
        className={cx(COLUMNS, "sticky top-0 z-10 h-8 border-b border-line bg-canvas text-xs font-medium text-ink-3")}
      >
        <span role="columnheader" />
        <span role="columnheader">Name</span>
        <span role="columnheader">Taken</span>
        <span role="columnheader">Dimensions</span>
        <span role="columnheader" className="text-right">
          Size
        </span>
        <span role="columnheader">State</span>
      </div>
      <div className="relative" style={{ height: total * ROW }}>
        {rows.map((index) => {
          const asset = source.get(index);
          const chosen = !!asset && selected.has(asset.id);
          return (
            <RightClick key={index} entries={menuFor(index)}>
              <div
                role="row"
                aria-selected={chosen}
                onClick={(e) => onPress(index, asset, e)}
                onDoubleClick={() => onOpen(index)}
                className={cx(
                  COLUMNS,
                  "absolute inset-x-0 border-b border-line",
                  chosen ? "bg-accent-soft" : "hover:bg-hover",
                  index === focus && "outline-1 -outline-offset-1 outline-accent",
                )}
                style={{ top: index * ROW, height: ROW }}
              >
                {asset ? (
                  <>
                    <span role="cell" className="size-9 overflow-hidden rounded bg-press">
                      {asset.status === "ready" && (
                        <img src={`/media/${asset.id}/thumb`} alt="" className="size-full object-cover" />
                      )}
                    </span>
                    <span role="cell" className="flex min-w-0 items-center gap-2">
                      {asset.kind === "video" ? (
                        <Film className="size-3.5 shrink-0 text-ink-3" />
                      ) : (
                        <ImageIcon className="size-3.5 shrink-0 text-ink-3" />
                      )}
                      <span className="truncate font-medium">{asset.original_name}</span>
                    </span>
                    <span role="cell" className="truncate text-ink-2">
                      {format.taken(asset.captured_at)}
                    </span>
                    <span role="cell" className="tabular-nums text-ink-2">
                      {asset.width ? `${asset.width} × ${asset.height}` : "–"}
                    </span>
                    <span role="cell" className="text-right tabular-nums text-ink-2">
                      {format.bytes(asset.size)}
                    </span>
                    <span role="cell" className="truncate text-ink-3">
                      {stateOf(asset)}
                    </span>
                  </>
                ) : (
                  <span className="col-span-6 h-3 w-1/2 rounded bg-press" />
                )}
              </div>
            </RightClick>
          );
        })}
      </div>
    </div>
  );
}

function stateOf(asset: Asset): string {
  if (asset.status === "error") return asset.error ?? "Damaged";
  if (asset.status === "pending") return "Processing";
  if (asset.missing) return "File not available";
  if (asset.approval === "pending") return "Waiting for approval";
  if (asset.excluded) return "Hidden";
  if (asset.privacy_hold && !asset.hold_override) return "Held back";
  if (asset.featured) return "Highlight";
  return "";
}

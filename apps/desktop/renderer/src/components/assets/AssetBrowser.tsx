import {
  Button,
  cx,
  format,
  Note,
  PhotoGrid,
  Segmented,
  Skeleton,
  toast,
  verticalNeighbour,
  type GridHeader,
  type PhotoGridHandle,
} from "@memento/ui";
import { ChevronDown, CircleAlert, Info, LayoutGrid, List, Rows3 } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type KeyboardEvent, type MouseEvent, type ReactNode } from "react";
import { usePreferences } from "../../lib/store";
import type { Asset } from "../../lib/types";
import { IconButton, Menu, RightClick } from "../menu";
import { useAssetActions } from "./actions";
import { AssetList } from "./AssetList";
import { Inspector } from "./Inspector";
import { Lightbox } from "./Lightbox";
import { Scrubber } from "./Scrubber";
import type { Source } from "./source";
import { Tile } from "./Tile";

interface Props {
  source: Source;
  eventId: string | null;
  collection?: { id: string; name: string };
  /** Filters and other controls at the start of the toolbar. */
  toolbar?: ReactNode;
  /** Shown between toolbar and grid. */
  banner?: ReactNode;
  empty: ReactNode;
  /** Turns the view into a list of decisions: the selected items can be accepted or rejected together. */
  decision?: { accept: string; reject: string; run: (ids: string[], accept: boolean) => Promise<unknown> };
}

const GAP = 4;

/** Virtualised media browser with selection, keyboard control, context menu, inspector and viewer. */
export function AssetBrowser({ source, eventId, collection, toolbar, banner, empty, decision }: Props) {
  const { thumb, layout: view, inspector, set } = usePreferences();
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [focus, setFocus] = useState(-1);
  const [open, setOpen] = useState<number | null>(null);
  const [current, setCurrent] = useState<GridHeader | null>(null);
  const anchor = useRef(-1);
  const scroller = useRef<HTMLDivElement>(null);
  const grid = useRef<PhotoGridHandle>(null);
  const actions = useAssetActions(eventId, collection);
  const total = source.shapes.ratios.length;
  const { get, ids: loadIds } = source;
  const timeline = new Set(source.shapes.groups.map((g) => g.day?.slice(0, 7))).size > 1;

  // Another filter is another list: start again at the top.
  const [key, setKey] = useState(source.key);
  if (key !== source.key) {
    setKey(source.key);
    setSelected(new Set());
    setFocus(-1);
    setOpen(null);
  }
  useEffect(() => {
    scroller.current?.scrollTo({ top: 0, behavior: "instant" });
  }, [source.key]);

  const range = useCallback(
    async (to: number) => {
      const from = anchor.current < 0 ? to : anchor.current;
      const ids = await loadIds(Math.min(from, to), Math.abs(to - from) + 1);
      setSelected(new Set(ids));
    },
    [loadIds],
  );

  const toggle = useCallback((index: number, id: string) => {
    anchor.current = index;
    setFocus(index);
    setSelected((before) => {
      const next = new Set(before);
      if (!next.delete(id)) next.add(id);
      return next;
    });
  }, []);

  const only = useCallback((index: number, id: string | undefined) => {
    anchor.current = index;
    setFocus(index);
    setSelected(new Set(id ? [id] : []));
  }, []);

  const press = (index: number, asset: Asset | undefined, e: MouseEvent): void => {
    if (!asset) return;
    if (e.shiftKey) {
      setFocus(index);
      void range(index);
    } else if (e.ctrlKey || e.metaKey) toggle(index, asset.id);
    else only(index, asset.id);
  };

  const move = (to: number, extend: boolean): void => {
    const index = Math.min(total - 1, Math.max(0, to));
    grid.current?.scrollToIndex(index);
    if (extend) {
      setFocus(index);
      void range(index);
    } else only(index, get(index)?.id);
  };

  // Items reached with the keyboard may arrive after the focus moved on to them.
  const focused = focus >= 0 ? get(focus) : undefined;
  useEffect(() => {
    if (focused && selected.size === 0 && anchor.current === focus) setSelected(new Set([focused.id]));
  }, [focused, focus, selected]);

  const chosen = [...selected];
  const [deciding, setDeciding] = useState(false);
  const decide = async (accept: boolean): Promise<void> => {
    if (!decision) return;
    setDeciding(true);
    try {
      await decision.run(chosen, accept);
      only(-1, undefined);
    } catch (error) {
      toast.bad(error);
    } finally {
      setDeciding(false);
    }
  };
  const onKeyDown = (e: KeyboardEvent): void => {
    if (e.defaultPrevented || open !== null || !total) return;
    const at = Math.max(0, focus);
    const layout = grid.current?.layout();
    const vertical = (d: 1 | -1): number => (layout?.rows.length ? verticalNeighbour(layout, at, d, GAP) : at + d);
    const mod = e.ctrlKey || e.metaKey;
    const steps: Record<string, () => number> = {
      ArrowRight: () => (focus < 0 ? 0 : at + 1),
      ArrowLeft: () => at - 1,
      ArrowDown: () => (focus < 0 ? 0 : vertical(1)),
      ArrowUp: () => vertical(-1),
      Home: () => 0,
      End: () => total - 1,
    };
    const step = steps[e.key];
    if (step) move(step(), e.shiftKey);
    else if (mod && e.key.toLowerCase() === "a") void loadIds().then((all) => setSelected(new Set(all)));
    else if (mod) return;
    else if (e.key === "Escape") only(-1, undefined);
    else if ((e.key === "Enter" || e.key === " ") && focus >= 0) setOpen(focus);
    else if (!chosen.length) return;
    else if (e.key === "Delete" || e.key === "Backspace")
      if (focused?.trashed_at) actions.purge(chosen);
      else actions.trash(chosen);
    else if (e.key.toLowerCase() === "f") actions.featured(chosen, !focused?.featured);
    else if (e.key.toLowerCase() === "h") actions.excluded(chosen, !focused?.excluded);
    else return;
    e.preventDefault();
  };

  const menuFor = (index: number) => () => {
    const asset = get(index);
    if (!asset) return [];
    // Right-clicking outside the selection acts on the item under the pointer alone.
    if (!selected.has(asset.id)) {
      queueMicrotask(() => only(index, asset.id));
      return actions.menu([asset.id], asset);
    }
    return actions.menu(chosen, asset);
  };

  const renderItem = (index: number): ReactNode => {
    const asset = get(index);
    return (
      <RightClick entries={menuFor(index)}>
        <div className="size-full">
          <Tile
            asset={asset}
            selected={!!asset && selected.has(asset.id)}
            focused={index === focus}
            selecting={selected.size > 1}
            cover
            onPress={(e) => press(index, asset, e)}
            onToggle={(e) => {
              e.stopPropagation();
              if (asset) toggle(index, asset.id);
            }}
            onOpen={() => setOpen(index)}
          />
        </div>
      </RightClick>
    );
  };

  return (
    <div className="flex min-h-0 flex-1">
      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex min-h-11 shrink-0 flex-wrap items-center gap-2 border-b border-line px-5 py-1.5">
          {toolbar}
          <div className="flex-1" />
          {decision && selected.size > 0 && (
            <>
              <Button size="sm" busy={deciding} onClick={() => void decide(false)}>
                {decision.reject}
              </Button>
              <Button size="sm" variant="primary" busy={deciding} onClick={() => void decide(true)}>
                {decision.accept}
              </Button>
            </>
          )}
          {selected.size > 1 ? (
            <Menu entries={actions.menu(chosen, focused)} align="end">
              <Button size="sm" variant="ghost" className="text-accent-text">
                {format.plural(selected.size, "item")} selected <ChevronDown className="size-3.5" />
              </Button>
            </Menu>
          ) : (
            <span className="px-1 tabular-nums text-ink-3">{format.plural(total, "item")}</span>
          )}
          {view !== "list" && (
            <input
              type="range"
              aria-label="Thumbnail size"
              title="Thumbnail size"
              min={90}
              max={420}
              step={10}
              value={thumb}
              onChange={(e) => set({ thumb: Number(e.target.value) })}
              className="w-24"
            />
          )}
          <Segmented
            size="sm"
            label="Layout"
            value={view}
            onChange={(layout) => set({ layout })}
            options={[
              { value: "natural", label: <Rows3 className="size-3.5" />, title: "Original shapes" },
              { value: "square", label: <LayoutGrid className="size-3.5" />, title: "Square tiles" },
              { value: "list", label: <List className="size-3.5" />, title: "List" },
            ]}
          />
          <IconButton
            label={inspector ? "Hide details" : "Show details"}
            icon={<Info />}
            active={inspector}
            onClick={() => set({ inspector: !inspector })}
          />
        </div>
        {banner}
        <div className="relative min-h-0 flex-1">
          <div
            ref={scroller}
            tabIndex={0}
            onKeyDown={onKeyDown}
            onClick={(e) => e.target === e.currentTarget && only(-1, undefined)}
            className={cx(
              "h-full overflow-y-auto outline-none",
              view !== "list" && "pb-10 pl-5 pt-1",
              view !== "list" && (timeline ? "pr-11 [scrollbar-width:none]" : "pr-5"),
            )}
          >
            {source.error ? (
              <div className="p-5">
                <Note tone="bad" icon={<CircleAlert />}>
                  {source.error.message}
                </Note>
              </div>
            ) : source.loading ? (
              <GridSkeleton size={thumb} />
            ) : total === 0 ? (
              empty
            ) : view === "list" ? (
              <AssetList
                source={source}
                scroller={scroller}
                handle={grid}
                selected={selected}
                focus={focus}
                onPress={press}
                onOpen={setOpen}
                menuFor={menuFor}
              />
            ) : (
              <PhotoGrid
                handle={grid}
                label="Media"
                shapes={source.shapes}
                size={thumb}
                gap={GAP}
                mode={view}
                scroller={scroller}
                onRange={source.onRange}
                onGroup={setCurrent}
                renderItem={renderItem}
                renderHeader={(header) => (
                  <DayHeader
                    header={header}
                    onSelect={() =>
                      void loadIds(header.first, header.group.count).then((ids) => {
                        anchor.current = header.first;
                        setSelected((before) => new Set([...before, ...ids]));
                      })
                    }
                  />
                )}
              />
            )}
          </div>
          {view !== "list" && timeline && (
            <Scrubber
              shapes={source.shapes}
              current={current}
              onJump={(index) => grid.current?.scrollToIndex(index, "start")}
            />
          )}
        </div>
      </div>
      {inspector && open === null && <Inspector selected={chosen} focused={focused} actions={actions} />}
      {open !== null && (
        <Lightbox
          index={open}
          total={total}
          get={get}
          onRange={source.onRange}
          actions={actions}
          onIndex={(index) => {
            setOpen(index);
            only(index, get(index)?.id);
          }}
          onClose={() => {
            setOpen(null);
            grid.current?.scrollToIndex(open);
            scroller.current?.focus();
          }}
        />
      )}
      {actions.dialogs}
    </div>
  );
}

function DayHeader({ header, onSelect }: { header: GridHeader; onSelect: () => void }) {
  return (
    <div className="group flex items-baseline gap-2">
      <h2 className="font-semibold">{format.day(header.group.day)}</h2>
      <span className="text-xs tabular-nums text-ink-3">{format.count(header.group.count)}</span>
      <button
        type="button"
        onClick={onSelect}
        className="rounded px-1 text-xs font-medium text-accent-text opacity-0 transition-opacity hover:underline focus-visible:opacity-100 group-hover:opacity-100"
      >
        Select day
      </button>
    </div>
  );
}

function GridSkeleton({ size }: { size: number }) {
  return (
    <div className="flex flex-wrap gap-1 pt-11" aria-label="Loading">
      {[1.5, 0.75, 1.33, 1.5, 1, 1.78, 0.8, 1.5, 1.33, 0.75, 1.5, 1.2].map((ratio, i) => (
        <div key={i} className="grow" style={{ height: size, flexBasis: size * ratio }}>
          <Skeleton className="size-full rounded-[3px]" />
        </div>
      ))}
    </div>
  );
}

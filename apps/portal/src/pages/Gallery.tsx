import {
  Button,
  cx,
  EMPTY,
  Empty,
  format,
  Note,
  PhotoGrid,
  Skeleton,
  usePages,
  type GridHeader,
  type PhotoGridHandle,
  type Shapes,
} from "@memento/ui";
import { useQuery } from "@tanstack/react-query";
import { CircleCheckBig, Download, Heart, Images, ListFilter, Search, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router";
import { DownloadSheet } from "../components/DownloadSheet";
import { EventHeader } from "../components/Event";
import { FilterSheet, type Filter } from "../components/FilterSheet";
import { Tile } from "../components/Tile";
import { Viewer } from "../components/Viewer";
import { get, queryClient, useAction } from "../lib/api";
import { useFavorite } from "../lib/favorites";
import type { Item, Me, Overview } from "../lib/types";

const FILTERS = ["kind", "category_id", "date_from", "date_to"] as const;

export function Gallery({ me }: { me: Me }) {
  const navigate = useNavigate();
  const location = useLocation();
  const [params, setParams] = useSearchParams();
  const section = params.get("section") ?? "all";
  const collection = params.get("collection_id");
  const filter = Object.fromEntries(FILTERS.map((k) => [k, params.get(k) ?? ""])) as unknown as Filter;
  const query = useMemo(() => Object.fromEntries(params), [params]);
  const filtered = FILTERS.some((k) => filter[k]);

  const overview = useQuery({
    queryKey: ["gallery", "overview"],
    queryFn: () => get<Overview>("/api/gallery"),
    refetchInterval: 30_000,
  });
  const layout = useQuery({
    queryKey: ["gallery", "list", query, "layout"],
    queryFn: () => get<Shapes>("/api/gallery/layout", query),
  });
  // New approvals change the numbers first; the lists follow only then.
  const mark = overview.data && `${overview.data.items}/${overview.data.bytes}`;
  const lastMark = useRef(mark);
  useEffect(() => {
    if (mark && lastMark.current && lastMark.current !== mark)
      void queryClient.invalidateQueries({ queryKey: ["gallery", "list"] });
    lastMark.current = mark;
  }, [mark]);

  const shapes = layout.data ?? EMPTY;
  const total = shapes.ratios.length;
  const load = useCallback(
    (offset: number, limit: number) => get<Item[]>("/api/gallery/items", { ...query, offset, limit }),
    [query],
  );
  const { get: item, onRange } = usePages<Item>(["gallery", "list", query], total, load);

  const [square, setSquare] = useState(() => localStorage.getItem("grid") === "square");
  const [selected, setSelected] = useState<ReadonlySet<string> | null>(null);
  const [filtering, setFiltering] = useState(false);
  const [downloading, setDownloading] = useState<string[] | null>(null);
  const lastPicked = useRef(0);
  const grid = useRef<PhotoGridHandle>(null);
  const favorite = useFavorite();
  const everything = useAction(() => get<string[]>("/api/gallery/ids", query));

  // The open picture lives in the history, so that the back button of the phone closes it.
  const view = (location.state as { view?: number } | null)?.view;
  const show = useCallback(
    (index: number, replace: boolean) =>
      void navigate({ search: location.search }, { state: { view: index }, replace, preventScrollReset: true }),
    [navigate, location.search],
  );
  const paged = useCallback(
    (index: number) => {
      show(index, true);
      grid.current?.scrollToIndex(index);
    },
    [show],
  );
  const close = useCallback(() => void navigate(-1), [navigate]);

  const pick = async (index: number, range: boolean): Promise<void> => {
    const id = item(index)?.id;
    if (!id) return;
    let ids = [id];
    if (range && selected) {
      const all = await everything.mutateAsync();
      const [from, to] = [Math.min(lastPicked.current, index), Math.max(lastPicked.current, index)];
      ids = all.slice(from, to + 1);
    }
    lastPicked.current = index;
    setSelected((now) => {
      const next = new Set(now);
      if (ids.length === 1 && next.has(id)) next.delete(id);
      else ids.forEach((i) => next.add(i));
      return next;
    });
  };

  const [today] = useState(() => window.innerWidth);
  const size = today < 640 ? (square ? 118 : 150) : square ? 170 : 220;
  const chosen = overview.data?.collections.find((c) => c.id === collection);
  const home = section === "all" && !collection && !filtered;
  const sections = overview.data?.sections.filter((s) => s.items > 0 || s.key === section) ?? [];

  const choose = (next: Record<string, string>): void => {
    setSelected(null);
    setParams(next, { preventScrollReset: true });
  };

  return (
    <>
      <div className="mx-auto max-w-[1800px] sm:px-6">
        {home && (
          <div className="px-4 pt-[env(safe-area-inset-top)] sm:px-0 sm:pt-6">
            <div className="-mx-4 sm:mx-0">
              <div className="[&_h1]:px-4 [&_p]:px-4 sm:[&_h1]:px-0 sm:[&_p]:px-0">
                <EventHeader event={me.event} cover={me.event.has_cover ? "/api/cover" : null} compact />
              </div>
            </div>
            {overview.data && overview.data.items > 0 && (
              <p className="mt-2 text-[15px] tabular-nums text-ink-3">
                {format.plural(overview.data.items - overview.data.videos, "photo")}
                {overview.data.videos > 0 && `, ${format.plural(overview.data.videos, "video")}`},{" "}
                {format.bytes(overview.data.bytes)}
              </p>
            )}
            <MatchNote me={me} />
            {overview.data && overview.data.collections.length > 0 && <Collections list={overview.data.collections} />}
          </div>
        )}
        {!home && (
          <div className="flex items-start gap-3 px-4 pb-1 pt-[calc(1.25rem+env(safe-area-inset-top))] sm:px-0">
            <div className="min-w-0 flex-1">
              <h1 className="font-title text-[1.75rem] font-semibold leading-tight tracking-tight">
                {chosen?.name ??
                  (collection ? "Collection" : sections.find((s) => s.key === section)?.title) ??
                  "Memories"}
              </h1>
              <p className="mt-1 text-[15px] text-ink-2">
                {layout.data && format.plural(total, "item")}
                {chosen?.description && ` · ${chosen.description}`}
              </p>
            </div>
            <Button
              variant="ghost"
              size="lg"
              className="-mr-3"
              icon={<X className="size-5" />}
              onClick={() => choose({})}
            >
              Close
            </Button>
          </div>
        )}
      </div>

      <div className="sticky top-0 z-10 bg-canvas pt-[env(safe-area-inset-top)]">
        <div className="mx-auto flex max-w-[1800px] items-center gap-1 px-2 py-2 sm:px-6">
          <nav aria-label="Sections" className="no-scrollbar flex min-w-0 flex-1 gap-1.5 overflow-x-auto px-2 sm:px-0">
            {overview.isPending && <Skeleton className="h-11 w-72 rounded-full" />}
            {sections.map((s) => (
              <Link
                key={s.key}
                to={s.key === "all" ? "/" : `/?section=${s.key}`}
                onClick={() => setSelected(null)}
                aria-current={section === s.key && !collection ? "page" : undefined}
                className={cx(
                  "flex h-11 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full px-4 text-[15px] font-medium transition-colors",
                  section === s.key && !collection ? "bg-ink text-canvas" : "bg-panel text-ink-2 hover:bg-press",
                )}
              >
                {s.title}
                <span
                  className={cx(
                    "text-sm tabular-nums",
                    section === s.key && !collection ? "text-canvas/80" : "text-ink-3",
                  )}
                >
                  {format.count(s.items)}
                </span>
              </Link>
            ))}
          </nav>
          <Tool label="Filter and view" active={filtered} icon={<ListFilter />} onClick={() => setFiltering(true)} />
          <Tool
            label={selected ? "End selection" : "Select"}
            active={selected !== null}
            icon={selected ? <X /> : <CircleCheckBig />}
            onClick={() => setSelected(selected ? null : new Set())}
          />
        </div>
      </div>

      <div className="mx-auto max-w-[1800px] sm:px-6">
        {layout.isPending ? (
          <GridSkeleton />
        ) : layout.isError ? (
          <Empty
            title="The gallery could not be loaded"
            action={
              <Button size="lg" onClick={() => void layout.refetch()}>
                Try again
              </Button>
            }
          >
            {layout.error.message}
          </Empty>
        ) : total === 0 ? (
          <Nothing me={me} home={home} filtered={filtered} />
        ) : (
          <PhotoGrid
            handle={grid}
            label="Photos and videos"
            shapes={shapes}
            size={size}
            gap={3}
            mode={square ? "square" : "natural"}
            headerHeight={48}
            onRange={onRange}
            renderHeader={DayHeader}
            renderItem={(index) => {
              const shown = item(index);
              return (
                <Tile
                  item={shown}
                  selected={selected && shown ? selected.has(shown.id) : null}
                  onOpen={() => show(index, false)}
                  onSelect={(range) => void pick(index, range)}
                />
              );
            }}
          />
        )}
      </div>

      {selected && (
        <div
          role="toolbar"
          aria-label="Selection"
          className="fixed inset-x-0 bottom-0 z-30 border-t border-line bg-raised pb-[env(safe-area-inset-bottom)] shadow-pop"
        >
          <div className="mx-auto flex min-h-[4.5rem] max-w-3xl items-center gap-2 px-4">
            <div className="min-w-0 flex-1">
              <p role="status" className="truncate font-semibold tabular-nums">
                {selected.size ? `${format.count(selected.size)} selected` : "Tap to select"}
              </p>
              <button
                type="button"
                disabled={everything.isPending}
                className="-my-1 py-1 text-[15px] font-medium text-accent-text"
                onClick={() =>
                  selected.size === total
                    ? setSelected(new Set())
                    : everything.mutate(undefined, { onSuccess: (ids) => setSelected(new Set(ids)) })
                }
              >
                {selected.size === total ? "Select none" : `Select all ${format.count(total)}`}
              </button>
            </div>
            <Tool
              label="Add to favorites"
              icon={<Heart />}
              disabled={!selected.size || selected.size > 200 || favorite.isPending}
              onClick={() =>
                favorite.mutate({ ids: [...selected], favorite: true }, { onSuccess: () => setSelected(null) })
              }
            />
            {me.features.downloads && (
              <Button
                size="lg"
                variant="primary"
                disabled={!selected.size}
                icon={<Download className="size-5" />}
                onClick={() => setDownloading([...selected])}
              >
                Download
              </Button>
            )}
          </div>
        </div>
      )}
      {filtering && (
        <FilterSheet
          value={filter}
          categories={overview.data?.categories ?? []}
          square={square}
          onSquare={(next) => {
            localStorage.setItem("grid", next ? "square" : "natural");
            setSquare(next);
          }}
          onClose={() => setFiltering(false)}
          onApply={(next) => {
            setFiltering(false);
            const kept = Object.entries({ ...query, ...next }).filter(([, v]) => v);
            choose(Object.fromEntries(kept));
          }}
        />
      )}
      {downloading && (
        <DownloadSheet
          ids={downloading}
          me={me}
          onClose={() => {
            setDownloading(null);
            setSelected(null);
          }}
        />
      )}
      {view !== undefined && total > 0 && (
        <Viewer
          index={Math.min(view, total - 1)}
          total={total}
          get={item}
          onRange={onRange}
          onIndex={paged}
          onClose={close}
          me={me}
        />
      )}
    </>
  );
}

function Tool({
  label,
  icon,
  active,
  disabled,
  onClick,
}: {
  label: string;
  icon: ReactNode;
  active?: boolean;
  disabled?: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      disabled={disabled}
      onClick={onClick}
      className={cx(
        "grid size-11 shrink-0 place-items-center rounded-full transition-colors disabled:opacity-40 [&_svg]:size-[22px] [&_svg]:stroke-[1.8]",
        active ? "bg-accent-soft text-accent-text" : "text-ink-2 hover:bg-hover hover:text-ink",
      )}
    >
      {icon}
    </button>
  );
}

const DayHeader = ({ group }: GridHeader): ReactNode => (
  <h2 className="px-4 text-[15px] font-semibold sm:px-0">{format.day(group.day)}</h2>
);

function Collections({ list }: { list: Overview["collections"] }) {
  return (
    <section aria-labelledby="collections" className="mt-7">
      <h2 id="collections" className="mb-3 text-lg font-semibold">
        Shared collections
      </h2>
      <ul className="no-scrollbar -mx-4 flex gap-3 overflow-x-auto px-4 pb-2 sm:mx-0 sm:px-0">
        {list.map((c) => (
          <li key={c.id} className="w-40 shrink-0 sm:w-52">
            <Link to={`/?collection_id=${c.id}`} className="block rounded-xl">
              <img
                src={`/media/${c.cover}/thumb`}
                alt=""
                loading="lazy"
                className="aspect-[4/3] w-full rounded-xl bg-press object-cover"
              />
              <span className="mt-2 block truncate font-medium">{c.name}</span>
              <span className="block text-[15px] text-ink-3">{format.plural(c.items, "item")}</span>
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Says honestly where the search for the person's photos stands. */
function MatchNote({ me }: { me: Me }) {
  if (!me.features.face_matching || me.registration !== "face") return null;
  const add = (text: string): ReactNode => (
    <Link to="/register" className="shrink-0 py-1.5 font-semibold text-accent-text">
      {text}
    </Link>
  );
  const notes: Record<Me["match_state"], [ReactNode, ReactNode?]> = {
    none: me.references.length
      ? ["Your photo is saved. The search for you starts shortly."]
      : ["Add a photo of your face so that your pictures can be found.", add("Add photo")],
    waiting: ["The organiser’s computer is looking for you in the photos."],
    review: ["Photos that may show you were found. They appear here once the organiser has confirmed them."],
    no_match: [
      "You were not found in the photos so far. Another photo of your face can help, or the organiser adds pictures by hand.",
      add("Add photo"),
    ],
    linked: [null],
  };
  const [text, action] = notes[me.match_state];
  return text ? (
    <div className="mt-5" role="status">
      <Note icon={<Search />} action={action}>
        {text}
      </Note>
    </div>
  ) : null;
}

function Nothing({ me, home, filtered }: { me: Me; home: boolean; filtered: boolean }) {
  if (filtered || !home)
    return (
      <Empty icon={<ListFilter />} title="Nothing here">
        {filtered ? "No picture fits this filter." : "Pictures appear here as soon as there are any."}
      </Empty>
    );
  return (
    <Empty
      icon={<Images />}
      title="No photos for you yet"
      action={
        me.features.contributions && (
          <Link
            to="/uploads"
            className="inline-flex min-h-12 items-center rounded-xl border border-line-strong/60 px-5 font-medium"
          >
            Upload your own photos
          </Link>
        )
      }
    >
      The organiser decides what is shared. Your gallery fills by itself, so just come back later.
    </Empty>
  );
}

function GridSkeleton() {
  return (
    <div aria-hidden className="grid grid-cols-3 gap-[3px] pt-12 sm:grid-cols-6">
      {Array.from({ length: 18 }, (_, i) => (
        <Skeleton key={i} className="aspect-square rounded-none" />
      ))}
    </div>
  );
}

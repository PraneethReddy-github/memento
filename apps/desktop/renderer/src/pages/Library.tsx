import { Button, Empty, format, Input, Note, Segmented, Select, toast } from "@memento/ui";
import { useQuery } from "@tanstack/react-query";
import {
  ChevronDown,
  Copy,
  Filter,
  ImagePlus,
  Images,
  Info,
  Map as MapIcon,
  RefreshCw,
  Search,
  Trash2,
  X,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { AssetBrowser } from "../components/assets/AssetBrowser";
import { useLibrary, useList } from "../components/assets/source";
import { Menu, type MenuEntry } from "../components/menu";
import { PageHeader } from "../components/Page";
import { post, url, useAction } from "../lib/api";
import { useFacets, useModels, useParticipants, useScope } from "../lib/queries";
import { useDialogs } from "../lib/store";
import type { Asset, AssetFilter, AssetView } from "../lib/types";

const VIEWS: { value: AssetView; label: string; count?: string }[] = [
  { value: "library", label: "All media", count: "library" },
  { value: "featured", label: "Highlights", count: "featured" },
  { value: "best", label: "Best shots" },
  { value: "blurry", label: "Possibly blurry", count: "blurry" },
  { value: "unclassified", label: "Unclassified" },
  { value: "excluded", label: "Hidden from participants", count: "excluded" },
  { value: "contributions", label: "Uploaded by participants", count: "contributions" },
  { value: "problems", label: "Needs attention", count: "problems" },
  { value: "trash", label: "Trash", count: "trash" },
];

const SORTS: { value: NonNullable<AssetFilter["sort"]>; label: string }[] = [
  { value: "captured", label: "Newest first" },
  { value: "captured_asc", label: "Oldest first" },
  { value: "added", label: "Recently added" },
  { value: "name", label: "Name" },
  { value: "size", label: "File size" },
  { value: "quality", label: "Technical quality" },
];

const KEYS = [
  "view",
  "kind",
  "category_id",
  "tag_id",
  "participant_id",
  "contributor_id",
  "date_from",
  "date_to",
  "country",
  "city",
  "people",
  "sort",
] as const;

const PEOPLE = { any: "With people", none: "Without people", group: "Groups of three or more" } as const;

export function LibraryPage() {
  const { eventId, event, events } = useScope();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const show = useDialogs((s) => s.show);
  const { data: facets } = useFacets(eventId);
  const { data: participants = [] } = useParticipants(eventId);
  const { data: models } = useModels();
  const semantic = models?.find((m) => m.key === "search")?.installed ?? false;
  const [mode, setMode] = useState<"meaning" | "text">("meaning");
  const query = params.get("q") ?? "";
  const [draft, setDraft] = useState(query);
  const [last, setLast] = useState(query);
  if (last !== query) {
    setLast(query);
    setDraft(query);
  }
  const byMeaning = semantic && mode === "meaning" && query !== "";

  const change = (values: Record<string, string | undefined>): void =>
    setParams((before) => {
      const next = new URLSearchParams(before);
      for (const [key, value] of Object.entries(values)) {
        if (value) next.set(key, value);
        else next.delete(key);
      }
      return next;
    });

  // Typing searches after a short pause instead of on every key.
  useEffect(() => {
    if (draft === query) return;
    const timer = setTimeout(() => change({ q: draft.trim() || undefined }), 350);
    return () => clearTimeout(timer);
  });

  const filter = useMemo<AssetFilter>(() => {
    const out: Record<string, unknown> = {};
    if (eventId) out.event_id = eventId;
    for (const key of KEYS) {
      const value = params.get(key);
      if (value) out[key] = value;
    }
    const bounds = params.get("bounds")?.split(",").map(Number);
    if (bounds?.length === 4 && bounds.every(Number.isFinite)) out.bounds = bounds;
    if (query && !byMeaning) out.text = query;
    return out;
  }, [eventId, params, query, byMeaning]);

  const library = useLibrary(filter, !byMeaning);
  const found = useQuery({
    queryKey: ["assets", "search", eventId, query],
    queryFn: ({ signal }) => post<Asset[]>("/api/search", { text: query, event_id: eventId }, signal),
    enabled: byMeaning,
  });
  const results = useList(`search:${eventId}:${query}`, found.data, found.isPending, found.error);
  const source = byMeaning ? results : library;

  const view = (params.get("view") ?? "library") as AssetView;
  const purge = useAction(
    async () => {
      const ids = await post<string[]>("/api/assets/ids", { event_id: eventId, view: "trash" });
      return post<{ count: number }>("/api/assets/purge", { ids });
    },
    { onSuccess: ({ count }) => toast.good(`Deleted ${format.plural(count, "item")} permanently.`) },
  );
  const [confirming, setConfirming] = useState(false);

  const chips = chipsOf(params, facets, participants);
  const filters: MenuEntry[] = [
    {
      label: "Type",
      items: [
        {
          label: "Photos",
          checked: filter.kind === "photo",
          run: () => change({ kind: filter.kind === "photo" ? undefined : "photo" }),
        },
        {
          label: "Videos",
          checked: filter.kind === "video",
          run: () => change({ kind: filter.kind === "video" ? undefined : "video" }),
        },
      ],
    },
    {
      label: "People in the picture",
      items: Object.entries(PEOPLE).map(([value, label]) => ({
        label,
        checked: filter.people === value,
        run: () => change({ people: filter.people === value ? undefined : value }),
      })),
    },
    {
      label: "Category",
      disabled: !facets?.categories.length,
      items: (facets?.categories ?? []).map((c) => ({
        label: c.name,
        hint: format.count(c.count),
        checked: filter.category_id === c.id,
        run: () => change({ category_id: filter.category_id === c.id ? undefined : c.id }),
      })),
    },
    {
      label: "Place",
      disabled: !facets?.places.length,
      items: (facets?.places ?? []).map((p) => ({
        label: [p.city, p.country].filter(Boolean).join(", "),
        hint: format.count(p.count),
        checked: filter.city === (p.city ?? undefined) && filter.country === p.country,
        run: () => change({ country: p.country, city: p.city ?? undefined }),
      })),
    },
    {
      label: "Tag",
      disabled: !facets?.tags.length,
      items: (facets?.tags ?? []).map((t) => ({
        label: t.name,
        hint: format.count(t.count),
        checked: filter.tag_id === t.id,
        run: () => change({ tag_id: filter.tag_id === t.id ? undefined : t.id }),
      })),
    },
    {
      label: "Gallery of",
      disabled: !participants.length,
      items: participants.map((p) => ({
        label: p.display_name,
        checked: filter.participant_id === p.id,
        run: () => change({ participant_id: filter.participant_id === p.id ? undefined : p.id }),
      })),
    },
    { label: "Dates…", run: () => setDates(true) },
  ];
  const [dates, setDates] = useState(false);
  const datesShown = dates || params.has("date_from") || params.has("date_to");
  const filtered = chips.length > 0 || query !== "";

  return (
    <>
      <PageHeader
        title="Media library"
        meta={event?.name ?? "All events"}
        actions={
          <>
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-2 size-4 text-ink-3" />
              <Input
                type="search"
                aria-label="Search media"
                placeholder={semantic && mode === "meaning" ? "Describe a picture" : "Name, place, camera or tag"}
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                className="w-64 pl-8"
              />
            </div>
            <Button
              variant="ghost"
              icon={<Copy className="size-4" />}
              onClick={() => void navigate("/library/similar")}
            >
              Similar photos
            </Button>
            <Button variant="ghost" icon={<MapIcon className="size-4" />} onClick={() => void navigate("/library/map")}>
              Map
            </Button>
          </>
        }
      />
      <AssetBrowser
        source={source}
        eventId={eventId}
        toolbar={
          <>
            <Menu
              entries={VIEWS.map((v) => ({
                label: v.label,
                checked: v.value === view,
                run: () => change({ view: v.value === "library" ? undefined : v.value }),
                ...(v.count && facets
                  ? { hint: format.count(facets.views[v.count as keyof typeof facets.views]) }
                  : {}),
              }))}
            >
              <Button size="sm" variant="ghost" disabled={byMeaning}>
                {VIEWS.find((v) => v.value === view)?.label} <ChevronDown className="size-3.5" />
              </Button>
            </Menu>
            {!byMeaning && (
              <Menu entries={filters}>
                <Button size="sm" variant="ghost" icon={<Filter className="size-3.5" />}>
                  Filter
                </Button>
              </Menu>
            )}
            {query && semantic && (
              <Segmented
                size="sm"
                label="Search in"
                value={mode}
                onChange={setMode}
                options={[
                  { value: "meaning", label: "What is shown" },
                  { value: "text", label: "Names, places, tags" },
                ]}
              />
            )}
            {!byMeaning && datesShown && (
              <span className="flex items-center gap-1">
                <Input
                  type="date"
                  aria-label="From"
                  className="h-7 w-36"
                  value={params.get("date_from") ?? ""}
                  onChange={(e) => change({ date_from: e.target.value })}
                />
                –
                <Input
                  type="date"
                  aria-label="To"
                  className="h-7 w-36"
                  value={params.get("date_to") ?? ""}
                  onChange={(e) => change({ date_to: e.target.value })}
                />
                <button
                  type="button"
                  aria-label="Remove date filter"
                  className="grid size-6 place-items-center rounded text-ink-3 hover:bg-hover hover:text-ink"
                  onClick={() => {
                    setDates(false);
                    change({ date_from: undefined, date_to: undefined });
                  }}
                >
                  <X className="size-3.5" />
                </button>
              </span>
            )}
            {!byMeaning &&
              chips.map((chip) => (
                <button
                  key={chip.label}
                  type="button"
                  onClick={() => change(Object.fromEntries(chip.keys.map((k) => [k, undefined])))}
                  aria-label={`Remove filter ${chip.label}`}
                  className="flex h-6 items-center gap-1 rounded bg-accent-soft pl-2 pr-1 text-xs font-medium text-accent-text"
                >
                  {chip.label} <X className="size-3" />
                </button>
              ))}
            {!byMeaning && (
              <Select
                aria-label="Sort by"
                className="h-7 w-auto border-transparent bg-transparent text-ink-2"
                value={filter.sort ?? "captured"}
                onChange={(e) => change({ sort: e.target.value === "captured" ? undefined : e.target.value })}
              >
                {SORTS.map((s) => (
                  <option key={s.value} value={s.value}>
                    {s.label}
                  </option>
                ))}
              </Select>
            )}
          </>
        }
        banner={
          <>
            {byMeaning && !!found.data?.length && (
              <p className="border-b border-line px-5 py-2 text-ink-3">
                Best matches first. The search compares pictures with your words on this computer and can be wrong.
              </p>
            )}
            {view === "problems" && !byMeaning && <CheckFiles eventId={eventId} />}
            {view === "trash" && !byMeaning && (facets?.views.trash ?? 0) > 0 && (
              <div className="flex items-center gap-3 border-b border-line px-5 py-2 text-ink-2">
                <Info className="size-4 shrink-0" />
                <span className="flex-1">Items are deleted permanently 30 days after they were moved here.</span>
                {confirming ? (
                  <>
                    <Button size="sm" onClick={() => setConfirming(false)}>
                      Keep
                    </Button>
                    <Button size="sm" variant="danger" busy={purge.isPending} onClick={() => purge.mutate()}>
                      Delete everything in the trash
                    </Button>
                  </>
                ) : (
                  <Button size="sm" icon={<Trash2 className="size-3.5" />} onClick={() => setConfirming(true)}>
                    Empty trash…
                  </Button>
                )}
              </div>
            )}
            {query && !semantic && models && (
              <div className="px-5 pt-3">
                <Note icon={<Info />}>
                  To search by what a picture shows, add the search model in{" "}
                  <Link to="/settings?tab=models" className="font-medium text-accent-text hover:underline">
                    Settings
                  </Link>
                  .
                </Note>
              </div>
            )}
          </>
        }
        empty={
          byMeaning ? (
            <Empty icon={<Search />} title="Nothing similar found">
              Try other words, or search names, places and tags instead.
            </Empty>
          ) : filtered ? (
            <Empty
              icon={<Filter />}
              title="No media matches these filters"
              action={<Button onClick={() => setParams({})}>Clear filters</Button>}
            />
          ) : view !== "library" ? (
            <Empty icon={<Images />} title={EMPTY_VIEW[view] ?? "Nothing here"} />
          ) : (
            <Empty
              icon={<ImagePlus />}
              title={events.length ? "No photos yet" : "Create an event to start"}
              action={
                <Button
                  variant="primary"
                  onClick={() => show(events.length ? { kind: "import" } : { kind: "create-event" })}
                >
                  {events.length ? "Add photos and videos" : "New event"}
                </Button>
              }
            >
              Import a folder, a memory card or single files. Previews, people and categories are worked out on this
              computer.
            </Empty>
          )
        }
      />
    </>
  );
}

const EMPTY_VIEW: Partial<Record<AssetView, string>> = {
  featured: "Highlight items to find them here",
  best: "No best shots yet",
  blurry: "No blurry photos found",
  unclassified: "Every item has a category",
  excluded: "Nothing is hidden from participants",
  contributions: "Participants have not uploaded anything",
  problems: "All files are in good order",
  trash: "The trash is empty",
};

function chipsOf(
  params: URLSearchParams,
  facets: ReturnType<typeof useFacets>["data"],
  participants: { id: string; display_name: string }[],
): { label: string; keys: string[] }[] {
  const out: { label: string; keys: string[] }[] = [];
  const kind = params.get("kind");
  if (kind) out.push({ label: kind === "photo" ? "Photos" : "Videos", keys: ["kind"] });
  const people = params.get("people");
  if (people) out.push({ label: PEOPLE[people as keyof typeof PEOPLE] ?? people, keys: ["people"] });
  const category = params.get("category_id");
  if (category)
    out.push({ label: facets?.categories.find((c) => c.id === category)?.name ?? "Category", keys: ["category_id"] });
  const tag = params.get("tag_id");
  if (tag) out.push({ label: `#${facets?.tags.find((t) => t.id === tag)?.name ?? "tag"}`, keys: ["tag_id"] });
  const country = params.get("country");
  if (country) out.push({ label: [params.get("city"), country].filter(Boolean).join(", "), keys: ["country", "city"] });
  const name = (id: string): string => participants.find((p) => p.id === id)?.display_name ?? "participant";
  const participant = params.get("participant_id");
  if (participant) out.push({ label: `Gallery of ${name(participant)}`, keys: ["participant_id"] });
  const contributor = params.get("contributor_id");
  if (contributor) out.push({ label: `Uploaded by ${name(contributor)}`, keys: ["contributor_id"] });
  if (params.get("bounds")) out.push({ label: "Map area", keys: ["bounds"] });
  return out;
}

function CheckFiles({ eventId }: { eventId: string | null }) {
  const check = useAction(
    () => post<{ found: number; missing: number }>(url("/api/assets/check-files", { event_id: eventId })),
    {
      onSuccess: ({ found, missing }) =>
        toast.good(
          missing || found
            ? `${format.plural(missing, "file is", "files are")} newly missing, ${format.count(found)} found again.`
            : "Nothing has changed since the last check.",
        ),
    },
  );
  return (
    <div className="flex items-center gap-3 border-b border-line px-5 py-2 text-ink-2">
      <span className="flex-1">Damaged files, and files on drives that are not connected.</span>
      <Button size="sm" busy={check.isPending} icon={<RefreshCw className="size-3.5" />} onClick={() => check.mutate()}>
        Check files now
      </Button>
    </div>
  );
}

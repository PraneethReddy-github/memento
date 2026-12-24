import { Button, cx, Empty, format, Segmented, Skeleton } from "@memento/ui";
import { useInfiniteQuery } from "@tanstack/react-query";
import { ArrowLeft, Check, Copy, Star } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router";
import { SingleItem } from "../components/assets/Lightbox";
import { More } from "../components/Faces";
import { IconButton } from "../components/menu";
import { PageBody, PageHeader } from "../components/Page";
import { get, post, useAction } from "../lib/api";
import { useScope } from "../lib/queries";
import type { Stack } from "../lib/types";

type Kind = "all" | Stack["kind"];
const PAGE = 30;

export function SimilarPage() {
  const { eventId, event } = useScope();
  const navigate = useNavigate();
  const [kind, setKind] = useState<Kind>("all");
  const [open, setOpen] = useState<string | null>(null);
  const { data, isPending, hasNextPage, fetchNextPage } = useInfiniteQuery({
    queryKey: ["stacks", eventId, kind],
    queryFn: ({ pageParam }) =>
      get<{ total: number; stacks: Stack[] }>("/api/stacks", {
        event_id: eventId,
        kind: kind === "all" ? null : kind,
        offset: pageParam,
        limit: PAGE,
      }),
    initialPageParam: 0,
    getNextPageParam: (last, pages) => (last.stacks.length === PAGE ? pages.length * PAGE : null),
  });
  const stacks = data?.pages.flatMap((p) => p.stacks) ?? [];
  return (
    <>
      <PageHeader
        title={
          <span className="flex items-center gap-2">
            <span className="no-drag -ml-2">
              <IconButton label="Back" icon={<ArrowLeft />} onClick={() => void navigate("/library")} />
            </span>
            Similar photos
          </span>
        }
        meta={event?.name ?? "All events"}
      />
      <PageBody className="max-w-6xl">
        <div className="mb-6 flex flex-wrap items-center gap-4">
          <Segmented
            size="sm"
            label="Show"
            value={kind}
            onChange={setKind}
            options={[
              { value: "all", label: "All" },
              { value: "duplicate", label: "Near duplicates" },
              { value: "burst", label: "Bursts" },
            ]}
          />
          <p className="text-ink-3">
            {data && `${format.plural(data.pages[0]!.total, "group")}. `}Tick what you want to keep. The rest goes to
            the trash, where you can restore it.
          </p>
        </div>
        {isPending ? (
          <Skeleton className="h-64" />
        ) : stacks.length === 0 ? (
          <Empty icon={<Copy />} title="No similar photos to sort out">
            Photos that are nearly identical or were taken in quick succession are grouped here after the analysis.
          </Empty>
        ) : (
          <ul className="grid gap-8">
            {stacks.map((s) => (
              <li key={s.id}>
                <StackRow stack={s} onOpen={setOpen} />
              </li>
            ))}
          </ul>
        )}
        <More active={hasNextPage} load={() => void fetchNextPage()} />
      </PageBody>
      {open && <SingleItem id={open} eventId={eventId} onClose={() => setOpen(null)} />}
    </>
  );
}

function StackRow({ stack, onOpen }: { stack: Stack; onOpen: (id: string) => void }) {
  const [keep, setKeep] = useState<ReadonlySet<string>>(
    () => new Set(stack.assets.filter((a) => a.best).map((a) => a.id)),
  );
  const resolve = useAction((ids: string[] | null) => post(`/api/stacks/${stack.id}/resolve`, { keep: ids }));
  const removed = stack.assets.length - keep.size;
  return (
    <article>
      <div className="mb-2 flex items-center gap-3">
        <h2 className="font-semibold">
          {stack.kind === "burst" ? "Burst" : "Near duplicates"}
          <span className="ml-2 font-normal text-ink-3">{format.taken(stack.assets[0]?.captured_at)}</span>
        </h2>
        <div className="flex-1" />
        <Button size="sm" disabled={resolve.isPending} onClick={() => resolve.mutate(null)}>
          Keep all
        </Button>
        <Button
          size="sm"
          variant="primary"
          disabled={resolve.isPending || keep.size === 0 || removed === 0}
          onClick={() => resolve.mutate([...keep])}
        >
          {removed ? `Keep ${keep.size}, remove ${removed}` : "Keep all"}
        </Button>
      </div>
      <ul className="flex flex-wrap gap-1.5">
        {stack.assets.map((a) => {
          const on = keep.has(a.id);
          return (
            <li key={a.id} className="relative w-min">
              <button
                type="button"
                aria-pressed={on}
                aria-label={`${on ? "Keep" : "Remove"} ${a.original_name}`}
                onClick={() =>
                  setKeep((before) => {
                    const next = new Set(before);
                    if (!next.delete(a.id)) next.add(a.id);
                    return next;
                  })
                }
                onDoubleClick={() => onOpen(a.id)}
                className="block h-44 overflow-hidden rounded-[3px]"
                style={{ aspectRatio: (a.width ?? 1) / (a.height ?? 1), backgroundColor: a.color ?? undefined }}
              >
                <img
                  src={`/media/${a.id}/thumb`}
                  alt=""
                  className={cx("size-full object-cover transition-opacity", !on && "opacity-45")}
                />
              </button>
              <span
                className={cx(
                  "pointer-events-none absolute left-1.5 top-1.5 grid size-5 place-items-center rounded-full border-2 [&_svg]:size-3 [&_svg]:stroke-[3.5]",
                  on ? "border-accent bg-accent text-accent-ink" : "border-white/90 bg-black/25 text-transparent",
                )}
              >
                <Check />
              </span>
              {Boolean(a.best) && (
                <span className="pointer-events-none absolute left-1.5 top-[9.4rem] flex items-center gap-1 rounded bg-black/60 px-1.5 text-xs font-medium leading-5 text-white">
                  <Star className="size-3" /> Best
                </span>
              )}
              <p className="mt-1 text-xs leading-snug text-ink-3">
                <span className="whitespace-nowrap">
                  {a.width}×{a.height}
                </span>{" "}
                <span className="whitespace-nowrap">{format.bytes(a.size)}</span>
              </p>
            </li>
          );
        })}
      </ul>
    </article>
  );
}

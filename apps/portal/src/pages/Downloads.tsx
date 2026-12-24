import { Empty, format, Progress, Skeleton } from "@memento/ui";
import { useQuery } from "@tanstack/react-query";
import { Download as DownloadIcon, Trash2 } from "lucide-react";
import { del, get, queryClient, useAction } from "../lib/api";
import type { Download } from "../lib/types";

export function Downloads() {
  const { data, isPending } = useQuery({
    queryKey: ["downloads"],
    queryFn: () => get<Download[]>("/api/downloads"),
    refetchInterval: ({ state }) => (state.data?.some((d) => d.state === "preparing") ? 1500 : 30_000),
  });
  return (
    <div className="mx-auto max-w-2xl px-4 pt-[calc(1.5rem+env(safe-area-inset-top))]">
      <h1 className="font-title text-[1.75rem] font-semibold leading-tight tracking-tight">Downloads</h1>
      {isPending ? (
        <Skeleton className="mt-6 h-20 w-full" />
      ) : data?.length ? (
        <>
          <p className="mt-2 text-ink-2">
            Prepared files are kept for a short time. You can always prepare them again.
          </p>
          <ul className="mt-6 divide-y divide-line border-y border-line">
            {data.map((d) => (
              <Row key={d.id} download={d} />
            ))}
          </ul>
        </>
      ) : (
        <Empty icon={<DownloadIcon />} title="Nothing prepared yet">
          Select photos and videos in your gallery and choose Download. Several files are packed into one ZIP file for
          you.
        </Empty>
      )}
    </div>
  );
}

function Row({ download: d }: { download: Download }) {
  const remove = useAction(() => del(`/api/downloads/${d.id}`), {
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["downloads"] }),
  });
  const what =
    d.kind === "clip"
      ? "Video clip"
      : `${format.plural(d.items, "item")}, ${d.variant === "original" ? "original quality" : "smaller files"}`;
  return (
    <li className="flex items-center gap-3 py-4">
      <div className="min-w-0 flex-1">
        <p className="truncate font-medium">{d.filename}</p>
        <p className="text-[15px] tabular-nums text-ink-3">
          {what}
          {d.size ? `, ${format.bytes(d.size)}` : ""}
        </p>
        {d.state === "preparing" && (
          <div className="mt-2" role="status">
            <Progress value={d.progress || null} label={`Preparing ${d.filename}`} />
            <p className="mt-1.5 text-[15px] text-ink-3">Being prepared on the organiser’s computer</p>
          </div>
        )}
        {d.state === "ready" && <p className="text-[15px] text-ink-3">Available until {format.moment(d.expires_at)}</p>}
        {d.state === "failed" && <p className="text-[15px] text-bad">{d.error ?? "This could not be prepared."}</p>}
      </div>
      {d.state === "ready" && (
        <a
          href={`/media/downloads/${d.id}`}
          download
          className="inline-flex min-h-12 shrink-0 items-center gap-2 rounded-xl bg-accent px-5 font-semibold text-accent-ink"
        >
          <DownloadIcon className="size-5" aria-hidden /> Save
        </a>
      )}
      <button
        type="button"
        aria-label={`Remove ${d.filename}`}
        disabled={remove.isPending}
        onClick={() => remove.mutate()}
        className="grid size-11 shrink-0 place-items-center rounded-full text-ink-2 hover:bg-hover hover:text-bad"
      >
        <Trash2 className="size-5" />
      </button>
    </li>
  );
}

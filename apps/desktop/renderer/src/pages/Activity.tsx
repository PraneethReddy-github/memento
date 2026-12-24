import { Button, Empty, Segmented, Skeleton } from "@memento/ui";
import { useInfiniteQuery } from "@tanstack/react-query";
import { Activity } from "lucide-react";
import { useState } from "react";
import { ActivityList } from "../components/ActivityList";
import { PageBody, PageHeader } from "../components/Page";
import { get } from "../lib/api";
import { useScope } from "../lib/queries";
import type { AuditEntry } from "../lib/types";

type Show = "all" | "sensitive" | "participant";

export function ActivityPage() {
  const { eventId, event } = useScope();
  const [show, setShow] = useState<Show>("all");
  const { data, isPending, hasNextPage, fetchNextPage, isFetchingNextPage } = useInfiniteQuery({
    queryKey: ["audit", eventId, show],
    queryFn: ({ pageParam }) =>
      get<AuditEntry[]>("/api/audit", {
        event_id: eventId,
        before: pageParam,
        ...(show === "sensitive" ? { sensitive: true } : show === "participant" ? { actor: "participant" } : {}),
        limit: 100,
      }),
    initialPageParam: null as number | null,
    getNextPageParam: (page) => (page.length === 100 ? page.at(-1)!.id : null),
    refetchInterval: 15_000,
  });
  const entries = data?.pages.flat() ?? [];
  return (
    <>
      <PageHeader title="Activity" meta={event?.name ?? "All events"} />
      <PageBody className="max-w-3xl">
        <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
          <p className="max-w-[56ch] leading-relaxed text-ink-3">
            A record of sharing decisions, access and consent. Entries never contain face data and are deleted after the
            time set in Settings.
          </p>
          <Segmented
            size="sm"
            label="Show"
            value={show}
            onChange={setShow}
            options={[
              { value: "all", label: "Everything" },
              { value: "sensitive", label: "Privacy and access" },
              { value: "participant", label: "Participants" },
            ]}
          />
        </div>
        {isPending ? (
          <Skeleton className="h-64" />
        ) : entries.length === 0 ? (
          <Empty icon={<Activity />} title="Nothing recorded yet" />
        ) : (
          <ActivityList entries={entries} showEvent={!event} />
        )}
        {hasNextPage && (
          <div className="mt-4 text-center">
            <Button busy={isFetchingNextPage} onClick={() => void fetchNextPage()}>
              Show older entries
            </Button>
          </div>
        )}
      </PageBody>
    </>
  );
}

import { Badge, Button, Empty, format, Skeleton } from "@memento/ui";
import { Plus, Tent } from "lucide-react";
import { Link } from "react-router";
import { PageBody, PageHeader, Rows } from "../components/Page";
import { useEvents } from "../lib/queries";
import { useDialogs, usePreferences } from "../lib/store";
import type { MemEvent } from "../lib/types";

export function EventsPage() {
  const { data } = useEvents();
  const show = useDialogs((s) => s.show);
  const groups = [
    { title: "", list: data?.filter((e) => e.status === "active") ?? [] },
    { title: "Archived", list: data?.filter((e) => e.status === "archived") ?? [] },
  ];
  return (
    <>
      <PageHeader
        title="Events"
        actions={
          <Button icon={<Plus className="size-4" />} onClick={() => show({ kind: "create-event" })}>
            New event
          </Button>
        }
      />
      <PageBody>
        {!data ? (
          <Skeleton className="h-60" />
        ) : data.length === 0 ? (
          <Empty
            icon={<Tent />}
            title="Your first event"
            action={
              <Button variant="primary" onClick={() => show({ kind: "create-event" })}>
                New event
              </Button>
            }
          >
            An event holds the photos, people and invitations of one occasion, such as a wedding, a trip or a reunion.
          </Empty>
        ) : (
          groups.map(
            (g) =>
              g.list.length > 0 && (
                <section key={g.title} className="mb-8">
                  {g.title && <h2 className="mb-2 font-semibold text-ink-2">{g.title}</h2>}
                  <Rows>
                    {g.list.map((e) => (
                      <EventRow key={e.id} event={e} />
                    ))}
                  </Rows>
                </section>
              ),
          )
        )}
      </PageBody>
    </>
  );
}

function EventRow({ event: e }: { event: MemEvent }) {
  const set = usePreferences((s) => s.set);
  return (
    <Link
      to={`/events/${e.id}`}
      onClick={() => set({ eventId: e.id })}
      className="group flex items-center gap-5 py-3.5"
    >
      <span className="grid aspect-[3/2] w-36 shrink-0 place-items-center overflow-hidden rounded-md bg-press text-ink-3">
        {e.cover_asset_id ? (
          <img src={`/media/${e.cover_asset_id}/thumb`} alt="" className="size-full object-cover" />
        ) : (
          <Tent className="size-6" />
        )}
      </span>
      <span className="min-w-0 flex-1">
        <span className="flex items-center gap-2">
          <span className="truncate text-[15px] font-semibold group-hover:text-accent-text">{e.name}</span>
          {e.waiting_participants > 0 && <Badge tone="accent">{e.waiting_participants} waiting</Badge>}
          {e.open_jobs > 0 && <Badge>Processing</Badge>}
        </span>
        <span className="block truncate text-ink-2">
          {[format.range(e.start_date, e.end_date), e.location].filter(Boolean).join(" · ") || "No dates yet"}
        </span>
        <span className="mt-1 block text-ink-3">
          {format.plural(e.photos, "photo")}, {format.plural(e.videos, "video")} · {format.bytes(e.bytes)} ·{" "}
          {format.plural(e.participants, "participant")}
        </span>
      </span>
    </Link>
  );
}

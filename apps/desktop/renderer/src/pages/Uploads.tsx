import { Empty, Segmented } from "@memento/ui";
import { CircleCheck, Upload } from "lucide-react";
import { Link, useSearchParams } from "react-router";
import { AssetBrowser } from "../components/assets/AssetBrowser";
import { useLibrary } from "../components/assets/source";
import { PageHeader } from "../components/Page";
import { post } from "../lib/api";
import { useFacets, useScope } from "../lib/queries";

/** Files sent by participants. Until they are accepted here, only the sender sees them. */
export function UploadsPage() {
  const { eventId, event, events } = useScope();
  const [params, setParams] = useSearchParams();
  const all = params.get("show") === "all";
  const { data: facets } = useFacets(eventId);
  const source = useLibrary({
    ...(eventId ? { event_id: eventId } : {}),
    view: all ? "contributions" : "pending",
    sort: "added",
  });
  const allowed = (event ? [event] : events).some((e) => e.policy.contributions);
  return (
    <>
      <PageHeader title="Uploads" meta={event?.name ?? "All events"} />
      <AssetBrowser
        source={source}
        eventId={eventId}
        decision={{
          accept: "Accept",
          reject: "Decline",
          run: (ids, approved) => post("/api/assets/approval", { ids, approved }),
        }}
        toolbar={
          <>
            <Segmented
              size="sm"
              label="Show"
              value={all ? "all" : "pending"}
              onChange={(value) => setParams(value === "all" ? { show: "all" } : {}, { replace: true })}
              options={[
                { value: "pending", label: `Waiting ${facets?.views.pending ?? 0}` },
                { value: "all", label: `All ${facets?.views.contributions ?? 0}` },
              ]}
            />
            {!all && !!facets?.views.pending && (
              <span className="text-ink-3">Only the sender sees these until you accept them.</span>
            )}
          </>
        }
        empty={
          !allowed ? (
            <Empty
              icon={<Upload />}
              title="Participants cannot upload yet"
              action={
                event && (
                  <Link to={`/events/${event.id}?tab=privacy`} className="font-medium text-accent-text hover:underline">
                    Allow uploads for this event
                  </Link>
                )
              }
            >
              When you allow it, participants can send their own photos and videos from the browser. You decide what becomes
              part of the library.
            </Empty>
          ) : all ? (
            <Empty icon={<Upload />} title="Nothing uploaded yet">
              Photos and videos sent by participants appear here.
            </Empty>
          ) : (
            <Empty icon={<CircleCheck />} title="Nothing waits for approval" />
          )
        }
      />
    </>
  );
}

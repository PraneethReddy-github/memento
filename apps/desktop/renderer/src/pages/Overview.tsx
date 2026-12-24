import { Button, Empty, format, Progress, Skeleton } from "@memento/ui";
import { ArrowRight, CircleCheck, ImagePlus, Pause, Play, Radio } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";
import { ActivityList } from "../components/ActivityList";
import { PageBody, PageHeader, Rows, Section } from "../components/Page";
import { StorageBar } from "../components/StorageBar";
import { post, useAction } from "../lib/api";
import { useJobSummary, useOverview, useScope } from "../lib/queries";
import { useDialogs } from "../lib/store";
import type { JobSummary, Overview } from "../lib/types";

export function OverviewPage() {
  const { eventId, event, events } = useScope();
  const { data } = useOverview(eventId);
  const { data: jobs } = useJobSummary();
  const show = useDialogs((s) => s.show);

  return (
    <>
      <PageHeader title="Overview" meta={event?.name ?? "All events"} />
      <PageBody className="max-w-6xl">
        {!data ? (
          <div className="grid gap-6">
            <Skeleton className="h-16" />
            <Skeleton className="h-64" />
          </div>
        ) : data.assets.photos + data.assets.videos === 0 && !jobs?.waiting && !jobs?.running ? (
          <Empty
            icon={<ImagePlus />}
            title={events.length ? "Add the first photos" : "Start with an event"}
            action={
              <Button
                variant="primary"
                onClick={() => show(events.length ? { kind: "import" } : { kind: "create-event" })}
              >
                {events.length ? "Add photos and videos" : "New event"}
              </Button>
            }
          >
            {events.length
              ? "Choose a folder, a memory card or files, or drop them onto this window."
              : "An event holds the photos, people and invitations of one occasion, such as a wedding or a trip."}
          </Empty>
        ) : (
          <>
            <Figures data={data} />
            <div className="grid gap-x-12 lg:grid-cols-[minmax(0,1fr)_19rem]">
              <div>
                <Decisions data={data} />
                <Processing jobs={jobs} />
                <Section
                  title="Recent activity"
                  actions={
                    <Link to="/activity" className="font-medium text-accent-text hover:underline">
                      Show all
                    </Link>
                  }
                >
                  <ActivityList entries={data.activity.slice(0, 8)} showEvent={!event} />
                </Section>
              </div>
              <div>
                <Sharing data={data} />
                <Section title="Storage">
                  <StorageBar
                    free={data.storage.free}
                    parts={[
                      { label: "Originals", bytes: data.storage.managed },
                      { label: "Previews and playback", bytes: data.storage.previews },
                      { label: "Recognition models", bytes: data.storage.models },
                    ]}
                  />
                  {data.storage.referenced > 0 && (
                    <p className="mt-2 text-ink-3">
                      {format.bytes(data.storage.referenced)} are linked and stay in their own folders.
                    </p>
                  )}
                </Section>
              </div>
            </div>
          </>
        )}
      </PageBody>
    </>
  );
}

function Figures({ data }: { data: Overview }) {
  const figures = [
    { label: "Photos", value: data.assets.photos, to: "/library?kind=photo" },
    { label: "Videos", value: data.assets.videos, to: "/library?kind=video" },
    { label: "People found", value: data.clusters, to: "/people" },
    { label: "Participants", value: data.participants.active, to: "/people?tab=participants" },
  ];
  return (
    <ul className="mb-9 flex flex-wrap gap-x-10 gap-y-4 border-b border-line pb-6">
      {figures.map((f) => (
        <li key={f.label}>
          <Link to={f.to} className="group block rounded-md">
            <span className="block text-ink-3 group-hover:text-ink">{f.label}</span>
            <span className="block text-2xl font-semibold leading-tight">{format.count(f.value)}</span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

function Decisions({ data }: { data: Overview }) {
  const rows: { count: number; text: string; detail: string; to: string }[] = [
    {
      count: data.participants.pending,
      text: format.plural(data.participants.pending, "person wants", "people want") + " to join",
      detail: "They see nothing until you approve them.",
      to: "/people?tab=participants",
    },
    {
      count: data.review.links,
      text: format.plural(data.review.links, "participant") + " to match with their photos",
      detail: "Compare the faces before the gallery opens.",
      to: "/people?tab=review",
    },
    {
      count: data.assets.waiting_uploads,
      text: format.plural(data.assets.waiting_uploads, "upload") + " waiting for approval",
      detail: "Sent by participants and not shared yet.",
      to: "/uploads",
    },
    {
      count: data.review.suggestions,
      text: format.plural(data.review.suggestions, "item") + " suggested for collections",
      detail: "Landscapes and other scenes. Suggestions are never shared by themselves.",
      to: "/collections",
    },
    {
      count: data.assets.errors + data.assets.missing,
      text: format.plural(data.assets.errors + data.assets.missing, "file needs", "files need") + " attention",
      detail: "Damaged, or on a drive that is not connected.",
      to: "/library?view=problems",
    },
  ].filter((r) => r.count > 0);
  return (
    <Section title="Waiting for you">
      {rows.length === 0 ? (
        <p className="flex items-center gap-2 text-ink-2">
          <CircleCheck className="size-4 text-good" /> Nothing needs a decision right now.
        </p>
      ) : (
        <Rows>
          {rows.map((r) => (
            <Link key={r.to + r.text} to={r.to} className="group flex items-center gap-4 py-2.5">
              <span className="min-w-0 flex-1">
                <span className="block font-medium group-hover:text-accent-text">{r.text}</span>
                <span className="block text-ink-3">{r.detail}</span>
              </span>
              <ArrowRight className="size-4 shrink-0 text-ink-3 transition-transform group-hover:translate-x-0.5 group-hover:text-accent-text" />
            </Link>
          ))}
        </Rows>
      )}
    </Section>
  );
}

function Processing({ jobs }: { jobs: JobSummary | undefined }) {
  const pause = useAction((paused: boolean) => post(`/api/jobs/paused?paused=${paused}`));
  if (!jobs) return null;
  const left = jobs.waiting + jobs.running;
  const kinds = jobs.kinds.filter((k) => k.queued + k.running + k.paused > 0);
  if (!left && !jobs.failed) return null;
  return (
    <Section
      title="Processing"
      actions={
        <>
          {left > 0 && (
            <Button
              size="sm"
              variant="ghost"
              icon={jobs.paused ? <Play className="size-3.5" /> : <Pause className="size-3.5" />}
              busy={pause.isPending}
              onClick={() => pause.mutate(!jobs.paused)}
            >
              {jobs.paused ? "Resume" : "Pause"}
            </Button>
          )}
          <Link to="/queue" className="font-medium text-accent-text hover:underline">
            Open queue
          </Link>
        </>
      }
    >
      {left > 0 && (
        <p className="mb-3 text-ink-2">
          {jobs.paused ? "Paused" : `${format.count(left)} steps left`}
          {!jobs.paused && jobs.eta_seconds != null && `, ${format.eta(jobs.eta_seconds)}`}
        </p>
      )}
      <ul className="grid gap-2.5">
        {kinds.map((k) => {
          const open = k.queued + k.running + k.paused;
          return (
            <li key={k.kind} className="grid grid-cols-[11rem_1fr_7rem] items-center gap-4">
              <span className="truncate">{k.label}</span>
              <Progress value={k.done / Math.max(1, k.done + open)} label={k.label} />
              <span className="text-right tabular-nums text-ink-3">{format.count(open)} left</span>
            </li>
          );
        })}
      </ul>
      {jobs.failed > 0 && (
        <p className="mt-3 text-ink-2">
          <Link to="/queue?tab=failed" className="font-medium text-bad hover:underline">
            {format.plural(jobs.failed, "step")} failed
          </Link>{" "}
          and can be retried.
        </p>
      )}
    </Section>
  );
}

function Sharing({ data }: { data: Overview }) {
  const { hosting } = data;
  const start = useAction(() => post("/api/hosting/start"));
  let body: ReactNode;
  if (!hosting.running)
    body = (
      <>
        <p className="leading-relaxed text-ink-2">Sharing is off. Participants cannot open their galleries.</p>
        <Button
          className="mt-3"
          icon={<Radio className="size-4" />}
          busy={start.isPending}
          onClick={() => start.mutate()}
        >
          Start sharing
        </Button>
      </>
    );
  else
    body = (
      <>
        <p className="font-medium [overflow-wrap:anywhere]">{hosting.url ?? "Connecting…"}</p>
        <p className="mt-1 text-ink-2">
          {hosting.traffic.people
            ? `${format.plural(hosting.traffic.people, "person", "people")} active`
            : "Nobody online"}
          {", "}
          {format.bytes(hosting.traffic.bytes_total)} sent
        </p>
      </>
    );
  return (
    <Section
      title="Sharing"
      actions={
        <Link to="/sharing" className="font-medium text-accent-text hover:underline">
          Manage
        </Link>
      }
    >
      {body}
    </Section>
  );
}

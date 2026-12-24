import { Badge, Button, Dialog, Empty, format, Note, Progress, Skeleton } from "@memento/ui";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import {
  ArrowDown,
  ArrowUp,
  CircleAlert,
  CircleCheck,
  Info,
  ListChecks,
  Pause,
  Play,
  RotateCcw,
  X,
} from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { More } from "../components/Faces";
import { IconButton } from "../components/menu";
import { PageBody, PageHeader, Rows, Section } from "../components/Page";
import { TabCount, useTab } from "../components/Tabs";
import { del, get, post, url, useAction } from "../lib/api";
import { useJobSummary, useScope } from "../lib/queries";
import type { Import, Job, JobSummary } from "../lib/types";

export function QueuePage() {
  const { eventId, event } = useScope();
  const { data: summary } = useJobSummary();
  const [tab, tabs] = useTab([
    { key: "open", label: "In progress" },
    { key: "failed", label: "Failed", badge: <TabCount value={summary?.failed ?? 0} /> },
    { key: "imports", label: "Imports" },
    { key: "done", label: "Finished" },
  ]);
  const pause = useAction((paused: boolean) => post(url("/api/jobs/paused", { paused })));
  return (
    <>
      <PageHeader
        title="Processing queue"
        meta={event?.name ?? "All events"}
        actions={
          summary && (
            <Button
              icon={summary.paused ? <Play className="size-4" /> : <Pause className="size-4" />}
              busy={pause.isPending}
              onClick={() => pause.mutate(!summary.paused)}
            >
              {summary.paused ? "Resume processing" : "Pause processing"}
            </Button>
          )
        }
      />
      {tabs}
      {tab === "open" && <Open eventId={eventId} summary={summary} />}
      {tab === "failed" && <Finished eventId={eventId} state="failed" />}
      {tab === "done" && <Finished eventId={eventId} state="done" />}
      {tab === "imports" && <Imports eventId={eventId} />}
    </>
  );
}

type Action = "pause" | "resume" | "cancel" | "retry" | "raise" | "lower";
const useJobAction = () =>
  useAction((body: { action: Action; ids?: number[]; kind?: string; event_id?: string | null }) =>
    post("/api/jobs/action", body),
  );

function useJobs(eventId: string | null, state: "open" | "failed" | "done", poll: boolean) {
  const PAGE = 100;
  return useInfiniteQuery({
    queryKey: ["jobs", "list", state, eventId],
    queryFn: ({ pageParam }) =>
      get<{ total: number; jobs: Job[] }>("/api/jobs", { state, event_id: eventId, offset: pageParam, limit: PAGE }),
    initialPageParam: 0,
    getNextPageParam: (last, pages) => (last.jobs.length === PAGE ? pages.length * PAGE : null),
    refetchInterval: poll ? 2000 : false,
  });
}

function Open({ eventId, summary }: { eventId: string | null; summary: JobSummary | undefined }) {
  const act = useJobAction();
  const jobs = useJobs(eventId, "open", Boolean(summary?.running));
  const rows = jobs.data?.pages.flatMap((p) => p.jobs) ?? [];
  if (!summary || !jobs.data) return <PageBody>{<Skeleton className="h-64" />}</PageBody>;
  const kinds = summary.kinds.filter((k) => k.queued + k.running + k.paused > 0);
  if (!kinds.length)
    return (
      <Empty icon={<CircleCheck />} title="Everything is processed">
        New photos and videos are analysed here, one step at a time. The queue survives restarts and power cuts.
      </Empty>
    );
  const left = summary.waiting + summary.running;
  return (
    <PageBody>
      {summary.paused && (
        <div className="mb-6">
          <Note tone="warn" icon={<Pause />}>
            Processing is paused. Nothing is lost; steps that were running are finished first.
          </Note>
        </div>
      )}
      <Section
        title={`${format.count(left)} steps left`}
        hint={
          !summary.paused && summary.eta_seconds != null
            ? `${format.eta(summary.eta_seconds)}, measured from the last minutes`
            : undefined
        }
      >
        <Rows>
          {kinds.map((k) => {
            const open = k.queued + k.running + k.paused;
            const allPaused = k.paused > 0 && k.queued + k.running === 0;
            return (
              <div key={k.kind} className="grid grid-cols-[12rem_1fr_13rem_auto] items-center gap-4 py-2">
                <span className="truncate font-medium">{k.label}</span>
                <Progress value={k.done / Math.max(1, k.done + open)} label={k.label} />
                <span className="text-right tabular-nums text-ink-3">
                  {format.count(open)} left
                  {k.per_minute > 0 && ` · ${format.count(Math.round(k.per_minute))}/min`}
                  {allPaused && " · paused"}
                </span>
                <span className="flex">
                  <IconButton
                    label={allPaused ? `Resume ${k.label}` : `Pause ${k.label}`}
                    icon={allPaused ? <Play /> : <Pause />}
                    onClick={() =>
                      act.mutate({ action: allPaused ? "resume" : "pause", kind: k.kind, event_id: eventId })
                    }
                  />
                  <IconButton
                    label={`Do ${k.label} first`}
                    icon={<ArrowUp />}
                    onClick={() => act.mutate({ action: "raise", kind: k.kind, event_id: eventId })}
                  />
                </span>
              </div>
            );
          })}
        </Rows>
      </Section>
      <Section title="Steps in order">
        <Rows>
          {rows.map((j) => (
            <JobRow key={j.id} job={j} showEvent={!eventId}>
              {j.state === "paused" ? (
                <IconButton
                  label="Resume"
                  icon={<Play />}
                  onClick={() => act.mutate({ action: "resume", ids: [j.id] })}
                />
              ) : (
                j.state === "queued" && (
                  <>
                    <IconButton
                      label="Sooner"
                      icon={<ArrowUp />}
                      onClick={() => act.mutate({ action: "raise", ids: [j.id] })}
                    />
                    <IconButton
                      label="Later"
                      icon={<ArrowDown />}
                      onClick={() => act.mutate({ action: "lower", ids: [j.id] })}
                    />
                    <IconButton
                      label="Pause"
                      icon={<Pause />}
                      onClick={() => act.mutate({ action: "pause", ids: [j.id] })}
                    />
                  </>
                )
              )}
              <IconButton label="Cancel" icon={<X />} onClick={() => act.mutate({ action: "cancel", ids: [j.id] })} />
            </JobRow>
          ))}
        </Rows>
        <More active={jobs.hasNextPage} load={() => void jobs.fetchNextPage()} />
      </Section>
    </PageBody>
  );
}

const KIND: Record<string, string> = {
  import: "Import",
  metadata: "Date, camera and place",
  renditions: "Preview",
  faces: "Faces",
  scenes: "Categories and search",
  video: "Video analysis",
  proxy: "Video for playback",
  clip: "Video clip",
  grouping: "Grouping people",
  matching: "Matching participants",
  similar: "Similar photos",
  collections: "Collections",
  categories: "Sorting categories",
  archive: "Preparing a download",
  export: "Export",
  backup: "Backup",
  models: "Model download",
};

function JobRow({ job: j, showEvent, children }: { job: Job; showEvent: boolean; children?: React.ReactNode }) {
  return (
    <div className="flex min-h-11 items-center gap-3 py-1.5">
      <div className="min-w-0 flex-1">
        <p className="truncate">
          <span className="font-medium">{KIND[j.kind] ?? j.kind}</span>
          {j.asset_name && <span className="text-ink-2"> · {j.asset_name}</span>}
          {showEvent && j.event_name && <span className="text-ink-3"> · {j.event_name}</span>}
        </p>
        {j.state === "running" && j.progress != null && (
          <div className="mt-1.5 max-w-sm">
            <Progress value={j.progress} label={KIND[j.kind] ?? j.kind} />
          </div>
        )}
        {(j.error ?? j.message) && (
          <p className={j.state === "failed" ? "text-bad" : "text-ink-3"} data-selectable>
            {j.error ?? j.message}
          </p>
        )}
      </div>
      {j.state === "running" && <Badge tone="accent">Running</Badge>}
      {j.state === "paused" && <Badge>Paused</Badge>}
      {j.state === "cancelled" && <Badge>Cancelled</Badge>}
      {j.finished_at && <span className="text-ink-3">{format.ago(j.finished_at)}</span>}
      <span className="flex">{children}</span>
    </div>
  );
}

function Finished({ eventId, state }: { eventId: string | null; state: "failed" | "done" }) {
  const act = useJobAction();
  const jobs = useJobs(eventId, state, false);
  const clear = useAction(() => del("/api/jobs/finished"));
  const rows = jobs.data?.pages.flatMap((p) => p.jobs) ?? [];
  if (!jobs.data) return <PageBody>{<Skeleton className="h-64" />}</PageBody>;
  if (!rows.length)
    return state === "failed" ? (
      <Empty icon={<CircleCheck />} title="Nothing failed" />
    ) : (
      <Empty icon={<ListChecks />} title="No finished steps in the list" />
    );
  return (
    <PageBody>
      <div className="mb-4 flex items-center gap-3">
        <p className="flex-1 text-ink-2">
          {state === "failed"
            ? "These steps were tried several times. Fix the cause, for example by connecting the drive, and try again."
            : "The latest finished steps."}
        </p>
        {state === "failed" ? (
          <Button
            icon={<RotateCcw className="size-4" />}
            busy={act.isPending}
            onClick={() => act.mutate({ action: "retry", ids: rows.map((j) => j.id) })}
          >
            Retry {jobs.hasNextPage ? "shown" : "all"}
          </Button>
        ) : (
          <Button busy={clear.isPending} onClick={() => clear.mutate()}>
            Clear list
          </Button>
        )}
      </div>
      <Rows>
        {rows.map((j) => (
          <JobRow key={j.id} job={j} showEvent={!eventId}>
            {state === "failed" && (
              <>
                <IconButton
                  label="Retry"
                  icon={<RotateCcw />}
                  onClick={() => act.mutate({ action: "retry", ids: [j.id] })}
                />
                <IconButton
                  label="Dismiss"
                  icon={<X />}
                  onClick={() => act.mutate({ action: "cancel", ids: [j.id] })}
                />
              </>
            )}
          </JobRow>
        ))}
      </Rows>
      <More active={jobs.hasNextPage} load={() => void jobs.fetchNextPage()} />
    </PageBody>
  );
}

const STATE: Record<Import["state"], string> = {
  queued: "Waiting",
  running: "Running",
  done: "Finished",
  failed: "Failed",
  cancelled: "Cancelled",
};

function Imports({ eventId }: { eventId: string | null }) {
  const { data } = useQuery({
    queryKey: ["imports", eventId],
    queryFn: () => get<Import[]>("/api/imports", { event_id: eventId }),
    refetchInterval: (query) => (query.state.data?.some((i) => i.state === "running") ? 1000 : false),
  });
  const [issues, setIssues] = useState<Import | null>(null);
  if (!data) return <PageBody>{<Skeleton className="h-64" />}</PageBody>;
  if (!data.length) return <Empty icon={<ListChecks />} title="Nothing imported yet" />;
  return (
    <PageBody>
      <Rows>
        {data.map((i) => (
          <div key={i.id} className="flex items-start gap-4 py-3">
            <div className="min-w-0 flex-1">
              <p className="truncate font-medium" title={i.paths.join("\n")}>
                {i.paths[0]}
                {i.paths.length > 1 && ` and ${i.paths.length - 1} more`}
              </p>
              <p className="text-ink-2">
                {[
                  `${format.count(i.added)} added`,
                  i.duplicates && `${format.count(i.duplicates)} already in the event`,
                  i.skipped && `${format.count(i.skipped)} skipped`,
                  i.failed && `${format.count(i.failed)} failed`,
                  i.bytes && format.bytes(i.bytes),
                ]
                  .filter(Boolean)
                  .join(", ")}
              </p>
              <p className="text-ink-3">
                {i.source === "watch" ? "Watched folder" : i.mode === "copy" ? "Copied" : "Left in place"}
                {!eventId && ` · ${i.event_name}`} · {format.moment(i.created_at)}
              </p>
              {i.state === "running" && i.found > 0 && (
                <div className="mt-2 max-w-sm">
                  <Progress value={(i.added + i.duplicates + i.skipped + i.failed) / i.found} label="Import" />
                </div>
              )}
            </div>
            {i.issues > 0 && (
              <Button size="sm" onClick={() => setIssues(i)}>
                {format.plural(i.issues, "note")}
              </Button>
            )}
            <Badge tone={i.state === "done" ? "good" : i.state === "failed" ? "bad" : "neutral"}>
              {STATE[i.state]}
            </Badge>
          </div>
        ))}
      </Rows>
      {issues && <Issues run={issues} onClose={() => setIssues(null)} />}
    </PageBody>
  );
}

function Issues({ run, onClose }: { run: Import; onClose: () => void }) {
  const { data } = useQuery({
    queryKey: ["imports", run.id, "issues"],
    queryFn: () => get<{ path: string; reason: string }[]>(`/api/imports/${run.id}/issues`),
  });
  return (
    <Dialog title="Files that were not imported normally" onClose={onClose} width="max-w-2xl">
      <div className="grid gap-4">
        <Note icon={<Info />}>The original files were not changed.</Note>
        <ul className="max-h-96 divide-y divide-line overflow-y-auto">
          {(data ?? []).map((issue) => (
            <li key={issue.path + issue.reason} className="flex gap-3 py-2">
              <CircleAlert className="mt-0.5 size-4 shrink-0 text-warn" />
              <div className="min-w-0">
                <p className="[overflow-wrap:anywhere]" data-selectable>
                  {issue.path}
                </p>
                <p className="text-ink-3">{issue.reason}</p>
              </div>
            </li>
          ))}
        </ul>
        <Link to="/library?view=problems" onClick={onClose} className="font-medium text-accent-text hover:underline">
          Show damaged files in the library
        </Link>
      </div>
    </Dialog>
  );
}

import { cx, format } from "@memento/ui";
import {
  Activity,
  Check,
  ChevronsUpDown,
  Images,
  LayoutDashboard,
  Layers,
  ListChecks,
  PanelLeft,
  Plus,
  Radio,
  Search,
  Settings,
  Tent,
  Upload,
  Users,
  Workflow,
} from "lucide-react";
import type { ReactNode } from "react";
import { NavLink } from "react-router";
import { useHosting, useJobSummary, useOverview, useScope } from "../lib/queries";
import { useDialogs, usePreferences } from "../lib/store";
import { IconButton, Menu } from "./menu";

export const PAGES = [
  { to: "/", label: "Overview", icon: LayoutDashboard },
  { to: "/events", label: "Events", icon: Tent },
  { to: "/library", label: "Media library", icon: Images },
  { to: "/people", label: "People", icon: Users },
  { to: "/collections", label: "Collections", icon: Layers },
  { to: "/uploads", label: "Uploads", icon: Upload },
  { to: "/queue", label: "Processing queue", icon: Workflow },
  { to: "/sharing", label: "Sharing and hosting", icon: Radio },
  { to: "/activity", label: "Activity", icon: Activity },
  { to: "/settings", label: "Settings", icon: Settings },
] as const;

const GROUPS = [PAGES.slice(0, 2), PAGES.slice(2, 6), PAGES.slice(6, 9), PAGES.slice(9)];

export function Sidebar() {
  const { eventId } = useScope();
  const set = usePreferences((s) => s.set);
  const show = useDialogs((s) => s.show);
  const { data: overview } = useOverview(eventId);
  const { data: jobs } = useJobSummary();
  const review = (overview?.review.links ?? 0) + (overview?.participants.pending ?? 0);
  const open = (jobs?.waiting ?? 0) + (jobs?.running ?? 0);
  const badges: Record<string, ReactNode> = {
    "/people": review > 0 && <Count value={review} label="waiting for your decision" strong />,
    "/collections": !!overview?.review.suggestions && (
      <Count value={overview.review.suggestions} label="suggestions for collections" />
    ),
    "/uploads": !!overview?.assets.waiting_uploads && (
      <Count value={overview.assets.waiting_uploads} label="uploads waiting for approval" strong />
    ),
    "/queue": open > 0 && <Count value={open} label="jobs left" />,
  };
  return (
    <aside className="flex w-60 shrink-0 flex-col border-r border-line bg-panel">
      <div
        className={cx(
          "drag flex h-12 shrink-0 items-center gap-2 px-3",
          window.memento.platform === "darwin" && "justify-end",
        )}
      >
        {window.memento.platform !== "darwin" && (
          <span className="flex flex-1 items-center gap-2 pl-1 text-[15px] font-semibold">
            <Mark className="size-5 text-accent" />
            Memento
          </span>
        )}
        <span className="no-drag">
          <IconButton label="Hide sidebar" icon={<PanelLeft />} onClick={() => set({ sidebar: false })} />
        </span>
      </div>

      <div className="space-y-2 px-3 pb-3">
        <EventSwitch />
        <div className="flex gap-1.5">
          <button
            type="button"
            onClick={() => show({ kind: "import" })}
            className="flex h-8 flex-1 items-center justify-center gap-1.5 rounded-md bg-accent font-semibold text-accent-ink transition-[filter] hover:brightness-108 active:brightness-95"
          >
            <Plus className="size-4" /> Add photos
          </button>
          <IconButton
            label={`Search and commands (${window.memento.platform === "darwin" ? "⌘" : "Ctrl "}K)`}
            icon={<Search />}
            className="border border-line-strong/70"
            onClick={() => show({ kind: "commands" })}
          />
        </div>
      </div>

      <nav aria-label="Main" className="min-h-0 flex-1 overflow-y-auto px-3 pb-3">
        {GROUPS.map((group, i) => (
          <ul key={i} className={cx("space-y-px", i > 0 && "mt-3 border-t border-line pt-3")}>
            {group.map(({ to, label, icon: Icon }) => (
              <li key={to}>
                <NavLink
                  to={to}
                  end={to === "/"}
                  className={({ isActive }) =>
                    cx(
                      "flex h-8 items-center gap-2.5 rounded-md px-2 transition-colors",
                      isActive ? "bg-press font-semibold text-ink [&_svg]:text-accent-text" : "text-ink-2 hover:bg-hover hover:text-ink",
                    )
                  }
                >
                  <Icon className="size-4 shrink-0" />
                  <span className="flex-1 truncate">{label}</span>
                  {badges[to]}
                </NavLink>
              </li>
            ))}
          </ul>
        ))}
      </nav>
      <SharingStatus />
    </aside>
  );
}

function Count({ value, label, strong = false }: { value: number; label: string; strong?: boolean }) {
  return (
    <span
      aria-label={`${value} ${label}`}
      title={`${format.count(value)} ${label}`}
      className={cx(
        "rounded px-1.5 text-xs font-semibold leading-5 tabular-nums",
        strong ? "bg-accent-soft text-accent-text" : "bg-press text-ink-2",
      )}
    >
      {value > 9999 ? "9999+" : value}
    </span>
  );
}

function EventSwitch() {
  const { event, events } = useScope();
  const set = usePreferences((s) => s.set);
  const show = useDialogs((s) => s.show);
  const active = events.filter((e) => e.status === "active");
  const archived = events.filter((e) => e.status === "archived");
  const entry = (e: (typeof events)[number]) => ({
    label: e.name,
    checked: e.id === event?.id,
    run: () => set({ eventId: e.id }),
  });
  return (
    <Menu
      entries={[
        { label: "All events", checked: !event, run: () => set({ eventId: null }) },
        active.length > 0 && "-",
        ...active.map(entry),
        archived.length > 0 && { heading: "Archived" },
        ...archived.map(entry),
        "-",
        { label: "New event…", icon: <Plus />, run: () => show({ kind: "create-event" }) },
      ]}
    >
      <button
        type="button"
        aria-label={`Event: ${event?.name ?? "All events"}. Change`}
        className="flex h-11 w-full items-center gap-2.5 rounded-lg border border-line-strong/70 bg-raised px-2 text-left transition-colors hover:border-line-strong"
      >
        {event?.cover_asset_id ? (
          <img src={`/media/${event.cover_asset_id}/thumb`} alt="" className="size-7 rounded object-cover" />
        ) : (
          <span className="grid size-7 place-items-center rounded bg-press text-ink-2">
            {event ? <Tent className="size-4" /> : <ListChecks className="size-4" />}
          </span>
        )}
        <span className="min-w-0 flex-1">
          <span className="block truncate font-semibold leading-tight">{event?.name ?? "All events"}</span>
          <span className="block truncate text-xs leading-tight text-ink-3">
            {event
              ? format.plural(event.photos + event.videos, "item")
              : format.plural(events.length, "event")}
          </span>
        </span>
        <ChevronsUpDown className="size-4 shrink-0 text-ink-3" />
      </button>
    </Menu>
  );
}

function SharingStatus() {
  const { data } = useHosting();
  if (!data) return null;
  const people = data.traffic.people;
  const text = !data.running
    ? "Sharing is off"
    : !data.ready
      ? (data.error ?? "Connecting…")
      : people
        ? `${format.plural(people, "person", "people")} online`
        : "Sharing is on";
  return (
    <NavLink
      to="/sharing"
      className="flex items-center gap-2.5 border-t border-line px-5 py-3 text-ink-2 transition-colors hover:bg-hover hover:text-ink"
    >
      <span
        className={cx(
          "size-2 shrink-0 rounded-full",
          !data.running ? "bg-line-strong" : data.ready ? "bg-good" : data.error ? "bg-bad" : "animate-breathe bg-warn",
        )}
      />
      <span className="min-w-0 flex-1 truncate">{text}</span>
      {data.running && data.traffic.bytes_per_second > 0 && (
        <span className="text-xs tabular-nums text-ink-3">{format.bytes(data.traffic.bytes_per_second)}/s</span>
      )}
      {data.ready && <Check className="size-3.5 text-good" />}
    </NavLink>
  );
}

/** The mark: two prints that overlap, one shared picture. */
export function Mark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={className} aria-hidden>
      <rect x="2" y="6" width="13" height="13" rx="2.5" fill="none" stroke="currentColor" strokeWidth="2" opacity=".55" />
      <rect x="9" y="3" width="13" height="13" rx="2.5" fill="none" stroke="currentColor" strokeWidth="2" />
      <rect x="9" y="6" width="6" height="10" fill="currentColor" />
    </svg>
  );
}

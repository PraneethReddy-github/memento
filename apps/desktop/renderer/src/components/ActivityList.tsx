import { cx, format } from "@memento/ui";
import { CircleDot, Computer, Shield, UserRound } from "lucide-react";
import { describe } from "../lib/audit";
import type { AuditEntry } from "../lib/types";
import { Tip } from "./menu";

export function ActivityList({ entries, showEvent }: { entries: AuditEntry[]; showEvent: boolean }) {
  if (!entries.length) return <p className="text-ink-3">Nothing has happened yet.</p>;
  return (
    <ul className="grid">
      {entries.map((entry) => {
        const { who, what } = describe(entry);
        const Icon = entry.sensitive
          ? Shield
          : entry.actor === "participant"
            ? UserRound
            : entry.actor === "host"
              ? CircleDot
              : Computer;
        return (
          <li key={entry.id} className="flex gap-3 py-1.5 leading-snug">
            <Icon
              className={cx("mt-0.5 size-4 shrink-0", entry.sensitive ? "text-accent-text" : "text-ink-3")}
              aria-hidden
            />
            <p className="min-w-0 flex-1 [overflow-wrap:anywhere]">
              <span className="font-medium">{who}</span> {what}
              {showEvent && entry.event_name && <span className="text-ink-3"> · {entry.event_name}</span>}
            </p>
            <Tip text={format.moment(entry.at)} side="left">
              <time className="shrink-0 text-ink-3">{format.ago(entry.at)}</time>
            </Tip>
          </li>
        );
      })}
    </ul>
  );
}

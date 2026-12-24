import { format, Progress } from "@memento/ui";
import { X } from "lucide-react";
import { cancelSending, useSending } from "../lib/send";
import { IconButton } from "./menu";

/** Progress of media on its way from this browser to the server, at the bottom of the sidebar. */
export function Sending() {
  const s = useSending();
  if (!s.queue.length && !s.failed.length) return null;
  const sent = s.doneBytes + s.queue.reduce((sum, i) => sum + i.sent, 0);
  return (
    <div className="grid gap-2 border-t border-line py-3 pl-5 pr-3">
      <div className="flex items-center gap-2">
        <p className="min-w-0 flex-1 truncate font-medium" role="status">
          {!s.queue.length
            ? `${format.plural(s.failed.length, "file")} could not be added`
            : s.offline
              ? "Waiting for the server…"
              : `Adding ${format.count(Math.min(s.done + 1, s.total))} of ${format.count(s.total)}`}
        </p>
        <IconButton
          label={s.queue.length ? "Cancel the remaining files" : "Dismiss"}
          icon={<X />}
          onClick={cancelSending}
        />
      </div>
      {s.queue.length > 0 && (
        <div className="grid gap-1 pr-2">
          <Progress value={s.bytes ? sent / s.bytes : 0} label="Adding files" />
          <p className="text-xs tabular-nums text-ink-3">
            {format.bytes(sent)} of {format.bytes(s.bytes)}. Keep this page open.
          </p>
        </div>
      )}
      {s.failed.length > 0 && (
        <details className="pr-2 text-xs">
          <summary className="text-ink-2">
            {s.queue.length ? `${format.plural(s.failed.length, "problem")} so far` : "Show which"}
          </summary>
          <ul className="mt-1 grid max-h-40 gap-1.5 overflow-y-auto">
            {s.failed.map((f, i) => (
              <li key={i} className="[overflow-wrap:anywhere]">
                <span className="font-medium">{f.name}</span> <span className="text-ink-3">{f.reason}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

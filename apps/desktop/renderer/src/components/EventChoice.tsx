import { Button, Empty } from "@memento/ui";
import { ChevronRight, Tent } from "lucide-react";
import type { ReactNode } from "react";
import { useScope } from "../lib/queries";
import { useDialogs, usePreferences } from "../lib/store";
import { PageBody, Rows } from "./Page";

/** For pages that only make sense inside one event. */
export function EventChoice({ title, children }: { title: string; children: ReactNode }) {
  const { events } = useScope();
  const set = usePreferences((s) => s.set);
  const show = useDialogs((s) => s.show);
  if (!events.length)
    return (
      <Empty
        icon={<Tent />}
        title="Start with an event"
        action={
          <Button variant="primary" onClick={() => show({ kind: "create-event" })}>
            New event
          </Button>
        }
      >
        {children}
      </Empty>
    );
  return (
    <PageBody className="max-w-xl">
      <h2 className="text-[15px] font-semibold">{title}</h2>
      <p className="mb-4 mt-1 leading-relaxed text-ink-2">{children}</p>
      <Rows>
        {events.map((e) => (
          <button
            key={e.id}
            type="button"
            onClick={() => set({ eventId: e.id })}
            className="group flex w-full items-center gap-3 py-2.5 text-left font-medium"
          >
            <span className="flex-1 truncate group-hover:text-accent-text">{e.name}</span>
            <ChevronRight className="size-4 text-ink-3" />
          </button>
        ))}
      </Rows>
    </PageBody>
  );
}

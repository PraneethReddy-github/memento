import { format, Mark } from "@memento/ui";
import type { ReactNode } from "react";
import type { EventCard, Notice as NoticeText } from "../lib/types";

export const when = (event: EventCard): string =>
  [format.range(event.start_date, event.end_date), event.location].filter(Boolean).join("  ·  ");

/** Name, dates and place of the event, with its cover when the organiser chose one. */
export function EventHeader({ event, cover, compact }: { event: EventCard; cover?: string | null; compact?: boolean }) {
  return (
    <header>
      {cover && (
        <img
          src={cover}
          alt=""
          className={
            compact
              ? "h-40 w-full object-cover sm:h-64 sm:rounded-xl"
              : "aspect-[3/2] w-full object-cover sm:rounded-2xl"
          }
        />
      )}
      <h1
        className={
          compact
            ? "mt-5 font-title text-[1.75rem] font-semibold leading-[1.1] tracking-tight"
            : "mt-7 font-title text-[2.25rem] font-semibold leading-[1.08] tracking-tight"
        }
      >
        {event.name}
      </h1>
      {when(event) && <p className="mt-2 text-ink-2">{when(event)}</p>}
      {event.description && <p className="mt-3 max-w-[60ch] whitespace-pre-line text-ink-2">{event.description}</p>}
    </header>
  );
}

export function Notice({ notice, part }: { notice: NoticeText; part: "general" | "faces" }) {
  return (
    <>
      <ul className="grid gap-3 text-[15px] leading-relaxed text-ink-2">
        {notice[part].map((text) => (
          <li
            key={text}
            className="relative pl-5 before:absolute before:left-0 before:top-[0.65em] before:size-1.5 before:rounded-full before:bg-line-strong"
          >
            {text}
          </li>
        ))}
      </ul>
      {part === "general" && notice.host_notice && (
        <p className="mt-4 whitespace-pre-line text-[15px] leading-relaxed text-ink-2">{notice.host_notice}</p>
      )}
      {notice.contact && <p className="mt-4 text-[15px] text-ink-2">Questions? {notice.contact}</p>}
    </>
  );
}

/** Single column page outside the gallery. */
export function Page({ children }: { children: ReactNode }) {
  return (
    <main className="mx-auto w-full max-w-lg px-5 pb-[calc(2.5rem+env(safe-area-inset-bottom))] pt-[calc(1.25rem+env(safe-area-inset-top))] sm:pt-10">
      {children}
    </main>
  );
}

export function Brand() {
  return (
    <p className="mb-6 flex items-center gap-2 font-semibold">
      <Mark className="size-6 text-accent" /> Memento
    </p>
  );
}

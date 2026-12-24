import { format, toast } from "@memento/ui";
import { create } from "zustand";
import { ApiError, call, get, url } from "./api";

export interface Item {
  file: File;
  eventId: string;
  sent: number;
}
type Outcome = "added" | "duplicate" | "unsupported";

interface Sending {
  queue: Item[];
  /** Files and bytes since the queue was last empty. */
  total: number;
  bytes: number;
  done: number;
  doneBytes: number;
  counts: Record<Outcome, number>;
  failed: { name: string; reason: string }[];
  offline: boolean;
}

const EMPTY: Sending = {
  queue: [],
  total: 0,
  bytes: 0,
  done: 0,
  doneBytes: 0,
  counts: { added: 0, duplicate: 0, unsupported: 0 },
  failed: [],
  offline: false,
};
const PIECE = 8 * 1024 * 1024;
const PARALLEL = 3;

export const useSending = create<Sending>(() => EMPTY);

let running = 0;
let abort = new AbortController();

/** Media picked or dropped in the browser. Transfers survive a lost connection and changes of the page. */
export function send(files: File[], eventId: string): void {
  useSending.setState((s) => {
    const base = s.queue.length ? s : EMPTY;
    return {
      ...base,
      queue: [...base.queue, ...files.map((file) => ({ file, eventId, sent: 0 }))],
      total: base.total + files.length,
      bytes: base.bytes + files.reduce((sum, f) => sum + f.size, 0),
    };
  });
  while (running < PARALLEL && running < useSending.getState().queue.length) void work();
}

export function cancelSending(): void {
  abort.abort();
  abort = new AbortController();
  useSending.setState(EMPTY);
}

const active = new Set<Item>();

async function work(): Promise<void> {
  running += 1;
  const { signal } = abort;
  for (;;) {
    const item = useSending.getState().queue.find((i) => !active.has(i));
    if (!item || signal.aborted) break;
    active.add(item);
    const result = await transfer(item, signal).catch((error: unknown) => error as Error);
    active.delete(item);
    if (signal.aborted) break;
    useSending.setState((s) => ({
      queue: s.queue.filter((i) => i !== item),
      done: s.done + 1,
      doneBytes: s.doneBytes + item.file.size,
      ...(typeof result === "string"
        ? { counts: { ...s.counts, [result]: s.counts[result] + 1 } }
        : { failed: [...s.failed, { name: item.file.name, reason: result.message }] }),
    }));
  }
  running -= 1;
  const { queue, counts, failed } = useSending.getState();
  if (running || queue.length || signal.aborted) return;
  const rest = [
    counts.duplicate && `${format.count(counts.duplicate)} were already there`,
    counts.unsupported && `${format.count(counts.unsupported)} are not photos or videos`,
  ].filter(Boolean);
  toast.good(`Added ${format.plural(counts.added, "item")}.${rest.length ? ` ${rest.join(", ")}.` : ""}`);
  if (!failed.length) useSending.setState(EMPTY);
}

async function transfer(item: Item, signal: AbortSignal): Promise<Outcome> {
  const { file, eventId } = item;
  const path = `/api/events/${eventId}/files/${await keyOf(file)}`;
  const about = { name: file.name, size: file.size, modified: file.lastModified };
  if (!file.size) return "unsupported";
  for (let failures = 0; ; failures++) {
    try {
      let { received } = await get<{ received: number }>(path, {}, signal);
      for (;;) {
        // A complete file whose answer was lost gets an empty last piece.
        const part = await file.slice(received, received + PIECE).arrayBuffer();
        const answer = await call<{ received: number; outcome: Outcome | null }>(
          "PUT",
          url(path, { ...about, offset: received }),
          part,
          signal,
        );
        useSending.setState({ offline: false });
        failures = 0;
        if (answer.outcome) return answer.outcome;
        received = answer.received;
        useSending.setState((s) => ({
          queue: s.queue.map((i) => (i === item ? Object.assign(i, { sent: received }) : i)),
        }));
      }
    } catch (error) {
      if (signal.aborted) throw error;
      if (error instanceof ApiError && error.code === "unsupported") return "unsupported";
      const unreadable = error instanceof DOMException;
      const refused = error instanceof ApiError && error.status < 500 && error.code !== "wrong_offset";
      if (unreadable) throw new Error("The file cannot be read any more. Choose it again.", { cause: error });
      if (refused || failures > 20) throw error;
      useSending.setState({ offline: !(error instanceof ApiError) });
      await new Promise((done) => setTimeout(done, Math.min(15_000, 1000 * 2 ** Math.min(failures, 4))));
    }
  }
}

/** The same file gets the same key, so that picking it again after closing the browser continues the transfer. */
export async function keyOf(file: File): Promise<string> {
  const text = new TextEncoder().encode(`${file.webkitRelativePath}|${file.name}|${file.size}|${file.lastModified}`);
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", text));
  return [...digest.slice(0, 16)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

/** Dropped files, including everything inside dropped folders. */
export async function filesIn(data: DataTransfer): Promise<File[]> {
  // The entries have to be taken at once: the browser empties the list after the event.
  const entries = [...data.items].map((i) => i.webkitGetAsEntry()).filter((e) => e !== null);
  return (await Promise.all(entries.map(walk))).flat();
}

async function walk(entry: FileSystemEntry): Promise<File[]> {
  if (entry.name.startsWith(".")) return [];
  if (entry.isFile) return [await new Promise<File>((ok, no) => (entry as FileSystemFileEntry).file(ok, no))];
  const reader = (entry as FileSystemDirectoryEntry).createReader();
  const found: File[] = [];
  for (;;) {
    // A reader hands out at most 100 entries at a time.
    const some = await new Promise<FileSystemEntry[]>((ok, no) => reader.readEntries(ok, no));
    if (!some.length) return found;
    for (const inner of some) found.push(...(await walk(inner)));
  }
}

window.addEventListener("beforeunload", (e) => {
  if (useSending.getState().queue.length) e.preventDefault();
});

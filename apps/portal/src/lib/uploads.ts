import { create } from "zustand";
import { ApiError, call, csrf, failure, get, post, queryClient, Unreachable, url } from "./api";
import type { Upload } from "./types";

export interface Entry {
  key: number;
  file: File;
  /** Set once the server knows the file. */
  id: string | null;
  sent: number;
  state: "waiting" | "sending" | "offline" | "checking" | "accepted" | "duplicate" | "failed";
  error: string | null;
  /** Whether sending the same file again can help. */
  retry: boolean;
  approval: Upload["approval"];
}

const PARALLEL = 2;
const SMALLEST = 512 * 1024;
const LARGEST = 8 * 1024 * 1024;

export const useUploads = create<{ entries: Entry[] }>(() => ({ entries: [] }));

const aborts = new Map<number, AbortController>();
let nextKey = 1;
let chunk = 1024 * 1024;

const OPEN = new Set<Entry["state"]>(["waiting", "sending", "offline", "checking"]);
export const isOpen = (entry: Entry): boolean => OPEN.has(entry.state);

function change(key: number, values: Partial<Entry>): void {
  useUploads.setState(({ entries }) => ({
    entries: entries.map((entry) => (entry.key === key ? { ...entry, ...values } : entry)),
  }));
}

/** Files picked again after an interruption continue where the server stopped receiving them. */
export function add(files: Iterable<File>, unfinished: Upload[]): void {
  const queued = useUploads.getState().entries.filter((e) => isOpen(e) || e.state === "accepted");
  const known = new Set(queued.map((e) => `${e.file.name}/${e.file.size}/${e.file.lastModified}`));
  const used = new Set(queued.map((e) => e.id));
  const entries: Entry[] = [];
  for (const file of files) {
    const mark = `${file.name}/${file.size}/${file.lastModified}`;
    if (known.has(mark)) continue;
    known.add(mark);
    const earlier = unfinished.find(
      (u) => u.state === "uploading" && u.filename === file.name && u.size === file.size && !used.has(u.id),
    );
    if (earlier) used.add(earlier.id);
    entries.push({
      key: nextKey++,
      file,
      id: earlier?.id ?? null,
      sent: earlier?.received ?? 0,
      state: "waiting",
      error: null,
      retry: false,
      approval: null,
    });
  }
  useUploads.setState((s) => ({ entries: [...s.entries, ...entries] }));
  pump();
}

export function retry(key: number): void {
  change(key, { state: "waiting", error: null });
  pump();
}

export async function cancel(entry: Entry): Promise<void> {
  aborts.get(entry.key)?.abort();
  useUploads.setState((s) => ({ entries: s.entries.filter((e) => e.key !== entry.key) }));
  if (entry.id && (isOpen(entry) || entry.state === "failed")) await call("DELETE", `/api/uploads/${entry.id}`);
  void queryClient.invalidateQueries({ queryKey: ["uploads"] });
}

export const clearFinished = (): void => useUploads.setState((s) => ({ entries: s.entries.filter(isOpen) }));

export function stopAll(): void {
  for (const abort of aborts.values()) abort.abort();
  useUploads.setState({ entries: [] });
}

function pump(): void {
  while (aborts.size < PARALLEL) {
    const entry = useUploads.getState().entries.find((e) => e.state === "waiting" && !aborts.has(e.key));
    if (!entry) return;
    const abort = new AbortController();
    aborts.set(entry.key, abort);
    void transfer(entry, abort.signal).finally(() => {
      aborts.delete(entry.key);
      void queryClient.invalidateQueries({ queryKey: ["uploads"] });
      pump();
    });
  }
}

/** Send one file. Lost connections are waited out; only a refusal by the server ends the attempt. */
async function transfer(entry: Entry, signal: AbortSignal): Promise<void> {
  const { key, file } = entry;
  let { id, sent } = entry;
  let failures = 0;
  while (!signal.aborted) {
    try {
      change(key, { state: "sending" });
      if (!id) {
        const created = await post<Upload>("/api/uploads", {
          filename: file.name,
          size: file.size,
          last_modified: file.lastModified,
        });
        id = created.id;
        if (signal.aborted) {
          await call("DELETE", `/api/uploads/${id}`);
          return;
        }
        change(key, { id });
      } else if (failures || sent) {
        const upload = await get<Upload>(`/api/uploads/${id}`);
        if (upload.state === "cancelled") {
          // Abandoned uploads are cleared after two days, so this one starts again.
          id = null;
          sent = 0;
          continue;
        }
        if (upload.state !== "uploading") return settle(key, upload);
        sent = upload.received;
      }
      while (sent < file.size) {
        const start = performance.now();
        const part = file.slice(sent, sent + chunk);
        const base = sent;
        await put(url(`/api/uploads/${id}`, { offset: sent }), part, signal, (done) =>
          change(key, { sent: base + done }),
        );
        sent += part.size;
        failures = 0;
        change(key, { sent });
        // Larger pieces on fast connections, smaller ones where a lost piece would cost minutes.
        const seconds = (performance.now() - start) / 1000;
        if (seconds < 1.5) chunk = Math.min(LARGEST, chunk * 2);
        else if (seconds > 8) chunk = Math.max(SMALLEST, chunk / 2);
      }
      change(key, { state: "checking" });
      return settle(key, await post<Upload>(`/api/uploads/${id}/finish`));
    } catch (error) {
      if (signal.aborted) return;
      const lost = error instanceof Unreachable || (error instanceof ApiError && error.status >= 500);
      const outOfStep = error instanceof ApiError && ["wrong_offset", "upload_busy", "incomplete"].includes(error.code);
      if (!lost && !(outOfStep && failures < 5)) {
        // Phones revoke access to a picked file when it was changed or deleted in the meantime.
        const text = error instanceof ApiError ? error.message : "The file cannot be read any more. Choose it again.";
        const refused = error instanceof ApiError && (error.status === 413 || error.status === 415);
        return change(key, { state: "failed", error: text, retry: error instanceof ApiError && !refused });
      }
      failures += 1;
      if (lost) change(key, { state: "offline" });
      await pause(Math.min(30_000, 1000 * 2 ** Math.min(failures, 5)), signal);
    }
  }
}

function settle(key: number, upload: Upload): void {
  if (upload.state === "uploading" || upload.state === "cancelled")
    return change(key, { state: "failed", error: "The upload did not finish. Try again.", retry: true });
  change(key, { state: upload.state, error: upload.error, approval: upload.approval, sent: upload.received });
  if (upload.state === "accepted") void queryClient.invalidateQueries({ queryKey: ["gallery"] });
}

/** Wait, but continue at once when the device is back online. */
function pause(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    const done = (): void => {
      clearTimeout(timer);
      window.removeEventListener("online", done);
      signal.removeEventListener("abort", done);
      resolve();
    };
    const timer = window.setTimeout(done, ms);
    window.addEventListener("online", done);
    signal.addEventListener("abort", done);
  });
}

/** XMLHttpRequest, because fetch does not report how much of a body was sent. */
function put(target: string, body: Blob, signal: AbortSignal, onProgress: (sent: number) => void): Promise<void> {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    const abort = (): void => request.abort();
    let shown = 0;
    request.open("PUT", target);
    request.setRequestHeader("x-csrf-token", csrf());
    request.upload.onprogress = (e) => {
      if (e.timeStamp - shown < 200) return;
      shown = e.timeStamp;
      onProgress(e.loaded);
    };
    request.onload = () => (request.status < 300 ? resolve() : reject(failure(request.status, request.responseText)));
    request.onerror = () => reject(new Unreachable());
    request.onabort = () => reject(new DOMException("Cancelled", "AbortError"));
    request.onloadend = () => signal.removeEventListener("abort", abort);
    signal.addEventListener("abort", abort);
    request.send(body);
  });
}

// Leaving the page would interrupt running transfers, so the browser asks first.
window.addEventListener("beforeunload", (e) => {
  if (useUploads.getState().entries.some(isOpen)) e.preventDefault();
});

// Phones stop transfers when the screen turns off. The lock exists only on encrypted connections.
let lock: WakeLockSentinel | null = null;
async function keepAwake(): Promise<void> {
  const needed = useUploads.getState().entries.some(isOpen) && document.visibilityState === "visible";
  if (!needed) {
    await lock?.release();
    lock = null;
  } else if (!lock || lock.released) {
    lock = (await navigator.wakeLock?.request("screen").catch(() => null)) ?? null;
  }
}
let busy = false;
useUploads.subscribe(({ entries }) => {
  if (entries.some(isOpen) === busy) return;
  busy = !busy;
  void keepAwake();
});
document.addEventListener("visibilitychange", () => void keepAwake());

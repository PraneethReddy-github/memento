import { useEffect } from "react";
import { queryClient } from "./api";

/** Which cached answers a change topic makes outdated. The first part of a query key is its topic. */
const ALSO: Record<string, string[]> = {
  assets: ["facets", "stacks", "overview"],
  events: ["overview"],
  people: ["review", "overview", "faces"],
  participants: ["review", "overview"],
  collections: ["overview"],
  jobs: ["overview", "models"],
  hosting: ["overview"],
  imports: ["overview"],
  settings: ["status"],
  models: ["categories"],
};

function apply(topics: string[]): void {
  if (topics.includes("*")) {
    void queryClient.invalidateQueries();
    return;
  }
  const keys = new Set(topics.flatMap((topic) => [topic, ...(ALSO[topic] ?? [])]));
  for (const key of keys) void queryClient.invalidateQueries({ queryKey: [key] });
}

async function listen(signal: AbortSignal): Promise<void> {
  const answer = await fetch("/api/stream", { signal, headers: { accept: "text/event-stream" } });
  if (answer.status === 401) location.reload();
  if (!answer.ok || !answer.body) throw new Error("no stream");
  const reader = answer.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    buffer += value;
    const messages = buffer.split("\n\n");
    buffer = messages.pop() ?? "";
    for (const message of messages) {
      if (message.startsWith("data: ")) apply(JSON.parse(message.slice(6)) as string[]);
    }
  }
}

/** Keeps every query current for as long as the app runs; reconnects after a restart of the service. */
export function useLiveUpdates(): void {
  useEffect(() => {
    const controller = new AbortController();
    void (async () => {
      while (!controller.signal.aborted) {
        await listen(controller.signal).catch(() => undefined);
        await new Promise((done) => setTimeout(done, 1000));
      }
    })();
    return () => controller.abort();
  }, []);
}

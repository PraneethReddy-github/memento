import { execFileSync, spawn } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { createServer, type AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";
import { test as base, type Page } from "@playwright/test";

export const root = join(import.meta.dirname, "../..");
export const python =
  process.env.MEMENTO_PYTHON ??
  join(root, "backend/.venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");

export type Api = <T = unknown>(method: string, path: string, body?: unknown) => Promise<T>;

export interface Service {
  api: Api;
  /** Address participants use. */
  url: string;
  media: string;
  upload: string;
  event: string;
  /** Another event with its own pictures, to prove that nothing leaks between them. */
  other: string;
  invite: (options?: Record<string, unknown>, event?: string) => Promise<{ id: string; url: string }>;
  share: (name: string, event?: string) => Promise<string>;
}

export function makeMedia(folder: string): void {
  execFileSync(python, [join(import.meta.dirname, "media.py"), folder]);
}

export async function until<T>(
  read: () => Promise<T | false | undefined | null>,
  what: string,
  ms = 20_000,
): Promise<T> {
  const end = Date.now() + ms;
  for (;;) {
    const value = await read();
    if (value) return value;
    if (Date.now() > end) throw new Error(`Timed out: ${what}`);
    await new Promise((done) => setTimeout(done, 150));
  }
}

interface Queue {
  summary: { kinds: { kind: string; queued: number; running: number }[] };
}
/** Waits for the media itself. Grouping similar pictures starts later and is not needed here. */
export const settled = (api: Api): Promise<unknown> =>
  until(async () => {
    const { kinds } = (await api<Queue>("GET", "/api/jobs")).summary;
    const media = kinds.filter((k) => ["import", "metadata", "renditions", "video", "proxy"].includes(k.kind));
    return media.length > 1 && media.every((k) => !k.queued && !k.running);
  }, "processing");

const freePort = (): Promise<number> =>
  new Promise((done) => {
    const server = createServer().listen(0, () => {
      const { port } = server.address() as AddressInfo;
      server.close(() => done(port));
    });
  });

async function start(): Promise<Service & { stop: () => Promise<void> }> {
  const folder = mkdtempSync(join(tmpdir(), "memento-e2e-"));
  const media = join(folder, "media");
  makeMedia(media);
  const token = "e2e-".padEnd(43, "x");
  const args = ["-m", "memento", "--data", join(folder, "data"), "--portal", join(root, "apps/portal/dist")];
  const child = spawn(python, args, { cwd: join(root, "backend"), stdio: ["pipe", "pipe", "inherit"] });
  child.stdin.write(`${JSON.stringify({ token, master_key: null, protection: "file" })}\n`);
  const ready = await new Promise<{ port: number }>((done, fail) => {
    createInterface({ input: child.stdout }).on("line", (line) => {
      const message = JSON.parse(line) as { event: string; port: number };
      if (message.event === "ready") done(message);
      else if (message.event === "error") fail(new Error(line));
    });
    child.on("exit", (code) => fail(new Error(`The service ended with code ${code}`)));
  });

  const api: Api = async <T>(method: string, path: string, body?: unknown) => {
    const answer = await fetch(`http://127.0.0.1:${ready.port}${path}`, {
      method,
      headers: { authorization: `Bearer ${token}`, "content-type": "application/json" },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    });
    if (!answer.ok) throw new Error(`${method} ${path}: ${answer.status} ${await answer.text()}`);
    return (await answer.json()) as T;
  };

  const create = async (name: string, paths: string[]): Promise<string> => {
    const { id } = await api<{ id: string }>("POST", "/api/events", { name, location: "Dolomites" });
    await api("POST", `/api/events/${id}/imports`, { paths });
    return id;
  };
  const event = await create("Summer hike", [media]);
  const other = await create("Private party", [join(media, "hill-0.jpg"), join(media, "hill-1.jpg")]);
  await api("PATCH", `/api/events/${event}/policy`, { policy: { contributions: true }, acknowledged: true });
  await api("PATCH", "/api/settings", { hosting: { mode: "lan", port: await freePort() } });
  await api("POST", "/api/hosting/start");
  const { url } = await until(async () => {
    const state = await api<{ ready: boolean; url: string }>("GET", "/api/hosting");
    return state.ready && state;
  }, "sharing");
  await settled(api);

  return {
    api,
    url,
    media,
    upload: join(folder, "upload"),
    event,
    other,
    invite: (options = {}, at = event) =>
      api("POST", `/api/events/${at}/invitations`, {
        kind: "event",
        label: "Guests",
        require_approval: false,
        ...options,
      }),
    share: async (name, at = event) => {
      const { id } = await api<{ id: string }>("POST", `/api/events/${at}/collections`, { name });
      const ids = await api<string[]>("POST", "/api/assets/ids", { event_id: at });
      await api("POST", `/api/collections/${id}/items`, { ids, state: "approved" });
      await api("PATCH", `/api/collections/${id}`, { visibility: "shared" });
      return id;
    },
    stop: async () => {
      const ended = new Promise((done) => child.on("exit", done));
      child.stdin.end();
      await ended;
      rmSync(folder, { recursive: true, force: true });
    },
  };
}

/** One service per worker, shared by its tests. Every test joins as a new participant. */
export const test = base.extend<object, { service: Service }>({
  service: [
    // eslint-disable-next-line no-empty-pattern -- Playwright requires the pattern
    async ({}, use) => {
      const service = await start();
      await use(service);
      await service.stop();
    },
    { scope: "worker", timeout: 60_000 },
  ],
});

/** Joins through an invitation and ends on the first page behind it. */
export async function enter(page: Page, link: string, name: string): Promise<void> {
  await page.goto(link);
  await page.getByLabel("Your name").fill(name);
  await page.getByRole("button", { name: "Accept and join" }).click();
}

export { expect } from "@playwright/test";

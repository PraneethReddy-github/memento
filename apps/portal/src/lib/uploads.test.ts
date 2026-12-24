import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Upload } from "./types";
import { add, cancel, stopAll, useUploads } from "./uploads";

/** A server that stores what it receives and can drop connections. */
class Server {
  files = new Map<string, { name: string; size: number; data: number; state: Upload["state"] }>();
  dropNext = 0;
  refuse: { status: number; code: string; message: string } | null = null;
  requests: string[] = [];

  answer(method: string, path: string, body: string | Blob | null): Response {
    const at = new URL(path, "http://host");
    const id = at.pathname.split("/")[3];
    this.requests.push(`${method} ${at.pathname}${at.search}`);
    const file = id ? this.files.get(id) : undefined;
    if (method === "POST" && !id) {
      if (this.refuse) return Response.json({ error: this.refuse }, { status: this.refuse.status });
      const { filename, size } = JSON.parse(body as string) as { filename: string; size: number };
      const created = `u${this.files.size + 1}`;
      this.files.set(created, { name: filename, size, data: 0, state: "uploading" });
      return this.show(created);
    }
    if (!id || !file) return Response.json({ error: { code: "not_found", message: "Unknown" } }, { status: 404 });
    if (method === "PUT") {
      if (Number(at.searchParams.get("offset")) !== file.data)
        return Response.json({ error: { code: "wrong_offset", message: "Wrong place" } }, { status: 409 });
      file.data += (body as Blob).size;
    } else if (method === "DELETE") this.files.delete(id);
    else if (method === "POST") file.state = file.data === file.size ? "accepted" : "failed";
    return this.show(id);
  }

  private show(id: string): Response {
    const f = this.files.get(id);
    return Response.json({
      id,
      filename: f?.name,
      size: f?.size,
      received: f?.data,
      state: f?.state,
      error: null,
      approval: null,
    });
  }
}

let server: Server;

/** The part of XMLHttpRequest that the uploads use. */
class Request {
  upload: { onprogress?: unknown } = {};
  onload?: () => void;
  onerror?: () => void;
  onabort?: () => void;
  onloadend?: () => void;
  status = 0;
  responseText = "";
  private target: [string, string] = ["", ""];
  open(method: string, url: string): void {
    this.target = [method, url];
  }
  setRequestHeader(): void {}
  abort(): void {
    this.onabort?.();
    this.onloadend?.();
  }
  send(body: Blob): void {
    queueMicrotask(() => {
      if (server.dropNext > 0) {
        server.dropNext -= 1;
        this.onerror?.();
      } else {
        const answer = server.answer(...this.target, body);
        this.status = answer.status;
        void answer.text().then((text) => {
          this.responseText = text;
          this.onload?.();
          this.onloadend?.();
        });
        return;
      }
      this.onloadend?.();
    });
  }
}

const file = (name: string, size: number): File => new File([new Uint8Array(size)], name, { lastModified: 1 });
const states = (): string[] => useUploads.getState().entries.map((e) => e.state);

beforeEach(() => {
  server = new Server();
  vi.stubGlobal("XMLHttpRequest", Request);
  vi.stubGlobal("fetch", (path: string, init: RequestInit) =>
    Promise.resolve(server.answer(init.method!, path, init.body as string | null)),
  );
});
afterEach(() => {
  stopAll();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("uploads", () => {
  it("sends files in pieces and finishes them", async () => {
    add([file("a.jpg", 3_000_000), file("b.jpg", 10)], []);
    await vi.waitFor(() => expect(states()).toEqual(["accepted", "accepted"]));
    expect([...server.files.values()].map((f) => f.data)).toEqual([3_000_000, 10]);
    expect(server.requests.filter((r) => r.startsWith("PUT /api/uploads/u1")).length).toBeGreaterThan(1);
  });

  it("waits out a lost connection and continues at the right place", async () => {
    vi.useFakeTimers();
    server.dropNext = 2;
    add([file("a.jpg", 2_500_000)], []);
    await vi.waitFor(() => expect(states()).toEqual(["offline"]));
    await vi.advanceTimersByTimeAsync(20_000);
    await vi.waitFor(() => expect(states()).toEqual(["accepted"]));
    expect([...server.files.values()]).toMatchObject([{ data: 2_500_000, state: "accepted" }]);
  });

  it("continues an earlier upload when the same file is chosen again", async () => {
    server.files.set("old", { name: "a.jpg", size: 2_000_000, data: 1_500_000, state: "uploading" });
    const earlier: Upload = {
      id: "old",
      filename: "a.jpg",
      size: 2_000_000,
      received: 1_500_000,
      state: "uploading",
      error: null,
      created_at: 0,
      approval: null,
    };
    add([file("a.jpg", 2_000_000)], [earlier]);
    await vi.waitFor(() => expect(states()).toEqual(["accepted"]));
    expect(server.files.size).toBe(1);
    expect(server.requests).toContain("PUT /api/uploads/old?offset=1500000");
  });

  it("reports a refusal instead of trying forever", async () => {
    server.refuse = { status: 413, code: "quota", message: "Your upload quota for this event is used up." };
    add([file("a.jpg", 10)], []);
    await vi.waitFor(() => expect(states()).toEqual(["failed"]));
    expect(useUploads.getState().entries[0]).toMatchObject({ error: server.refuse.message, retry: false });
  });

  it("does not queue the same file twice", () => {
    add([file("a.jpg", 10), file("a.jpg", 10)], []);
    add([file("a.jpg", 10)], []);
    expect(useUploads.getState().entries).toHaveLength(1);
  });

  it("removes a cancelled upload from the server", async () => {
    vi.useFakeTimers();
    server.dropNext = 99;
    add([file("a.jpg", 10)], []);
    await vi.waitFor(() => expect(states()).toEqual(["offline"]));
    await cancel(useUploads.getState().entries[0]!);
    expect(states()).toEqual([]);
    expect(server.files.size).toBe(0);
  });
});

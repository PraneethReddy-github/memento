import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { cancelSending, keyOf, send, useSending } from "./send";

const file = (name: string, size: number): File => new File([new Uint8Array(size)], name, { lastModified: 1 });
let received: number;
let puts: { offset: number; size: number }[];
let lose: number;

beforeEach(() => {
  received = 0;
  lose = 0;
  puts = [];
  vi.useFakeTimers({ toFake: ["setTimeout"], shouldAdvanceTime: true, advanceTimeDelta: 500 });
  vi.stubGlobal("fetch", (path: string, init: RequestInit) => {
    if (init.method === "GET") return Promise.resolve(Response.json({ received }));
    if (path.includes("name=notes.txt"))
      return Promise.resolve(Response.json({ error: { code: "unsupported", message: "No." } }, { status: 415 }));
    const query = new URL(path, "http://localhost").searchParams;
    const part = (init.body as ArrayBuffer).byteLength;
    puts.push({ offset: Number(query.get("offset")), size: part });
    received += part;
    // The piece arrived, but the answer got lost.
    if (lose-- > 0) return Promise.reject(new TypeError("Failed to fetch"));
    const done = received >= Number(query.get("size"));
    return Promise.resolve(Response.json({ received, outcome: done ? "added" : null }));
  });
});
afterEach(() => {
  cancelSending();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const finished = () => vi.waitFor(() => expect(useSending.getState().queue).toHaveLength(0), 5000);

test("a lost answer continues at the byte the server has", async () => {
  lose = 1;
  send([file("a.jpg", 9 * 1024 * 1024)], "event");
  await finished();
  expect(puts).toEqual([
    { offset: 0, size: 8 * 1024 * 1024 },
    { offset: 8 * 1024 * 1024, size: 1024 * 1024 },
  ]);
});

test("a complete file whose last answer was lost is finished with an empty piece", async () => {
  lose = 1;
  send([file("a.jpg", 10)], "event");
  await finished();
  expect(puts).toEqual([
    { offset: 0, size: 10 },
    { offset: 10, size: 0 },
  ]);
});

test("other files are counted and do not stop the rest", async () => {
  send([file("notes.txt", 5), file("empty.jpg", 0), file("a.jpg", 5)], "event");
  await finished();
  expect(puts).toHaveLength(1);
  expect(useSending.getState().failed).toEqual([]);
});

test("the same file has the same key, another one does not", async () => {
  expect(await keyOf(file("a.jpg", 5))).toBe(await keyOf(file("a.jpg", 5)));
  expect(await keyOf(file("a.jpg", 5))).not.toBe(await keyOf(file("a.jpg", 6)));
  expect(await keyOf(file("a.jpg", 5))).toMatch(/^[0-9a-f]{32}$/);
});

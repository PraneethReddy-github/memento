import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, fetchMe, post, Unreachable, url } from "./api";

const answer = (response: () => Response | Promise<Response>) => {
  const spy = vi.fn((_path: string, _init: RequestInit) => Promise.resolve(response()));
  vi.stubGlobal("fetch", spy);
  return spy;
};
afterEach(() => vi.unstubAllGlobals());

describe("requests", () => {
  it("treats a missing session as a visitor", async () => {
    answer(() =>
      Response.json({ error: { code: "unauthorized", message: "Your access has ended." } }, { status: 401 }),
    );
    expect(await fetchMe()).toBeNull();
  });

  it("sends the token of the session with every change", async () => {
    answer(() => Response.json({ csrf: "secret" }));
    await fetchMe();
    const spy = answer(() => Response.json({}));
    await post("/api/consent", { granted: true });
    expect(spy.mock.calls[0]![1].headers).toMatchObject({ "x-csrf-token": "secret" });
  });

  it("shows messages of the service as they are", async () => {
    answer(() => Response.json({ error: { code: "pin_wrong", message: "This PIN is not correct." } }, { status: 403 }));
    const error = await post("/api/join").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ code: "pin_wrong", status: 403, message: "This PIN is not correct." });
  });

  it("recognises that a tunnel or a dead connection answered instead", async () => {
    answer(() => new Response("<html>error 1033</html>", { status: 530 }));
    await expect(post("/api/join")).rejects.toBeInstanceOf(Unreachable);
    answer(() => Promise.reject(new TypeError("Failed to fetch")));
    await expect(fetchMe()).rejects.toBeInstanceOf(Unreachable);
  });

  it("leaves empty filters out of addresses", () => {
    expect(url("/x", { a: "", b: null, c: 0, d: "ä b" })).toBe("/x?c=0&d=%C3%A4+b");
  });
});

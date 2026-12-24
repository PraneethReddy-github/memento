import { describe, expect, it } from "vitest";
import { ago, bytes, clock, eta, plural, range, taken } from "./format";

describe("format", () => {
  it("shows sizes with a sensible precision", () => {
    expect([0, 999, 1000, 1_250_000, 21_300_000_000].map(bytes)).toEqual(["0 B", "999 B", "1 KB", "1.3 MB", "21.3 GB"]);
    expect(bytes(null)).toBe("–");
  });
  it("counts in words", () => {
    expect([plural(1, "photo"), plural(0, "photo"), plural(2, "person", "people")]).toEqual([
      "1 photo",
      "0 photos",
      "2 people",
    ]);
  });
  it("shows the length of videos", () => {
    expect([clock(0), clock(7400), clock(3_765_000)]).toEqual(["0:00", "0:07", "1:02:45"]);
  });
  it("estimates the remaining time roughly", () => {
    expect([eta(null), eta(20), eta(600), eta(5400)]).toEqual([
      "",
      "less than a minute left",
      "about 10 min left",
      "about 1 h 30 min left",
    ]);
  });
  it("does not shift capture times between time zones", () => {
    expect(taken("2026-07-01T23:59:00")).toMatch(/11:59|23:59/);
    expect(taken("2026-07-01T23:59:00")).toMatch(/\b1\b|01/);
  });
  it("joins the dates of an event", () => {
    expect(range(null, null)).toBe("");
    expect(range("2026-07-01", "2026-07-01")).toBe(range("2026-07-01", null));
    expect(range("2026-07-01", "2026-07-04")).toMatch(/1.*4.*2026/);
  });
  it("tells how long ago something was", () => {
    expect(ago(1_000_000, 1_010_000)).toBe("just now");
    expect(ago(0, 3 * 3_600_000)).toMatch(/3/);
    expect(ago(null)).toBe("never");
  });
});

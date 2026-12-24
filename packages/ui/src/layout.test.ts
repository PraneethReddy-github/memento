import { describe, expect, it } from "vitest";
import { findAt, layoutGrid, rowOf, verticalNeighbour, type GridOptions, type Shapes } from "./layout";

const options: GridOptions = { width: 1000, size: 200, gap: 4, mode: "natural", headerHeight: 40 };
const shapes = (groups: number[], ratio = (i: number) => 60 + ((i * 37) % 140)): Shapes => {
  const total = groups.reduce((a, b) => a + b, 0);
  return {
    groups: groups.map((count, i) => ({ day: `2026-07-0${i + 1}`, count })),
    ratios: Array.from({ length: total }, (_, i) => ratio(i)),
  };
};

describe("layoutGrid", () => {
  it("places every picture once and in order", () => {
    const layout = layoutGrid(shapes([13, 1, 40]), options);
    expect(layout.total).toBe(54);
    expect(layout.rows.flatMap((r) => r.widths.map((_, i) => r.first + i))).toEqual([...Array(54).keys()]);
    expect(layout.headers.map((h) => h.first)).toEqual([0, 13, 14]);
  });

  it("fills full rows exactly and never overlaps", () => {
    const { rows } = layoutGrid(shapes([60]), options);
    rows.slice(0, -1).forEach((row, i) => {
      const width = row.widths.reduce((a, b) => a + b, 0) + options.gap * (row.widths.length - 1);
      expect(width).toBeCloseTo(options.width, 3);
      expect(rows[i + 1]!.top).toBeCloseTo(row.top + row.height + options.gap, 6);
    });
  });

  it("does not blow up a lonely picture at the end of a day", () => {
    const { rows } = layoutGrid(
      shapes([1], () => 100),
      options,
    );
    expect(rows[0]).toMatchObject({ height: 200, widths: [200] });
  });

  it("keeps an extreme panorama inside the width", () => {
    const { rows } = layoutGrid(
      shapes([1], () => 1200),
      options,
    );
    expect(rows[0]!.widths[0]).toBeLessThanOrEqual(options.width);
  });

  it("uses equal cells for squares", () => {
    const { rows } = layoutGrid(shapes([7]), { ...options, mode: "square" });
    expect(rows.map((r) => r.widths.length)).toEqual([5, 2]);
    expect(new Set(rows.flatMap((r) => r.widths)).size).toBe(1);
  });

  it("has no rows before the width is known", () => {
    expect(layoutGrid(shapes([5]), { ...options, width: 0 }).rows).toEqual([]);
  });
});

describe("finding positions", () => {
  const layout = layoutGrid(shapes([30, 30]), options);

  it("finds the row at a scroll position", () => {
    const row = layout.rows[4]!;
    expect(findAt(layout.rows, row.top)).toBe(4);
    expect(findAt(layout.rows, row.top - 1)).toBe(3);
    expect(findAt(layout.rows, -100)).toBe(0);
  });

  it("finds the row of a picture", () => {
    for (const [i, row] of layout.rows.entries())
      for (const at of [row.first, row.first + row.widths.length - 1]) expect(rowOf(layout, at)).toBe(i);
  });

  it("moves up and down to the nearest picture and stops at the edges", () => {
    const below = verticalNeighbour(layout, 0, 1, options.gap);
    expect(rowOf(layout, below)).toBe(1);
    expect(verticalNeighbour(layout, below, -1, options.gap)).toBeLessThan(layout.rows[1]!.first);
    expect(verticalNeighbour(layout, 0, -1, options.gap)).toBe(0);
    expect(verticalNeighbour(layout, 59, 1, options.gap)).toBe(59);
  });
});

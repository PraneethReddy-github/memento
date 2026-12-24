/** Pure layout maths for grids with tens of thousands of pictures. */

export interface Group {
  day: string | null;
  count: number;
}

/** Shapes in display order, as sent by the server: width per 100 units of height. */
export interface Shapes {
  groups: Group[];
  ratios: number[];
}

export interface GridRow {
  top: number;
  height: number;
  first: number;
  widths: number[];
}

export interface GridHeader {
  top: number;
  group: Group;
  first: number;
}

export interface GridLayout {
  rows: GridRow[];
  headers: GridHeader[];
  height: number;
  total: number;
}

export interface GridOptions {
  width: number;
  /** Row height for natural shapes, cell size for squares. */
  size: number;
  gap: number;
  mode: "natural" | "square";
  headerHeight: number;
}

export const EMPTY: Shapes = { groups: [], ratios: [] };

export function layoutGrid({ groups, ratios }: Shapes, o: GridOptions): GridLayout {
  const rows: GridRow[] = [];
  const headers: GridHeader[] = [];
  if (o.width <= 0) return { rows, headers, height: 0, total: ratios.length };
  const columns = Math.max(1, Math.round((o.width + o.gap) / (o.size + o.gap)));
  const side = (o.width - o.gap * (columns - 1)) / columns;
  let top = 0;
  let index = 0;
  for (const group of groups) {
    if (group.day !== null) {
      headers.push({ top, group, first: index });
      top += o.headerHeight;
    }
    const end = index + group.count;
    while (index < end) {
      const row = o.mode === "square" ? squareRow(index, end, columns, side) : naturalRow(ratios, index, end, o);
      rows.push({ top, height: row.height, first: index, widths: row.widths });
      top += row.height + o.gap;
      index += row.widths.length;
    }
  }
  return { rows, headers, height: Math.max(0, top - o.gap), total: index };
}

function squareRow(index: number, end: number, columns: number, side: number) {
  return { height: side, widths: new Array<number>(Math.min(columns, end - index)).fill(side) };
}

function naturalRow(ratios: number[], start: number, end: number, o: GridOptions) {
  let sum = 0;
  let index = start;
  while (index < end) {
    sum += (ratios[index] ?? 100) / 100;
    index += 1;
    if (sum * o.size + (index - start - 1) * o.gap >= o.width) break;
  }
  const items = index - start;
  const fitted = (o.width - (items - 1) * o.gap) / sum;
  // The last row of a group keeps the normal height instead of blowing up a single picture.
  const height = Math.min(fitted, index === end && fitted > o.size * 1.15 ? o.size : o.size * 1.5);
  return { height, widths: ratios.slice(start, index).map((r) => Math.min(o.width, (r / 100) * height)) };
}

/** Index of the last entry whose top is at or above ``y``. */
export function findAt(entries: { top: number }[], y: number): number {
  let low = 0;
  let high = entries.length - 1;
  let found = 0;
  while (low <= high) {
    const mid = (low + high) >> 1;
    if (entries[mid]!.top <= y) {
      found = mid;
      low = mid + 1;
    } else high = mid - 1;
  }
  return found;
}

export function rowOf(layout: GridLayout, index: number): number {
  let low = 0;
  let high = layout.rows.length - 1;
  while (low < high) {
    const mid = (low + high + 1) >> 1;
    if (layout.rows[mid]!.first <= index) low = mid;
    else high = mid - 1;
  }
  return low;
}

/** The picture above or below ``index``, chosen by horizontal position. */
export function verticalNeighbour(layout: GridLayout, index: number, direction: 1 | -1, gap: number): number {
  const at = rowOf(layout, index);
  const from = layout.rows[at];
  const to = layout.rows[at + direction];
  if (!from || !to) return index;
  const centre = (row: GridRow, position: number): number => {
    let x = 0;
    for (let i = 0; i < position; i += 1) x += row.widths[i]! + gap;
    return x + row.widths[position]! / 2;
  };
  const target = centre(from, index - from.first);
  let best = 0;
  let distance = Infinity;
  to.widths.forEach((_, i) => {
    const d = Math.abs(centre(to, i) - target);
    if (d < distance) {
      distance = d;
      best = i;
    }
  });
  return to.first + best;
}

const UNITS = ["B", "KB", "MB", "GB", "TB"];

export function bytes(value: number | null | undefined): string {
  if (value == null) return "–";
  let n = value;
  let unit = 0;
  while (n >= 1000 && unit < UNITS.length - 1) {
    n /= 1000;
    unit += 1;
  }
  return `${unit === 0 || n >= 100 ? Math.round(n) : n.toFixed(1).replace(/\.0$/, "")} ${UNITS[unit]}`;
}

const integer = new Intl.NumberFormat();
export const count = (value: number | null | undefined): string => integer.format(value ?? 0);

/** “1 photo”, “3 photos”, “1,204 photos”. */
export function plural(value: number, one: string, many = `${one}s`): string {
  return `${count(value)} ${value === 1 ? one : many}`;
}

/** Length of a video, for example 0:07 or 1:02:45. */
export function clock(ms: number | null | undefined): string {
  const total = Math.max(0, Math.round((ms ?? 0) / 1000));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = String(total % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`;
}

/** Rough remaining time. */
export function eta(seconds: number | null | undefined): string {
  if (seconds == null) return "";
  if (seconds < 60) return "less than a minute left";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `about ${minutes} min left`;
  const hours = Math.floor(minutes / 60);
  return `about ${hours} h ${minutes % 60} min left`;
}

function local(value: string): Date {
  // Capture times are wall-clock times without a zone and must not be shifted.
  const [date = "", time = "00:00:00"] = value.split("T");
  const [y = 1970, m = 1, d = 1] = date.split("-").map(Number);
  const [hh = 0, mm = 0, ss = 0] = time.split(":").map((part) => Number.parseInt(part, 10));
  return new Date(y, m - 1, d, hh, mm, ss);
}

const sameYear = (d: Date): boolean => d.getFullYear() === new Date().getFullYear();

export function day(value: string | null | undefined): string {
  if (!value) return "No date";
  const d = local(value);
  return d.toLocaleDateString(undefined, {
    weekday: "short",
    day: "numeric",
    month: "long",
    ...(sameYear(d) ? {} : { year: "numeric" }),
  });
}

export function month(value: string): string {
  return local(value).toLocaleDateString(undefined, { month: "long", year: "numeric" });
}

export function taken(value: string | null | undefined): string {
  if (!value) return "Unknown";
  return local(value).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

/** “1–4 July 2026”, for the dates of an event. */
export function range(from: string | null, to: string | null): string {
  if (!from && !to) return "";
  const format = new Intl.DateTimeFormat(undefined, { day: "numeric", month: "long", year: "numeric" });
  if (!from || !to || from === to) return format.format(local((from ?? to)!));
  return format.formatRange(local(from), local(to));
}

export function moment(ms: number | null | undefined): string {
  if (ms == null) return "Never";
  return new Date(ms).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

const relative = new Intl.RelativeTimeFormat(undefined, { numeric: "auto", style: "short" });

export function ago(ms: number | null | undefined, now = Date.now()): string {
  if (ms == null) return "never";
  const seconds = Math.round((ms - now) / 1000);
  const size = Math.abs(seconds);
  if (size < 45) return "just now";
  if (size < 3600) return relative.format(Math.round(seconds / 60), "minute");
  if (size < 86_400) return relative.format(Math.round(seconds / 3600), "hour");
  if (size < 7 * 86_400) return relative.format(Math.round(seconds / 86_400), "day");
  return new Date(ms).toLocaleDateString(undefined, { dateStyle: "medium" });
}

/** Similarities are shown as rounded percentages of the scale; they are not probabilities. */
export const percent = (value: number | null | undefined): string =>
  value == null ? "–" : `${Math.round(value * 100)}%`;

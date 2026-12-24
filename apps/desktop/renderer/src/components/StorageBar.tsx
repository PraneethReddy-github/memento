import { format } from "@memento/ui";

const COLORS = ["bg-series-1", "bg-series-2", "bg-series-3"];

/** One whole split into at most three parts; the list below carries names and amounts. */
export function StorageBar({ parts, free }: { parts: { label: string; bytes: number }[]; free?: number }) {
  const total = parts.reduce((sum, p) => sum + p.bytes, 0);
  const text = parts.map((p) => `${p.label} ${format.bytes(p.bytes)}`).join(", ");
  return (
    <div>
      <p className="mb-2">
        <span className="text-lg font-semibold">{format.bytes(total)}</span>
        <span className="text-ink-3"> used{free != null && `, ${format.bytes(free)} free`}</span>
      </p>
      <div role="img" aria-label={text} className="flex h-2 gap-0.5 overflow-hidden rounded-full bg-press">
        {parts.map(
          (p, i) =>
            p.bytes > 0 && (
              <span
                key={p.label}
                title={`${p.label}: ${format.bytes(p.bytes)}, ${format.percent(p.bytes / total)}`}
                className={`h-full min-w-1 ${COLORS[i]}`}
                style={{ flexGrow: p.bytes / total, flexBasis: 0 }}
              />
            ),
        )}
      </div>
      <dl className="mt-3 grid gap-1.5">
        {parts.map((p, i) => (
          <div key={p.label} className="flex items-center gap-2">
            <dt className="flex flex-1 items-center gap-2 text-ink-2">
              <span className={`size-2 rounded-[2px] ${COLORS[i]}`} />
              {p.label}
            </dt>
            <dd className="tabular-nums">{format.bytes(p.bytes)}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

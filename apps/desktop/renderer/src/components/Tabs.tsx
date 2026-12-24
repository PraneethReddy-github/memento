import { cx } from "@memento/ui";
import type { ReactNode } from "react";
import { useSearchParams } from "react-router";

export interface Tab {
  key: string;
  label: string;
  badge?: ReactNode;
}

/** Tabs that live in the address, so that other pages can link to them. */
export function useTab(tabs: readonly Tab[]): [string, ReactNode] {
  const [params, setParams] = useSearchParams();
  const wanted = params.get("tab");
  const current = tabs.find((t) => t.key === wanted)?.key ?? tabs[0]!.key;
  return [
    current,
    <nav
      key="tabs"
      aria-label="Sections"
      className="flex h-11 shrink-0 items-stretch gap-1 overflow-x-auto border-b border-line px-3"
    >
      {tabs.map((t) => (
        <button
          key={t.key}
          type="button"
          aria-current={t.key === current ? "page" : undefined}
          onClick={() => setParams(t.key === tabs[0]!.key ? {} : { tab: t.key }, { replace: true })}
          className={cx(
            "relative flex items-center gap-1.5 whitespace-nowrap px-2.5 transition-colors after:absolute after:inset-x-2.5 after:bottom-0 after:h-0.5 after:rounded-full",
            t.key === current ? "font-semibold text-ink after:bg-accent" : "text-ink-2 hover:text-ink",
          )}
        >
          {t.label}
          {t.badge}
        </button>
      ))}
    </nav>,
  ];
}

export const TabCount = ({ value }: { value: number }) =>
  value > 0 ? (
    <span className="rounded bg-accent-soft px-1.5 text-xs font-semibold leading-5 tabular-nums text-accent-text">
      {value}
    </span>
  ) : null;

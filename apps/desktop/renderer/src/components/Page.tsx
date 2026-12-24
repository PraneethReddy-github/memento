import { cx } from "@memento/ui";
import { PanelLeft } from "lucide-react";
import type { ReactNode, Ref } from "react";
import { usePreferences } from "../lib/store";
import { IconButton } from "./menu";

/** Title bar of a page. It doubles as the handle for moving the window. */
export function PageHeader({ title, meta, actions }: { title: ReactNode; meta?: ReactNode; actions?: ReactNode }) {
  const { sidebar, set } = usePreferences();
  return (
    <header
      className={cx(
        "drag window-controls-right flex h-12 shrink-0 items-center gap-3 border-b border-line pl-5",
        !sidebar && window.memento.platform === "darwin" && "pl-20",
      )}
    >
      {!sidebar && (
        <span className="no-drag -ml-2">
          <IconButton label="Show sidebar" icon={<PanelLeft />} onClick={() => set({ sidebar: true })} />
        </span>
      )}
      <h1 className="min-w-0 truncate text-[15px] font-semibold">{title}</h1>
      {meta && <div className="min-w-0 truncate text-[13px] text-ink-3">{meta}</div>}
      <div className="flex-1 self-stretch" />
      <div className="no-drag flex items-center gap-1.5">{actions}</div>
    </header>
  );
}

export function PageBody({
  children,
  className,
  ref,
}: {
  children: ReactNode;
  className?: string;
  ref?: Ref<HTMLDivElement>;
}) {
  return (
    <div ref={ref} className="min-h-0 flex-1 overflow-y-auto">
      <div className={cx("mx-auto w-full max-w-5xl px-6 pb-16 pt-6", className)}>{children}</div>
    </div>
  );
}

/** Titled part of a page. */
export function Section({
  title,
  hint,
  actions,
  children,
}: {
  title: string;
  hint?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="mb-9">
      <div className="mb-3 flex items-end justify-between gap-4">
        <div>
          <h2 className="text-[15px] font-semibold">{title}</h2>
          {hint && <p className="mt-0.5 max-w-[70ch] text-[13px] leading-relaxed text-ink-3">{hint}</p>}
        </div>
        {actions && <div className="flex shrink-0 items-center gap-1.5">{actions}</div>}
      </div>
      {children}
    </section>
  );
}

/** Rows separated by hairlines. */
export function Rows({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cx("divide-y divide-line border-y border-line", className)}>{children}</div>;
}

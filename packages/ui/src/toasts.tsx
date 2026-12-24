import { CircleAlert, CircleCheck, X } from "lucide-react";
import { useEffect, useRef } from "react";
import { create } from "zustand";
import { cx } from "./controls";

interface Toast {
  id: number;
  text: string;
  tone: "good" | "bad";
  action?: { label: string; run: () => void };
}

const useToasts = create<{ list: Toast[] }>(() => ({ list: [] }));
let next = 1;

function show(tone: Toast["tone"], text: string, action?: Toast["action"]): void {
  const id = next;
  next += 1;
  useToasts.setState(({ list }) => ({
    list: [...list.filter((t) => t.text !== text).slice(-2), { id, text, tone, ...(action ? { action } : {}) }],
  }));
  window.setTimeout(() => dismiss(id), tone === "bad" || action ? 9000 : 4500);
}

const dismiss = (id: number): void => useToasts.setState(({ list }) => ({ list: list.filter((t) => t.id !== id) }));

export const toast = {
  good: (text: string, action?: Toast["action"]) => show("good", text, action),
  bad: (error: unknown) => show("bad", error instanceof Error ? error.message : String(error)),
};

export function Toasts({ className }: { className?: string }) {
  const list = useToasts((s) => s.list);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // In the top layer messages stay visible above open dialogs.
    const box = ref.current;
    if (!box?.showPopover) return;
    if (box.matches(":popover-open")) box.hidePopover();
    if (list.length) box.showPopover();
  }, [list]);
  return (
    <div
      ref={ref}
      popover="manual"
      role="status"
      aria-live="polite"
      className={cx(
        "fixed inset-x-0 bottom-0 top-auto m-0 mx-auto w-fit max-w-[min(32rem,100vw)] flex-col items-center gap-2 bg-transparent p-4 open:flex",
        className,
      )}
    >
      {list.map((t) => (
        <div
          key={t.id}
          className="flex animate-slide items-start gap-2.5 rounded-lg border border-line bg-raised py-2 pl-3 pr-1.5 text-[13px] leading-5 text-ink shadow-pop"
        >
          {t.tone === "good" ? (
            <CircleCheck className="mt-0.5 size-4 shrink-0 text-good" aria-hidden />
          ) : (
            <CircleAlert className="mt-0.5 size-4 shrink-0 text-bad" aria-hidden />
          )}
          <span className="min-w-0 py-px [overflow-wrap:anywhere]">{t.text}</span>
          {t.action && (
            <button
              type="button"
              className="rounded px-1.5 py-px font-semibold text-accent-text hover:bg-hover"
              onClick={() => {
                t.action!.run();
                dismiss(t.id);
              }}
            >
              {t.action.label}
            </button>
          )}
          <button
            type="button"
            aria-label="Dismiss"
            onClick={() => dismiss(t.id)}
            className="grid size-6 shrink-0 place-items-center rounded text-ink-3 hover:bg-hover hover:text-ink"
          >
            <X className="size-3.5" />
          </button>
        </div>
      ))}
    </div>
  );
}

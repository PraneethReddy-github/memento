import { cx } from "@memento/ui";
import { X } from "lucide-react";
import { useEffect, useRef, type ReactNode } from "react";

/** Slides up from the bottom on phones and is a centred dialog on larger screens. */
export function Sheet({
  title,
  onClose,
  children,
  footer,
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    if (dialog && !dialog.open) dialog.showModal();
    document.documentElement.style.overflow = "hidden";
    return () => {
      document.documentElement.style.overflow = "";
      dialog?.close();
    };
  }, []);
  return (
    <dialog
      ref={ref}
      aria-label={title}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      onClick={(e) => e.target === ref.current && onClose()}
      onKeyDown={(e) => e.stopPropagation()}
      className={cx(
        "m-0 mt-auto max-h-[88dvh] w-full max-w-none animate-slide flex-col rounded-t-2xl bg-raised p-0 text-ink shadow-pop backdrop:animate-fade backdrop:bg-scrim open:flex",
        "sm:m-auto sm:max-w-md sm:rounded-2xl",
      )}
    >
      <header className="flex items-center gap-3 pb-1 pl-5 pr-2 pt-3">
        <h2 className="min-w-0 flex-1 truncate text-lg font-semibold">{title}</h2>
        <button
          type="button"
          aria-label="Close"
          onClick={onClose}
          className="grid size-11 shrink-0 place-items-center rounded-full text-ink-2 hover:bg-hover"
        >
          <X className="size-5" />
        </button>
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-5 pb-5">{children}</div>
      {footer && (
        <footer className="grid gap-2 border-t border-line px-5 pb-[max(1rem,env(safe-area-inset-bottom))] pt-4">
          {footer}
        </footer>
      )}
    </dialog>
  );
}

import { X } from "lucide-react";
import { useEffect, useRef, type ReactNode } from "react";
import { Button, cx } from "./controls";

/** Modal dialog on the native element, which brings focus handling and the top layer with it. */
export function Dialog({
  title,
  description,
  onClose,
  children,
  footer,
  width = "max-w-md",
  dismissable = true,
}: {
  title: string;
  description?: ReactNode;
  onClose: () => void;
  children?: ReactNode;
  footer?: ReactNode;
  width?: string;
  dismissable?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const pressed = useRef(false);

  useEffect(() => {
    const dialog = ref.current;
    if (dialog && !dialog.open) dialog.showModal();
    return () => dialog?.close();
  }, []);

  return (
    <dialog
      ref={ref}
      aria-label={title}
      onCancel={(e) => {
        e.preventDefault();
        if (dismissable) onClose();
      }}
      // A press that starts inside and ends outside, as when selecting text, must not close the dialog.
      onPointerDown={(e) => {
        pressed.current = e.target === ref.current;
      }}
      onClick={(e) => {
        if (dismissable && pressed.current && e.target === ref.current) onClose();
      }}
      onKeyDown={(e) => e.stopPropagation()}
      className={cx(
        "m-auto max-h-[min(86dvh,860px)] w-[calc(100vw-2rem)] animate-pop flex-col overflow-hidden rounded-xl border border-line bg-raised p-0 text-ink shadow-pop backdrop:animate-fade backdrop:bg-scrim open:flex",
        width,
      )}
    >
      <header className="flex items-start gap-4 px-5 pb-3 pt-4">
        <div className="min-w-0 flex-1">
          <h2 className="text-base font-semibold leading-snug">{title}</h2>
          {description && <p className="mt-1 text-[13px] leading-relaxed text-ink-2">{description}</p>}
        </div>
        {dismissable && (
          <button
            type="button"
            aria-label="Close"
            onClick={onClose}
            className="-mr-1.5 -mt-0.5 grid size-8 shrink-0 place-items-center rounded-md text-ink-3 transition-colors hover:bg-hover hover:text-ink"
          >
            <X className="size-4" />
          </button>
        )}
      </header>
      {children && <div className="min-h-0 flex-1 overflow-y-auto px-5 pb-5 pt-1">{children}</div>}
      {footer && <footer className="flex flex-wrap justify-end gap-2 border-t border-line px-5 py-3">{footer}</footer>}
    </dialog>
  );
}

export function Confirm({
  title,
  children,
  action,
  danger = false,
  busy = false,
  onConfirm,
  onClose,
}: {
  title: string;
  children: ReactNode;
  action: string;
  danger?: boolean;
  busy?: boolean;
  onConfirm: () => void;
  onClose: () => void;
}) {
  return (
    <Dialog
      title={title}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant={danger ? "danger" : "primary"} busy={busy} onClick={onConfirm} autoFocus={!danger}>
            {action}
          </Button>
        </>
      }
    >
      <div className="text-[13px] leading-relaxed text-ink-2">{children}</div>
    </Dialog>
  );
}

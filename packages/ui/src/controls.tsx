import { ChevronDown, LoaderCircle } from "lucide-react";
import {
  useId,
  type ButtonHTMLAttributes,
  type InputHTMLAttributes,
  type ReactNode,
  type Ref,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
} from "react";

export const cx = (...parts: (string | false | null | undefined)[]): string => parts.filter(Boolean).join(" ");

type Variant = "primary" | "default" | "ghost" | "danger";
type Size = "sm" | "md" | "lg";

const VARIANTS: Record<Variant, string> = {
  primary: "bg-accent text-accent-ink font-semibold hover:brightness-108 active:brightness-95",
  default: "bg-raised text-ink border border-line-strong/70 hover:border-line-strong hover:bg-hover active:bg-press",
  ghost: "text-ink-2 hover:bg-hover hover:text-ink active:bg-press",
  danger: "bg-bad-soft text-bad font-semibold hover:bg-bad hover:text-canvas",
};

const SIZES: Record<Size, string> = {
  sm: "h-7 px-2.5 text-ui gap-1.5 rounded-md",
  md: "h-8 px-3 text-ui gap-1.5 rounded-md",
  lg: "min-h-12 px-5 text-base gap-2 rounded-xl",
};

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  size?: Size;
  icon?: ReactNode;
  busy?: boolean;
  ref?: Ref<HTMLButtonElement>;
}

export function Button({
  variant = "default",
  size = "md",
  icon,
  busy = false,
  className,
  children,
  disabled,
  type = "button",
  ...rest
}: ButtonProps) {
  return (
    <button
      type={type}
      disabled={disabled || busy}
      aria-busy={busy || undefined}
      className={cx(
        "inline-flex shrink-0 select-none items-center justify-center whitespace-nowrap font-medium transition-[background-color,border-color,filter,color] duration-150 disabled:pointer-events-none disabled:opacity-50",
        VARIANTS[variant],
        SIZES[size],
        className,
      )}
      {...rest}
    >
      {busy ? <Spinner /> : icon}
      {children}
    </button>
  );
}

export function Spinner({ className = "size-4" }: { className?: string }) {
  return <LoaderCircle className={cx("animate-spin", className)} aria-hidden />;
}

const FIELD =
  "rounded-md border border-line-strong/70 bg-inset px-2.5 text-ink transition-colors hover:border-line-strong focus:border-accent focus:outline-none focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-accent/45 disabled:opacity-50 aria-invalid:border-bad";

/** Field classes; a width or height in ``className`` replaces the default instead of competing with it. */
const field = (className = "", ...defaults: string[]): string =>
  cx(FIELD, !/(^|\s)w-/.test(className) && "w-full", !/(^|\s)h-/.test(className) && defaults.join(" "), className);

export function Input({ className, ...rest }: InputHTMLAttributes<HTMLInputElement> & { ref?: Ref<HTMLInputElement> }) {
  return <input className={field(className, "h-8", "text-ui")} {...rest} />;
}

export function Textarea({ className, ...rest }: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea className={field(className, "min-h-20", "py-1.5", "text-ui", "leading-relaxed")} {...rest} />;
}

export function Select({ className, children, ...rest }: SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <span className={cx("relative inline-flex min-w-0", /(^|\s)w-/.test(className ?? "") ? "w-fit" : "w-full")}>
      <select
        className={cx(field(className, "h-8", "text-ui"), "appearance-none truncate !pr-7 leading-none")}
        {...rest}
      >
        {children}
      </select>
      <ChevronDown
        aria-hidden
        className="pointer-events-none absolute right-2 top-1/2 size-3.5 -translate-y-1/2 text-ink-3"
      />
    </span>
  );
}

/** Label, control and explanation. ``children`` receives the id that links them. */
export function Field({
  label,
  hint,
  error,
  children,
}: {
  label: ReactNode;
  hint?: ReactNode;
  error?: string | null;
  children: (props: { id: string; "aria-describedby"?: string; "aria-invalid"?: boolean }) => ReactNode;
}) {
  const id = useId();
  const note = error || hint;
  return (
    <div className="grid content-start gap-1.5">
      <label htmlFor={id} className="text-ui font-medium text-ink">
        {label}
      </label>
      {children({
        id,
        ...(note ? { "aria-describedby": `${id}-note` } : {}),
        ...(error ? { "aria-invalid": true } : {}),
      })}
      {note && (
        <p id={`${id}-note`} className={cx("text-note leading-relaxed", error ? "text-bad" : "text-ink-3")}>
          {note}
        </p>
      )}
    </div>
  );
}

export function Switch({
  checked,
  onChange,
  label,
  hint,
  disabled,
  hideLabel,
}: {
  checked: boolean;
  onChange: (checked: boolean) => void;
  label: ReactNode;
  hint?: ReactNode;
  disabled?: boolean;
  /** For rows that already name what is switched; the label stays available to screen readers. */
  hideLabel?: boolean;
}) {
  const id = useId();
  return (
    <div className={cx("flex items-start justify-between gap-6", disabled && "opacity-50")}>
      <div className="min-w-0">
        <label htmlFor={id} className={hideLabel ? "sr-only" : "text-ui font-medium"}>
          {label}
        </label>
        {hint && (
          <p id={`${id}-hint`} className="mt-0.5 max-w-[68ch] text-note leading-relaxed text-ink-3">
            {hint}
          </p>
        )}
      </div>
      <span className="relative mt-0.5 inline-flex h-[18px] w-8 shrink-0">
        <input
          id={id}
          type="checkbox"
          role="switch"
          checked={checked}
          disabled={disabled}
          aria-describedby={hint ? `${id}-hint` : undefined}
          onChange={(e) => onChange(e.target.checked)}
          className="peer size-full appearance-none rounded-full bg-line-strong transition-colors duration-150 checked:bg-accent"
        />
        <span className="pointer-events-none absolute left-0.5 top-0.5 size-3.5 rounded-full bg-white shadow-sm transition-transform duration-150 ease-out peer-checked:translate-x-3.5" />
      </span>
    </div>
  );
}

export function Check({
  checked,
  onChange,
  children,
  disabled,
}: {
  checked: boolean;
  onChange: (checked: boolean) => void;
  children: ReactNode;
  disabled?: boolean;
}) {
  return (
    <label className={cx("flex items-start gap-2.5 text-ui leading-relaxed", disabled && "opacity-50")}>
      <input
        type="checkbox"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
        className="mt-[3px] size-4 shrink-0"
      />
      <span>{children}</span>
    </label>
  );
}

/** One choice out of a few, always visible. */
export function Segmented<T extends string>({
  value,
  options,
  onChange,
  label,
  size = "md",
}: {
  value: T;
  options: { value: T; label: ReactNode; title?: string }[];
  onChange: (value: T) => void;
  label: string;
  size?: "sm" | "md" | "lg";
}) {
  const name = useId();
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex w-fit rounded-md bg-press p-0.5">
      {options.map((option) => (
        <label
          key={option.value}
          title={option.title}
          className={cx(
            "relative inline-flex select-none items-center justify-center gap-1.5 rounded-[5px] font-medium transition-colors has-focus-visible:outline-2 has-focus-visible:outline-accent",
            size === "sm" ? "h-6 px-2 text-xs" : size === "md" ? "h-7 px-2.5 text-ui" : "h-10 px-4 text-[15px]",
            value === option.value ? "bg-raised text-ink shadow-sm" : "text-ink-2 hover:text-ink",
          )}
        >
          <input
            type="radio"
            name={name}
            value={option.value}
            checked={value === option.value}
            onChange={() => onChange(option.value)}
            className="absolute inset-0 appearance-none outline-none"
            aria-label={option.title}
          />
          {option.label}
        </label>
      ))}
    </div>
  );
}

/** Progress towards a known end. ``value`` runs from 0 to 1. */
export function Progress({
  value,
  label,
  tone = "accent",
  className = "h-1.5",
}: {
  value: number | null;
  label: string;
  tone?: "accent" | "warn" | "bad" | "good";
  className?: string;
}) {
  const share = value == null ? null : Math.min(1, Math.max(0, value));
  const color = { accent: "bg-accent", warn: "bg-warn", bad: "bg-bad", good: "bg-good" }[tone];
  const track = { accent: "bg-accent-soft", warn: "bg-warn-soft", bad: "bg-bad-soft", good: "bg-good-soft" }[tone];
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={share == null ? undefined : Math.round(share * 100)}
      className={cx("overflow-hidden rounded-full", track, className)}
    >
      <div
        className={cx(
          "h-full origin-left rounded-full transition-transform duration-300",
          color,
          share == null && "animate-breathe",
        )}
        style={{ transform: `scaleX(${share ?? 1})` }}
      />
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden className={cx("animate-breathe rounded-md bg-press", className)} />;
}

export function Empty({
  icon,
  title,
  children,
  action,
}: {
  icon?: ReactNode;
  title: string;
  children?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="mx-auto flex max-w-[46ch] flex-col items-center px-6 py-16 text-center">
      {icon && <div className="mb-4 text-ink-3 [&_svg]:size-7 [&_svg]:stroke-[1.5]">{icon}</div>}
      <h2 className="text-[15px] font-semibold">{title}</h2>
      {children && <div className="mt-1.5 text-ui leading-relaxed text-ink-2">{children}</div>}
      {action && <div className="mt-5 flex flex-wrap justify-center gap-2">{action}</div>}
    </div>
  );
}

const TONES = {
  neutral: "bg-press text-ink-2",
  accent: "bg-accent-soft text-accent-text",
  good: "bg-good-soft text-good",
  warn: "bg-warn-soft text-warn",
  bad: "bg-bad-soft text-bad",
};

export function Badge({ tone = "neutral", children }: { tone?: keyof typeof TONES; children: ReactNode }) {
  return (
    <span
      className={cx(
        "inline-flex h-5 shrink-0 items-center gap-1 whitespace-nowrap rounded px-1.5 text-xs font-medium [&_svg]:size-3",
        TONES[tone],
      )}
    >
      {children}
    </span>
  );
}

/** A message inside the page flow. */
export function Note({
  tone = "neutral",
  icon,
  children,
  action,
}: {
  tone?: keyof typeof TONES;
  icon?: ReactNode;
  children: ReactNode;
  action?: ReactNode;
}) {
  const ink = {
    neutral: "text-ink-2",
    accent: "text-accent-text",
    good: "text-good",
    warn: "text-warn",
    bad: "text-bad",
  };
  const fill = {
    neutral: "bg-hover",
    accent: "bg-accent-soft",
    good: "bg-good-soft",
    warn: "bg-warn-soft",
    bad: "bg-bad-soft",
  };
  return (
    <div
      role={tone === "bad" ? "alert" : undefined}
      className={cx("flex items-start gap-2.5 rounded-lg px-3 py-2.5 text-ui leading-relaxed", fill[tone])}
    >
      {icon && <span className={cx("mt-0.5 shrink-0 [&_svg]:size-4", ink[tone])}>{icon}</span>}
      <div className="min-w-0 flex-1 text-ink">{children}</div>
      {action}
    </div>
  );
}

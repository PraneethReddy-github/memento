import { cx } from "@memento/ui";
import { Check, ChevronRight } from "lucide-react";
import { ContextMenu, DropdownMenu, Tooltip } from "radix-ui";
import type { ReactNode } from "react";

export type MenuEntry =
  | {
      label: string;
      icon?: ReactNode;
      run?: () => void;
      danger?: boolean;
      disabled?: boolean;
      checked?: boolean;
      hint?: string;
      items?: MenuEntry[];
    }
  | { heading: string }
  | "-"
  | null
  | undefined
  | false;

const PANEL =
  "z-50 max-h-[min(70vh,560px)] min-w-52 max-w-80 overflow-y-auto rounded-lg border border-line bg-raised p-1 text-[13px] text-ink shadow-pop data-[state=open]:animate-pop";
const ITEM =
  "relative flex min-h-7 select-none items-center gap-2 rounded-md px-2 py-1 outline-none data-[disabled]:opacity-45 data-[highlighted]:bg-hover [&_svg]:size-4 [&_svg]:shrink-0";

type Parts = typeof DropdownMenu | typeof ContextMenu;

function Entries({ entries, parts: P }: { entries: MenuEntry[]; parts: Parts }) {
  const list = entries.filter((e): e is Exclude<MenuEntry, null | undefined | false> => Boolean(e));
  return list.map((entry, i) => {
    if (entry === "-") return <P.Separator key={i} className="mx-2 my-1 h-px bg-line" />;
    if ("heading" in entry)
      return (
        <P.Label key={i} className="px-2 pb-1 pt-1.5 text-xs text-ink-3">
          {entry.heading}
        </P.Label>
      );
    const tone = entry.danger ? "text-bad" : "[&>svg]:text-ink-3";
    if (entry.items)
      return (
        <P.Sub key={i}>
          <P.SubTrigger disabled={entry.disabled ?? false} className={cx(ITEM, tone, "data-[state=open]:bg-hover")}>
            {entry.icon}
            <span className="flex-1 truncate">{entry.label}</span>
            <ChevronRight />
          </P.SubTrigger>
          <P.Portal>
            <P.SubContent className={PANEL} sideOffset={4} collisionPadding={8}>
              <Entries entries={entry.items} parts={P} />
            </P.SubContent>
          </P.Portal>
        </P.Sub>
      );
    if (entry.checked !== undefined)
      return (
        <P.CheckboxItem
          key={i}
          checked={entry.checked}
          disabled={entry.disabled ?? false}
          onSelect={() => entry.run?.()}
          className={cx(ITEM, "pl-8")}
        >
          <P.ItemIndicator className="absolute left-2">
            <Check className="text-accent-text" />
          </P.ItemIndicator>
          <span className="flex-1 truncate">{entry.label}</span>
          {entry.hint && <span className="text-xs text-ink-3">{entry.hint}</span>}
        </P.CheckboxItem>
      );
    return (
      <P.Item key={i} disabled={entry.disabled ?? false} onSelect={() => entry.run?.()} className={cx(ITEM, tone)}>
        {entry.icon}
        <span className="flex-1 truncate">{entry.label}</span>
        {entry.hint && <span className="text-xs text-ink-3">{entry.hint}</span>}
      </P.Item>
    );
  });
}

export function Menu({
  entries,
  children,
  align = "start",
}: {
  entries: MenuEntry[];
  children: ReactNode;
  align?: "start" | "end";
}) {
  return (
    <DropdownMenu.Root modal={false}>
      <DropdownMenu.Trigger asChild>{children}</DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content align={align} sideOffset={4} collisionPadding={8} className={PANEL}>
          <Entries entries={entries} parts={DropdownMenu} />
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}

/** Right-click menu. The entries are only built when the menu opens. */
export function RightClick({ entries, children }: { entries: () => MenuEntry[]; children: ReactNode }) {
  return (
    <ContextMenu.Root modal={false}>
      <ContextMenu.Trigger asChild>{children}</ContextMenu.Trigger>
      <ContextMenu.Portal>
        <ContextMenu.Content collisionPadding={8} className={PANEL}>
          <LazyEntries entries={entries} />
        </ContextMenu.Content>
      </ContextMenu.Portal>
    </ContextMenu.Root>
  );
}

const LazyEntries = ({ entries }: { entries: () => MenuEntry[] }) => (
  <Entries entries={entries()} parts={ContextMenu} />
);

export function Tip({
  text,
  children,
  side = "bottom",
}: {
  text: ReactNode;
  children: ReactNode;
  side?: "bottom" | "top" | "right" | "left";
}) {
  return (
    <Tooltip.Root>
      <Tooltip.Trigger asChild>{children}</Tooltip.Trigger>
      <Tooltip.Portal>
        <Tooltip.Content
          side={side}
          sideOffset={6}
          collisionPadding={8}
          className="z-50 max-w-64 animate-fade rounded-md border border-line bg-raised px-2 py-1 text-xs leading-relaxed text-ink shadow-pop"
        >
          {text}
        </Tooltip.Content>
      </Tooltip.Portal>
    </Tooltip.Root>
  );
}

/** Icon button with a visible name on hover. */
export function IconButton({
  label,
  icon,
  onClick,
  active = false,
  disabled = false,
  side,
  className,
}: {
  label: string;
  icon: ReactNode;
  onClick?: () => void;
  active?: boolean;
  disabled?: boolean;
  side?: "bottom" | "top" | "right" | "left";
  className?: string;
}) {
  return (
    <Tip text={label} {...(side ? { side } : {})}>
      <button
        type="button"
        aria-label={label}
        aria-pressed={active || undefined}
        disabled={disabled}
        onClick={onClick}
        className={cx(
          "grid size-8 shrink-0 place-items-center rounded-md transition-colors disabled:opacity-40 [&_svg]:size-4",
          active
            ? "bg-accent-soft text-accent-text"
            : "text-ink-2 enabled:hover:bg-hover enabled:hover:text-ink enabled:active:bg-press",
          className,
        )}
      >
        {icon}
      </button>
    </Tip>
  );
}

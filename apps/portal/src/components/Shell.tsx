import { cx, Mark } from "@memento/ui";
import { CircleUser, Download, Images, Upload } from "lucide-react";
import { useEffect, type ReactNode } from "react";
import { NavLink, useLocation } from "react-router";
import type { Me } from "../lib/types";
import { isOpen, useUploads } from "../lib/uploads";

/** Tabs at the thumb on phones, a slim bar at the top elsewhere. */
export function Shell({ me, children }: { me: Me; children: ReactNode }) {
  const { pathname } = useLocation();
  const open = useUploads((s) => s.entries.filter(isOpen).length);
  useEffect(() => {
    document.title = `${me.event.name} – Memento`;
  }, [me.event.name]);
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [pathname]);

  const links = [
    { to: "/", label: "Memories", icon: Images },
    ...(me.features.contributions ? [{ to: "/uploads", label: "Upload", icon: Upload, count: open }] : []),
    ...(me.features.downloads ? [{ to: "/downloads", label: "Downloads", icon: Download }] : []),
    { to: "/profile", label: "You", icon: CircleUser },
  ];
  return (
    <div className="flex min-h-dvh flex-col sm:flex-col-reverse sm:justify-end">
      <main className="flex-1 pb-[calc(4.5rem+env(safe-area-inset-bottom))] sm:pb-10">{children}</main>
      <nav
        aria-label="Main"
        className="fixed inset-x-0 bottom-0 z-20 border-t border-line bg-panel pb-[env(safe-area-inset-bottom)] sm:static sm:border-b sm:border-t-0 sm:pb-0"
      >
        <div className="mx-auto flex max-w-[1800px] items-center sm:h-14 sm:gap-1 sm:px-6">
          <span className="mr-auto hidden min-w-0 items-center gap-2.5 pr-4 font-semibold sm:flex">
            <Mark className="size-6 shrink-0 text-accent" />
            <span className="truncate">{me.event.name}</span>
          </span>
          {links.map(({ to, label, icon: Icon, count }) => (
            <NavLink
              key={to}
              to={to}
              end
              className={({ isActive }) =>
                cx(
                  "relative flex flex-1 flex-col items-center gap-1 pb-2 pt-2.5 text-xs font-medium transition-colors sm:flex-none sm:flex-row sm:gap-2 sm:rounded-lg sm:px-3.5 sm:py-2 sm:text-[15px]",
                  isActive ? "text-accent-text sm:bg-accent-soft" : "text-ink-2 hover:text-ink",
                )
              }
            >
              <Icon className="size-6 sm:size-[18px]" strokeWidth={1.8} aria-hidden />
              {label}
              {Boolean(count) && (
                <span className="absolute left-1/2 top-1 ml-1.5 min-w-5 rounded-full bg-accent px-1.5 text-center text-xs font-semibold leading-5 text-accent-ink sm:static sm:ml-0">
                  {count}
                </span>
              )}
            </NavLink>
          ))}
        </div>
      </nav>
    </div>
  );
}

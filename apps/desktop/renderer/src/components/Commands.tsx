import { cx, Dialog, Input, toast } from "@memento/ui";
import { CornerDownLeft, Images, Pause, Play, Plus, Radio, Search, Tent } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useNavigate } from "react-router";
import { post } from "../lib/api";
import { useHosting, useScope, useSettings } from "../lib/queries";
import { useDialogs, usePreferences } from "../lib/store";
import { PAGES } from "./Sidebar";

interface Command {
  label: string;
  hint: string;
  icon: ReactNode;
  run: () => unknown;
}

/** Quick access to pages, events, actions and search (Ctrl/⌘ K). */
export function Commands() {
  const show = useDialogs((s) => s.show);
  const set = usePreferences((s) => s.set);
  const navigate = useNavigate();
  const { events } = useScope();
  const { data: hosting } = useHosting();
  const { data: settings } = useSettings();
  const [text, setText] = useState("");
  const [at, setAt] = useState(0);
  const query = text.trim().toLowerCase();

  const all: Command[] = [
    ...PAGES.map(({ to, label, icon: Icon }) => ({ label, hint: "Page", icon: <Icon />, run: () => navigate(to) })),
    { label: "Add photos and videos", hint: "Action", icon: <Plus />, run: () => show({ kind: "import" }) },
    { label: "New event", hint: "Action", icon: <Plus />, run: () => show({ kind: "create-event" }) },
    ...(hosting
      ? [
          {
            label: hosting.running ? "Stop sharing" : "Start sharing",
            hint: "Action",
            icon: <Radio />,
            run: () => post(`/api/hosting/${hosting.running ? "stop" : "start"}`).catch(toast.bad),
          },
        ]
      : []),
    ...(settings
      ? [
          {
            label: settings.paused ? "Resume processing" : "Pause processing",
            hint: "Action",
            icon: settings.paused ? <Play /> : <Pause />,
            run: () => post(`/api/jobs/paused?paused=${!settings.paused}`).catch(toast.bad),
          },
        ]
      : []),
    ...events.map((e) => ({
      label: e.name,
      hint: "Event",
      icon: <Tent />,
      run: () => {
        set({ eventId: e.id });
        return navigate(`/events/${e.id}`);
      },
    })),
  ];
  const found = all.filter((c) => c.label.toLowerCase().includes(query)).slice(0, 12);
  if (query)
    found.push({
      label: `Search media for “${text.trim()}”`,
      hint: "Search",
      icon: <Images />,
      run: () => navigate(`/library?q=${encodeURIComponent(text.trim())}`),
    });
  const active = Math.min(at, found.length - 1);
  const run = (command: Command | undefined): void => {
    if (!command) return;
    show(null);
    void command.run();
  };

  return (
    <Dialog title="Search and commands" onClose={() => show(null)} width="max-w-lg">
      <div
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") setAt((active + 1) % found.length);
          else if (e.key === "ArrowUp") setAt((active - 1 + found.length) % found.length);
          else if (e.key === "Enter") run(found[active]);
          else return;
          e.preventDefault();
        }}
      >
        <div className="relative">
          <Search className="pointer-events-none absolute left-2.5 top-2 size-4 text-ink-3" />
          <Input
            autoFocus
            role="combobox"
            aria-expanded
            aria-controls="commands"
            aria-activedescendant={`command-${active}`}
            aria-label="Command or search text"
            placeholder="Go to a page, an event or search your photos"
            value={text}
            onChange={(e) => {
              setText(e.target.value);
              setAt(0);
            }}
            className="pl-8"
          />
        </div>
        <ul id="commands" role="listbox" aria-label="Commands" className="-mx-2 mt-2 max-h-80 overflow-y-auto">
          {found.map((command, i) => (
            <li
              key={`${command.hint}${command.label}${i}`}
              id={`command-${i}`}
              role="option"
              aria-selected={i === active}
              onPointerMove={() => setAt(i)}
              onClick={() => run(command)}
              className={cx(
                "flex h-9 items-center gap-2.5 rounded-md px-2.5 [&_svg]:size-4 [&_svg]:text-ink-3",
                i === active && "bg-hover",
              )}
            >
              {command.icon}
              <span className="flex-1 truncate">{command.label}</span>
              {i === active ? <CornerDownLeft /> : <span className="text-xs text-ink-3">{command.hint}</span>}
            </li>
          ))}
        </ul>
      </div>
    </Dialog>
  );
}

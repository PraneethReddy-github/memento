import { Button, Check, cx, Dialog, Field, format, Note, Segmented, Select, toast } from "@memento/ui";
import { useQuery } from "@tanstack/react-query";
import { Camera, File, Folder, HardDrive, Info, Server, X } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useNavigate } from "react-router";
import { get, post, useAction } from "../lib/api";
import { useEvents, useScope, useSettings } from "../lib/queries";
import { send } from "../lib/send";
import { useDialogs } from "../lib/store";
import type { Volume } from "../lib/types";
import { inBrowser } from "../lib/web";

/** Choose what to import, for which event, and whether files are copied or only linked. */
export function ImportDialog({
  paths: initial = [],
  files: dropped = [],
  eventId,
}: {
  paths?: string[];
  files?: File[];
  eventId?: string;
}) {
  const close = useDialogs((s) => s.show);
  const show = close;
  const scope = useScope();
  const { data: events = [] } = useEvents();
  const { data: settings } = useSettings();
  const navigate = useNavigate();
  const active = events.filter((e) => e.status === "active");
  const [event, setEvent] = useState(eventId ?? scope.eventId ?? (active.length === 1 ? active[0]!.id : ""));
  const [paths, setPaths] = useState(initial);
  const [files, setFiles] = useState(dropped);
  const [chosenMode, setMode] = useState<"copy" | "reference" | null>(null);
  const [watch, setWatch] = useState(false);
  const mode = chosenMode ?? settings?.library.default_mode ?? "copy";
  const { data: volumes = [] } = useQuery({
    queryKey: ["volumes"],
    queryFn: () => get<Volume[]>("/api/volumes"),
    refetchInterval: 4000,
  });

  const add = (more: string[]): void => setPaths((p) => [...new Set([...p, ...more])]);
  const pick = async (kind: "media" | "folder"): Promise<void> =>
    add(await window.memento.pick({ kind, title: kind === "folder" ? "Choose folders" : "Choose photos and videos" }));

  const start = useAction(
    async () => {
      if (files.length) send(files, event);
      if (!paths.length) return;
      await post(`/api/events/${event}/imports`, { paths, mode });
      if (watch) for (const path of paths) await post(`/api/events/${event}/watches`, { path, mode });
    },
    {
      onSuccess: () => {
        if (paths.length)
          toast.good("Import started. You can keep working while it runs.", {
            label: "Show progress",
            run: () => void navigate("/queue"),
          });
        close(null);
      },
    },
  );

  if (events.length > 0 && active.length === 0 && !event)
    return (
      <Dialog title="Add photos and videos" onClose={() => close(null)}>
        <Note icon={<Info />}>All events are archived. Reopen one or create a new event first.</Note>
      </Dialog>
    );

  return (
    <Dialog
      title="Add photos and videos"
      onClose={() => close(null)}
      width="max-w-lg"
      footer={
        <>
          <Button onClick={() => close(null)}>Cancel</Button>
          <Button
            variant="primary"
            disabled={!event || (paths.length === 0 && files.length === 0)}
            busy={start.isPending}
            onClick={() => start.mutate()}
          >
            Start import
          </Button>
        </>
      }
    >
      <div className="grid gap-5">
        <Field label="Event">
          {(p) => (
            <div className="flex gap-2">
              <Select {...p} value={event} onChange={(e) => setEvent(e.target.value)}>
                <option value="" disabled>
                  Choose an event
                </option>
                {active.map((e) => (
                  <option key={e.id} value={e.id}>
                    {e.name}
                  </option>
                ))}
              </Select>
              <Button onClick={() => show({ kind: "create-event" })}>New event</Button>
            </div>
          )}
        </Field>

        <div className="grid gap-2">
          <span className="font-medium">Source</span>
          <div className="flex flex-wrap gap-2">
            {inBrowser && (
              <>
                <FileButton icon={<File className="size-4" />} onChoose={(more) => setFiles((f) => [...f, ...more])}>
                  Choose files…
                </FileButton>
                <FileButton
                  folder
                  icon={<Folder className="size-4" />}
                  onChoose={(more) => setFiles((f) => [...f, ...more])}
                >
                  Choose a folder…
                </FileButton>
                <Button icon={<Server className="size-4" />} onClick={() => void pick("folder")}>
                  Folder on the server…
                </Button>
              </>
            )}
            {!inBrowser && (
              <>
                <Button icon={<Folder className="size-4" />} onClick={() => void pick("folder")}>
                  Choose folders…
                </Button>
                <Button icon={<File className="size-4" />} onClick={() => void pick("media")}>
                  Choose files…
                </Button>
              </>
            )}
            {volumes.map((v) => (
              <Button
                key={v.path}
                icon={v.camera ? <Camera className="size-4" /> : <HardDrive className="size-4" />}
                title={v.path}
                onClick={() => add([v.path])}
              >
                {v.name} <span className="font-normal text-ink-3">{format.bytes(v.used)}</span>
              </Button>
            ))}
          </div>
          {files.length > 0 && (
            <p className="mt-1 flex items-center gap-2 rounded-md border border-line py-1 pl-2.5 pr-1">
              <span className="flex-1">
                {format.plural(files.length, "file")} from this device,{" "}
                {format.bytes(files.reduce((sum, f) => sum + f.size, 0))}
              </span>
              <button
                type="button"
                aria-label="Remove the files from this device"
                onClick={() => setFiles([])}
                className="grid size-6 place-items-center rounded text-ink-3 hover:bg-hover hover:text-ink"
              >
                <X className="size-3.5" />
              </button>
            </p>
          )}
          {paths.length > 0 ? (
            <ul className="mt-1 max-h-40 divide-y divide-line overflow-y-auto rounded-md border border-line">
              {paths.map((path) => (
                <li key={path} className="flex items-center gap-2 py-1 pl-2.5 pr-1">
                  <span className="min-w-0 flex-1 truncate" title={path} dir="rtl">
                    <bdi>{path}</bdi>
                  </span>
                  <button
                    type="button"
                    aria-label={`Remove ${path}`}
                    onClick={() => setPaths(paths.filter((p) => p !== path))}
                    className="grid size-6 place-items-center rounded text-ink-3 hover:bg-hover hover:text-ink"
                  >
                    <X className="size-3.5" />
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            !files.length && (
              <p className="text-ink-3">
                Folders are searched including everything inside them. You can also drop files onto the window.
              </p>
            )
          )}
        </div>

        {(!inBrowser || paths.length > 0) && (
          <>
            <Field
              label="Original files"
              hint={
                mode === "copy"
                  ? "Memento keeps its own copy. The originals are never changed, and the source can be removed afterwards."
                  : "Files stay where they are and are only read. If the drive is disconnected, previews still work but originals cannot be downloaded."
              }
            >
              {() => (
                <Segmented
                  label="Original files"
                  value={mode}
                  onChange={setMode}
                  options={[
                    { value: "copy", label: "Copy into the library" },
                    { value: "reference", label: "Leave in place" },
                  ]}
                />
              )}
            </Field>
            <div className={cx(paths.length === 0 && "opacity-50")}>
              <Check checked={watch} disabled={paths.length === 0} onChange={setWatch}>
                Keep watching these folders
                <span className="block text-ink-3">New files are added automatically while Memento is running.</span>
              </Check>
            </div>
          </>
        )}
      </div>
    </Dialog>
  );
}

/** Opens the file dialog of the browser. */
function FileButton({
  folder = false,
  icon,
  onChoose,
  children,
}: {
  folder?: boolean;
  icon: ReactNode;
  onChoose: (files: File[]) => void;
  children: ReactNode;
}) {
  const choose = (): void => {
    const input = document.createElement("input");
    input.type = "file";
    input.multiple = true;
    input.webkitdirectory = folder;
    // Files the system hides, such as .DS_Store, are never media.
    input.onchange = () => onChoose([...(input.files ?? [])].filter((f) => !f.name.startsWith(".")));
    input.click();
  };
  return (
    <Button icon={icon} onClick={choose}>
      {children}
    </Button>
  );
}

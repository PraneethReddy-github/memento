import { Button, Dialog, Note, Skeleton } from "@memento/ui";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, CircleAlert, File, Folder } from "lucide-react";
import { useState } from "react";
import type { PickOptions } from "../../../electron/bridge";
import { get } from "../lib/api";
import { usePicker } from "../lib/web";

interface Listing {
  path: string | null;
  parent: string | null;
  folders: string[];
  files: string[];
}

export function FolderPicker() {
  const open = usePicker((s) => s.open);
  return open && <Picker key={open.title} {...open} />;
}

const name = (path: string): string => path.slice(path.lastIndexOf("/") + 1);
const row = "flex w-full items-center gap-2.5 rounded-md px-2 py-1.5 text-left hover:bg-hover";

/** Chooses among the folders that compose.yaml shares with the container. */
function Picker({ title, kind, done }: PickOptions & { done: (paths: string[]) => void }) {
  const [path, setPath] = useState<string | null>(null);
  const files = kind === "file" ? "backup" : kind === "media" ? "media" : "none";
  const { data, error } = useQuery({
    queryKey: ["folders", path, files],
    queryFn: () => get<Listing>("/api/folders", { path, files }),
    staleTime: 0,
  });
  return (
    <Dialog
      title={title}
      description="Folders on the server that are shared with Memento."
      width="max-w-lg"
      onClose={() => done([])}
      footer={
        <>
          <Button onClick={() => done([])}>Cancel</Button>
          {kind === "folder" && (
            <Button variant="primary" disabled={!path} onClick={() => done([path!])}>
              Use this folder
            </Button>
          )}
        </>
      }
    >
      <div className="grid gap-2">
        <div className="flex min-h-8 items-center gap-2">
          {path && (
            <Button size="sm" icon={<ArrowLeft className="size-3.5" />} onClick={() => setPath(data?.parent ?? null)}>
              Back
            </Button>
          )}
          <p className="min-w-0 truncate font-medium" data-selectable>
            {path ?? "Shared folders"}
          </p>
        </div>
        {error ? (
          <Note tone="bad" icon={<CircleAlert />}>
            {error.message}
          </Note>
        ) : !data ? (
          <Skeleton className="h-40" />
        ) : (
          <ul className="max-h-72 min-h-40 overflow-y-auto rounded-lg border border-line p-1">
            {data.folders.map((f) => (
              <li key={f}>
                <button type="button" className={row} onClick={() => setPath(f)}>
                  <Folder className="size-4 shrink-0 text-ink-3" /> <span className="truncate">{name(f)}</span>
                </button>
              </li>
            ))}
            {data.files.map((f) => (
              <li key={f}>
                <button type="button" className={row} onClick={() => done([f])}>
                  <File className="size-4 shrink-0 text-ink-3" /> <span className="truncate">{name(f)}</span>
                </button>
              </li>
            ))}
            {!data.folders.length && !data.files.length && (
              <li className="px-2 py-1.5 text-ink-3">
                {path ? "Nothing to choose in this folder." : "No folder is shared yet. Add one in compose.yaml."}
              </li>
            )}
          </ul>
        )}
      </div>
    </Dialog>
  );
}

import { Badge, Button, format, Note, Progress, toast } from "@memento/ui";
import { CircleAlert, CircleCheck, Download, FolderInput } from "lucide-react";
import { post, useAction } from "../lib/api";
import { useModels } from "../lib/queries";
import type { ModelPack } from "../lib/types";
import { Rows } from "./Page";

/** Download, progress and licence of every recognition model. */
export function ModelPacks({ licences = false }: { licences?: boolean }) {
  const { data: packs = [] } = useModels();
  const fromFolder = useAction((path: string) => post<{ imported: string[] }>("/api/models/import", { path }), {
    onSuccess: ({ imported }) => toast.good(`Added ${format.plural(imported.length, "model file")}.`),
  });
  const choose = async (): Promise<void> => {
    const [path] = await window.memento.pick({ kind: "folder", title: "Folder with model files" });
    if (path) fromFolder.mutate(path);
  };
  const missing = packs.filter((p) => !p.installed && !busy(p));
  const all = useAction(async () => {
    for (const pack of missing) await post(`/api/models/${pack.key}/install`);
  });
  return (
    <div className="grid gap-3">
      <Rows>
        {packs.map((pack) => (
          <Pack key={pack.key} pack={pack} licences={licences} />
        ))}
      </Rows>
      {missing.length > 0 && (
        <div className="flex flex-wrap gap-2">
          <Button
            variant="primary"
            icon={<Download className="size-4" />}
            busy={all.isPending}
            onClick={() => all.mutate()}
          >
            Download all ({format.bytes(missing.reduce((sum, p) => sum + p.size, 0))})
          </Button>
          <Button
            icon={<FolderInput className="size-4" />}
            busy={fromFolder.isPending}
            title="For computers without internet access"
            onClick={() => void choose()}
          >
            Add from a folder…
          </Button>
        </div>
      )}
    </div>
  );
}

const busy = (pack: ModelPack): boolean => pack.job !== null && ["queued", "running"].includes(pack.job.state);

function Pack({ pack, licences }: { pack: ModelPack; licences: boolean }) {
  const install = useAction(() => post(`/api/models/${pack.key}/install`));
  const cancel = useAction(() => post("/api/jobs/action", { action: "cancel", ids: [pack.job!.id] }));
  const damaged = pack.files.some((f) => f.damaged);
  return (
    <div className="grid gap-2 py-3">
      <div className="flex items-start gap-4">
        <div className="min-w-0 flex-1">
          <h3 className="flex items-center gap-2 font-semibold">
            {pack.title}
            {pack.installed && (
              <Badge tone="good">
                <CircleCheck /> Installed
              </Badge>
            )}
          </h3>
          <p className="max-w-[60ch] leading-relaxed text-ink-2">{pack.purpose}</p>
        </div>
        <span className="pt-0.5 tabular-nums text-ink-3">{format.bytes(pack.size)}</span>
        {!pack.installed &&
          (busy(pack) ? (
            <Button size="sm" onClick={() => cancel.mutate()}>
              Cancel
            </Button>
          ) : (
            <Button size="sm" busy={install.isPending} onClick={() => install.mutate()}>
              {damaged ? "Repair" : "Download"}
            </Button>
          ))}
      </div>
      {busy(pack) && <Progress value={pack.job!.progress} label={`Downloading ${pack.title}`} />}
      {pack.job?.state === "failed" && (
        <Note tone="bad" icon={<CircleAlert />}>
          {pack.job.error}
        </Note>
      )}
      {licences && (
        <ul className="grid gap-0.5 text-xs text-ink-3">
          {pack.files.map((f) => (
            <li key={f.name}>
              {f.title} · {f.license} ·{" "}
              <button
                type="button"
                className="text-accent-text hover:underline"
                onClick={() => void window.memento.openExternal(f.source)}
              >
                Source
              </button>
              {f.damaged && <span className="text-bad"> · damaged</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

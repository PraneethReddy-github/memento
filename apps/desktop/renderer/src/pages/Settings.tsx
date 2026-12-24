import {
  Button,
  Check,
  cx,
  Dialog,
  Field,
  format,
  Input,
  Note,
  Segmented,
  Select,
  Skeleton,
  Switch,
  toast,
} from "@memento/ui";
import { useQuery } from "@tanstack/react-query";
import {
  CircleCheck,
  FolderOpen,
  HardDriveDownload,
  HardDriveUpload,
  Info,
  ScrollText,
  TriangleAlert,
} from "lucide-react";
import { useEffect, useState } from "react";
import { ModelPacks } from "../components/ModelPacks";
import { PageBody, PageHeader, Section } from "../components/Page";
import { useTab } from "../components/Tabs";
import { TextSetting } from "../components/TextSetting";
import { get, patch, post, queryClient, useAction } from "../lib/api";
import { useSettings, useStatus } from "../lib/queries";
import type { Capabilities, Job, Settings, Status } from "../lib/types";
import { authenticate, inBrowser, signOut } from "../lib/web";

const TABS = [
  { key: "general", label: "General" },
  { key: "processing", label: "Processing" },
  { key: "models", label: "Recognition models" },
  { key: "privacy", label: "Privacy" },
  { key: "backup", label: "Backup" },
  { key: "about", label: "About" },
] as const;

interface Part<K extends keyof Settings> {
  settings: Settings;
  save: (values: Partial<Settings[K]>) => void;
}

export function SettingsPage() {
  const { data: settings } = useSettings();
  const [tab, tabs] = useTab(TABS);
  const change = useAction((values: Record<string, unknown>) => patch("/api/settings", values));
  const part =
    (key: string) =>
    (values: unknown): void =>
      change.mutate({ [key]: values });
  return (
    <>
      <PageHeader title="Settings" />
      {tabs}
      <PageBody className="max-w-3xl">
        {!settings ? (
          <Skeleton className="h-64" />
        ) : (
          <>
            {tab === "general" && (
              <>
                <Appearance settings={settings} save={part("appearance")} />
                <Library settings={settings} save={part("library")} />
              </>
            )}
            {tab === "processing" && <Processing settings={settings} save={part("processing")} />}
            {tab === "models" && (
              <Section
                title="Recognition models"
                hint="They run on this computer. Your photos are never sent anywhere to be analysed. Every file is checked against a known fingerprint before it is used."
              >
                <ModelPacks licences />
              </Section>
            )}
            {tab === "privacy" && <Privacy settings={settings} save={part("privacy")} />}
            {tab === "backup" && <Backup />}
            {tab === "about" && <About />}
          </>
        )}
      </PageBody>
    </>
  );
}

const ACCENTS: { value: Settings["appearance"]["accent"]; label: string; color: string }[] = [
  { value: "safelight", label: "Safelight", color: "oklch(0.6 0.19 33)" },
  { value: "amber", label: "Amber", color: "oklch(0.7 0.14 75)" },
  { value: "moss", label: "Moss", color: "oklch(0.6 0.12 135)" },
  { value: "teal", label: "Teal", color: "oklch(0.6 0.1 195)" },
  { value: "cobalt", label: "Cobalt", color: "oklch(0.58 0.17 260)" },
  { value: "plum", label: "Plum", color: "oklch(0.58 0.17 335)" },
  { value: "graphite", label: "Graphite", color: "oklch(0.55 0.008 255)" },
];

function Appearance({ settings, save }: Part<"appearance">) {
  const { theme, accent, reduce_motion } = settings.appearance;
  return (
    <Section title="Appearance">
      <div className="grid gap-5">
        <Field label="Theme">
          {() => (
            <Segmented
              label="Theme"
              value={theme}
              onChange={(next) => save({ theme: next })}
              options={[
                { value: "system", label: "Like the system" },
                { value: "light", label: "Light" },
                { value: "dark", label: "Dark" },
              ]}
            />
          )}
        </Field>
        <fieldset>
          <legend className="mb-2 font-medium">Accent colour</legend>
          <div className="flex gap-2">
            {ACCENTS.map((a) => (
              <label
                key={a.value}
                title={a.label}
                className={cx(
                  "grid size-8 place-items-center rounded-full border-2 has-focus-visible:outline-2 has-focus-visible:outline-accent",
                  accent === a.value ? "border-ink" : "border-transparent",
                )}
              >
                <input
                  type="radio"
                  name="accent"
                  className="sr-only"
                  aria-label={a.label}
                  checked={accent === a.value}
                  onChange={() => save({ accent: a.value })}
                />
                <span className="size-5 rounded-full" style={{ backgroundColor: a.color }} />
              </label>
            ))}
          </div>
        </fieldset>
        <Switch
          label="Less movement"
          hint="Turns off transitions. The setting of your system is respected in any case."
          checked={reduce_motion}
          onChange={(value) => save({ reduce_motion: value })}
        />
      </div>
    </Section>
  );
}

function Library({ settings, save }: Part<"library">) {
  const { data: status } = useStatus();
  const choose = async (): Promise<void> => {
    const [path] = await window.memento.pick({ kind: "folder", title: "Folder for original photos and videos" });
    if (path) save({ path });
  };
  return (
    <Section title="Library">
      <div className="grid gap-5">
        <div className="flex items-end justify-between gap-6">
          <div className="min-w-0">
            <p className="font-medium">Folder for copied originals</p>
            <p className="truncate text-ink-2" title={status?.library_folder} data-selectable>
              {status?.library_folder}
            </p>
            <p className="text-ink-3">{status && `${format.bytes(status.library_free_bytes)} free`}</p>
          </div>
          <span className="flex shrink-0 gap-2">
            {!inBrowser && (
              <>
                <Button
                  icon={<FolderOpen className="size-4" />}
                  onClick={() => status && void window.memento.reveal(status.library_folder)}
                >
                  Open
                </Button>
                <Button onClick={() => void choose()}>Change…</Button>
              </>
            )}
          </span>
        </div>
        <Field
          label="When importing"
          hint={
            settings.library.default_mode === "copy"
              ? "Originals are copied into the library folder. You can remove the memory card afterwards."
              : "Originals stay where they are and are only read. They must stay connected so that participants can download them."
          }
        >
          {() => (
            <Segmented
              label="When importing"
              value={settings.library.default_mode}
              onChange={(default_mode) => save({ default_mode })}
              options={[
                { value: "copy", label: "Copy into the library" },
                { value: "reference", label: "Leave in place" },
              ]}
            />
          )}
        </Field>
      </div>
    </Section>
  );
}

function Processing({ settings, save }: Part<"processing">) {
  const p = settings.processing;
  const { data: tools } = useQuery({
    queryKey: ["capabilities"],
    queryFn: () => get<Capabilities>("/api/capabilities"),
  });
  const number = (key: keyof typeof p) => (value: string) => save({ [key]: Number(value) });
  const encoders = tools?.video_encoders ?? [];
  return (
    <>
      <Section title="What is worked out" hint="Steps you turn off are skipped for new items. Existing results stay.">
        <div className="grid gap-5">
          <Switch
            label="Find faces"
            hint="Only for events with face matching turned on."
            checked={p.faces}
            onChange={(faces) => save({ faces })}
          />
          <Switch
            label="Sort into categories and prepare the search"
            hint="Needs the models for scenes and search."
            checked={p.scenes}
            onChange={(scenes) => save({ scenes })}
          />
          <Switch
            label="Analyse videos"
            hint="Looks at single frames of each video. This is the slowest step."
            checked={p.videos}
            onChange={(videos) => save({ videos })}
          />
          <Switch
            label="Group similar photos and bursts"
            checked={p.similar}
            onChange={(similar) => save({ similar })}
          />
          <Switch
            label="Name places"
            hint="Uses a list of cities that comes with the app, without the internet."
            checked={p.places}
            onChange={(places) => save({ places })}
          />
        </div>
      </Section>
      <Section title="Videos">
        <div className="grid gap-5">
          <Field
            label="Look at a frame every"
            hint="Shorter finds more people, but takes longer. Someone who appears only between two frames is missed."
          >
            {(f) => (
              <Select
                {...f}
                className="w-44"
                value={p.video_interval_ms}
                onChange={(e) => save({ video_interval_ms: Number(e.target.value) })}
              >
                {[...new Set([500, 1000, 2000, 5000, 10_000, p.video_interval_ms])]
                  .sort((a, b) => a - b)
                  .map((ms) => (
                    <option key={ms} value={ms}>
                      {ms / 1000} seconds
                    </option>
                  ))}
              </Select>
            )}
          </Field>
          <div className="grid grid-cols-2 gap-4">
            <Field label="Create a version for playback" hint="Browsers cannot play every camera format.">
              {(f) => (
                <Select
                  {...f}
                  value={p.proxy_policy}
                  onChange={(e) => save({ proxy_policy: e.target.value as typeof p.proxy_policy })}
                >
                  <option value="needed">When browsers need it</option>
                  <option value="always">Always, to save bandwidth</option>
                  <option value="never">Never</option>
                </Select>
              )}
            </Field>
            <Field label="Resolution for playback">
              {(f) => (
                <Select {...f} value={p.proxy_edge} onChange={(e) => save({ proxy_edge: Number(e.target.value) })}>
                  <option value={854}>480p</option>
                  <option value={1280}>720p</option>
                  <option value={1920}>1080p</option>
                </Select>
              )}
            </Field>
          </div>
          <Switch
            label="Use the graphics chip for video conversion"
            hint={
              encoders.length
                ? `Available: ${encoders.join(", ")}. Falls back to the processor when it fails.`
                : "No supported graphics chip was found. Videos are converted on the processor."
            }
            disabled={!encoders.length}
            checked={p.hardware_acceleration && encoders.length > 0}
            onChange={(hardware_acceleration) => save({ hardware_acceleration })}
          />
        </div>
      </Section>
      <Section title="Speed" hint="Lower values keep the computer responsive while you work on something else.">
        <div className="grid gap-5">
          <Switch
            label="Give way to other programs"
            checked={p.low_priority}
            onChange={(low_priority) => save({ low_priority })}
          />
          <div className="grid grid-cols-2 gap-4">
            <TextSetting
              label="Steps at the same time"
              type="number"
              className="w-28"
              value={String(p.cpu_workers)}
              onSave={number("cpu_workers")}
            />
            <TextSetting
              label="Processor threads for recognition"
              type="number"
              className="w-28"
              value={String(p.analysis_threads)}
              onSave={number("analysis_threads")}
            />
            <TextSetting
              label="Processor time (%)"
              hint="Below 100, pauses are added between steps."
              type="number"
              className="w-28"
              value={String(p.cpu_percent)}
              onSave={number("cpu_percent")}
            />
            <TextSetting
              label="Memory limit (MB)"
              hint="Large pictures are worked on one after another to stay below it."
              type="number"
              className="w-28"
              value={String(p.memory_mb)}
              onSave={number("memory_mb")}
            />
          </div>
          <p className="text-ink-3">
            {tools && `Recognition uses ONNX Runtime ${tools.onnxruntime} on the processor.`}
          </p>
        </div>
      </Section>
    </>
  );
}

function Password() {
  const [password, setPassword] = useState("");
  const [next, setNext] = useState("");
  const change = useAction(() => authenticate("password", { password, new_password: next }), {
    onSuccess: () => {
      setPassword("");
      setNext("");
      toast.good("The password was changed. Other browsers have to sign in again.");
    },
  });
  const leave = useAction(signOut);
  return (
    <Section
      title="Password"
      hint="It opens this page and unlocks face data after a restart. Signing out closes only this page: sharing goes on."
      actions={
        <Button size="sm" busy={leave.isPending} onClick={() => leave.mutate()}>
          Sign out
        </Button>
      }
    >
      <form
        className="grid grid-cols-[1fr_1fr_auto] items-start gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          change.mutate();
        }}
      >
        <Field label="Current password">
          {(p) => (
            <Input
              {...p}
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          )}
        </Field>
        <Field label="New password" hint="At least 10 characters.">
          {(p) => (
            <Input
              {...p}
              type="password"
              autoComplete="new-password"
              value={next}
              onChange={(e) => setNext(e.target.value)}
            />
          )}
        </Field>
        <Button type="submit" className="mt-6.5" busy={change.isPending} disabled={!password || next.length < 10}>
          Change
        </Button>
      </form>
    </Section>
  );
}

function Privacy({ settings, save }: Part<"privacy">) {
  const p = settings.privacy;
  const { data: status } = useStatus();
  return (
    <>
      {inBrowser && <Password />}
      <Section title="On this computer">
        <div className="grid gap-5">
          <p className="leading-relaxed text-ink-2">
            Memento sends no usage data and has no account. Face profiles and reference photos are encrypted, and the
            key is{" "}
            {status?.key_protection === "password"
              ? "locked with your password. Photos and videos themselves are not encrypted: turn on the disk encryption of this computer to protect them if it is lost."
              : status?.key_protection === "keychain"
                ? "stored in your system keychain."
                : "kept in a file only your user account can read, because no system keychain was found."}
          </p>
          <Switch
            label="Online map"
            hint="Shows streets instead of country outlines. The map server then learns roughly which places you look at, but nothing about your photos."
            checked={p.online_map}
            onChange={(online_map) => save({ online_map })}
          />
          {p.online_map && (
            <TextSetting
              label="Map server"
              hint="OpenStreetMap by default. Use your own server for heavy use."
              value={p.map_tiles_url}
              onSave={(map_tiles_url) => save({ map_tiles_url })}
            />
          )}
        </div>
      </Section>
      <Section title="Participants">
        <div className="grid grid-cols-2 gap-4">
          <TextSetting
            label="Stay signed in for (days)"
            hint="Afterwards they need a new link from you."
            type="number"
            className="w-28"
            value={String(p.session_days)}
            onSave={(v) => save({ session_days: Number(v) })}
          />
          <TextSetting
            label="Keep the activity record for (days)"
            type="number"
            className="w-28"
            value={String(p.audit_days)}
            onSave={(v) => save({ audit_days: Number(v) })}
          />
        </div>
      </Section>
    </>
  );
}

function Backup() {
  const { data: status } = useStatus();
  const { data: estimate } = useQuery({
    queryKey: ["backup", "estimate"],
    queryFn: () => get<{ database: number; media: number }>("/api/backup/estimate"),
    staleTime: 0,
  });
  const { data: job } = useQuery({
    queryKey: ["jobs", "backup"],
    queryFn: () =>
      get<{ jobs: Job[] }>("/api/jobs", { state: "open", kind: "backup", limit: 1 }).then((r) => r.jobs[0] ?? null),
    refetchInterval: (query) => (query.state.data ? 1000 : false),
  });
  const [open, setOpen] = useState<"create" | "restore" | null>(null);
  const running = Boolean(job);
  useEffect(() => {
    if (!running) void queryClient.invalidateQueries({ queryKey: ["status"] });
  }, [running]);
  return (
    <>
      <Section
        title="Back up"
        hint="One file with your events, decisions, participants and settings, protected by a passphrase. Without the passphrase nobody can open it, not even you."
      >
        <div className="flex items-center justify-between gap-6">
          <p className="text-ink-2">
            {job
              ? `A backup is being created${job.progress != null ? `: ${format.percent(job.progress)}` : "…"}`
              : status?.last_backup?.at
                ? `Last backup ${format.moment(status.last_backup.at)}`
                : "There is no backup yet."}
          </p>
          <Button
            icon={<HardDriveDownload className="size-4" />}
            disabled={Boolean(job)}
            onClick={() => setOpen("create")}
          >
            Create backup…
          </Button>
        </div>
      </Section>
      <Section
        title="Restore"
        hint="Replaces everything in this library with the contents of a backup. The current library is kept in a separate folder."
      >
        <Button icon={<HardDriveUpload className="size-4" />} onClick={() => setOpen("restore")}>
          Restore a backup…
        </Button>
      </Section>
      {open === "create" && <CreateBackup estimate={estimate} onClose={() => setOpen(null)} />}
      {open === "restore" && <RestoreBackup onClose={() => setOpen(null)} />}
    </>
  );
}

function CreateBackup({
  estimate,
  onClose,
}: {
  estimate: { database: number; media: number } | undefined;
  onClose: () => void;
}) {
  const [folder, setFolder] = useState("");
  const [media, setMedia] = useState(true);
  const [secret, setSecret] = useState("");
  const [repeat, setRepeat] = useState("");
  const create = useAction(
    () => post<{ target: string }>("/api/backup", { folder, passphrase: secret, include_media: media }),
    {
      onSuccess: () => {
        toast.good("The backup was started. It runs in the processing queue.");
        onClose();
      },
    },
  );
  const choose = async (): Promise<void> => {
    const [path] = await window.memento.pick({ kind: "folder", title: "Folder for the backup" });
    if (path) setFolder(path);
  };
  const mismatch = repeat !== "" && repeat !== secret;
  return (
    <Dialog
      title="Create backup"
      onClose={onClose}
      width="max-w-lg"
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="primary"
            busy={create.isPending}
            disabled={!folder || secret.length < 8 || repeat !== secret}
            onClick={() => create.mutate()}
          >
            Create backup
          </Button>
        </>
      }
    >
      <div className="grid gap-4">
        <Field
          label="Folder"
          hint={
            inBrowser ? "Copy the finished file to another drive afterwards." : "An external drive is a good place."
          }
        >
          {(p) => (
            <div className="flex gap-2">
              <Input {...p} readOnly value={folder} placeholder="Not chosen" onClick={() => void choose()} />
              <Button onClick={() => void choose()}>Choose…</Button>
            </div>
          )}
        </Field>
        <Check checked={media} onChange={setMedia}>
          Include original photos and videos{estimate && ` (${format.bytes(estimate.media)})`}
        </Check>
        {!media && (
          <Note tone="warn" icon={<TriangleAlert />}>
            Without the originals, only decisions and settings can be restored. Keep the library folder safe yourself.
          </Note>
        )}
        <Field label="Passphrase" hint="At least 8 characters. Write it down: it cannot be recovered.">
          {(p) => (
            <Input
              {...p}
              type="password"
              autoComplete="new-password"
              value={secret}
              onChange={(e) => setSecret(e.target.value)}
            />
          )}
        </Field>
        <Field label="Repeat the passphrase" error={mismatch ? "The passphrases are different." : null}>
          {(p) => (
            <Input
              {...p}
              type="password"
              autoComplete="new-password"
              value={repeat}
              onChange={(e) => setRepeat(e.target.value)}
            />
          )}
        </Field>
      </div>
    </Dialog>
  );
}

function RestoreBackup({ onClose }: { onClose: () => void }) {
  const [file, setFile] = useState("");
  const [secret, setSecret] = useState("");
  const [sure, setSure] = useState(false);
  const inspect = useAction((path: string) =>
    post<{ app_version: string; created_at: number; includes_media: boolean }>("/api/backup/inspect", { path }),
  );
  const restore = useAction(async () => {
    await post("/api/backup/restore", { path: file, passphrase: secret });
    await window.memento.backend.restart();
  });
  const choose = async (): Promise<void> => {
    const [path] = await window.memento.pick({ kind: "file", title: "Choose a Memento backup" });
    if (!path) return;
    setFile(path);
    inspect.mutate(path);
  };
  const found = inspect.data;
  return (
    <Dialog
      title="Restore a backup"
      onClose={onClose}
      width="max-w-lg"
      dismissable={!restore.isPending}
      footer={
        <>
          <Button disabled={restore.isPending} onClick={onClose}>
            Cancel
          </Button>
          <Button
            variant="danger"
            busy={restore.isPending}
            disabled={!found || !secret || !sure}
            onClick={() => restore.mutate()}
          >
            Restore and restart
          </Button>
        </>
      }
    >
      <div className="grid gap-4">
        <Field label="Backup file">
          {(p) => (
            <div className="flex gap-2">
              <Input {...p} readOnly value={file} placeholder="Not chosen" onClick={() => void choose()} />
              <Button busy={inspect.isPending} onClick={() => void choose()}>
                Choose…
              </Button>
            </div>
          )}
        </Field>
        {found && (
          <Note icon={<CircleCheck />}>
            Created {format.moment(found.created_at)}, {found.includes_media ? "with" : "without"} original photos and
            videos.
          </Note>
        )}
        <Field label="Passphrase">
          {(p) => (
            <Input
              {...p}
              type="password"
              autoComplete="off"
              value={secret}
              onChange={(e) => setSecret(e.target.value)}
            />
          )}
        </Field>
        <Check checked={sure} onChange={setSure}>
          Replace the current library. Sharing stops and participants have to sign in again if they joined after the
          backup.
        </Check>
      </div>
    </Dialog>
  );
}

function About() {
  const { data: status } = useStatus();
  const [text, setText] = useState<string | null>(null);
  const show = async (): Promise<void> => setText(await window.memento.licenses());
  const rows: [string, string | null | undefined][] = [
    ["Version", status?.version],
    ["Data folder", status?.data_folder],
    ["FFmpeg", status?.ffmpeg ?? "Not found"],
    ["System", inBrowser ? "Container" : window.memento.platform],
  ];
  return (
    <>
      <Section title="Memento">
        <dl className="grid grid-cols-[9rem_1fr] gap-y-1.5" data-selectable>
          {rows.map(([label, value]) => (
            <div key={label} className="contents">
              <dt className="text-ink-3">{label}</dt>
              <dd className="[overflow-wrap:anywhere]">{value}</dd>
            </div>
          ))}
        </dl>
        <div className="mt-5 flex flex-wrap gap-2">
          {!inBrowser && (
            <Button onClick={() => status && void window.memento.reveal(status.data_folder)}>Open data folder</Button>
          )}
          <Button onClick={() => void window.memento.openLogs()}>Open logs</Button>
          <Button icon={<ScrollText className="size-4" />} onClick={() => void show()}>
            Licences
          </Button>
        </div>
      </Section>
      <Problems status={status} />
      {text !== null && (
        <Dialog title="Licences of the software inside Memento" width="max-w-3xl" onClose={() => setText(null)}>
          <pre
            className="max-h-[60vh] overflow-auto whitespace-pre-wrap text-xs leading-relaxed text-ink-2"
            data-selectable
          >
            {text}
          </pre>
        </Dialog>
      )}
    </>
  );
}

function Problems({ status }: { status: Status | undefined }) {
  if (!status || (status.ffmpeg && status.ffprobe)) return null;
  return (
    <Note tone="warn" icon={<Info />}>
      FFmpeg was not found, so videos cannot be processed. Installing Memento again restores it.
    </Note>
  );
}

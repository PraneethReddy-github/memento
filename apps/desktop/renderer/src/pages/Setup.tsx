import { Button, Check, cx, format, Mark, Note } from "@memento/ui";
import { useQuery } from "@tanstack/react-query";
import { CircleAlert, CircleCheck, FolderOpen, HardDrive, Info, ShieldCheck } from "lucide-react";
import { useState, type ReactNode } from "react";
import { ModelPacks } from "../components/ModelPacks";
import { get, patch, useAction } from "../lib/api";
import { useModels, useStatus } from "../lib/queries";
import { useDialogs } from "../lib/store";
import type { Capabilities, Settings } from "../lib/types";
import { inBrowser } from "../lib/web";

const STEPS = ["Welcome", "Storage", "Recognition"] as const;

/** First start: checks the parts that were installed, the storage and the models before anything is imported. */
export function SetupPage({ settings }: { settings: Settings }) {
  const [step, setStep] = useState(0);
  const { data: models } = useModels();
  const show = useDialogs((s) => s.show);
  const finish = useAction(() => patch("/api/settings", { setup_complete: true }), {
    onSuccess: () => show({ kind: "create-event" }),
  });
  const last = step === STEPS.length - 1;
  const installing = models?.some((m) => m.job && ["queued", "running"].includes(m.job.state));
  return (
    <div className="flex h-full flex-col">
      <header className="drag window-controls-right flex h-12 shrink-0 items-center gap-2 px-5">
        <Mark className={cx("size-5 text-accent", window.memento.platform === "darwin" && "ml-16")} />
        <span className="text-[15px] font-semibold">Memento</span>
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto grid min-h-full w-full max-w-2xl content-center gap-6 px-8 py-8">
          <ol className="flex gap-6" aria-label="Setup steps">
            {STEPS.map((name, i) => (
              <li
                key={name}
                aria-current={i === step ? "step" : undefined}
                className={cx("flex items-center gap-1.5", i === step ? "font-semibold" : "text-ink-3")}
              >
                {i < step && <CircleCheck className="size-4 text-good" />}
                {name}
              </li>
            ))}
          </ol>
          <div key={step} className="grid animate-fade gap-5">
            {step === 0 && <Welcome />}
            {step === 1 && <Storage settings={settings} />}
            {step === 2 && <Recognition />}
          </div>
          <footer className="flex items-center gap-2 border-t border-line pt-5">
            {step > 0 && <Button onClick={() => setStep(step - 1)}>Back</Button>}
            <span className="flex-1 text-right text-ink-3">
              {last && installing && "Downloads continue in the background."}
            </span>
            <Button
              variant="primary"
              busy={finish.isPending}
              onClick={() => (last ? finish.mutate() : setStep(step + 1))}
            >
              {last ? "Create the first event" : "Continue"}
            </Button>
          </footer>
        </div>
      </div>
    </div>
  );
}

const Title = ({ children }: { children: ReactNode }) => (
  <h1 className="text-2xl font-semibold leading-tight tracking-[-0.01em]">{children}</h1>
);
const Lead = ({ children }: { children: ReactNode }) => (
  <p className="max-w-[62ch] text-[15px] leading-relaxed text-ink-2">{children}</p>
);

function Welcome() {
  return (
    <>
      <Title>Bringing shared experiences and personal memories together, effortlessly.</Title>
      <Lead>
        Import the photos and videos of an event. Memento sorts them on this computer, and everyone you invite opens
        their own gallery in the browser, without installing anything.
      </Lead>
      <ul className="grid gap-3 text-[15px] leading-relaxed">
        <Point title="Your computer is the server">
          Photos are not uploaded to a cloud service. Participants can only open their galleries while this computer is
          on, connected and running Memento.
        </Point>
        <Point title="You decide what is shared">
          Participants see nothing until you confirm who they are or share a collection with them. Suggestions stay
          suggestions.
        </Point>
        <Point title="Faces are matched only with consent">
          Face matching is off for every event until you switch it on, and each participant is asked first.
        </Point>
      </ul>
    </>
  );
}

function Point({ title, children }: { title: string; children: ReactNode }) {
  return (
    <li className="flex gap-3">
      <ShieldCheck className="mt-1 size-4 shrink-0 text-accent-text" />
      <span>
        <strong className="font-semibold">{title}.</strong> <span className="text-ink-2">{children}</span>
      </span>
    </li>
  );
}

function Storage({ settings }: { settings: Settings }) {
  const { data: status } = useStatus();
  const tools = useQuery({
    queryKey: ["capabilities"],
    queryFn: () => get<Capabilities>("/api/capabilities"),
  });
  const change = useAction((path: string | null) => patch("/api/settings", { library: { path } }));
  const choose = async (): Promise<void> => {
    const [folder] = await window.memento.pick({ kind: "folder", title: "Folder for original photos and videos" });
    if (folder) change.mutate(folder);
  };
  const low = status && status.library_free_bytes < 20e9;
  return (
    <>
      <Title>Where your photos are kept</Title>
      <Lead>
        {inBrowser
          ? "Imported photos and videos are copied into the storage of the container. It survives restarts and updates. Make a backup from time to time."
          : "Imported photos and videos are copied here unless you choose to leave them in place. An external drive works too, as long as it stays connected."}
      </Lead>
      <div className="flex items-center gap-3 rounded-lg border border-line bg-raised p-3.5">
        <HardDrive className="size-5 shrink-0 text-ink-3" />
        <div className="min-w-0 flex-1">
          <p className="truncate font-medium" title={status?.library_folder}>
            {status?.library_folder ?? "…"}
          </p>
          <p className={cx("text-xs", low ? "text-warn" : "text-ink-3")}>
            {status && `${format.bytes(status.library_free_bytes)} free`}
            {low && ". That is little for a photo library."}
          </p>
        </div>
        {!inBrowser && (
          <Button icon={<FolderOpen className="size-4" />} busy={change.isPending} onClick={() => void choose()}>
            Change…
          </Button>
        )}
        {settings.library.path && <Button onClick={() => change.mutate(null)}>Use default</Button>}
      </div>
      <div className="grid gap-2">
        <h2 className="font-semibold">Installed parts</h2>
        <ul className="divide-y divide-line rounded-lg border border-line">
          <Part name="Image and video analysis" ok={Boolean(tools.data)} loading={tools.isPending}>
            {tools.error
              ? tools.error.message
              : tools.data && `ONNX Runtime ${tools.data.onnxruntime}, on this processor`}
          </Part>
          <Part name="Video conversion" ok={Boolean(status?.ffmpeg && status.ffprobe)} loading={!status}>
            {status?.ffmpeg ? `FFmpeg ${status.ffmpeg}` : "FFmpeg is missing. Photos work, videos cannot be processed."}
          </Part>
          <Part name="Protection of face data" ok loading={!status} soft={status?.key_protection === "file"}>
            {status?.key_protection === "password"
              ? "Encrypted with ChaCha20-Poly1305. Only your password opens the key."
              : status?.key_protection === "keychain"
                ? "Encrypted. The key is stored in your system keychain."
                : "Encrypted. No system keychain was found, so the key is kept in a file only your user account can read."}
          </Part>
        </ul>
      </div>
    </>
  );
}

function Part({
  name,
  ok,
  loading,
  soft = false,
  children,
}: {
  name: string;
  ok: boolean;
  loading: boolean;
  soft?: boolean;
  children: ReactNode;
}) {
  return (
    <li className="flex items-start gap-3 px-3.5 py-2.5">
      {loading ? (
        <span className="mt-0.5 size-4 animate-breathe rounded-full bg-press" />
      ) : soft ? (
        <Info className="mt-0.5 size-4 shrink-0 text-warn" />
      ) : ok ? (
        <CircleCheck className="mt-0.5 size-4 shrink-0 text-good" />
      ) : (
        <CircleAlert className="mt-0.5 size-4 shrink-0 text-bad" />
      )}
      <div>
        <p className="font-medium">{name}</p>
        <p className="text-ink-2">{loading ? "Checking…" : children}</p>
      </div>
    </li>
  );
}

function Recognition() {
  const { data: models } = useModels();
  const [understood, setUnderstood] = useState(false);
  const none = models?.every((m) => !m.installed && !m.job);
  return (
    <>
      <Title>What Memento may recognise</Title>
      <Lead>
        Recognition runs on this computer with openly licensed models. They are downloaded once and checked against
        known fingerprints. Everything works without them, only without people, categories or search by content.
      </Lead>
      <ModelPacks />
      {none && (
        <Check checked={understood} onChange={setUnderstood}>
          Continue without recognition for now. The models can be added later in Settings.
        </Check>
      )}
      <Note icon={<Info />}>
        Finding faces is not identifying people: groups stay unnamed until a participant agrees to be matched. In many
        countries face data needs the explicit consent of the people shown. Memento gives you the tools, but checking
        the rules that apply to you remains your responsibility.
      </Note>
    </>
  );
}

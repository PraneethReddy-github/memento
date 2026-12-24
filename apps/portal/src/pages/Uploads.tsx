import { Button, cx, Empty, format, Progress } from "@memento/ui";
import { useQuery } from "@tanstack/react-query";
import { CircleAlert, CircleCheck, CloudOff, ImagePlus, RotateCw, Upload as UploadIcon, X } from "lucide-react";
import { useRef, useState, type DragEvent } from "react";
import { call, get, queryClient, useAction } from "../lib/api";
import type { Me, Upload } from "../lib/types";
import { add, cancel, clearFinished, isOpen, retry, useUploads, type Entry } from "../lib/uploads";

const ACCEPT = "image/*,video/*,.heic,.heif,.arw,.cr2,.cr3,.nef,.dng,.mkv,.mov,.avi,.webm";

export function Uploads({ me }: { me: Me }) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const entries = useUploads((s) => s.entries);
  const { data } = useQuery({
    queryKey: ["uploads"],
    queryFn: () => get<{ items: Upload[]; used_bytes: number }>("/api/uploads"),
    refetchInterval: 30_000,
  });
  const local = new Set(entries.map((e) => e.id));
  const earlier = data?.items.filter((u) => !local.has(u.id)) ?? [];
  const { max_file_bytes: max, quota_bytes: quota, contribution_approval: approval } = me.features;
  const open = entries.filter(isOpen);
  const totalSize = open.reduce((sum, e) => sum + e.file.size, 0);
  const totalSent = open.reduce((sum, e) => sum + e.sent, 0);

  const choose = (files: Iterable<File>): void => add(files, data?.items ?? []);
  const drop = (e: DragEvent): void => {
    e.preventDefault();
    setOver(false);
    choose(e.dataTransfer.files);
  };

  return (
    <div className="mx-auto max-w-2xl px-4 pt-[calc(1.5rem+env(safe-area-inset-top))]">
      <h1 className="font-title text-[1.75rem] font-semibold leading-tight tracking-tight">Share your photos</h1>
      <p className="mt-2 text-ink-2">
        They go to the organiser of “{me.event.name}”
        {approval ? ", who looks at them before others can see them." : " and can be shared with the others."}
      </p>
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={drop}
        className={cx(
          "mt-6 grid justify-items-center gap-4 rounded-2xl border-2 border-dashed px-5 py-8 text-center transition-colors",
          over ? "border-accent bg-accent-soft" : "border-line-strong/60",
        )}
      >
        <Button
          size="lg"
          variant="primary"
          icon={<ImagePlus className="size-5" />}
          onClick={() => input.current?.click()}
        >
          Choose photos and videos
        </Button>
        <p className="hidden text-[15px] text-ink-2 pointer-fine:block">or drop them here</p>
        <p className="text-[15px] text-ink-3">
          Up to {format.bytes(max)} per file.{" "}
          {data && `${format.bytes(Math.max(0, quota - data.used_bytes))} of ${format.bytes(quota)} left.`}
        </p>
        <input
          ref={input}
          type="file"
          multiple
          hidden
          accept={ACCEPT}
          onChange={(e) => {
            if (e.target.files) choose(e.target.files);
            e.target.value = "";
          }}
        />
      </div>

      {entries.length > 0 && (
        <section aria-labelledby="now" className="mt-8">
          <div className="flex min-h-11 items-center gap-3">
            <h2 id="now" className="flex-1 text-lg font-semibold">
              {open.length ? `Uploading ${format.plural(open.length, "file")}` : "Finished"}
            </h2>
            {entries.length > open.length && (
              <button type="button" className="py-2 font-medium text-accent-text" onClick={clearFinished}>
                Clear finished
              </button>
            )}
          </div>
          {open.length > 0 && (
            <div className="mb-3">
              <Progress value={totalSize ? totalSent / totalSize : 0} label="All uploads" />
              <p className="mt-2 text-[15px] tabular-nums text-ink-3">
                {format.bytes(totalSent)} of {format.bytes(totalSize)}. Keep this page open.
              </p>
            </div>
          )}
          <ul className="divide-y divide-line border-y border-line">
            {entries.map((entry) => (
              <Row key={entry.key} entry={entry} approval={approval} />
            ))}
          </ul>
        </section>
      )}

      {earlier.length > 0 && (
        <section aria-labelledby="earlier" className="mt-8">
          <h2 id="earlier" className="mb-2 text-lg font-semibold">
            Earlier
          </h2>
          <ul className="divide-y divide-line border-y border-line">
            {earlier.map((upload) => (
              <Earlier key={upload.id} upload={upload} />
            ))}
          </ul>
        </section>
      )}
      {data && !entries.length && !earlier.length && (
        <Empty icon={<UploadIcon />} title="You have not shared anything yet">
          If the connection breaks, the upload continues where it stopped.
        </Empty>
      )}
    </div>
  );
}

const OUTCOME = {
  pending: "Received. The organiser still has to accept it.",
  approved: "Added to the event.",
  rejected: "The organiser did not add this one.",
};

function Row({ entry, approval }: { entry: Entry; approval: boolean }) {
  const { state, file, sent } = entry;
  const remove = useAction(() => cancel(entry));
  const text = {
    waiting: "Waiting",
    sending: `${format.bytes(sent)} of ${format.bytes(file.size)}`,
    offline: "Connection lost. Continues by itself.",
    checking: "Checking the file…",
    accepted: OUTCOME[entry.approval ?? (approval ? "pending" : "approved")],
    duplicate: "This file is already part of the event.",
    failed: entry.error,
  }[state];
  return (
    <li className="flex items-center gap-3 py-2.5 [contain-intrinsic-size:auto_64px] [content-visibility:auto]">
      <div className="min-w-0 flex-1">
        <p className="truncate font-medium">{file.name}</p>
        <p
          className={cx("text-[15px] tabular-nums", state === "failed" ? "text-bad" : "text-ink-3")}
          role={state === "failed" ? "alert" : undefined}
        >
          {text}
        </p>
        {(state === "sending" || state === "offline") && (
          <Progress
            value={sent / file.size}
            label={file.name}
            tone={state === "offline" ? "warn" : "accent"}
            className="mt-1.5 h-1"
          />
        )}
      </div>
      {state === "offline" && <CloudOff className="size-5 text-warn" aria-hidden />}
      {(state === "accepted" || state === "duplicate") && <CircleCheck className="size-5 text-good" aria-hidden />}
      {state === "failed" && entry.retry && (
        <Action label={`Try ${file.name} again`} icon={<RotateCw />} onClick={() => retry(entry.key)} />
      )}
      {(isOpen(entry) || state === "failed") && state !== "checking" && (
        <Action label={`Cancel ${file.name}`} icon={<X />} onClick={() => remove.mutate()} />
      )}
    </li>
  );
}

function Earlier({ upload }: { upload: Upload }) {
  const remove = useAction(() => call("DELETE", `/api/uploads/${upload.id}`), {
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["uploads"] }),
  });
  const unfinished = upload.state === "uploading";
  const text =
    upload.state === "accepted"
      ? upload.approval
        ? OUTCOME[upload.approval]
        : "No longer part of the event."
      : upload.state === "duplicate"
        ? "This file is already part of the event."
        : upload.state === "failed"
          ? upload.error
          : unfinished
            ? `Interrupted at ${format.bytes(upload.received)} of ${format.bytes(upload.size)}. Choose the same file again to continue.`
            : "Checking the file…";
  return (
    <li className="flex items-center gap-3 py-2.5">
      <div className="min-w-0 flex-1">
        <p className="truncate font-medium">{upload.filename}</p>
        <p className="text-[15px] text-ink-3">{text}</p>
      </div>
      {(unfinished || upload.state === "failed") && <CircleAlert className="size-5 shrink-0 text-warn" aria-hidden />}
      {unfinished && <Action label={`Cancel ${upload.filename}`} icon={<X />} onClick={() => remove.mutate()} />}
    </li>
  );
}

function Action({ label, icon, onClick }: { label: string; icon: React.ReactNode; onClick: () => void }) {
  return (
    <button
      type="button"
      aria-label={label}
      onClick={onClick}
      className="grid size-11 shrink-0 place-items-center rounded-full text-ink-2 hover:bg-hover hover:text-ink [&_svg]:size-5"
    >
      {icon}
    </button>
  );
}

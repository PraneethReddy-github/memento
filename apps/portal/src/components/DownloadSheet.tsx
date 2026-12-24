import { Button, cx, format, Skeleton, toast } from "@memento/ui";
import { useQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router";
import { post, queryClient, useAction } from "../lib/api";
import type { Download as Prepared, Me } from "../lib/types";
import { Sheet } from "./Sheet";

type Variant = "original" | "optimized";

/** Shows how much will be downloaded before anything starts. */
export function DownloadSheet({ ids, me, onClose }: { ids: string[]; me: Me; onClose: () => void }) {
  const navigate = useNavigate();
  const originals = me.features.original_downloads;
  const [variant, setVariant] = useState<Variant>(originals ? "original" : "optimized");
  const totals = useQuery({
    queryKey: ["totals", ids],
    queryFn: () => post<{ items: number; bytes: number; optimized_bytes: number }>("/api/gallery/totals", { ids }),
  });
  const prepare = useAction(() => post<Prepared>("/api/downloads", { ids, variant }), {
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["downloads"] });
      onClose();
      void navigate("/downloads");
    },
  });
  const single = ids.length === 1;
  const sum = totals.data;
  const options: { value: Variant; title: string; text: string; bytes: number | undefined }[] = [
    ...(originals
      ? [
          {
            value: "original" as const,
            title: "Original quality",
            text: me.features.strip_metadata
              ? "Full resolution. The organiser removes details such as the location."
              : "The files as they came from the camera.",
            bytes: sum?.bytes,
          },
        ]
      : []),
    {
      value: "optimized" as const,
      title: "Smaller files",
      text: "Good for phones and sharing. Photos as JPEG, videos as MP4.",
      bytes: sum?.optimized_bytes,
    },
  ];

  return (
    <Sheet
      title={single ? "Download" : `Download ${format.plural(ids.length, "item")}`}
      onClose={onClose}
      footer={
        single ? (
          <a
            href={`/media/${ids[0]}/download?variant=${variant}`}
            download
            onClick={() => {
              onClose();
              toast.good("The download starts in your browser.");
            }}
            className="inline-flex min-h-12 items-center justify-center gap-2 rounded-xl bg-accent px-5 font-semibold text-accent-ink"
          >
            <Download className="size-5" aria-hidden /> Save
          </a>
        ) : (
          <Button
            size="lg"
            variant="primary"
            busy={prepare.isPending}
            disabled={!sum?.items}
            onClick={() => prepare.mutate()}
          >
            Prepare ZIP file
          </Button>
        )
      }
    >
      <fieldset className="mt-1 grid gap-2">
        <legend className="sr-only">Quality</legend>
        {options.map((option) => (
          <label
            key={option.value}
            className={cx(
              "flex items-start gap-3 rounded-xl border p-4",
              variant === option.value ? "border-accent bg-accent-soft" : "border-line",
            )}
          >
            <input
              type="radio"
              name="variant"
              className="mt-0.5 size-5 shrink-0"
              checked={variant === option.value}
              onChange={() => setVariant(option.value)}
            />
            <span className="min-w-0 flex-1">
              <span className="block font-semibold">{option.title}</span>
              <span className="mt-0.5 block text-[15px] leading-snug text-ink-2">{option.text}</span>
            </span>
            <span className="shrink-0 pt-0.5 font-medium tabular-nums">
              {option.bytes === undefined ? <Skeleton className="h-5 w-14" /> : `≈ ${format.bytes(option.bytes)}`}
            </span>
          </label>
        ))}
      </fieldset>
      {totals.isError && <p className="mt-3 text-bad">{totals.error.message}</p>}
      {!single && (
        <p className="mt-4 text-[15px] leading-relaxed text-ink-2">
          The organiser’s computer packs the files first. You find the finished ZIP under Downloads.
        </p>
      )}
    </Sheet>
  );
}

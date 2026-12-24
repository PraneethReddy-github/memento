import { ScanFace, Trash2 } from "lucide-react";
import { del, refreshMe, useAction } from "../lib/api";
import type { Me } from "../lib/types";

/** The person's own reference photos, with a way to remove each. */
export function References({ me }: { me: Me }) {
  const remove = useAction((id: string) => del(`/api/references/${id}`), { onSuccess: refreshMe });
  return (
    <ul className="flex flex-wrap gap-4" aria-label="Your reference photos">
      {me.references.map((reference, i) => (
        <li key={reference.id} className="relative w-24">
          {reference.has_image ? (
            <img
              src={`/api/references/${reference.id}`}
              alt={`Reference photo ${i + 1}`}
              className="size-24 rounded-full bg-press object-cover"
            />
          ) : (
            <span className="grid size-24 place-items-center rounded-full bg-press text-ink-3">
              <ScanFace className="size-9" strokeWidth={1.4} aria-hidden />
            </span>
          )}
          <button
            type="button"
            aria-label={`Remove reference photo ${i + 1}`}
            disabled={remove.isPending}
            onClick={() => remove.mutate(reference.id)}
            className="absolute -right-2 top-[3.75rem] grid size-11 place-items-center rounded-full border border-line bg-raised text-ink-2 shadow-sm hover:text-bad"
          >
            <Trash2 className="size-[18px]" />
          </button>
          {!reference.has_image && (
            <p className="mt-3 text-sm leading-snug text-ink-3">Photo deleted, face profile kept</p>
          )}
        </li>
      ))}
    </ul>
  );
}

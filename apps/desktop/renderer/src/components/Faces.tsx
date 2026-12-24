import { cx, format } from "@memento/ui";
import { useInfiniteQuery } from "@tanstack/react-query";
import { Check, Film, UserRound } from "lucide-react";
import { useEffect, useRef, useState, type MouseEvent } from "react";
import { get } from "../lib/api";
import type { FaceItem } from "../lib/types";

export function FaceImage({
  id,
  className = "size-12",
  alt = "",
}: {
  id: string | null;
  className?: string;
  alt?: string;
}) {
  const [broken, setBroken] = useState(false);
  if (!id || broken)
    return (
      <span className={cx("grid shrink-0 place-items-center rounded-md bg-press text-ink-3", className)}>
        <UserRound className="size-1/2 max-w-8 stroke-[1.5]" />
      </span>
    );
  return (
    <img
      src={`/faces/${id}`}
      alt={alt}
      loading="lazy"
      draggable={false}
      onError={() => setBroken(true)}
      className={cx("shrink-0 rounded-md bg-press object-cover", className)}
    />
  );
}

const PAGE = 200;

/** Every face of a person, or the ones that belong to nobody, in pages. */
export function useFaces(key: string, path: string, query: Record<string, string>) {
  const result = useInfiniteQuery({
    queryKey: ["faces", key, query],
    queryFn: ({ pageParam }) =>
      get<{ total: number; faces: FaceItem[] }>(path, { ...query, offset: pageParam, limit: PAGE }),
    initialPageParam: 0,
    getNextPageParam: (last, pages) => (last.faces.length === PAGE ? pages.length * PAGE : null),
  });
  return {
    ...result,
    faces: result.data?.pages.flatMap((p) => p.faces) ?? [],
    total: result.data?.pages[0]?.total ?? 0,
  };
}

/** Calls ``load`` when the end of a list comes into view. */
export function More({ load, active }: { load: () => void; active: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!active || !ref.current) return;
    const observer = new IntersectionObserver((entries) => entries.some((e) => e.isIntersecting) && load(), {
      rootMargin: "600px",
    });
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, [active, load]);
  return <div ref={ref} className="h-px" />;
}

/** Faces that can be ticked, with shift for ranges. */
export function FaceGrid({
  faces,
  selected,
  onSelect,
  onOpen,
}: {
  faces: FaceItem[];
  selected: ReadonlySet<string>;
  onSelect: (ids: ReadonlySet<string>) => void;
  onOpen?: (face: FaceItem) => void;
}) {
  const anchor = useRef(0);
  const press = (index: number, e: MouseEvent): void => {
    const next = new Set(selected);
    if (e.shiftKey) {
      const [from, to] = [Math.min(anchor.current, index), Math.max(anchor.current, index)];
      for (const face of faces.slice(from, to + 1)) next.add(face.id);
    } else {
      anchor.current = index;
      const id = faces[index]!.id;
      if (!next.delete(id)) next.add(id);
    }
    onSelect(next);
  };
  return (
    <ul className="grid grid-cols-[repeat(auto-fill,minmax(5.5rem,1fr))] gap-2">
      {faces.map((face, index) => {
        const on = selected.has(face.id);
        return (
          <li key={face.id}>
            <button
              type="button"
              aria-pressed={on}
              title={[
                format.taken(face.captured_at),
                face.similarity != null && `${format.percent(face.similarity)} like the group`,
                face.assigned_by === "host" && "Placed here by you",
              ]
                .filter(Boolean)
                .join("\n")}
              onClick={(e) => press(index, e)}
              onDoubleClick={() => onOpen?.(face)}
              className="group relative block w-full"
            >
              <FaceImage
                id={face.id}
                alt={`Face from ${format.taken(face.captured_at)}`}
                className={cx("aspect-square w-full transition-transform", on && "scale-90")}
              />
              <span
                className={cx(
                  "absolute left-1.5 top-1.5 grid size-5 place-items-center rounded-full border-2 [&_svg]:size-3 [&_svg]:stroke-[3.5]",
                  on
                    ? "border-accent bg-accent text-accent-ink"
                    : "border-white/90 bg-black/25 text-transparent opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100",
                )}
              >
                <Check />
              </span>
              {face.frame_ms != null && (
                <span className="absolute bottom-1 right-1 rounded bg-black/55 p-0.5 text-white">
                  <Film className="size-3" />
                </span>
              )}
            </button>
          </li>
        );
      })}
    </ul>
  );
}

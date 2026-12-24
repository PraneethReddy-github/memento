import { Badge, Button, format, Note, Skeleton } from "@memento/ui";
import {
  CircleAlert,
  CloudOff,
  EyeOff,
  FolderOpen,
  Info,
  Layers,
  ShieldAlert,
  Star,
  Trash2,
  UserRound,
  X,
} from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";
import { post, useAction } from "../../lib/api";
import type { Asset, AssetDetail, Face } from "../../lib/types";
import { inBrowser } from "../../lib/web";
import { Tip } from "../menu";
import type { AssetActions } from "./actions";
import { useDetail } from "./useDetail";

interface Props {
  selected: string[];
  focused: Asset | undefined;
  actions: AssetActions;
}

/** Details next to the grid: one item in full, or the totals of a selection. */
export function Inspector({ selected, focused, actions }: Props) {
  const id = selected.length === 1 ? selected[0] : undefined;
  return (
    <aside aria-label="Details" className="w-80 shrink-0 overflow-y-auto border-l border-line bg-panel">
      {selected.length > 1 ? (
        <Selection ids={selected} focused={focused} actions={actions} />
      ) : id ? (
        <Details key={id} id={id} preview />
      ) : (
        <p className="px-6 py-10 text-center leading-relaxed text-ink-3">
          Select an item to see its details. Double-click or press Enter to open it.
        </p>
      )}
    </aside>
  );
}

function Selection({ ids, focused, actions }: { ids: string[]; focused: Asset | undefined; actions: AssetActions }) {
  const trashed = Boolean(focused?.trashed_at);
  return (
    <div className="grid gap-4 p-5">
      <div>
        <h2 className="text-[15px] font-semibold">{format.plural(ids.length, "item")} selected</h2>
        <p className="mt-1 leading-relaxed text-ink-3">
          Actions apply to all of them. Right-click the selection for more.
        </p>
      </div>
      <div className="grid grid-cols-6 gap-1">
        {ids.slice(0, 18).map((id) => (
          <span key={id} className="aspect-square overflow-hidden rounded-[3px] bg-press">
            <img
              src={`/media/${id}/thumb`}
              alt=""
              // Damaged or unfinished files have no thumbnail. The plain tile stands for them.
              onError={(e) => (e.currentTarget.hidden = true)}
              className="size-full object-cover"
            />
          </span>
        ))}
      </div>
      {trashed ? (
        <div className="grid gap-2">
          <Button onClick={() => actions.restore(ids)}>Restore</Button>
          <Button variant="danger" onClick={() => actions.purge(ids)}>
            Delete permanently…
          </Button>
        </div>
      ) : (
        <div className="grid grid-cols-2 gap-2">
          <Button icon={<Star className="size-4" />} onClick={() => actions.featured(ids, !focused?.featured)}>
            {focused?.featured ? "Unhighlight" : "Highlight"}
          </Button>
          <Button icon={<EyeOff className="size-4" />} onClick={() => actions.excluded(ids, !focused?.excluded)}>
            {focused?.excluded ? "Allow sharing" : "Hide"}
          </Button>
          <Button
            variant="danger"
            className="col-span-2"
            icon={<Trash2 className="size-4" />}
            onClick={() => actions.trash(ids)}
          >
            Move to trash
          </Button>
        </div>
      )}
    </div>
  );
}

/** Everything known about one item. ``onSeek`` turns video appearances into jump marks. */
export function Details({
  id,
  preview = false,
  onSeek,
  onFace,
}: {
  id: string;
  preview?: boolean;
  onSeek?: (ms: number) => void;
  onFace?: (face: Face | null) => void;
}) {
  const { data: a } = useDetail(id);
  if (!a)
    return (
      <div className="grid gap-3 p-5">
        <Skeleton className="aspect-[4/3]" />
        <Skeleton className="h-4 w-3/4" />
        <Skeleton className="h-4 w-1/2" />
      </div>
    );
  const m = a.metadata;
  const place = [m?.city, m?.region, m?.country].filter((p, i, all) => p && all.indexOf(p) === i).join(", ");
  const camera = [m?.camera_make, m?.camera_model?.replace(m.camera_make ?? "\0", "").trim()].filter(Boolean).join(" ");
  const shot = [
    m?.focal_length && `${Math.round(m.focal_length)} mm`,
    m?.aperture && `ƒ/${m.aperture}`,
    m?.exposure && `${m.exposure} s`,
    m?.iso && `ISO ${m.iso}`,
  ].filter(Boolean);
  return (
    <div className="pb-8">
      {preview && a.status === "ready" && (
        <div className="px-5 pt-5">
          <div
            className="grid max-h-56 place-items-center overflow-hidden rounded-md"
            style={{ backgroundColor: a.color ?? undefined }}
          >
            <img src={`/media/${a.id}/preview`} alt="" className="max-h-56 max-w-full object-contain" />
          </div>
        </div>
      )}
      <div className="px-5 pt-4">
        <h2 className="text-[15px] font-semibold leading-snug [overflow-wrap:anywhere]" data-selectable>
          {a.original_name}
        </h2>
        <p className="mt-1 text-ink-2">{format.taken(a.captured_at)}</p>
        <p className="text-ink-3">
          {[a.width && `${a.width} × ${a.height}`, format.bytes(a.size), a.duration_ms && format.clock(a.duration_ms)]
            .filter(Boolean)
            .join("  ·  ")}
        </p>
        <Problems asset={a} />
      </div>

      <Audience asset={a} />
      <People asset={a} {...(onSeek ? { onSeek } : {})} {...(onFace ? { onFace } : {})} />

      <Block title="Categories">
        {a.categories.length === 0 && <span className="text-ink-3">None found</span>}
        {a.categories.map((c) => (
          <CategoryChip key={c.id} asset={a} category={c} />
        ))}
      </Block>
      {(a.collections.length > 0 || a.tags.length > 0) && (
        <Block title="Collections and tags">
          {a.collections.map((c) => (
            <Link key={c.id} to={`/collections/${c.id}`}>
              <Badge tone={c.state === "approved" ? "neutral" : "warn"}>
                <Layers /> {c.name}
                {c.state === "suggested" && " (suggested)"}
              </Badge>
            </Link>
          ))}
          {a.tags.map((t) => (
            <Badge key={t.id}>#{t.name}</Badge>
          ))}
        </Block>
      )}

      <dl className="mt-5 grid grid-cols-[6.5rem_1fr] gap-x-3 gap-y-1.5 px-5 leading-snug">
        <Entry name="Place">{place}</Entry>
        <Entry name="Camera">{camera}</Entry>
        <Entry name="Lens">{m?.lens}</Entry>
        <Entry name="Exposure">{shot.join("  ")}</Entry>
        <Entry name="Video">
          {[m?.video_codec, m?.frame_rate && `${Math.round(m.frame_rate)} fps`].filter(Boolean).join(", ")}
        </Entry>
        <Entry name="Quality">
          {a.quality != null && a.kind === "photo" && (
            <Tip
              text="Technical estimate from sharpness and exposure. It says nothing about how good the moment is."
              side="left"
            >
              <span>
                {format.percent(a.quality)}
                {a.blurry && <span className="text-warn"> · looks blurry</span>}
              </span>
            </Tip>
          )}
        </Entry>
        <Entry name="Uploaded by">{a.contributor_name}</Entry>
        <Entry name="Favorites">{a.favorites ? format.plural(a.favorites, "participant") : null}</Entry>
        <Entry name="Stored">
          {a.file.storage === "managed" ? "Copy in the library" : "Linked, not copied"}
          {!inBrowser && (
            <button
              type="button"
              className="mt-1 flex items-center gap-1 text-left font-medium text-accent-text hover:underline"
              onClick={() => void window.memento.reveal(a.file.path)}
            >
              <FolderOpen className="size-3.5 shrink-0" /> Show file
            </button>
          )}
        </Entry>
      </dl>
    </div>
  );
}

function Problems({ asset: a }: { asset: AssetDetail }) {
  const notes: ReactNode[] = [];
  if (a.status === "error")
    notes.push(
      <Note key="e" tone="bad" icon={<CircleAlert />}>
        {a.error}
      </Note>,
    );
  if (a.missing)
    notes.push(
      <Note key="m" tone="warn" icon={<CloudOff />}>
        The original file is not where it was. Connect its drive or restore the file; previews still work.
      </Note>,
    );
  if (a.privacy_hold && !a.hold_override)
    notes.push(
      <Note key="h" tone="warn" icon={<ShieldAlert />}>
        {a.privacy_hold === 2
          ? "Held back for good: someone in it opted out before the event’s face data was deleted."
          : "Held back from participants because it shows someone who opted out."}
      </Note>,
    );
  return notes.length ? <div className="mt-3 grid gap-2">{notes}</div> : null;
}

function Audience({ asset: a }: { asset: AssetDetail }) {
  const names = a.audience.map((p) => p.display_name);
  return (
    <section className="mx-5 mt-4 rounded-lg border border-line bg-raised px-3 py-2.5">
      <h3 className="text-xs font-medium text-ink-3">Who can see this</h3>
      <p className="mt-0.5 leading-snug">
        {names.length === 0 ? (
          "Only you"
        ) : (
          <>
            You and {names.slice(0, 4).join(", ")}
            {names.length > 4 && (
              <Tip text={names.slice(4).join(", ")} side="left">
                <span className="font-medium"> and {names.length - 4} more</span>
              </Tip>
            )}
          </>
        )}
      </p>
    </section>
  );
}

function People({
  asset: a,
  onSeek,
  onFace,
}: {
  asset: AssetDetail;
  onSeek?: (ms: number) => void;
  onFace?: (face: Face | null) => void;
}) {
  const faces = a.faces.filter((f) => !f.ignored);
  const manual = a.participants.filter((p) => p.source === "manual" && p.state === "approved");
  if (!faces.length && !manual.length)
    return (
      <Block title="People">
        <span className="text-ink-3">
          {a.face_count === null
            ? "Not analysed yet"
            : a.face_count
              ? format.plural(a.face_count, "face")
              : "No faces found"}
        </span>
      </Block>
    );
  return (
    <section className="mt-5 px-5">
      <h3 className="mb-2 text-xs font-medium text-ink-3">People</h3>
      <ul className="grid gap-1">
        {faces.map((f) => {
          const spans = a.appearances.filter((s) => s.face_id === f.id);
          return (
            <li
              key={f.id}
              onMouseEnter={() => onFace?.(f)}
              onMouseLeave={() => onFace?.(null)}
              className="-mx-1.5 rounded-md px-1.5 py-1 hover:bg-hover"
            >
              <div className="flex items-center gap-2.5">
                <img src={`/faces/${f.id}`} alt="" className="size-9 rounded-full bg-press object-cover" />
                {f.cluster_id ? (
                  <Link to={`/people/${f.cluster_id}`} className="min-w-0 flex-1 truncate font-medium hover:underline">
                    {f.participant_name ?? (f.cluster_state === "opted_out" ? "Opted out" : "Unnamed person")}
                  </Link>
                ) : (
                  <span className="flex-1 text-ink-3">Not grouped</span>
                )}
                <NotAPerson face={f} />
              </div>
              {spans.length > 0 && (
                <div className="mt-1 flex flex-wrap gap-1 pl-[46px]">
                  {spans.map((s) => (
                    <button
                      key={s.start_ms}
                      type="button"
                      disabled={!onSeek}
                      onClick={() => onSeek?.(s.start_ms)}
                      className="rounded bg-press px-1.5 text-xs leading-5 tabular-nums text-ink-2 enabled:hover:bg-accent-soft enabled:hover:text-accent-text"
                    >
                      {format.clock(s.start_ms)}
                      {s.end_ms > s.start_ms && `–${format.clock(s.end_ms)}`}
                    </button>
                  ))}
                </div>
              )}
            </li>
          );
        })}
        {manual.map((p) => (
          <li key={p.id} className="flex items-center gap-2.5 py-1">
            <span className="grid size-9 place-items-center rounded-full bg-press text-ink-3">
              <UserRound className="size-4" />
            </span>
            <span className="flex-1 truncate font-medium">{p.display_name}</span>
            <span className="text-xs text-ink-3">added by you</span>
          </li>
        ))}
      </ul>
      {a.kind === "video" && (
        <p className="mt-2 flex gap-1.5 text-xs leading-relaxed text-ink-3">
          <Info className="mt-0.5 size-3.5 shrink-0" /> Videos are checked at intervals. Brief appearances can be
          missed.
        </p>
      )}
    </section>
  );
}

function NotAPerson({ face }: { face: Face }) {
  const ignore = useAction(() => post("/api/people/ignore-faces", { face_ids: [face.id] }));
  return (
    <Tip text="Not a face, or should not be matched" side="left">
      <button
        type="button"
        aria-label="Ignore this face"
        disabled={ignore.isPending}
        onClick={() => ignore.mutate()}
        className="grid size-6 shrink-0 place-items-center rounded text-ink-3 hover:bg-press hover:text-ink"
      >
        <X className="size-3.5" />
      </button>
    </Tip>
  );
}

function CategoryChip({ asset, category: c }: { asset: AssetDetail; category: AssetDetail["categories"][number] }) {
  const remove = useAction(() => post("/api/assets/categories", { ids: [asset.id], category_id: c.id, active: false }));
  return (
    <span className="inline-flex h-6 items-center gap-1 rounded bg-press pl-2 pr-0.5 text-xs font-medium">
      {c.name}
      {c.source === "auto" && c.score != null && (
        <span className="font-normal text-ink-3">{format.percent(c.score)}</span>
      )}
      <button
        type="button"
        aria-label={`Remove category ${c.name}`}
        disabled={remove.isPending}
        onClick={() => remove.mutate()}
        className="grid size-5 place-items-center rounded text-ink-3 hover:text-ink"
      >
        <X className="size-3" />
      </button>
    </span>
  );
}

function Block({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="mt-5 px-5">
      <h3 className="mb-1.5 text-xs font-medium text-ink-3">{title}</h3>
      <div className="flex flex-wrap items-center gap-1.5">{children}</div>
    </section>
  );
}

function Entry({ name, children }: { name: string; children: ReactNode }) {
  if (!children) return null;
  return (
    <>
      <dt className="text-ink-3">{name}</dt>
      <dd className="min-w-0 [overflow-wrap:anywhere]">{children}</dd>
    </>
  );
}

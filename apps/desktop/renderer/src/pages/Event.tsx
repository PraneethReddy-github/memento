import {
  Badge,
  Button,
  Check,
  Confirm,
  Dialog,
  Field,
  format,
  Input,
  Note,
  Segmented,
  Skeleton,
  Switch,
  Textarea,
  toast,
} from "@memento/ui";
import { useQuery } from "@tanstack/react-query";
import {
  Archive,
  ArchiveRestore,
  Eye,
  FolderSync,
  Info,
  MoreHorizontal,
  ScanFace,
  ShieldAlert,
  Trash2,
  Upload,
} from "lucide-react";
import { useState } from "react";
import { Navigate, useNavigate, useParams } from "react-router";
import { datesValid, EventForm, eventBody, fieldsOf } from "../components/EventDialog";
import { Invitations } from "../components/Invitations";
import { Menu } from "../components/menu";
import { PageBody, PageHeader, Rows, Section } from "../components/Page";
import { StorageBar } from "../components/StorageBar";
import { useTab } from "../components/Tabs";
import { del, get, patch, post, url, useAction } from "../lib/api";
import { useEvents, useSettings } from "../lib/queries";
import { useDialogs, usePreferences } from "../lib/store";
import type { EventDetails, MemEvent, Policy, Watch } from "../lib/types";

const TABS = [
  { key: "details", label: "Details" },
  { key: "invitations", label: "Invitations" },
  { key: "privacy", label: "Privacy and access" },
  { key: "files", label: "Files" },
] as const;

export function EventPage() {
  const { id } = useParams();
  const { data: events } = useEvents();
  const event = events?.find((e) => e.id === id);
  const [tab, tabs] = useTab(TABS);
  const [deleting, setDeleting] = useState(false);
  const show = useDialogs((s) => s.show);
  const archive = useAction((archived: boolean) => post(`/api/events/${id}/${archived ? "archive" : "restore"}`), {
    onSuccess: (_r, archived) =>
      toast.good(archived ? "Event archived. Participants no longer have access." : "Event reopened."),
  });
  const exportEvent = useAction((path: string) => post(`/api/events/${id}/export`, { path }), {
    onSuccess: () => toast.good("Export started. It runs in the processing queue."),
  });
  if (!events) return <PageHeader title="Event" />;
  if (!event) return <Navigate to="/events" replace />;
  const archived = event.status === "archived";

  const startExport = async (): Promise<void> => {
    const [path] = await window.memento.pick({ kind: "folder", title: "Folder for the exported event" });
    if (path) exportEvent.mutate(path);
  };

  return (
    <>
      <PageHeader
        title={event.name}
        meta={
          <span className="flex items-center gap-2">
            {[format.range(event.start_date, event.end_date), event.location].filter(Boolean).join(" · ")}
            {archived && <Badge>Archived</Badge>}
          </span>
        }
        actions={
          <>
            <Button
              icon={<Upload className="size-4" />}
              disabled={archived}
              onClick={() => show({ kind: "import", eventId: event.id })}
            >
              Add photos
            </Button>
            <Menu
              align="end"
              entries={[
                { label: "Export originals…", icon: <FolderSync />, run: () => void startExport() },
                archived
                  ? { label: "Reopen event", icon: <ArchiveRestore />, run: () => archive.mutate(false) }
                  : { label: "Archive event", icon: <Archive />, run: () => archive.mutate(true) },
                "-",
                { label: "Delete event…", icon: <Trash2 />, danger: true, run: () => setDeleting(true) },
              ]}
            >
              <button
                type="button"
                aria-label="More actions"
                className="grid size-8 place-items-center rounded-md text-ink-2 hover:bg-hover hover:text-ink"
              >
                <MoreHorizontal className="size-4" />
              </button>
            </Menu>
          </>
        }
      />
      {tabs}
      <PageBody key={event.id + tab} className="max-w-3xl">
        {archived && tab !== "files" && (
          <div className="mb-6">
            <Note
              icon={<Archive />}
              action={
                <Button size="sm" onClick={() => archive.mutate(false)}>
                  Reopen
                </Button>
              }
            >
              This event is archived. Its media stays in your library, but nobody can open a gallery.
            </Note>
          </div>
        )}
        {tab === "details" && <Details event={event} />}
        {tab === "invitations" && (
          <Section
            title="Invitations"
            hint="A link only lets people ask for a gallery. What they see afterwards depends on your approvals, never on the link."
          >
            <Invitations eventId={event.id} archived={archived} />
          </Section>
        )}
        {tab === "privacy" && <Privacy event={event} />}
        {tab === "files" && <Files event={event} />}
      </PageBody>
      {deleting && <DeleteEvent event={event} onClose={() => setDeleting(false)} />}
    </>
  );
}

const useDetails = (id: string) =>
  useQuery({ queryKey: ["events", id, "details"], queryFn: () => get<EventDetails>(`/api/events/${id}/details`) });

function Details({ event }: { event: MemEvent }) {
  const [fields, setFields] = useState(fieldsOf(event));
  const { data: details } = useDetails(event.id);
  const changed = JSON.stringify(fields) !== JSON.stringify(fieldsOf(event));
  const save = useAction(() => patch(`/api/events/${event.id}`, eventBody(fields)), {
    onSuccess: () => toast.good("Event saved."),
  });
  const cover = useAction((id: string | null) => patch(`/api/events/${event.id}`, { cover_asset_id: id }));
  const suggestions = [
    ...new Set([...(event.cover_asset_id ? [event.cover_asset_id] : []), ...(details?.cover_suggestions ?? [])]),
  ];
  return (
    <>
      <Section title="About">
        <EventForm value={fields} onChange={setFields} />
        <div className="mt-4 flex justify-end gap-2">
          {changed && <Button onClick={() => setFields(fieldsOf(event))}>Undo changes</Button>}
          <Button
            variant="primary"
            disabled={!changed || !fields.name.trim() || !datesValid(fields)}
            busy={save.isPending}
            onClick={() => save.mutate()}
          >
            Save
          </Button>
        </div>
      </Section>
      <Section
        title="Cover"
        hint="Everyone with an invitation link sees the cover before joining, so choose one that is fine to show. In the library, right-click any item to use it instead."
      >
        {suggestions.length === 0 ? (
          <p className="text-ink-3">Suggestions appear once photos have been processed.</p>
        ) : (
          <div className="flex flex-wrap gap-2">
            {suggestions.map((id) => (
              <button
                key={id}
                type="button"
                aria-pressed={id === event.cover_asset_id}
                onClick={() => cover.mutate(id)}
                className="aspect-[3/2] w-40 overflow-hidden rounded-md bg-press outline-offset-2 transition-opacity hover:opacity-85 aria-pressed:outline-2 aria-pressed:outline-accent"
              >
                <img src={`/media/${id}/thumb`} alt="Suggested cover" className="size-full object-cover" />
              </button>
            ))}
            {event.cover_asset_id && (
              <Button variant="ghost" className="self-end" onClick={() => cover.mutate(null)}>
                No cover
              </Button>
            )}
          </div>
        )}
      </Section>
    </>
  );
}

const GIGABYTE = 1000;

function Privacy({ event }: { event: MemEvent }) {
  const p = event.policy;
  const { data: details } = useDetails(event.id);
  const [asking, setAsking] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [erasing, setErasing] = useState(false);
  const change = useAction((values: { policy: Partial<Policy>; acknowledged?: boolean }) =>
    patch(`/api/events/${event.id}/policy`, values),
  );
  const set = (policy: Partial<Policy>): void => change.mutate({ policy });
  const erase = useAction(() => del<{ faces: number }>(`/api/events/${event.id}/biometrics`), {
    onSuccess: ({ faces }) => {
      setErasing(false);
      toast.good(`Deleted ${format.plural(faces, "face profile")}.`);
    },
  });
  return (
    <>
      <Section title="Face matching">
        <div className="grid gap-5">
          <Switch
            label="Match participants with their photos"
            hint="Groups similar faces, and proposes photos to participants who agreed and added a photo of themselves. Everything is calculated on this computer."
            checked={p.face_matching}
            disabled={change.isPending}
            onChange={(on) => (on ? setAsking(true) : setStopping(true))}
          />
          {p.face_matching && (
            <>
              <Choice
                label="Who confirms that a participant is the person in the photos"
                value={p.link_policy}
                onChange={(link_policy) => set({ link_policy })}
                options={[
                  {
                    value: "host",
                    label: "I confirm every match",
                    hint: "You compare the faces before anything appears in a gallery. Recommended.",
                  },
                  {
                    value: "invited",
                    label: "Personal invitations are matched automatically",
                    hint: "Only for people who used a personal link, and only when the match is strong. Someone who passes the link on could reach the photos of another person.",
                  },
                ]}
              />
              <Choice
                label="New photos of a confirmed person"
                value={p.media_policy}
                onChange={(media_policy) => set({ media_policy })}
                options={[
                  {
                    value: "auto",
                    label: "Appear in the gallery when the match is strong",
                    hint: "Uncertain ones wait for you.",
                  },
                  { value: "review", label: "Always wait for my approval", hint: "Nothing is added without you." },
                ]}
              />
              <Thresholds policy={p} onSave={set} />
              <Switch
                label="Hold back media of people who opted out"
                hint="Items that show someone you marked as opted out are hidden from all participants."
                checked={p.protect_opted_out}
                onChange={(protect_opted_out) => set({ protect_opted_out })}
              />
            </>
          )}
        </div>
      </Section>

      <Section title="Sharing">
        <div className="grid gap-5">
          <Switch
            label="Allow collections to share suggestions without asking me"
            hint="You still choose this for each shared collection. Leave it off if pictures could show documents, homes or anything else private: the recognition cannot judge that."
            checked={p.auto_publish}
            onChange={(auto_publish) => set({ auto_publish })}
          />
          <Switch
            label="Participants may download"
            checked={p.downloads}
            onChange={(downloads) => set({ downloads })}
          />
          <Switch
            label="Offer the original files"
            hint="Without it, participants get smaller versions that look the same on a phone."
            checked={p.original_downloads}
            disabled={!p.downloads}
            onChange={(original_downloads) => set({ original_downloads })}
          />
          <Switch
            label="Remove place and camera from shared files"
            hint="Location, device and serial numbers are taken out of everything participants download. Your originals keep them."
            checked={p.strip_metadata}
            onChange={(strip_metadata) => set({ strip_metadata })}
          />
        </div>
      </Section>

      <Section title="Uploads from participants">
        <div className="grid gap-5">
          <Switch
            label="Participants may upload"
            checked={p.contributions}
            onChange={(contributions) => set({ contributions })}
          />
          {p.contributions && (
            <>
              <Switch
                label="I approve uploads first"
                hint="Uploads are only visible to the person who sent them until you accept them."
                checked={p.contribution_approval}
                onChange={(contribution_approval) => set({ contribution_approval })}
              />
              <div className="grid grid-cols-2 gap-4">
                <NumberField
                  label="Largest file (GB)"
                  value={p.max_file_mb / GIGABYTE}
                  min={0.01}
                  onSave={(v) => set({ max_file_mb: Math.round(v * GIGABYTE) })}
                />
                <NumberField
                  label="Space per participant (GB)"
                  value={p.participant_quota_mb / GIGABYTE}
                  min={0.01}
                  onSave={(v) => set({ participant_quota_mb: Math.round(v * GIGABYTE) })}
                />
              </div>
            </>
          )}
        </div>
      </Section>

      <Section title="Expiry and deletion">
        <div className="grid gap-5">
          <Field label="Access ends on" hint="After this day nobody can open a gallery. Your library is not affected.">
            {(f) => (
              <div className="flex gap-2">
                <Input
                  {...f}
                  type="date"
                  className="w-44"
                  value={p.access_expires_at ? isoDay(p.access_expires_at) : ""}
                  onChange={(e) => set({ access_expires_at: e.target.value ? endOfDay(e.target.value) : null })}
                />
                {p.access_expires_at && <Button onClick={() => set({ access_expires_at: null })}>No end</Button>}
              </div>
            )}
          </Field>
          <NumberField
            label="Delete face data after (days)"
            hint={
              details?.biometrics_due
                ? `Counted from the end of the event. All face data is due to be deleted on ${format.moment(details.biometrics_due)}.`
                : "Counted from the end of the event or from archiving it. Leave empty to keep it until you delete it."
            }
            value={p.biometric_days}
            min={0}
            onSave={(v) => set({ biometric_days: v })}
            onClear={() => set({ biometric_days: null })}
          />
          <Switch
            label="Keep reference photos of participants"
            hint="Normally the photo a participant added is deleted as soon as you confirmed the match."
            checked={p.keep_reference_images}
            onChange={(keep_reference_images) => set({ keep_reference_images })}
          />
          <div className="flex items-center justify-between gap-6">
            <p className="leading-relaxed text-ink-2">
              {details?.faces
                ? `${format.plural(details.faces, "face")} found in this event.`
                : details?.biometrics_purged_at
                  ? `Face data was deleted on ${format.moment(details.biometrics_purged_at)}.`
                  : "No face data is stored for this event."}
            </p>
            <Button variant="danger" disabled={!details?.faces} onClick={() => setErasing(true)}>
              Delete all face data…
            </Button>
          </div>
        </div>
      </Section>

      <Notice event={event} onSave={set} />

      {asking && (
        <EnableMatching
          busy={change.isPending}
          onClose={() => setAsking(false)}
          onConfirm={() =>
            change.mutate(
              { policy: { face_matching: true }, acknowledged: true },
              { onSuccess: () => setAsking(false) },
            )
          }
        />
      )}
      {stopping && (
        <Confirm
          title="Turn off face matching?"
          action="Turn off and delete face data"
          danger
          busy={change.isPending}
          onClose={() => setStopping(false)}
          onConfirm={() => change.mutate({ policy: { face_matching: false } }, { onSuccess: () => setStopping(false) })}
        >
          All face profiles, groups, matches and reference photos of this event are deleted. Participants keep the items
          they already received, but no new ones are found for them.
        </Confirm>
      )}
      {erasing && (
        <Confirm
          title="Delete all face data of this event?"
          action="Delete face data"
          danger
          busy={erase.isPending}
          onClose={() => setErasing(false)}
          onConfirm={() => erase.mutate()}
        >
          Face profiles, groups and reference photos are erased for good. Galleries keep the items that were already
          approved. Face matching stays on, so photos you add later are analysed again. Turn it off to stop that too.
        </Confirm>
      )}
    </>
  );
}

const isoDay = (ms: number): string => {
  const d = new Date(ms);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};
const endOfDay = (day: string): number => new Date(`${day}T23:59:59`).getTime();

function EnableMatching({ busy, onClose, onConfirm }: { busy: boolean; onClose: () => void; onConfirm: () => void }) {
  const [informed, setInformed] = useState(false);
  return (
    <Dialog
      title="Turn on face matching"
      onClose={onClose}
      width="max-w-lg"
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="primary"
            icon={<ScanFace className="size-4" />}
            disabled={!informed}
            busy={busy}
            onClick={onConfirm}
          >
            Turn on
          </Button>
        </>
      }
    >
      <div className="grid gap-4 leading-relaxed text-ink-2">
        <p>
          Memento will calculate a numeric profile of every face in this event, also of people who never use the app.
          The profiles stay encrypted on this computer and are deleted after the time you set.
        </p>
        <p>
          Participants are asked for consent before their own face is used, and can refuse or withdraw. For everybody
          else you are responsible: in many countries this needs a legal basis such as their explicit consent.
        </p>
        <Check checked={informed} onChange={setInformed}>
          <span className="text-ink">
            The people in this event have been informed, and I am allowed to process their faces.
          </span>
        </Check>
      </div>
    </Dialog>
  );
}

function Choice<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: T;
  options: { value: T; label: string; hint: string }[];
  onChange: (value: T) => void;
}) {
  return (
    <fieldset className="grid gap-2">
      <legend className="mb-2 font-medium">{label}</legend>
      {options.map((o) => (
        <label key={o.value} className="flex items-start gap-2.5">
          <input
            type="radio"
            name={label}
            checked={value === o.value}
            onChange={() => onChange(o.value)}
            className="mt-0.5 size-4 shrink-0"
          />
          <span>
            {o.label}
            <span className="block max-w-[64ch] text-xs leading-relaxed text-ink-3">{o.hint}</span>
          </span>
        </label>
      ))}
    </fieldset>
  );
}

const PRESETS = {
  strict: { match_threshold: 0.6, review_threshold: 0.47 },
  balanced: { match_threshold: 0.55, review_threshold: 0.42 },
  broad: { match_threshold: 0.5, review_threshold: 0.38 },
} as const;

/** Measured false matches between strangers at each setting; see docs/models.md. */
const PRESET_TEXT: Record<keyof typeof PRESETS, string> = {
  strict: "Misses more photos. In our tests, about 1 in 50,000 comparisons of strangers was wrongly rated as strong.",
  balanced: "Recommended. In our tests, about 1 in 11,000 comparisons of strangers was wrongly rated as strong.",
  broad:
    "Finds more, but about 1 in 4,000 comparisons of strangers was wrongly rated as strong. Relatives can be confused.",
};

function Thresholds({ policy, onSave }: { policy: Policy; onSave: (values: Partial<Policy>) => void }) {
  const preset = (Object.keys(PRESETS) as (keyof typeof PRESETS)[]).find(
    (k) =>
      PRESETS[k].match_threshold === policy.match_threshold && PRESETS[k].review_threshold === policy.review_threshold,
  );
  return (
    <Field label="How sure a match must be" hint={preset ? PRESET_TEXT[preset] : `Custom: ${policy.match_threshold}`}>
      {() => (
        <Segmented
          label="How sure a match must be"
          value={preset ?? "balanced"}
          onChange={(k) => onSave(PRESETS[k])}
          options={[
            { value: "strict", label: "Strict" },
            { value: "balanced", label: "Balanced" },
            { value: "broad", label: "Broad" },
          ]}
        />
      )}
    </Field>
  );
}

function NumberField({
  label,
  hint,
  value,
  min,
  onSave,
  onClear,
}: {
  label: string;
  hint?: string;
  value: number | null;
  min: number;
  onSave: (value: number) => void;
  onClear?: () => void;
}) {
  const [text, setText] = useState(value == null ? "" : String(value));
  const [last, setLast] = useState(value);
  if (last !== value) {
    setLast(value);
    setText(value == null ? "" : String(value));
  }
  const commit = (): void => {
    if (text.trim() === "") {
      if (onClear) onClear();
      else setText(value == null ? "" : String(value));
      return;
    }
    const number = Number(text);
    if (Number.isFinite(number) && number >= min && number !== value) onSave(number);
  };
  return (
    <Field label={label} hint={hint}>
      {(p) => (
        <Input
          {...p}
          type="number"
          min={min}
          step="any"
          className="w-32"
          value={text}
          onChange={(e) => setText(e.target.value)}
          onBlur={commit}
          onKeyDown={(e) => e.key === "Enter" && commit()}
        />
      )}
    </Field>
  );
}

function Notice({ event, onSave }: { event: MemEvent; onSave: (values: Partial<Policy>) => void }) {
  const [text, setText] = useState(event.policy.host_notice);
  const [contact, setContact] = useState(event.policy.contact);
  const changed = text !== event.policy.host_notice || contact !== event.policy.contact;
  return (
    <Section
      title="Your message to participants"
      hint="Shown together with the privacy notice before anyone joins. The notice itself is written from the settings above."
    >
      <div className="grid gap-4">
        <Field label="Message">
          {(p) => <Textarea {...p} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} />}
        </Field>
        <Field
          label="How to reach you"
          hint="For questions about photos or data, for example a phone number or an email address."
        >
          {(p) => <Input {...p} maxLength={200} value={contact} onChange={(e) => setContact(e.target.value)} />}
        </Field>
        <div className="flex justify-end">
          <Button variant="primary" disabled={!changed} onClick={() => onSave({ host_notice: text, contact })}>
            Save message
          </Button>
        </div>
      </div>
    </Section>
  );
}

function Files({ event }: { event: MemEvent }) {
  const { data: details } = useDetails(event.id);
  const { data: settings } = useSettings();
  const { data: watches } = useQuery({
    queryKey: ["watches", event.id],
    queryFn: () => get<Watch[]>("/api/watches", { event_id: event.id }),
  });
  const add = useAction((path: string) =>
    post(`/api/events/${event.id}/watches`, { path, mode: settings?.library.default_mode ?? "copy" }),
  );
  const remove = useAction((id: string) => del(`/api/watches/${id}`));
  const pause = useAction((paused: boolean) => post(url(`/api/events/${event.id}/jobs-paused`, { paused })));
  const choose = async (): Promise<void> => {
    for (const path of await window.memento.pick({ kind: "folder", title: "Folder to watch" })) add.mutate(path);
  };
  if (!details) return <Skeleton className="h-40" />;
  return (
    <>
      <Section title="Storage">
        <StorageBar
          parts={[
            { label: "Originals", bytes: details.storage.managed },
            { label: "Previews and playback", bytes: details.storage.cache },
            { label: "Prepared downloads", bytes: details.storage.downloads },
          ]}
        />
        {details.storage.referenced > 0 && (
          <p className="mt-2 text-ink-3">
            {format.bytes(details.storage.referenced)} are linked and stay in their own folders.
          </p>
        )}
      </Section>
      <Section
        title="Watched folders"
        hint="New photos and videos in these folders are added while Memento is running. Deleting a file there does not delete it here."
        actions={
          <Button size="sm" icon={<Eye className="size-3.5" />} busy={add.isPending} onClick={() => void choose()}>
            Watch a folder…
          </Button>
        }
      >
        {watches?.length ? (
          <Rows>
            {watches.map((w) => (
              <div key={w.id} className="flex items-center gap-3 py-2">
                <div className="min-w-0 flex-1">
                  <p className="truncate font-medium" title={w.path}>
                    {w.path}
                  </p>
                  <p className={w.available ? "text-ink-3" : "text-warn"}>
                    {w.available
                      ? `${w.mode === "copy" ? "Copied" : "Left in place"} · checked ${format.ago(w.last_scan_at)}`
                      : "Not available. Connect the drive to continue."}
                  </p>
                </div>
                <Button size="sm" onClick={() => remove.mutate(w.id)}>
                  Stop watching
                </Button>
              </div>
            ))}
          </Rows>
        ) : (
          <p className="text-ink-3">No folders are watched.</p>
        )}
      </Section>
      <Section title="Processing">
        <Switch
          label="Pause processing for this event"
          hint="Imports and analysis wait until you switch this off again. Other events continue."
          checked={Boolean(event.jobs_paused)}
          onChange={(paused) => pause.mutate(paused)}
        />
      </Section>
    </>
  );
}

function DeleteEvent({ event, onClose }: { event: MemEvent; onClose: () => void }) {
  const [name, setName] = useState("");
  const navigate = useNavigate();
  const set = usePreferences((s) => s.set);
  const remove = useAction(() => del(`/api/events/${event.id}`, { confirm_name: name }), {
    onSuccess: () => {
      set({ eventId: null });
      toast.good(`“${event.name}” was deleted.`);
      void navigate("/events");
    },
  });
  return (
    <Dialog
      title={`Delete “${event.name}”?`}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="danger"
            disabled={name.trim() !== event.name}
            busy={remove.isPending}
            onClick={() => remove.mutate()}
          >
            Delete event
          </Button>
        </>
      }
    >
      <div className="grid gap-4">
        <Note tone="bad" icon={<ShieldAlert />}>
          {format.plural(event.photos + event.videos, "item")}, all galleries, invitations and face data are deleted for
          good. This cannot be undone.
        </Note>
        <p className="flex gap-2 leading-relaxed text-ink-2">
          <Info className="mt-0.5 size-4 shrink-0" /> Files that were left in place are not touched. Export the
          originals first if you do not have them elsewhere.
        </p>
        <Field label={`Type ${event.name} to confirm`}>
          {(p) => <Input {...p} autoFocus autoComplete="off" value={name} onChange={(e) => setName(e.target.value)} />}
        </Field>
      </div>
    </Dialog>
  );
}

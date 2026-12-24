import { Badge, Button, Check, Confirm, Empty, Field, format, Input, Skeleton, Textarea, toast } from "@memento/ui";
import { useQuery } from "@tanstack/react-query";
import {
  ArrowLeft,
  CircleCheck,
  Images,
  LogOut,
  MoreHorizontal,
  ScanFace,
  Smartphone,
  Trash2,
  UserCheck,
  UserX,
} from "lucide-react";
import { useState } from "react";
import { Link, Navigate, useNavigate, useParams } from "react-router";
import { AssetBrowser } from "../components/assets/AssetBrowser";
import { useLibrary } from "../components/assets/source";
import { FaceImage } from "../components/Faces";
import { QrDialog } from "../components/Invitations";
import { IconButton, Menu } from "../components/menu";
import { PageBody, PageHeader, Rows, Section } from "../components/Page";
import { TabCount, useTab } from "../components/Tabs";
import { ApiError, del, get, patch, post, url, useAction } from "../lib/api";
import type { ParticipantDetail } from "../lib/types";
import { matchText } from "./People";

export function ParticipantPage() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const { data: person, error } = useQuery({
    queryKey: ["participants", "one", id],
    queryFn: () => get<ParticipantDetail>(`/api/participants/${id}`),
  });
  const [tab, tabs] = useTab([
    { key: "about", label: "About" },
    { key: "gallery", label: "Personal items", badge: person && <TabMuted value={person.personal_items} /> },
    { key: "pending", label: "To check", badge: <TabCount value={person?.pending_items ?? 0} /> },
    { key: "uploads", label: "Uploads", badge: person && <TabMuted value={person.contributed} /> },
  ]);
  const [device, setDevice] = useState<{ id: string; url: string | null; expires_at: number } | null>(null);
  const [deleting, setDeleting] = useState(false);
  const status = useAction((next: "active" | "blocked") => post(`/api/participants/${id}/status`, { status: next }));
  const signOut = useAction(() => post<{ devices: number }>(`/api/participants/${id}/sign-out`), {
    onSuccess: ({ devices }) => toast.good(`Signed out on ${format.plural(devices, "device")}.`),
  });
  const link = useAction(
    () => post<{ id: string; url: string | null; expires_at: number }>(`/api/participants/${id}/device-link`),
    {
      onSuccess: (made) =>
        made.url ? setDevice(made) : toast.bad(new Error("Start sharing first, so that the link has an address.")),
    },
  );
  if (error instanceof ApiError && error.status === 404) return <Navigate to="/people?tab=participants" replace />;
  if (!person)
    return (
      <>
        <PageHeader title="Participant" />
        <PageBody>{<Skeleton className="h-64" />}</PageBody>
      </>
    );
  const blocked = person.status === "blocked";
  return (
    <>
      <PageHeader
        title={
          <span className="flex items-center gap-2.5">
            <span className="no-drag -ml-2">
              <IconButton label="Back" icon={<ArrowLeft />} onClick={() => void navigate(-1)} />
            </span>
            {person.display_name}
            {blocked && <Badge tone="bad">Blocked</Badge>}
          </span>
        }
        meta={person.event_name}
        actions={
          <>
            {person.status === "pending" ? (
              <>
                <Button onClick={() => status.mutate("blocked")}>Decline</Button>
                <Button variant="primary" onClick={() => status.mutate("active")}>
                  Let in
                </Button>
              </>
            ) : (
              <Button
                icon={<Smartphone className="size-4" />}
                disabled={blocked}
                busy={link.isPending}
                onClick={() => link.mutate()}
              >
                Link for a device
              </Button>
            )}
            <Menu
              align="end"
              entries={[
                {
                  label: "Sign out on all devices",
                  icon: <LogOut />,
                  disabled: !person.sessions.length,
                  run: () => signOut.mutate(),
                },
                blocked
                  ? { label: "Allow access again", icon: <UserCheck />, run: () => status.mutate("active") }
                  : { label: "Block access", icon: <UserX />, run: () => status.mutate("blocked") },
                "-",
                { label: "Delete participant…", icon: <Trash2 />, danger: true, run: () => setDeleting(true) },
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
      {tab === "about" && <About key={person.id} person={person} />}
      {tab === "gallery" && <Items person={person} state="approved" />}
      {tab === "pending" && <Items person={person} state="pending" />}
      {tab === "uploads" && <Uploaded person={person} />}
      {device?.url && (
        <QrDialog
          id={device.id}
          url={device.url}
          title={`Device of ${person.display_name}`}
          hint={`Works once and expires ${format.moment(device.expires_at)}. It opens this gallery directly, so give it only to ${person.display_name}.`}
          onClose={() => setDevice(null)}
        />
      )}
      {deleting && <DeleteParticipant person={person} onClose={() => setDeleting(false)} />}
    </>
  );
}

const TabMuted = ({ value }: { value: number }) => (
  <span className="tabular-nums text-ink-3">{format.count(value)}</span>
);

function Items({ person, state }: { person: ParticipantDetail; state: "approved" | "pending" }) {
  const source = useLibrary({ participant_id: person.id, participant_state: state, view: "any" });
  const decide = (ids: string[], accept: boolean): Promise<unknown> =>
    post("/api/assets/participants", { ids, participant_id: person.id, state: accept ? "approved" : "rejected" });
  return (
    <AssetBrowser
      source={source}
      eventId={person.event_id}
      decision={{
        accept: state === "pending" ? "Add to gallery" : "Keep",
        reject: state === "pending" ? "Not them" : "Remove from gallery",
        run: decide,
      }}
      toolbar={
        <span className="text-ink-2">
          {state === "pending"
            ? `${person.display_name} may be in these items. They see them only after you add them.`
            : `Items ${person.display_name} sees as their own. Shared collections come on top.`}
        </span>
      }
      empty={
        state === "pending" ? (
          <Empty icon={<CircleCheck />} title="Nothing to check" />
        ) : (
          <Empty icon={<Images />} title="No personal items yet">
            Confirm a match under People, or right-click items in the library and choose “Add to gallery of”.
          </Empty>
        )
      }
    />
  );
}

function Uploaded({ person }: { person: ParticipantDetail }) {
  const source = useLibrary({ contributor_id: person.id, view: "any" });
  return (
    <AssetBrowser
      source={source}
      eventId={person.event_id}
      empty={<Empty icon={<Images />} title="Nothing uploaded yet" />}
    />
  );
}

const device = (agent: string): string => {
  const system = /iPhone|iPad|Android|Windows|Macintosh|CrOS|Linux/.exec(agent)?.[0] ?? "Unknown device";
  const browser = /Edg|Firefox|FxiOS|CriOS|Chrome|Safari/.exec(agent)?.[0];
  const names: Record<string, string> = {
    Edg: "Edge",
    FxiOS: "Firefox",
    CriOS: "Chrome",
    Macintosh: "Mac",
    CrOS: "ChromeOS",
  };
  return [names[system] ?? system, browser && (names[browser] ?? browser)].filter(Boolean).join(", ");
};

function About({ person }: { person: ParticipantDetail }) {
  const [name, setName] = useState(person.display_name);
  const [note, setNote] = useState(person.note);
  const [withdrawing, setWithdrawing] = useState(false);
  const save = useAction((values: Record<string, unknown>) => patch(`/api/participants/${person.id}`, values));
  const withdraw = useAction(() => post<{ faces: number }>(`/api/participants/${person.id}/withdraw-consent`), {
    onSuccess: () => {
      setWithdrawing(false);
      toast.good("The face data was deleted.");
    },
  });
  const decide = useAction(({ cluster, decision }: { cluster: string; decision: "approve" | "reject" | "unlink" }) =>
    post("/api/people/links", { participant_id: person.id, cluster_id: cluster, decision }),
  );
  const links = person.links.filter((l) => l.state !== "rejected");
  return (
    <PageBody className="max-w-3xl">
      <Section title="Face matching">
        <p className="flex items-center gap-2">
          <ScanFace className="size-4 text-ink-3" />
          {matchText(person)}
        </p>
        {person.registration === "manual" && (
          <p className="mt-2 max-w-[65ch] leading-relaxed text-ink-2">
            {person.display_name} uses the gallery without face matching. Add items by hand: right-click them in the
            library and choose “Add to gallery of”.
          </p>
        )}
        {links.length > 0 && (
          <Rows className="mt-3">
            {links.map((l) => (
              <div key={l.cluster_id} className="flex items-center gap-3 py-2.5">
                <FaceImage id={l.cover_face_id} className="size-11" />
                <Link to={`/people/${l.cluster_id}`} className="min-w-0 flex-1 font-medium hover:text-accent-text">
                  Person in {format.plural(l.asset_count, "item")}
                  <span className="block font-normal text-ink-3">
                    {l.state === "approved" ? "Confirmed" : "Proposed"}
                    {l.similarity != null && ` · ${format.percent(l.similarity)} similar`}
                  </span>
                </Link>
                {l.state === "pending" ? (
                  <Link to="/people?tab=review" className="font-medium text-accent-text hover:underline">
                    Review
                  </Link>
                ) : (
                  <Button size="sm" onClick={() => decide.mutate({ cluster: l.cluster_id, decision: "unlink" })}>
                    Undo match
                  </Button>
                )}
              </div>
            ))}
          </Rows>
        )}
        {person.references.length > 0 && (
          <div className="mt-4">
            <h3 className="mb-2 font-medium">Photos they added</h3>
            <ul className="flex flex-wrap gap-2">
              {person.references.map((r) => (
                <li key={r.id}>
                  {r.has_image ? (
                    <img
                      src={`/references/${r.id}`}
                      alt={`Reference photo from ${format.moment(r.created_at)}`}
                      className="size-20 rounded-md bg-press object-cover"
                    />
                  ) : (
                    <span className="grid size-20 place-items-center rounded-md bg-press p-2 text-center text-xs leading-tight text-ink-3">
                      Photo deleted
                    </span>
                  )}
                </li>
              ))}
            </ul>
          </div>
        )}
        {Boolean(person.face_consent) && (
          <div className="mt-4 flex items-center justify-between gap-6">
            <p className="text-ink-2">
              Agreed{" "}
              {format.moment(
                person.consents.find((c) => c.purpose === "face_matching" && c.granted && !c.withdrawn_at)?.created_at,
              )}
            </p>
            <Button variant="danger" onClick={() => setWithdrawing(true)}>
              Delete face data…
            </Button>
          </div>
        )}
      </Section>

      <Section title="Details">
        <div className="grid gap-4">
          <Field label="Name">
            {(p) => (
              <Input
                {...p}
                maxLength={80}
                value={name}
                onChange={(e) => setName(e.target.value)}
                onBlur={() => name.trim() && name !== person.display_name && save.mutate({ name })}
              />
            )}
          </Field>
          <Field label="Note" hint="Only you see this.">
            {(p) => (
              <Textarea
                {...p}
                maxLength={1000}
                value={note}
                onChange={(e) => setNote(e.target.value)}
                onBlur={() => note !== person.note && save.mutate({ note })}
              />
            )}
          </Field>
          <Field label="Access ends on" hint="Leave empty to use the end of access of the event.">
            {(p) => (
              <Input
                {...p}
                type="date"
                className="w-44"
                value={
                  person.expires_at
                    ? new Date(person.expires_at - new Date().getTimezoneOffset() * 60_000).toISOString().slice(0, 10)
                    : ""
                }
                onChange={(e) =>
                  save.mutate(
                    e.target.value
                      ? { expires_at: new Date(`${e.target.value}T23:59:59`).getTime() }
                      : { clear_expiry: true },
                  )
                }
              />
            )}
          </Field>
          <dl className="grid grid-cols-[10rem_1fr] gap-y-1.5">
            <dt className="text-ink-3">Joined</dt>
            <dd>{format.moment(person.created_at)}</dd>
            <dt className="text-ink-3">Invitation</dt>
            <dd>
              {person.invitation_kind === "individual"
                ? "Personal invitation"
                : person.invitation_kind === "event"
                  ? `Link for everyone${person.invitation_label ? ` (${person.invitation_label})` : ""}`
                  : "Added by you"}
            </dd>
          </dl>
        </div>
      </Section>

      <Section title="Signed-in devices">
        {person.sessions.length ? (
          <Rows>
            {person.sessions.map((s) => (
              <p key={s.id} className="flex justify-between gap-4 py-2">
                <span>{device(s.user_agent)}</span>
                <span className="text-ink-3">Last used {format.ago(s.last_seen_at)}</span>
              </p>
            ))}
          </Rows>
        ) : (
          <p className="text-ink-3">Not signed in anywhere. Create a device link to give access again.</p>
        )}
      </Section>
      {withdrawing && (
        <Confirm
          title={`Delete the face data of ${person.display_name}?`}
          action="Delete face data"
          danger
          busy={withdraw.isPending}
          onClose={() => setWithdrawing(false)}
          onConfirm={() => withdraw.mutate()}
        >
          Their reference photos, their consent and the face profiles of the matched people are erased. Items found by
          face matching leave the gallery; items you added by hand stay.
        </Confirm>
      )}
    </PageBody>
  );
}

function DeleteParticipant({ person, onClose }: { person: ParticipantDetail; onClose: () => void }) {
  const [uploads, setUploads] = useState(false);
  const navigate = useNavigate();
  const remove = useAction(() => del(url(`/api/participants/${person.id}`, { uploads })), {
    onSuccess: () => {
      toast.good(`${person.display_name} was deleted.`);
      void navigate("/people?tab=participants");
    },
  });
  return (
    <Confirm
      title={`Delete ${person.display_name}?`}
      action="Delete participant"
      danger
      busy={remove.isPending}
      onClose={onClose}
      onConfirm={() => remove.mutate()}
    >
      <span className="grid gap-3">
        <span>Their access, consent, face data, favourites and prepared downloads are deleted for good.</span>
        {person.contributed > 0 && (
          <Check checked={uploads} onChange={setUploads}>
            Also delete the {format.plural(person.contributed, "item")} they uploaded
          </Check>
        )}
      </span>
    </Confirm>
  );
}

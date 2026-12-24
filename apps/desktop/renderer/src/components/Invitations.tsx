import {
  Badge,
  Button,
  Confirm,
  Dialog,
  Empty,
  Field,
  format,
  Input,
  Note,
  Segmented,
  Skeleton,
  Switch,
  toast,
} from "@memento/ui";
import { Copy, Info, Link2, MoreHorizontal, Plus, QrCode } from "lucide-react";
import { useState } from "react";
import { Link, useLocation } from "react-router";
import { del, post, useAction } from "../lib/api";
import { useHosting, useInvitations } from "../lib/queries";
import type { Invitation } from "../lib/types";
import { Menu } from "./menu";
import { Rows } from "./Page";

const STATE = { active: "Active", expired: "Expired", used: "Used up", revoked: "Revoked" } as const;

export const copyLink = async (url: string): Promise<void> => {
  await window.memento.copy(url);
  toast.good("Link copied.");
};

/** Invitations of one event with links, QR codes and limits. */
export function Invitations({ eventId, archived = false }: { eventId: string; archived?: boolean }) {
  const { data } = useInvitations(eventId);
  const { data: hosting } = useHosting();
  const { pathname } = useLocation();
  const [creating, setCreating] = useState(false);
  const [code, setCode] = useState<string | null>(null);
  const [revoking, setRevoking] = useState<Invitation | null>(null);
  const revoke = useAction((id: string) => del(`/api/invitations/${id}`), { onSuccess: () => setRevoking(null) });
  const shown = data?.find((i) => i.id === code);

  return (
    <div className="grid gap-3">
      {hosting && !hosting.running && !!data?.length && (
        <Note
          icon={<Info />}
          action={
            pathname !== "/sharing" && (
              <Link to="/sharing" className="shrink-0 font-medium text-accent-text hover:underline">
                Set up sharing
              </Link>
            )
          }
        >
          Links only work while sharing is on.
        </Note>
      )}
      {!data ? (
        <Skeleton className="h-24" />
      ) : data.length === 0 ? (
        <div className="rounded-lg border border-dashed border-line-strong">
          <Empty
            icon={<QrCode />}
            title="Invite people to this event"
            action={
              <Button
                variant="primary"
                icon={<Plus className="size-4" />}
                disabled={archived}
                onClick={() => setCreating(true)}
              >
                New invitation
              </Button>
            }
          >
            Create one link for everyone, or a personal link for each person. They open it in the browser of their phone
            or computer.
          </Empty>
        </div>
      ) : (
        <>
          <Rows>
            {data.map((i) => (
              <div key={i.id} className="flex items-center gap-3 py-2.5">
                <div className="min-w-0 flex-1">
                  <p className="flex items-center gap-2 font-medium">
                    <span className="truncate">{i.label || (i.kind === "event" ? "Everyone" : "Personal")}</span>
                    {i.state !== "active" && <Badge>{STATE[i.state]}</Badge>}
                    {i.kind === "individual" && <Badge tone="accent">Personal</Badge>}
                  </p>
                  <p className="text-ink-3">
                    {[
                      i.kind === "event" && `${format.plural(i.uses, "person", "people")} joined`,
                      i.max_uses && i.kind === "event" && `limit ${i.max_uses}`,
                      i.has_pin && "PIN required",
                      i.require_approval ? "you approve each person" : "joins without approval",
                      i.expires_at && `expires ${format.moment(i.expires_at)}`,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </p>
                </div>
                {i.state === "active" && (
                  <>
                    <Button
                      size="sm"
                      icon={<QrCode className="size-3.5" />}
                      disabled={!i.url}
                      onClick={() => setCode(i.id)}
                    >
                      QR code
                    </Button>
                    <Button
                      size="sm"
                      icon={<Copy className="size-3.5" />}
                      disabled={!i.url}
                      title={i.url ? undefined : "The link gets its address when sharing is started"}
                      onClick={() => void copyLink(i.url!)}
                    >
                      Copy link
                    </Button>
                    <Menu align="end" entries={[{ label: "Revoke…", danger: true, run: () => setRevoking(i) }]}>
                      <button
                        type="button"
                        aria-label="More"
                        className="grid size-7 place-items-center rounded-md text-ink-2 hover:bg-hover hover:text-ink"
                      >
                        <MoreHorizontal className="size-4" />
                      </button>
                    </Menu>
                  </>
                )}
              </div>
            ))}
          </Rows>
          <div>
            <Button icon={<Plus className="size-4" />} disabled={archived} onClick={() => setCreating(true)}>
              New invitation
            </Button>
          </div>
        </>
      )}
      {creating && (
        <CreateInvitation
          eventId={eventId}
          onClose={() => setCreating(false)}
          onCreated={(id) => {
            setCreating(false);
            setCode(id);
          }}
        />
      )}
      {shown?.url && (
        <QrDialog
          id={shown.id}
          url={shown.url}
          title={shown.label || "Invitation for everyone"}
          hint={shown.has_pin ? "The PIN has to be told separately." : undefined}
          onClose={() => setCode(null)}
        />
      )}
      {revoking && (
        <Confirm
          title={`Revoke “${revoking.label || "Everyone"}”?`}
          action="Revoke invitation"
          danger
          busy={revoke.isPending}
          onConfirm={() => revoke.mutate(revoking.id)}
          onClose={() => setRevoking(null)}
        >
          The link and its QR code stop working at once. People who already joined keep their access; you can block them
          under People.
        </Confirm>
      )}
    </div>
  );
}

/** QR code of any invitation, also of the short-lived links for a second device. */
export function QrDialog({
  id,
  url,
  title,
  hint,
  onClose,
}: {
  id: string;
  url: string;
  title: string;
  hint?: string | undefined;
  onClose: () => void;
}) {
  const { data: hosting } = useHosting();
  const save = useAction(async () => {
    const answer = await fetch(`/api/invitations/${id}/qr?kind=png`);
    if (!answer.ok) throw new Error("The QR code could not be created.");
    const link = document.createElement("a");
    link.href = URL.createObjectURL(await answer.blob());
    link.download = `Memento invitation ${title}.png`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 10_000);
  });
  return (
    <Dialog
      title={title}
      onClose={onClose}
      width="max-w-sm"
      footer={
        <>
          <Button onClick={() => save.mutate()}>Save image…</Button>
          <Button variant="primary" icon={<Copy className="size-4" />} onClick={() => void copyLink(url)}>
            Copy link
          </Button>
        </>
      }
    >
      <div className="grid justify-items-center gap-3 text-center">
        <img src={`/api/invitations/${id}/qr`} alt="QR code of the link" className="w-64 rounded-lg bg-white p-2" />
        <p className="leading-relaxed text-ink-2">
          Scan with the camera of a phone.
          {hosting?.mode === "lan" && " The phone must be in the same Wi-Fi as this computer."}
          {hint && ` ${hint}`}
        </p>
        <p className="w-full truncate text-xs text-ink-3" data-selectable>
          {url.split("#")[0]}
        </p>
        {hosting && !hosting.running && (
          <Note tone="warn" icon={<Info />}>
            Sharing is off, so the link does not open yet.
          </Note>
        )}
      </div>
    </Dialog>
  );
}

const DAY = 86_400_000;

/** Four random digits from the secure generator, so that a PIN cannot be predicted. */
const randomPin = (): string => String(1000 + (crypto.getRandomValues(new Uint32Array(1))[0]! % 9000));

function CreateInvitation({
  eventId,
  onClose,
  onCreated,
}: {
  eventId: string;
  onClose: () => void;
  onCreated: (id: string) => void;
}) {
  const [kind, setKind] = useState<"event" | "individual">("event");
  const [label, setLabel] = useState("");
  const [usePin, setUsePin] = useState(false);
  const [pin, setPin] = useState(randomPin);
  const [approve, setApprove] = useState(true);
  const [days, setDays] = useState("30");
  const [limit, setLimit] = useState("");
  const create = useAction(
    () =>
      post<{ id: string }>(`/api/events/${eventId}/invitations`, {
        kind,
        label,
        pin: usePin ? pin : null,
        require_approval: approve,
        expires_at: days ? Date.now() + Number(days) * DAY : null,
        max_uses: kind === "event" && limit ? Number(limit) : null,
      }),
    { onSuccess: ({ id }) => onCreated(id) },
  );
  const pinValid = !usePin || /^\d{4,10}$/.test(pin);
  return (
    <Dialog
      title="New invitation"
      onClose={onClose}
      width="max-w-lg"
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="primary"
            icon={<Link2 className="size-4" />}
            busy={create.isPending}
            disabled={!pinValid || (kind === "individual" && !label.trim())}
            onClick={() => create.mutate()}
          >
            Create link
          </Button>
        </>
      }
    >
      <div className="grid gap-5">
        <Field
          label="Who is it for"
          hint={
            kind === "event"
              ? "One link and QR code for many people, for example on a table card or in a group chat."
              : "Works once and carries the name of the person. Send it only to them."
          }
        >
          {() => (
            <Segmented
              label="Who is it for"
              value={kind}
              onChange={(next) => {
                setKind(next);
                setApprove(next === "event");
              }}
              options={[
                { value: "event", label: "Everyone" },
                { value: "individual", label: "One person" },
              ]}
            />
          )}
        </Field>
        <Field label={kind === "event" ? "Label (only you see it)" : "Name of the person"}>
          {(p) => <Input {...p} maxLength={80} value={label} onChange={(e) => setLabel(e.target.value)} />}
        </Field>
        <Switch
          label="I approve each person"
          hint="People who join wait until you let them in. Without it, anyone who gets hold of the link can enter."
          checked={approve}
          onChange={setApprove}
        />
        <div className="grid gap-2">
          <Switch
            label="Ask for a PIN"
            hint="Tell it separately from the link, so that a forwarded link alone is not enough."
            checked={usePin}
            onChange={setUsePin}
          />
          {usePin && (
            <Input
              aria-label="PIN"
              inputMode="numeric"
              maxLength={10}
              className="w-32"
              aria-invalid={!pinValid}
              value={pin}
              onChange={(e) => setPin(e.target.value)}
            />
          )}
        </div>
        <div className="grid grid-cols-2 gap-4">
          <Field label="Valid for (days)" hint="Leave empty for no end.">
            {(p) => (
              <Input {...p} type="number" min={1} max={3650} value={days} onChange={(e) => setDays(e.target.value)} />
            )}
          </Field>
          {kind === "event" && (
            <Field label="Limit" hint="How many people may join.">
              {(p) => (
                <Input
                  {...p}
                  type="number"
                  min={1}
                  placeholder="No limit"
                  value={limit}
                  onChange={(e) => setLimit(e.target.value)}
                />
              )}
            </Field>
          )}
        </div>
      </div>
    </Dialog>
  );
}

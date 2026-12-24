import {
  Badge,
  Button,
  Check,
  Confirm,
  Dialog,
  Empty,
  Field,
  format,
  Input,
  Note,
  Switch,
  Textarea,
  toast,
} from "@memento/ui";
import {
  ArrowLeft,
  CircleCheck,
  Images,
  Info,
  ListFilter,
  MoreHorizontal,
  Share2,
  SquarePen,
  Trash2,
} from "lucide-react";
import { useState } from "react";
import { Navigate, useNavigate, useParams } from "react-router";
import { AssetBrowser } from "../components/assets/AssetBrowser";
import { useLibrary } from "../components/assets/source";
import { IconButton, Menu } from "../components/menu";
import { PageHeader } from "../components/Page";
import { emptyRules, RulesForm } from "../components/RulesForm";
import { TabCount, useTab } from "../components/Tabs";
import { del, patch, post, useAction } from "../lib/api";
import { useCollections, useEvents, useParticipants } from "../lib/queries";
import type { Collection } from "../lib/types";
import { VISIBILITY } from "./Collections";

export function CollectionPage() {
  const { id = "" } = useParams();
  const { data } = useCollections(null);
  const collection = data?.find((c) => c.id === id);
  if (!data) return <PageHeader title="Collection" />;
  if (!collection) return <Navigate to="/collections" replace />;
  return <Loaded key={id} collection={collection} />;
}

function Loaded({ collection: c }: { collection: Collection }) {
  const navigate = useNavigate();
  const [tab, tabs] = useTab([
    {
      key: "items",
      label: "Included",
      badge: <span className="tabular-nums text-ink-3">{format.count(c.approved)}</span>,
    },
    { key: "suggested", label: "Suggested", badge: <TabCount value={c.suggested} /> },
    { key: "rejected", label: "Left out" },
  ]);
  const [dialog, setDialog] = useState<"share" | "edit" | "rules" | "delete" | "all" | null>(null);
  const close = (): void => setDialog(null);
  const state = tab === "suggested" ? "suggested" : tab === "rejected" ? "rejected" : "approved";
  const source = useLibrary({ collection_id: c.id, collection_state: state, view: "any" });
  const remove = useAction(() => del(`/api/collections/${c.id}`), {
    onSuccess: () => {
      toast.good(`“${c.name}” was deleted. The photos stay in the library.`);
      void navigate("/collections");
    },
  });
  const all = useAction(() => post<{ count: number }>(`/api/collections/${c.id}/approve-all`), {
    onSuccess: ({ count }) => {
      close();
      toast.good(`Added ${format.plural(count, "item")}.`);
    },
  });
  const shared = c.visibility !== "private";
  const v = VISIBILITY[c.visibility];
  return (
    <>
      <PageHeader
        title={
          <span className="flex items-center gap-2">
            <span className="no-drag -ml-2">
              <IconButton label="Back" icon={<ArrowLeft />} onClick={() => void navigate(-1)} />
            </span>
            {c.name}
            <Badge tone={shared ? "accent" : "neutral"}>
              {v.icon} {v.label}
            </Badge>
          </span>
        }
        meta={c.event_name}
        actions={
          <>
            <Button icon={<Share2 className="size-4" />} onClick={() => setDialog("share")}>
              Who can see it
            </Button>
            <Menu
              align="end"
              entries={[
                { label: "Name and description…", icon: <SquarePen />, run: () => setDialog("edit") },
                c.kind === "smart" && { label: "Conditions…", icon: <ListFilter />, run: () => setDialog("rules") },
                "-",
                { label: "Delete collection…", icon: <Trash2 />, danger: true, run: () => setDialog("delete") },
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
      <AssetBrowser
        source={source}
        eventId={c.event_id}
        collection={{ id: c.id, name: c.name }}
        decision={
          state === "approved"
            ? {
                accept: "Keep",
                reject: "Leave out",
                run: (ids, ok) => (ok ? Promise.resolve() : setItems(c.id, ids, "rejected")),
              }
            : {
                accept: shared ? "Share" : "Include",
                reject: "Leave out",
                run: (ids, ok) => setItems(c.id, ids, ok ? "approved" : "rejected"),
              }
        }
        toolbar={
          state === "suggested" ? (
            <>
              <span className="text-ink-2">Select the items you want{shared && " to share"}.</span>
              {c.suggested > 0 && (
                <Button size="sm" variant="ghost" className="text-accent-text" onClick={() => setDialog("all")}>
                  Include all…
                </Button>
              )}
            </>
          ) : (
            <span className="truncate text-ink-3">{c.description}</span>
          )
        }
        empty={
          state === "suggested" ? (
            <Empty icon={<CircleCheck />} title="No open suggestions">
              {c.kind === "smart"
                ? "New photos that fit the conditions appear here."
                : "This collection is filled by hand from the library."}
            </Empty>
          ) : state === "rejected" ? (
            <Empty icon={<Images />} title="Nothing was left out">
              Items you leave out are remembered, so they are not suggested again.
            </Empty>
          ) : (
            <Empty
              icon={<Images />}
              title="Nothing included yet"
              action={
                c.suggested > 0 && (
                  <Button variant="primary" onClick={() => void navigate("?tab=suggested", { replace: true })}>
                    Look at {format.plural(c.suggested, "suggestion")}
                  </Button>
                )
              }
            >
              Include suggestions, or right-click items in the library and choose “Add to collection”.
            </Empty>
          )
        }
      />
      {dialog === "share" && <ShareDialog collection={c} onClose={close} />}
      {dialog === "edit" && <EditDialog collection={c} onClose={close} />}
      {dialog === "rules" && <RulesDialog collection={c} onClose={close} />}
      {dialog === "delete" && (
        <Confirm
          title={`Delete “${c.name}”?`}
          action="Delete collection"
          danger
          busy={remove.isPending}
          onClose={close}
          onConfirm={() => remove.mutate()}
        >
          {shared ? "Participants no longer see it. " : ""}The photos and videos stay in your library.
        </Confirm>
      )}
      {dialog === "all" && (
        <Confirm
          title={`Include all ${format.plural(c.suggested, "suggestion")}?`}
          action={shared ? "Share all" : "Include all"}
          busy={all.isPending}
          onClose={close}
          onConfirm={() => all.mutate()}
        >
          {shared
            ? "They become visible to participants at once. Have you looked through them? A picture without a face can still show something private."
            : "They are included in the collection. It is visible only to you."}
        </Confirm>
      )}
    </>
  );
}

const setItems = (id: string, ids: string[], state: "approved" | "rejected"): Promise<unknown> =>
  post(`/api/collections/${id}/items`, { ids, state });

const CHOICES: { value: Collection["visibility"]; label: string; hint: string }[] = [
  { value: "private", label: "Only me", hint: "Nobody else sees the collection." },
  { value: "shared", label: "All participants", hint: "Everyone you let into the event, also people who join later." },
  { value: "restricted", label: "Chosen participants", hint: "Only the people you tick." },
];

function ShareDialog({ collection: c, onClose }: { collection: Collection; onClose: () => void }) {
  const [visibility, setVisibility] = useState(c.visibility);
  const [people, setPeople] = useState<ReadonlySet<string>>(new Set(c.participants));
  const [auto, setAuto] = useState(Boolean(c.auto_publish));
  const { data: participants = [] } = useParticipants(c.event_id);
  const { data: events } = useEvents();
  const allowed = events?.find((e) => e.id === c.event_id)?.policy.auto_publish ?? false;
  const active = participants.filter((p) => p.status === "active");
  const save = useAction(
    () =>
      patch(`/api/collections/${c.id}`, {
        visibility,
        participants: [...people],
        ...(c.kind === "smart" ? { auto_publish: auto && allowed && visibility !== "private" } : {}),
      }),
    { onSuccess: onClose },
  );
  return (
    <Dialog
      title={`Who can see “${c.name}”`}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="primary"
            busy={save.isPending}
            disabled={visibility === "restricted" && people.size === 0}
            onClick={() => save.mutate()}
          >
            {visibility === "private" ? "Save" : `Share ${format.plural(c.approved, "item")}`}
          </Button>
        </>
      }
    >
      <div className="grid gap-4">
        <fieldset className="grid gap-3">
          <legend className="sr-only">Who can see it</legend>
          {CHOICES.map((choice) => (
            <label key={choice.value} className="flex items-start gap-2.5">
              <input
                type="radio"
                name="visibility"
                className="mt-0.5 size-4 shrink-0"
                checked={visibility === choice.value}
                onChange={() => setVisibility(choice.value)}
              />
              <span>
                <span className="font-medium">{choice.label}</span>
                <span className="block text-ink-3">{choice.hint}</span>
              </span>
            </label>
          ))}
        </fieldset>
        {visibility === "restricted" &&
          (active.length ? (
            <div className="grid max-h-52 gap-2 overflow-y-auto rounded-lg border border-line p-3">
              {active.map((p) => (
                <Check
                  key={p.id}
                  checked={people.has(p.id)}
                  onChange={(on) =>
                    setPeople((before) => {
                      const next = new Set(before);
                      if (on) next.add(p.id);
                      else next.delete(p.id);
                      return next;
                    })
                  }
                >
                  {p.display_name}
                </Check>
              ))}
            </div>
          ) : (
            <p className="text-ink-3">Nobody has joined this event yet.</p>
          ))}
        {visibility !== "private" && c.kind === "smart" && (
          <Switch
            label="Share new suggestions without asking me"
            hint={
              allowed
                ? "Anything that fits the conditions is shared at once. The recognition makes mistakes and cannot tell what is private."
                : "Not allowed for this event. You can allow it in the event under Privacy and access."
            }
            disabled={!allowed}
            checked={auto && allowed}
            onChange={setAuto}
          />
        )}
        {visibility !== "private" && !(auto && allowed) && c.suggested > 0 && (
          <Note icon={<Info />}>
            Only the {format.count(c.approved)} included items are shared. {format.count(c.suggested)} suggestions still
            wait for you.
          </Note>
        )}
      </div>
    </Dialog>
  );
}

function EditDialog({ collection: c, onClose }: { collection: Collection; onClose: () => void }) {
  const [name, setName] = useState(c.name);
  const [description, setDescription] = useState(c.description);
  const save = useAction(() => patch(`/api/collections/${c.id}`, { name, description }), { onSuccess: onClose });
  return (
    <Dialog
      title="Name and description"
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" disabled={!name.trim()} busy={save.isPending} onClick={() => save.mutate()}>
            Save
          </Button>
        </>
      }
    >
      <div className="grid gap-4">
        <Field label="Name">
          {(p) => <Input {...p} autoFocus maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />}
        </Field>
        <Field label="Description" hint="Participants see it above the pictures.">
          {(p) => (
            <Textarea {...p} maxLength={500} value={description} onChange={(e) => setDescription(e.target.value)} />
          )}
        </Field>
      </div>
    </Dialog>
  );
}

function RulesDialog({ collection: c, onClose }: { collection: Collection; onClose: () => void }) {
  const [rules, setRules] = useState(c.rules ?? {});
  const save = useAction(() => patch(`/api/collections/${c.id}`, { rules }), { onSuccess: onClose });
  return (
    <Dialog
      title={`Conditions of “${c.name}”`}
      description="Items you already included stay. Open suggestions are worked out again."
      width="max-w-xl"
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" disabled={emptyRules(rules)} busy={save.isPending} onClick={() => save.mutate()}>
            Save
          </Button>
        </>
      }
    >
      <RulesForm eventId={c.event_id} value={rules} onChange={setRules} />
    </Dialog>
  );
}

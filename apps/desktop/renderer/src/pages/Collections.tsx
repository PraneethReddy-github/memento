import { Badge, Button, Dialog, Empty, Field, format, Input, Note, Segmented, Skeleton } from "@memento/ui";
import { Info, Layers, Lock, Plus, Shapes, Users, Zap } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { PageBody, PageHeader } from "../components/Page";
import { emptyRules, RulesForm } from "../components/RulesForm";
import { post, useAction } from "../lib/api";
import { useCollections, useScope } from "../lib/queries";
import type { Collection, Rules } from "../lib/types";

export const VISIBILITY: Record<Collection["visibility"], { label: string; icon: React.ReactNode }> = {
  private: { label: "Only me", icon: <Lock /> },
  shared: { label: "All participants", icon: <Users /> },
  restricted: { label: "Chosen participants", icon: <Users /> },
};

export function CollectionsPage() {
  const { eventId, event, events } = useScope();
  const { data } = useCollections(eventId);
  const [creating, setCreating] = useState(false);
  const target = event ?? events[0];
  const byEvent = Map.groupBy(data ?? [], (c) => c.event_id);
  const suggested = data?.reduce((sum, c) => sum + c.suggested, 0) ?? 0;
  return (
    <>
      <PageHeader
        title="Collections"
        meta={event?.name ?? "All events"}
        actions={
          <>
            <Link
              to="/categories"
              className="inline-flex h-8 items-center gap-1.5 rounded-md px-2.5 font-medium text-ink-2 hover:bg-hover hover:text-ink"
            >
              <Shapes className="size-4" /> Categories
            </Link>
            <Button icon={<Plus className="size-4" />} disabled={!target} onClick={() => setCreating(true)}>
              New collection
            </Button>
          </>
        }
      />
      <PageBody className="max-w-6xl">
        {!data ? (
          <Skeleton className="h-64" />
        ) : data.length === 0 ? (
          <Empty icon={<Layers />} title="No collections yet">
            Collections bring together landscapes, places or anything else you want to share with everyone. New events
            start with a few suggestions.
          </Empty>
        ) : (
          <>
            {suggested > 0 && (
              <div className="mb-6">
                <Note icon={<Info />}>
                  {format.plural(suggested, "item")} {suggested === 1 ? "is" : "are"} suggested. Look through them
                  before you share: the recognition does not know whether a picture shows something private.
                </Note>
              </div>
            )}
            {[...byEvent].map(([id, list]) => (
              <section key={id} className="mb-10">
                {!event && <h2 className="mb-3 text-[15px] font-semibold">{list[0]!.event_name}</h2>}
                <ul className="grid grid-cols-[repeat(auto-fill,minmax(13rem,1fr))] gap-x-5 gap-y-7">
                  {list.map((c) => (
                    <li key={c.id}>
                      <CollectionCard collection={c} />
                    </li>
                  ))}
                </ul>
              </section>
            ))}
          </>
        )}
      </PageBody>
      {creating && target && (
        <CreateCollection eventId={target.id} eventName={target.name} onClose={() => setCreating(false)} />
      )}
    </>
  );
}

function CollectionCard({ collection: c }: { collection: Collection }) {
  const v = VISIBILITY[c.visibility];
  return (
    <Link to={`/collections/${c.id}`} className="group block rounded-lg">
      <span className="grid aspect-[4/3] place-items-center overflow-hidden rounded-lg bg-press text-ink-3">
        {c.cover ? (
          <img
            src={`/media/${c.cover}/thumb`}
            alt=""
            loading="lazy"
            className="size-full object-cover transition-opacity group-hover:opacity-90"
          />
        ) : (
          <Layers className="size-7 stroke-[1.5]" />
        )}
      </span>
      <span className="mt-2 flex items-center gap-1.5">
        <span className="truncate font-semibold group-hover:text-accent-text">{c.name}</span>
        {c.kind === "smart" && <Zap className="size-3.5 shrink-0 text-ink-3" aria-label="Filled by rules" />}
        <span className="flex-1" />
        {c.suggested > 0 && <Badge tone="accent">{format.count(c.suggested)} suggested</Badge>}
      </span>
      <span className="flex items-center gap-1.5 text-ink-3 [&_svg]:size-3.5">
        {v.icon} {v.label} · {format.plural(c.approved, "item")}
      </span>
    </Link>
  );
}

function CreateCollection({
  eventId,
  eventName,
  onClose,
}: {
  eventId: string;
  eventName: string;
  onClose: () => void;
}) {
  const [name, setName] = useState("");
  const [kind, setKind] = useState<"manual" | "smart">("smart");
  const [rules, setRules] = useState<Rules>({});
  const navigate = useNavigate();
  const create = useAction(
    () =>
      post<{ id: string }>(`/api/events/${eventId}/collections`, {
        name,
        kind,
        ...(kind === "smart" ? { rules } : {}),
      }),
    {
      onSuccess: ({ id }) => {
        onClose();
        void navigate(`/collections/${id}`);
      },
    },
  );
  return (
    <Dialog
      title="New collection"
      description={`In ${eventName}. Only you can see it until you share it.`}
      width="max-w-xl"
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="primary"
            busy={create.isPending}
            disabled={!name.trim() || (kind === "smart" && emptyRules(rules))}
            onClick={() => create.mutate()}
          >
            Create collection
          </Button>
        </>
      }
    >
      <div className="grid gap-5">
        <Field label="Name">
          {(p) => <Input {...p} autoFocus maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />}
        </Field>
        <Field
          label="How it is filled"
          hint={
            kind === "smart"
              ? "Items that fit the conditions are suggested. You decide which ones are included."
              : "You add items in the library."
          }
        >
          {() => (
            <Segmented
              label="How it is filled"
              value={kind}
              onChange={setKind}
              options={[
                { value: "smart", label: "By conditions" },
                { value: "manual", label: "By hand" },
              ]}
            />
          )}
        </Field>
        {kind === "smart" && <RulesForm eventId={eventId} value={rules} onChange={setRules} />}
      </div>
    </Dialog>
  );
}

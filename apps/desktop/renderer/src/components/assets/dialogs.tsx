import { Button, Confirm, Dialog, Field, format, Input, Segmented, toast } from "@memento/ui";
import { useState } from "react";
import { patch, post, useAction } from "../../lib/api";
import { useFacets } from "../../lib/queries";

interface Props {
  ids: string[];
  onClose: () => void;
}

export function TagDialog({ ids, onClose }: Props) {
  const [name, setName] = useState("");
  const { data } = useFacets(null);
  const save = useAction((remove: boolean) => post("/api/assets/tags", { ids, name, remove }), {
    onSuccess: (_result, remove) => {
      toast.good(`Tag “${name.trim()}” ${remove ? "removed from" : "added to"} ${format.plural(ids.length, "item")}.`);
      onClose();
    },
  });
  return (
    <Dialog
      title={`Tag ${format.plural(ids.length, "item")}`}
      onClose={onClose}
      footer={
        <>
          <Button disabled={!name.trim()} onClick={() => save.mutate(true)}>
            Remove tag
          </Button>
          <Button variant="primary" busy={save.isPending} disabled={!name.trim()} onClick={() => save.mutate(false)}>
            Add tag
          </Button>
        </>
      }
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) save.mutate(false);
        }}
      >
        <Field label="Tag" hint="Tags are only visible to you.">
          {(p) => (
            <Input
              {...p}
              autoFocus
              maxLength={60}
              list="known-tags"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          )}
        </Field>
        <datalist id="known-tags">
          {data?.tags.map((t) => (
            <option key={t.id} value={t.name} />
          ))}
        </datalist>
      </form>
    </Dialog>
  );
}

export function DateDialog({ ids, onClose }: Props) {
  const [value, setValue] = useState("");
  const save = useAction(
    () => patch("/api/assets", { ids, captured_at: value.length === 16 ? `${value}:00` : value }),
    { onSuccess: onClose },
  );
  return (
    <Dialog
      title="Change date"
      description={`Sets when ${format.plural(ids.length, "item")} ${ids.length === 1 ? "was" : "were"} taken. The original files stay unchanged.`}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" disabled={!value} busy={save.isPending} onClick={() => save.mutate()}>
            Change date
          </Button>
        </>
      }
    >
      <Field label="Date and time">
        {(p) => (
          <Input {...p} type="datetime-local" step={1} value={value} onChange={(e) => setValue(e.target.value)} />
        )}
      </Field>
    </Dialog>
  );
}

export function ConfirmPurge({ ids, onClose }: Props) {
  const purge = useAction(() => post<{ count: number }>("/api/assets/purge", { ids }), {
    onSuccess: ({ count }) => {
      toast.good(`Deleted ${format.plural(count, "item")} permanently.`);
      onClose();
    },
  });
  return (
    <Confirm
      title={`Delete ${format.plural(ids.length, "item")} permanently?`}
      action="Delete permanently"
      danger
      busy={purge.isPending}
      onConfirm={() => purge.mutate()}
      onClose={onClose}
    >
      Memento’s copies, previews and face data are erased and cannot be recovered. Files that were only linked stay
      where they are on your disk.
    </Confirm>
  );
}

export function NewCollectionDialog({
  eventId,
  ids = [],
  onClose,
}: {
  eventId: string;
  ids?: string[];
  onClose: () => void;
}) {
  const [name, setName] = useState("");
  const [visibility, setVisibility] = useState<"private" | "shared">("private");
  const create = useAction(
    async () => {
      const { id } = await post<{ id: string }>(`/api/events/${eventId}/collections`, { name, kind: "manual" });
      if (ids.length) await post(`/api/collections/${id}/items`, { ids, state: "approved" });
      if (visibility !== "private") await patch(`/api/collections/${id}`, { visibility });
    },
    {
      onSuccess: () => {
        toast.good(`Collection “${name.trim()}” created.`);
        onClose();
      },
    },
  );
  return (
    <Dialog
      title="New collection"
      {...(ids.length ? { description: `Starts with ${format.plural(ids.length, "item")}.` } : {})}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" disabled={!name.trim()} busy={create.isPending} onClick={() => create.mutate()}>
            Create collection
          </Button>
        </>
      }
    >
      <div className="grid gap-4">
        <Field label="Name">
          {(p) => <Input {...p} autoFocus maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />}
        </Field>
        <Field
          label="Who can see it"
          hint={
            visibility === "private"
              ? "Only you. You can share it later."
              : "Every approved participant of this event sees the items in this collection."
          }
        >
          {() => (
            <Segmented
              label="Who can see it"
              value={visibility}
              onChange={setVisibility}
              options={[
                { value: "private", label: "Only me" },
                { value: "shared", label: "All participants" },
              ]}
            />
          )}
        </Field>
      </div>
    </Dialog>
  );
}

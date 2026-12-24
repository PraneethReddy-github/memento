import { Button, Dialog, Field, Input, Textarea } from "@memento/ui";
import { useState } from "react";
import { useNavigate } from "react-router";
import { post, useAction } from "../lib/api";
import { useDialogs, usePreferences } from "../lib/store";
import type { MemEvent } from "../lib/types";

export interface EventFields {
  name: string;
  description: string;
  location: string;
  theme: string;
  start_date: string;
  end_date: string;
}

export const fieldsOf = (e?: MemEvent): EventFields => ({
  name: e?.name ?? "",
  description: e?.description ?? "",
  location: e?.location ?? "",
  theme: e?.theme ?? "",
  start_date: e?.start_date ?? "",
  end_date: e?.end_date ?? "",
});

export const eventBody = (f: EventFields) => ({ ...f, start_date: f.start_date || null, end_date: f.end_date || null });

export const datesValid = (f: EventFields): boolean => !f.start_date || !f.end_date || f.start_date <= f.end_date;

export function EventForm({
  value,
  onChange,
  autoFocus = false,
}: {
  value: EventFields;
  onChange: (value: EventFields) => void;
  autoFocus?: boolean;
}) {
  const bind = (key: keyof EventFields) => ({
    value: value[key],
    onChange: (e: { target: { value: string } }) => onChange({ ...value, [key]: e.target.value }),
  });
  return (
    <div className="grid grid-cols-2 gap-4">
      <div className="col-span-2">
        <Field label="Name">
          {(p) => (
            <Input
              {...p}
              autoFocus={autoFocus}
              maxLength={120}
              placeholder="Summer in the Dolomites"
              {...bind("name")}
            />
          )}
        </Field>
      </div>
      <Field label="From">{(p) => <Input {...p} type="date" {...bind("start_date")} />}</Field>
      <Field label="To" error={datesValid(value) ? null : "The end is before the start."}>
        {(p) => <Input {...p} type="date" min={value.start_date} {...bind("end_date")} />}
      </Field>
      <Field label="Location">{(p) => <Input {...p} maxLength={200} {...bind("location")} />}</Field>
      <Field label="Theme">
        {(p) => <Input {...p} maxLength={120} placeholder="Family holiday" {...bind("theme")} />}
      </Field>
      <div className="col-span-2">
        <Field
          label="Description"
          hint="Participants see name, dates, location and description when they open the invitation."
        >
          {(p) => <Textarea {...p} maxLength={5000} {...bind("description")} />}
        </Field>
      </div>
    </div>
  );
}

export function CreateEventDialog() {
  const show = useDialogs((s) => s.show);
  const set = usePreferences((s) => s.set);
  const navigate = useNavigate();
  const [fields, setFields] = useState(fieldsOf());
  const create = useAction(() => post<{ id: string }>("/api/events", eventBody(fields)), {
    onSuccess: ({ id }) => {
      set({ eventId: id });
      void navigate(`/events/${id}`);
      show({ kind: "import", eventId: id });
    },
  });
  return (
    <Dialog
      title="New event"
      description="An event keeps its own media, people, participants and links. Nothing is mixed between events."
      width="max-w-lg"
      onClose={() => show(null)}
      footer={
        <>
          <Button onClick={() => show(null)}>Cancel</Button>
          <Button
            variant="primary"
            busy={create.isPending}
            disabled={!fields.name.trim() || !datesValid(fields)}
            onClick={() => create.mutate()}
          >
            Create event
          </Button>
        </>
      }
    >
      <EventForm autoFocus value={fields} onChange={setFields} />
    </Dialog>
  );
}

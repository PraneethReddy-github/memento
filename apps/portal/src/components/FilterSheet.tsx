import { Button, Field, Input, Segmented, Select } from "@memento/ui";
import { useState } from "react";
import type { Overview } from "../lib/types";
import { Sheet } from "./Sheet";

export interface Filter {
  kind: string;
  category_id: string;
  date_from: string;
  date_to: string;
}

export function FilterSheet({
  value,
  categories,
  square,
  onSquare,
  onApply,
  onClose,
}: {
  value: Filter;
  square: boolean;
  onSquare: (square: boolean) => void;
  categories: Overview["categories"];
  onApply: (filter: Filter) => void;
  onClose: () => void;
}) {
  const [draft, setDraft] = useState(value);
  const set = (values: Partial<Filter>): void => setDraft((d) => ({ ...d, ...values }));
  const wrong = Boolean(draft.date_from && draft.date_to && draft.date_from > draft.date_to);
  return (
    <Sheet
      title="Filter and view"
      onClose={onClose}
      footer={
        <div className="grid grid-cols-2 gap-2">
          <Button size="lg" onClick={() => onApply({ kind: "", category_id: "", date_from: "", date_to: "" })}>
            Clear
          </Button>
          <Button size="lg" variant="primary" disabled={wrong} onClick={() => onApply(draft)}>
            Show
          </Button>
        </div>
      }
    >
      <div className="grid gap-5 pt-2">
        <Segmented
          size="lg"
          label="Type"
          value={draft.kind}
          options={[
            { value: "", label: "Everything" },
            { value: "photo", label: "Photos" },
            { value: "video", label: "Videos" },
          ]}
          onChange={(kind) => set({ kind })}
        />
        {categories.length > 0 && (
          <Field label="Shows" hint="Recognised automatically, so not always right.">
            {(p) => (
              <Select
                {...p}
                className="h-12 text-base"
                value={draft.category_id}
                onChange={(e) => set({ category_id: e.target.value })}
              >
                <option value="">Anything</option>
                {categories.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name} ({c.items})
                  </option>
                ))}
              </Select>
            )}
          </Field>
        )}
        <div className="grid grid-cols-2 gap-3">
          <Field label="From">
            {(p) => (
              <Input
                {...p}
                type="date"
                className="h-12 text-base"
                value={draft.date_from}
                onChange={(e) => set({ date_from: e.target.value })}
              />
            )}
          </Field>
          <Field label="To" error={wrong ? "This is before the first date." : null}>
            {(p) => (
              <Input
                {...p}
                type="date"
                className="h-12 text-base"
                value={draft.date_to}
                onChange={(e) => set({ date_to: e.target.value })}
              />
            )}
          </Field>
        </div>
        <div className="grid gap-1.5">
          <p className="text-ui font-medium">Layout</p>
          <Segmented
            size="lg"
            label="Layout"
            value={square ? "square" : "natural"}
            options={[
              { value: "natural", label: "Whole pictures" },
              { value: "square", label: "Squares" },
            ]}
            onChange={(mode) => onSquare(mode === "square")}
          />
        </div>
      </div>
    </Sheet>
  );
}

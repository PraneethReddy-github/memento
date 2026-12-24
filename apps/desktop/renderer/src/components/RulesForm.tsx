import { cx, Field, format, Input, Select } from "@memento/ui";
import { useCategories, useFacets, useModels } from "../lib/queries";
import type { Rules } from "../lib/types";

export const emptyRules = (rules: Rules): boolean =>
  !Object.values(rules).some((v) => (Array.isArray(v) ? v.length > 0 : v != null && v !== ""));

/** Conditions of a smart collection. All of them have to be true; of the categories, one is enough. */
export function RulesForm({
  eventId,
  value,
  onChange,
}: {
  eventId: string;
  value: Rules;
  onChange: (rules: Rules) => void;
}) {
  const { data: categories = [] } = useCategories();
  const { data: facets } = useFacets(eventId);
  const { data: models } = useModels();
  const semantic = models?.find((m) => m.key === "search")?.installed;
  const set = (values: Rules): void => onChange({ ...value, ...values });
  const chosen = value.categories ?? [];
  return (
    <div className="grid gap-5">
      <fieldset>
        <legend className="mb-2 font-medium">Shows any of these</legend>
        <div className="flex flex-wrap gap-1.5">
          {categories
            .filter((c) => c.enabled || chosen.includes(c.key ?? c.id))
            .map((c) => {
              const key = c.key ?? c.id;
              const on = chosen.includes(key);
              return (
                <button
                  key={c.id}
                  type="button"
                  aria-pressed={on}
                  onClick={() => set({ categories: on ? chosen.filter((k) => k !== key) : [...chosen, key] })}
                  className={cx(
                    "h-7 rounded-md border px-2.5 transition-colors",
                    on
                      ? "border-accent bg-accent-soft font-medium text-accent-text"
                      : "border-line text-ink-2 hover:bg-hover hover:text-ink",
                  )}
                >
                  {c.name}
                </button>
              );
            })}
        </div>
      </fieldset>
      <div className="grid grid-cols-2 gap-4">
        <Field label="People" hint="Without people means that no face was found, which is not always right.">
          {(p) => (
            <Select
              {...p}
              value={value.people ?? ""}
              onChange={(e) => set({ people: (e.target.value || null) as Rules["people"] })}
            >
              <option value="">Any</option>
              <option value="none">Without people</option>
              <option value="any">With people</option>
              <option value="group">Groups of three or more</option>
            </Select>
          )}
        </Field>
        <Field label="Type">
          {(p) => (
            <Select
              {...p}
              value={value.kind ?? ""}
              onChange={(e) => set({ kind: (e.target.value || null) as Rules["kind"] })}
            >
              <option value="">Photos and videos</option>
              <option value="photo">Photos</option>
              <option value="video">Videos</option>
            </Select>
          )}
        </Field>
        <Field label="From">
          {(p) => (
            <Input
              {...p}
              type="date"
              value={value.date_from ?? ""}
              onChange={(e) => set({ date_from: e.target.value || null })}
            />
          )}
        </Field>
        <Field label="To">
          {(p) => (
            <Input
              {...p}
              type="date"
              value={value.date_to ?? ""}
              onChange={(e) => set({ date_to: e.target.value || null })}
            />
          )}
        </Field>
        <Field label="Place">
          {(p) => (
            <Select
              {...p}
              value={value.country ? JSON.stringify([value.country, value.city ?? null]) : ""}
              onChange={(e) => {
                const [country, city] = e.target.value
                  ? (JSON.parse(e.target.value) as [string, string | null])
                  : [null, null];
                set({ country, city });
              }}
            >
              <option value="">Anywhere</option>
              {(facets?.places ?? []).map((place) => (
                <option key={`${place.country}/${place.city}`} value={JSON.stringify([place.country, place.city])}>
                  {[place.city, place.country].filter(Boolean).join(", ")}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Tag">
          {(p) => (
            <Select {...p} value={value.tag ?? ""} onChange={(e) => set({ tag: e.target.value || null })}>
              <option value="">Any</option>
              {(facets?.tags ?? []).map((t) => (
                <option key={t.id} value={t.name}>
                  {t.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Technical quality" hint="Sharpness and exposure, not beauty.">
          {(p) => (
            <Select
              {...p}
              value={value.min_quality ?? ""}
              onChange={(e) => set({ min_quality: e.target.value ? Number(e.target.value) : null })}
            >
              <option value="">Any</option>
              {[...new Set([0.5, 0.7, 0.85, ...(value.min_quality != null ? [value.min_quality] : [])])]
                .sort()
                .map((q) => (
                  <option key={q} value={q}>
                    At least {format.percent(q)}
                  </option>
                ))}
            </Select>
          )}
        </Field>
        <Field label="Highlights">
          {(p) => (
            <Select
              {...p}
              value={value.featured ? "yes" : ""}
              onChange={(e) => set({ featured: e.target.value ? true : null })}
            >
              <option value="">All items</option>
              <option value="yes">Only highlights</option>
            </Select>
          )}
        </Field>
      </div>
      <Field
        label="Looks like"
        hint={
          semantic
            ? "Describe the pictures in a few words, for example “boats at sunset”."
            : "Needs the search model from Settings."
        }
      >
        {(p) => (
          <Input
            {...p}
            maxLength={200}
            disabled={!semantic && !value.query}
            value={value.query ?? ""}
            onChange={(e) => set({ query: e.target.value || null })}
          />
        )}
      </Field>
    </div>
  );
}

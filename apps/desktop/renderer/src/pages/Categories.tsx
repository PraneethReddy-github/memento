import {
  Badge,
  Button,
  Confirm,
  Dialog,
  Empty,
  Field,
  format,
  Input,
  Skeleton,
  Switch,
  Textarea,
  toast,
} from "@memento/ui";
import { ArrowLeft, Pencil, Plus, Shapes } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { IconButton } from "../components/menu";
import { PageBody, PageHeader, Rows } from "../components/Page";
import { del, patch, post, useAction } from "../lib/api";
import { useCategories, useModels } from "../lib/queries";
import type { Category } from "../lib/types";

export function CategoriesPage() {
  const navigate = useNavigate();
  const { data } = useCategories();
  const { data: models } = useModels();
  const [editing, setEditing] = useState<Category | "new" | null>(null);
  const toggle = useAction(({ id, enabled }: { id: string; enabled: boolean }) =>
    patch(`/api/categories/${id}`, { enabled }),
  );
  const canCreate = models?.find((m) => m.key === "search")?.installed;
  return (
    <>
      <PageHeader
        title={
          <span className="flex items-center gap-2">
            <span className="no-drag -ml-2">
              <IconButton label="Back" icon={<ArrowLeft />} onClick={() => void navigate("/collections")} />
            </span>
            Categories
          </span>
        }
        actions={
          <Button
            icon={<Plus className="size-4" />}
            disabled={!canCreate}
            title={canCreate ? undefined : "Needs the search model, see Settings"}
            onClick={() => setEditing("new")}
          >
            New category
          </Button>
        }
      />
      <PageBody className="max-w-3xl">
        <p className="mb-5 max-w-[68ch] leading-relaxed text-ink-2">
          Photos and videos can have several categories. They are estimated on this computer and are sometimes wrong.
          Your own corrections always win: right-click items in the library to add or remove a category.
        </p>
        {!data ? (
          <Skeleton className="h-64" />
        ) : data.length === 0 ? (
          <Empty icon={<Shapes />} title="No categories" />
        ) : (
          <Rows>
            {data.map((c) => (
              <div key={c.id} className="flex items-center gap-4 py-2.5">
                <div className="min-w-0 flex-1">
                  <p className="flex items-center gap-2 font-medium">
                    {c.name}
                    {!c.builtin && <Badge>Your own</Badge>}
                  </p>
                  <p className="truncate text-ink-3">
                    {c.items ? (
                      <Link to={`/library?category_id=${c.id}`} className="hover:text-accent-text hover:underline">
                        {format.plural(c.items, "item")}
                      </Link>
                    ) : (
                      "No items"
                    )}
                    {!c.builtin && ` · ${c.prompts.join(", ")}`}
                  </p>
                </div>
                <IconButton label={`Edit ${c.name}`} icon={<Pencil />} onClick={() => setEditing(c)} />
                <Switch
                  label={`Use ${c.name}`}
                  hideLabel
                  checked={Boolean(c.enabled)}
                  onChange={(enabled) => toggle.mutate({ id: c.id, enabled })}
                />
              </div>
            ))}
          </Rows>
        )}
      </PageBody>
      {editing && <CategoryDialog category={editing === "new" ? null : editing} onClose={() => setEditing(null)} />}
    </>
  );
}

function CategoryDialog({ category: c, onClose }: { category: Category | null; onClose: () => void }) {
  const [name, setName] = useState(c?.name ?? "");
  const [prompts, setPrompts] = useState(c?.prompts.join("\n") ?? "");
  const [threshold, setThreshold] = useState(c?.threshold ?? 0.6);
  const [deleting, setDeleting] = useState(false);
  const phrases = prompts
    .split("\n")
    .map((p) => p.trim())
    .filter(Boolean);
  const described = c?.source !== "faces" && !c?.builtin;
  const save = useAction(
    async () => {
      if (!c) await post("/api/categories", { name, prompts: phrases });
      else await patch(`/api/categories/${c.id}`, { name, threshold, ...(c.builtin ? {} : { prompts: phrases }) });
    },
    {
      onSuccess: () => {
        toast.good("Saved. Your library is being sorted again.");
        onClose();
      },
    },
  );
  const remove = useAction(() => del(`/api/categories/${c!.id}`), { onSuccess: onClose });
  if (deleting && c)
    return (
      <Confirm
        title={`Delete the category “${c.name}”?`}
        action="Delete category"
        danger
        busy={remove.isPending}
        onClose={() => setDeleting(false)}
        onConfirm={() => remove.mutate()}
      >
        It is removed from {format.plural(c.items, "item")}. The photos themselves stay.
      </Confirm>
    );
  return (
    <Dialog
      title={c ? `Edit “${c.name}”` : "New category"}
      onClose={onClose}
      footer={
        <>
          {c && !c.builtin && (
            <Button variant="danger" className="mr-auto" onClick={() => setDeleting(true)}>
              Delete…
            </Button>
          )}
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="primary"
            busy={save.isPending}
            disabled={!name.trim() || (described && !phrases.length)}
            onClick={() => save.mutate()}
          >
            Save
          </Button>
        </>
      }
    >
      <div className="grid gap-4">
        <Field label="Name">
          {(p) => <Input {...p} autoFocus maxLength={60} value={name} onChange={(e) => setName(e.target.value)} />}
        </Field>
        {described && (
          <Field
            label="What the pictures show"
            hint="One short English phrase per line, for example “a photo of a campfire”. Two or three phrases work best."
          >
            {(p) => <Textarea {...p} rows={4} value={prompts} onChange={(e) => setPrompts(e.target.value)} />}
          </Field>
        )}
        {c?.source === "clip" && (
          <Field
            label={`How sure it must be: ${format.percent(threshold)}`}
            hint="Higher finds fewer items with fewer mistakes."
          >
            {(p) => (
              <input
                {...p}
                type="range"
                min={0.3}
                max={0.95}
                step={0.05}
                value={threshold}
                onChange={(e) => setThreshold(Number(e.target.value))}
                className="w-full"
              />
            )}
          </Field>
        )}
      </div>
    </Dialog>
  );
}

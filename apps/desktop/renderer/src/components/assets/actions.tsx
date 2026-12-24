import { toast, format } from "@memento/ui";
import {
  BookImage,
  CalendarClock,
  Check,
  EyeOff,
  Eye,
  FolderOpen,
  Images,
  Layers,
  RefreshCw,
  RotateCcw,
  ShieldOff,
  Star,
  StarOff,
  Tag,
  Trash2,
  UserPlus,
  X,
} from "lucide-react";
import { useMemo, useState } from "react";
import { get, patch, post, queryClient } from "../../lib/api";
import { useCategories, useCollections, useParticipants } from "../../lib/queries";
import type { Asset, AssetDetail } from "../../lib/types";
import { inBrowser } from "../../lib/web";
import type { MenuEntry } from "../menu";
import { ConfirmPurge, DateDialog, NewCollectionDialog, TagDialog } from "./dialogs";

/** Everything the host can do with a set of items, shared by menus, shortcuts and the selection bar. */
export interface AssetActions {
  featured: (ids: string[], on: boolean) => void;
  excluded: (ids: string[], on: boolean) => void;
  approve: (ids: string[], approved: boolean) => void;
  trash: (ids: string[]) => void;
  restore: (ids: string[]) => void;
  purge: (ids: string[]) => void;
  /** Menu for the given items; ``one`` describes the item under the pointer. */
  menu: (ids: string[], one: Asset | undefined) => MenuEntry[];
  dialogs: React.ReactNode;
}

const items = (n: number): string => format.plural(n, "item");

async function attempt(work: () => Promise<unknown>, done?: string, undo?: () => void): Promise<void> {
  try {
    await work();
    if (done) toast.good(done, undo && { label: "Undo", run: undo });
  } catch (error) {
    toast.bad(error);
  }
}

export function useAssetActions(eventId: string | null, collection?: { id: string; name: string }): AssetActions {
  const { data: categories = [] } = useCategories();
  const { data: collections = [] } = useCollections(eventId);
  const { data: participants = [] } = useParticipants(eventId);
  const [dialog, setDialog] = useState<{
    kind: "tag" | "date" | "purge" | "collection";
    ids: string[];
    event: string;
  } | null>(null);

  return useMemo(() => {
    const flag = (ids: string[], changes: Record<string, boolean>, done?: string): void =>
      void attempt(() => patch("/api/assets", { ids, ...changes }), done);
    const restore = (ids: string[]): void =>
      void attempt(() => post("/api/assets/restore", { ids }), `Restored ${items(ids.length)}.`);

    const actions: Omit<AssetActions, "menu" | "dialogs"> = {
      featured: (ids, on) => flag(ids, { featured: on }),
      excluded: (ids, on) =>
        flag(
          ids,
          { excluded: on },
          on ? `${items(ids.length)} hidden from every participant.` : `${items(ids.length)} can be shared again.`,
        ),
      approve: (ids, approved) =>
        void attempt(
          () => post("/api/assets/approval", { ids, approved }),
          approved ? `Accepted ${items(ids.length)} into the library.` : `Declined ${items(ids.length)}.`,
        ),
      trash: (ids) =>
        void attempt(
          () => post("/api/assets/trash", { ids }),
          `Moved ${items(ids.length)} to the trash.`,
          () => restore(ids),
        ),
      restore,
      purge: (ids) => setDialog({ kind: "purge", ids, event: "" }),
    };

    const menu = (ids: string[], one: Asset | undefined): MenuEntry[] => {
      if (one?.trashed_at)
        return [
          { label: "Restore", icon: <RotateCcw />, run: () => restore(ids) },
          "-",
          { label: "Delete permanently…", icon: <Trash2 />, danger: true, run: () => actions.purge(ids) },
        ];
      const event = one?.event_id ?? eventId;
      const own = collections.filter((c) => c.event_id === event);
      const people = participants.filter((p) => p.event_id === event && p.status === "active");
      const single = ids.length === 1 ? one : undefined;
      const assign = (id: string, name: string, state: "approved" | "rejected"): void =>
        void attempt(
          () => post("/api/assets/participants", { ids, participant_id: id, state }),
          state === "approved"
            ? `${items(ids.length)} added to the gallery of ${name}.`
            : `${items(ids.length)} removed from the gallery of ${name}.`,
        );
      return [
        one?.approval === "pending" && {
          label: "Accept upload",
          icon: <Check />,
          run: () => actions.approve(ids, true),
        },
        one?.approval === "pending" && { label: "Decline upload", icon: <X />, run: () => actions.approve(ids, false) },
        one?.approval === "pending" && "-",
        one?.featured
          ? { label: "Remove highlight", icon: <StarOff />, hint: "F", run: () => actions.featured(ids, false) }
          : { label: "Highlight", icon: <Star />, hint: "F", run: () => actions.featured(ids, true) },
        {
          label: "Add to collection",
          icon: <Layers />,
          items: [
            ...own.map((c) => ({
              label: c.name,
              run: () =>
                void attempt(
                  () => post(`/api/collections/${c.id}/items`, { ids, state: "approved" }),
                  `${items(ids.length)} added to ${c.name}${c.visibility === "private" ? "" : ", which is shared"}.`,
                ),
            })),
            own.length > 0 && "-",
            {
              label: "New collection…",
              disabled: !event,
              run: () => setDialog({ kind: "collection", ids, event: event! }),
            },
          ],
        },
        collection && {
          label: `Remove from ${collection.name}`,
          icon: <X />,
          run: () => void attempt(() => post(`/api/collections/${collection.id}/items`, { ids, state: "rejected" })),
        },
        {
          label: "Add to gallery of",
          icon: <UserPlus />,
          disabled: people.length === 0,
          items: people.map((p) => ({ label: p.display_name, run: () => assign(p.id, p.display_name, "approved") })),
        },
        {
          label: "Category",
          icon: <BookImage />,
          items: categories
            .filter((c) => c.enabled)
            .map((c) => ({
              label: c.name,
              items: [
                {
                  label: "Add",
                  run: () =>
                    void attempt(() => post("/api/assets/categories", { ids, category_id: c.id, active: true })),
                },
                {
                  label: "Remove",
                  run: () =>
                    void attempt(() => post("/api/assets/categories", { ids, category_id: c.id, active: false })),
                },
              ],
            })),
        },
        { label: "Tags…", icon: <Tag />, hint: "T", run: () => setDialog({ kind: "tag", ids, event: event ?? "" }) },
        "-",
        one?.excluded
          ? { label: "Allow sharing again", icon: <Eye />, hint: "H", run: () => actions.excluded(ids, false) }
          : { label: "Hide from participants", icon: <EyeOff />, hint: "H", run: () => actions.excluded(ids, true) },
        one?.privacy_hold === 1 && {
          label: one.hold_override ? "Respect the opt-out again" : "Share despite the opt-out",
          icon: <ShieldOff />,
          run: () => flag(ids, { hold_override: !one.hold_override }),
        },
        single && {
          label: "Use as event cover",
          icon: <Images />,
          run: () =>
            void attempt(
              () => patch(`/api/events/${single.event_id}`, { cover_asset_id: single.id }),
              "This is now the cover of the event.",
            ),
        },
        "-",
        {
          label: "Change date…",
          icon: <CalendarClock />,
          run: () => setDialog({ kind: "date", ids, event: event ?? "" }),
        },
        {
          label: "Analyse again",
          icon: <RefreshCw />,
          run: () =>
            void attempt(
              () => post("/api/assets/reanalyse", { ids }),
              `${items(ids.length)} added to the processing queue.`,
            ),
        },
        !inBrowser &&
          single && {
            label: "Show original file",
            icon: <FolderOpen />,
            run: () =>
              void attempt(async () => {
                const detail = await queryClient.fetchQuery({
                  queryKey: ["assets", "detail", single.id],
                  queryFn: () => get<AssetDetail>(`/api/assets/${single.id}`),
                });
                if (!(await window.memento.reveal(detail.file.path)))
                  throw new Error("The original file is not available. Connect the drive it is stored on.");
              }),
          },
        "-",
        { label: "Move to trash", icon: <Trash2 />, hint: "Del", danger: true, run: () => actions.trash(ids) },
      ];
    };

    const close = (): void => setDialog(null);
    return {
      ...actions,
      menu,
      dialogs: (
        <>
          {dialog?.kind === "tag" && <TagDialog ids={dialog.ids} onClose={close} />}
          {dialog?.kind === "date" && <DateDialog ids={dialog.ids} onClose={close} />}
          {dialog?.kind === "purge" && <ConfirmPurge ids={dialog.ids} onClose={close} />}
          {dialog?.kind === "collection" && (
            <NewCollectionDialog eventId={dialog.event} ids={dialog.ids} onClose={close} />
          )}
        </>
      ),
    };
  }, [eventId, collection, categories, collections, participants, dialog]);
}

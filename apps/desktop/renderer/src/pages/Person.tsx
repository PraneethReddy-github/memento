import { Badge, Button, Confirm, Dialog, Empty, format, Note, Segmented, toast } from "@memento/ui";
import { useQuery } from "@tanstack/react-query";
import {
  ArrowLeft,
  EyeOff,
  Images,
  Link2,
  MoreHorizontal,
  ShieldAlert,
  ShieldCheck,
  Unlink,
  UserRound,
} from "lucide-react";
import { useState } from "react";
import { Link, Navigate, useNavigate, useParams } from "react-router";
import { AssetBrowser } from "../components/assets/AssetBrowser";
import { SingleItem } from "../components/assets/Lightbox";
import { useLibrary } from "../components/assets/source";
import { FaceGrid, FaceImage, More, useFaces } from "../components/Faces";
import { IconButton, Menu } from "../components/menu";
import { PageBody, PageHeader } from "../components/Page";
import { useTab } from "../components/Tabs";
import { ApiError, get, post, url, useAction } from "../lib/api";
import { useEvents, useParticipants } from "../lib/queries";
import type { Person, PersonState } from "../lib/types";

const TABS = [
  { key: "items", label: "Photos and videos" },
  { key: "faces", label: "Faces" },
] as const;

export function PersonPage() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const { data: person, error } = useQuery({
    queryKey: ["people", "one", id],
    queryFn: () => get<Person>(`/api/people/${id}`),
  });
  const { data: events } = useEvents();
  const { data: participants = [] } = useParticipants(person?.event_id ?? null);
  const [tab, tabs] = useTab(TABS);
  const [confirming, setConfirming] = useState<string | null>(null);
  const [optingOut, setOptingOut] = useState(false);
  const state = useAction((next: PersonState) => post(`/api/people/${id}/state`, { state: next }), {
    onSuccess: () => setOptingOut(false),
  });
  const link = useAction(
    ({ participant, decision }: { participant: string; decision: "approve" | "unlink" }) =>
      post("/api/people/links", { participant_id: participant, cluster_id: id, decision }),
    { onSuccess: () => setConfirming(null) },
  );
  const source = useLibrary({ event_id: person?.event_id, cluster_id: id, view: "any" }, Boolean(person));

  if (error instanceof ApiError && error.status === 404) return <Navigate to="/people" replace />;
  if (!person) return <PageHeader title="Person" />;
  const linked = person.participant_id;
  const candidates = participants.filter((p) => p.status === "active" && p.registration === "face");
  const chosen = candidates.find((p) => p.id === confirming);
  return (
    <>
      <PageHeader
        title={
          <span className="flex items-center gap-2.5">
            <span className="no-drag -ml-2">
              <IconButton label="Back" icon={<ArrowLeft />} onClick={() => void navigate(-1)} />
            </span>
            <FaceImage id={person.cover_face_id} className="size-8" />
            {person.participant_name ?? "Unnamed person"}
            {person.state === "hidden" && <Badge>Hidden</Badge>}
            {person.state === "opted_out" && <Badge tone="warn">Opted out</Badge>}
          </span>
        }
        meta={`${format.plural(person.asset_count, "item")} · ${events?.find((e) => e.id === person.event_id)?.name ?? ""}`}
        actions={
          <>
            {linked ? (
              <Link
                to={`/participants/${linked}`}
                className="inline-flex h-8 items-center gap-1.5 rounded-md px-2.5 font-medium text-accent-text hover:bg-hover"
              >
                <UserRound className="size-4" /> Open participant
              </Link>
            ) : (
              <Menu
                align="end"
                entries={[
                  { heading: "Participants who agreed to face matching" },
                  ...candidates.map((p) => ({ label: p.display_name, run: () => setConfirming(p.id) })),
                  !candidates.length && { label: "Nobody yet", disabled: true },
                ]}
              >
                <Button icon={<Link2 className="size-4" />} disabled={person.state === "opted_out"}>
                  Match with…
                </Button>
              </Menu>
            )}
            <Menu
              align="end"
              entries={[
                linked != null && {
                  label: `Undo the match with ${person.participant_name}`,
                  icon: <Unlink />,
                  run: () => link.mutate({ participant: linked, decision: "unlink" }),
                },
                person.state === "anonymous" && {
                  label: "Hide from the list",
                  icon: <EyeOff />,
                  run: () => state.mutate("hidden"),
                },
                person.state === "hidden" && {
                  label: "Show in the list",
                  icon: <Images />,
                  run: () => state.mutate("anonymous"),
                },
                person.state === "opted_out"
                  ? { label: "Undo the opt-out", icon: <ShieldCheck />, run: () => state.mutate("anonymous") }
                  : { label: "Opted out…", icon: <ShieldAlert />, danger: true, run: () => setOptingOut(true) },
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
      {tab === "items" ? (
        <AssetBrowser
          source={source}
          eventId={person.event_id}
          empty={<Empty icon={<Images />} title="No items show this person any more" />}
        />
      ) : (
        <Faces person={person} />
      )}
      {optingOut && (
        <Confirm
          title="Mark this person as opted out?"
          action="Mark as opted out"
          danger
          busy={state.isPending}
          onClose={() => setOptingOut(false)}
          onConfirm={() => state.mutate("opted_out")}
        >
          Every item that shows this person is held back from all participants{linked && ", and the match is removed"}.
          New items are held back too, as far as the face is recognised. You can share single items anyway.
        </Confirm>
      )}
      {chosen && (
        <Confirm
          title={`Is this ${chosen.display_name}?`}
          action="Same person, open the gallery"
          busy={link.isPending}
          onClose={() => setConfirming(null)}
          onConfirm={() => link.mutate({ participant: chosen.id, decision: "approve" })}
        >
          {chosen.display_name} will see the items that clearly show this person. Only confirm if you recognise them.
        </Confirm>
      )}
    </>
  );
}

function Faces({ person }: { person: Person }) {
  const [order, setOrder] = useState<"similarity" | "doubtful">("doubtful");
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [moving, setMoving] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const { faces, total, hasNextPage, fetchNextPage } = useFaces(person.id, `/api/people/${person.id}/faces`, { order });
  const ids = [...selected];
  const done = (text: string) => ({
    onSuccess: () => {
      setSelected(new Set());
      setMoving(false);
      toast.good(text);
    },
  });
  const move = useAction(
    (target: string | null) => post("/api/people/move-faces", { face_ids: ids, target }),
    done(`Moved ${format.plural(ids.length, "face")}.`),
  );
  const ignore = useAction(
    () => post("/api/people/ignore-faces", { face_ids: ids }),
    done(`${format.plural(ids.length, "face")} will be ignored.`),
  );
  const cover = useAction(
    () => post(url(`/api/people/${person.id}/cover`, { face_id: ids[0]! })),
    done("Picture changed."),
  );
  return (
    <PageBody className="max-w-6xl">
      <div className="mb-4 flex min-h-8 flex-wrap items-center gap-2">
        <Segmented
          size="sm"
          label="Order"
          value={order}
          onChange={setOrder}
          options={[
            { value: "doubtful", label: "Least alike first" },
            { value: "similarity", label: "Clearest first" },
          ]}
        />
        <span className="text-ink-3">{format.plural(total, "face")}</span>
        <div className="flex-1" />
        {ids.length === 1 && (
          <Button size="sm" onClick={() => cover.mutate()}>
            Use as picture
          </Button>
        )}
        {ids.length > 0 && (
          <>
            <Button size="sm" busy={ignore.isPending} onClick={() => ignore.mutate()}>
              Ignore
            </Button>
            <Button size="sm" onClick={() => setMoving(true)}>
              Move to…
            </Button>
            <Button
              size="sm"
              variant="primary"
              disabled={ids.length === total}
              busy={move.isPending}
              onClick={() => move.mutate(null)}
            >
              Split off as a new person
            </Button>
          </>
        )}
      </div>
      {ids.length === 0 && order === "doubtful" && total > 1 && (
        <div className="mb-4">
          <Note>
            If someone else slipped in, they are most likely at the top. Select those faces to split them off.
          </Note>
        </div>
      )}
      <FaceGrid faces={faces} selected={selected} onSelect={setSelected} onOpen={(face) => setOpen(face.asset_id)} />
      <More active={hasNextPage} load={() => void fetchNextPage()} />
      {open && <SingleItem id={open} eventId={person.event_id} onClose={() => setOpen(null)} />}
      {moving && (
        <MoveDialog
          person={person}
          busy={move.isPending}
          onClose={() => setMoving(false)}
          onChoose={(id) => move.mutate(id)}
        />
      )}
    </PageBody>
  );
}

function MoveDialog({
  person,
  busy,
  onChoose,
  onClose,
}: {
  person: Person;
  busy: boolean;
  onChoose: (id: string) => void;
  onClose: () => void;
}) {
  const { data } = useQuery({
    queryKey: ["people", person.event_id, "choice"],
    queryFn: () => get<{ people: Person[] }>("/api/people", { event_id: person.event_id, limit: 200 }),
  });
  return (
    <Dialog title="Move to which person?" onClose={onClose} width="max-w-2xl">
      <ul className="grid max-h-96 grid-cols-[repeat(auto-fill,minmax(6rem,1fr))] gap-3 overflow-y-auto p-1">
        {(data?.people ?? [])
          .filter((p) => p.id !== person.id)
          .map((p) => (
            <li key={p.id}>
              <button
                type="button"
                disabled={busy}
                onClick={() => onChoose(p.id)}
                className="block w-full text-left hover:opacity-80"
              >
                <FaceImage id={p.cover_face_id} className="aspect-square w-full" />
                <span className="mt-1 block truncate">
                  {p.participant_name ?? format.plural(p.asset_count, "item")}
                </span>
              </button>
            </li>
          ))}
      </ul>
    </Dialog>
  );
}

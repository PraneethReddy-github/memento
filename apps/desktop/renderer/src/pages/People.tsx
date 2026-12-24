import { Badge, Button, cx, Dialog, Empty, Field, format, Input, Note, Segmented, Skeleton, toast } from "@memento/ui";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Check, Info, MoreHorizontal, RefreshCw, ScanFace, ShieldOff, UserPlus, Users, X } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { EventChoice } from "../components/EventChoice";
import { FaceGrid, FaceImage, More, useFaces } from "../components/Faces";
import { Menu } from "../components/menu";
import { PageBody, PageHeader, Rows, Section } from "../components/Page";
import { TabCount, useTab } from "../components/Tabs";
import { get, post, url, useAction } from "../lib/api";
import { useModels, useParticipants, useReview, useScope } from "../lib/queries";
import type { FaceItem, MemEvent, MergeSuggestion, Participant, Person, PersonState, Review } from "../lib/types";

export function PeoplePage() {
  const { eventId, event } = useScope();
  const { data: review } = useReview(eventId);
  const { data: participants } = useParticipants(eventId);
  const waiting = participants?.filter((p) => p.status === "pending").length ?? 0;
  const open = (review?.links.length ?? 0) + (review?.items.length ?? 0);
  const [tab, tabs] = useTab([
    { key: "people", label: "People" },
    { key: "review", label: "To review", badge: <TabCount value={open} /> },
    { key: "participants", label: "Participants", badge: <TabCount value={waiting} /> },
    { key: "unassigned", label: "Unassigned faces" },
  ]);
  const [adding, setAdding] = useState(false);
  return (
    <>
      <PageHeader
        title="People"
        meta={event?.name ?? "All events"}
        actions={
          <>
            {tab === "participants" && eventId && (
              <Button icon={<UserPlus className="size-4" />} onClick={() => setAdding(true)}>
                Add participant
              </Button>
            )}
            {tab === "people" && event?.policy.face_matching && <PeopleMenu eventId={event.id} />}
          </>
        }
      />
      {tabs}
      {tab === "people" &&
        (event ? (
          <Clusters event={event} />
        ) : (
          <EventChoice title="Choose an event">
            People are kept separately for every event. A face is never compared with the faces of another event.
          </EventChoice>
        ))}
      {tab === "review" && <ReviewList review={review} eventId={eventId} />}
      {tab === "participants" && <Participants list={participants} event={event} />}
      {tab === "unassigned" &&
        (event ? (
          <Unassigned event={event} />
        ) : (
          <EventChoice title="Choose an event">Faces are kept separately for every event.</EventChoice>
        ))}
      {adding && eventId && <AddParticipant eventId={eventId} onClose={() => setAdding(false)} />}
    </>
  );
}

function PeopleMenu({ eventId }: { eventId: string }) {
  const regroup = useAction(() => post(url("/api/people/regroup", { event_id: eventId })), {
    onSuccess: () => toast.good("Grouping started. Your own corrections are kept."),
  });
  return (
    <Menu align="end" entries={[{ label: "Group all faces again", icon: <RefreshCw />, run: () => regroup.mutate() }]}>
      <button
        type="button"
        aria-label="More actions"
        className="grid size-8 place-items-center rounded-md text-ink-2 hover:bg-hover hover:text-ink"
      >
        <MoreHorizontal className="size-4" />
      </button>
    </Menu>
  );
}

// -- people found in the pictures ----------------------------------------------------------------

const STATES: { value: PersonState; label: string }[] = [
  { value: "anonymous", label: "Shown" },
  { value: "hidden", label: "Hidden" },
  { value: "opted_out", label: "Opted out" },
];
const PAGE = 100;

function Clusters({ event }: { event: MemEvent }) {
  const [state, setState] = useState<PersonState>("anonymous");
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const navigate = useNavigate();
  const { data: models } = useModels();
  const installed = models?.find((m) => m.key === "faces")?.installed;
  const { data, isPending, hasNextPage, fetchNextPage } = useInfiniteQuery({
    queryKey: ["people", event.id, state],
    queryFn: ({ pageParam }) =>
      get<{ total: number; people: Person[]; unassigned_faces: number; counts: Partial<Record<PersonState, number>> }>(
        "/api/people",
        { event_id: event.id, state, offset: pageParam, limit: PAGE },
      ),
    initialPageParam: 0,
    getNextPageParam: (last, pages) => (last.people.length === PAGE ? pages.length * PAGE : null),
  });
  const people = data?.pages.flatMap((p) => p.people) ?? [];
  const counts = data?.pages[0]?.counts ?? {};
  const merge = useAction(
    () => {
      const ids = [...selected];
      // The person that is already linked to a participant stays; otherwise the one with the most pictures.
      const target =
        people.find((p) => selected.has(p.id) && p.participant_id) ?? people.find((p) => selected.has(p.id));
      return post("/api/people/merge", { target: target!.id, sources: ids.filter((id) => id !== target!.id) });
    },
    {
      onSuccess: () => {
        toast.good(`Merged ${selected.size} groups into one person.`);
        setSelected(new Set());
      },
    },
  );
  const mark = useAction(
    async (next: PersonState) => {
      for (const id of selected) await post(`/api/people/${id}/state`, { state: next });
    },
    { onSuccess: () => setSelected(new Set()) },
  );

  if (!event.policy.face_matching)
    return (
      <Empty
        icon={<ScanFace />}
        title="Face matching is off for this event"
        action={
          <Link to={`/events/${event.id}?tab=privacy`} className="font-medium text-accent-text hover:underline">
            Open the privacy settings of the event
          </Link>
        }
      >
        When you turn it on, similar faces are grouped here, without names. You can always put items into a gallery by
        hand instead.
      </Empty>
    );
  if (installed === false)
    return (
      <Empty
        icon={<ScanFace />}
        title="The face model is not installed"
        action={
          <Link to="/settings?tab=models" className="font-medium text-accent-text hover:underline">
            Open model settings
          </Link>
        }
      >
        It is downloaded once and works without an internet connection afterwards.
      </Empty>
    );
  const total = Object.values(counts).reduce((sum, n) => sum + n, 0);
  return (
    <PageBody className="max-w-6xl">
      <Suggestions eventId={event.id} />
      <div className="mb-4 flex min-h-8 flex-wrap items-center gap-2">
        <Segmented
          size="sm"
          label="Show"
          value={state}
          onChange={(next) => {
            setState(next);
            setSelected(new Set());
          }}
          options={STATES.map((s) => ({ value: s.value, label: `${s.label} ${format.count(counts[s.value])}` }))}
        />
        <div className="flex-1" />
        {selected.size > 0 && (
          <>
            <span className="text-ink-2">{selected.size} selected</span>
            {selected.size > 1 && (
              <Button size="sm" variant="primary" busy={merge.isPending} onClick={() => merge.mutate()}>
                Merge into one person
              </Button>
            )}
            {state !== "anonymous" && (
              <Button size="sm" onClick={() => mark.mutate("anonymous")}>
                Show again
              </Button>
            )}
            {state !== "hidden" && (
              <Button size="sm" onClick={() => mark.mutate("hidden")}>
                Hide
              </Button>
            )}
            <Button size="sm" variant="ghost" onClick={() => setSelected(new Set())}>
              Clear
            </Button>
          </>
        )}
      </div>
      {isPending ? (
        <Skeleton className="h-64" />
      ) : people.length === 0 ? (
        <Empty icon={<Users />} title={total ? "Nobody here" : "No people found yet"}>
          {state === "opted_out"
            ? "Open a person and choose “Opted out” when someone does not want to appear in shared photos."
            : state === "hidden"
              ? "People you hide, such as passers-by, are listed here."
              : "People appear here after the photos have been analysed."}
        </Empty>
      ) : (
        <ul className="grid grid-cols-[repeat(auto-fill,minmax(8rem,1fr))] gap-x-4 gap-y-5">
          {people.map((p) => {
            const on = selected.has(p.id);
            const toggle = (): void =>
              setSelected((before) => {
                const next = new Set(before);
                if (!next.delete(p.id)) next.add(p.id);
                return next;
              });
            return (
              <li key={p.id} className="group relative">
                <button
                  type="button"
                  className="block w-full text-left"
                  onClick={(e) =>
                    selected.size > 0 || e.ctrlKey || e.metaKey ? toggle() : void navigate(`/people/${p.id}`)
                  }
                >
                  <FaceImage
                    id={p.cover_face_id}
                    className={cx("aspect-square w-full rounded-xl transition-transform", on && "scale-[0.93]")}
                  />
                  <span className="mt-1.5 block truncate font-medium">{p.participant_name ?? "Unnamed person"}</span>
                  <span className="block text-ink-3">{format.plural(p.asset_count, "item")}</span>
                </button>
                <button
                  type="button"
                  aria-label={on ? "Deselect" : "Select"}
                  aria-pressed={on}
                  onClick={toggle}
                  className={cx(
                    "absolute left-2 top-2 grid size-5 place-items-center rounded-full border-2 [&_svg]:size-3 [&_svg]:stroke-[3.5]",
                    on
                      ? "border-accent bg-accent text-accent-ink"
                      : "border-white/90 bg-black/25 text-transparent focus-visible:opacity-100 group-hover:opacity-100",
                    !on && selected.size === 0 && "opacity-0",
                  )}
                >
                  <Check />
                </button>
                {p.proposals > 0 && (
                  <span className="pointer-events-none absolute right-2 top-2 rounded bg-accent px-1.5 text-xs font-semibold leading-5 text-accent-ink">
                    Review
                  </span>
                )}
              </li>
            );
          })}
        </ul>
      )}
      <More active={hasNextPage} load={() => void fetchNextPage()} />
    </PageBody>
  );
}

function Suggestions({ eventId }: { eventId: string }) {
  const { data } = useQuery({
    queryKey: ["people", "suggestions", eventId],
    queryFn: () => get<MergeSuggestion[]>("/api/people/suggestions", { event_id: eventId }),
  });
  const same = useAction((s: MergeSuggestion) => {
    const [target, source] = s.a.asset_count >= s.b.asset_count ? [s.a, s.b] : [s.b, s.a];
    return post("/api/people/merge", { target: target.id, sources: [source.id] });
  });
  const different = useAction((s: MergeSuggestion) => post("/api/people/distinct", { a: s.a.id, b: s.b.id }));
  if (!data?.length) return null;
  return (
    <Section title="Is this the same person?" hint="These groups look alike. Nothing is merged without you.">
      <ul className="flex snap-x gap-3 overflow-x-auto pb-2">
        {data.map((s) => (
          <li key={s.a.id + s.b.id} className="w-60 shrink-0 snap-start rounded-lg border border-line p-3">
            <div className="grid grid-cols-2 gap-2">
              {[s.a, s.b].map((side) => (
                <Link key={side.id} to={`/people/${side.id}`} title={format.plural(side.asset_count, "item")}>
                  <FaceImage id={side.cover_face_id} className="aspect-square w-full" />
                </Link>
              ))}
            </div>
            <div className="mt-3 grid grid-cols-2 gap-2">
              <Button size="sm" disabled={different.isPending} onClick={() => different.mutate(s)}>
                Different
              </Button>
              <Button size="sm" variant="primary" disabled={same.isPending} onClick={() => same.mutate(s)}>
                Same
              </Button>
            </div>
          </li>
        ))}
      </ul>
    </Section>
  );
}

// -- decisions about identities ------------------------------------------------------------------

function ReviewList({ review, eventId }: { review: Review | undefined; eventId: string | null }) {
  if (!review) return <PageBody>{<Skeleton className="h-64" />}</PageBody>;
  if (!review.links.length && !review.items.length)
    return (
      <Empty icon={<Check />} title="Nothing to review">
        When a participant agrees to face matching and adds a photo, the people who look alike are proposed here.
      </Empty>
    );
  return (
    <PageBody className="max-w-4xl">
      {review.links.length > 0 && (
        <Section
          title="Match participants with people"
          hint="Compare the photo the participant added with the people in your pictures. A photo only shows what someone looks like, not who sent it, so ask if you are unsure."
        >
          <Rows>
            {review.links.map((link) => (
              <LinkReview key={link.participant_id + link.cluster_id} link={link} showEvent={!eventId} />
            ))}
          </Rows>
        </Section>
      )}
      {review.items.length > 0 && (
        <Section
          title="Uncertain items"
          hint="Pictures that probably show a participant, but not clearly enough to add them without you."
        >
          <Rows>
            {review.items.map((i) => (
              <div key={i.participant_id} className="flex items-center gap-4 py-2.5">
                <p className="flex-1">
                  <span className="font-medium">{i.display_name}</span>
                  <span className="text-ink-3">
                    {" "}
                    · {format.plural(i.items, "item")}
                    {!eventId && ` · ${i.event_name}`}
                  </span>
                </p>
                <Link
                  to={`/participants/${i.participant_id}?tab=pending`}
                  className="font-medium text-accent-text hover:underline"
                >
                  Check items
                </Link>
              </div>
            ))}
          </Rows>
        </Section>
      )}
    </PageBody>
  );
}

function LinkReview({ link, showEvent }: { link: Review["links"][number]; showEvent: boolean }) {
  const { data } = useQuery({
    queryKey: ["faces", link.cluster_id, "sample"],
    queryFn: () => get<{ faces: FaceItem[] }>(`/api/people/${link.cluster_id}/faces`, { limit: 7 }),
  });
  const decide = useAction((decision: "approve" | "reject") =>
    post("/api/people/links", { participant_id: link.participant_id, cluster_id: link.cluster_id, decision }),
  );
  return (
    <article className="grid gap-4 py-5">
      <div className="flex gap-5">
        <figure className="shrink-0">
          {link.reference_id ? (
            <img
              src={`/references/${link.reference_id}`}
              alt={`Photo added by ${link.display_name}`}
              className="size-32 rounded-lg bg-press object-cover"
            />
          ) : (
            <span className="grid size-32 place-items-center rounded-lg bg-press p-3 text-center text-xs text-ink-3">
              The photo was already deleted
            </span>
          )}
          <figcaption className="mt-1.5 max-w-32 truncate font-medium">{link.display_name}</figcaption>
          <p className="text-xs text-ink-3">added this photo</p>
        </figure>
        <figure className="min-w-0 flex-1">
          <div className="flex h-32 flex-wrap content-start gap-1.5 overflow-hidden">
            {(data?.faces ?? []).map((f) => (
              <FaceImage key={f.id} id={f.id} className="size-[3.8rem]" alt="Face from your pictures" />
            ))}
          </div>
          <figcaption className="mt-1.5 font-medium">
            <Link to={`/people/${link.cluster_id}`} className="hover:text-accent-text hover:underline">
              Person in {format.plural(link.asset_count, "item")}
            </Link>
          </figcaption>
          <p className="text-xs text-ink-3">
            {format.percent(link.similarity)} similar{showEvent && ` · ${link.event_name}`}
          </p>
        </figure>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <p className="min-w-0 flex-1 text-ink-2">
          {link.owner_name
            ? `This person is already matched with ${link.owner_name}.`
            : link.invitation_kind === "individual"
              ? "Joined with a personal invitation."
              : "Joined with the link for everyone, so the name is what they typed themselves."}
        </p>
        <Button icon={<X className="size-4" />} disabled={decide.isPending} onClick={() => decide.mutate("reject")}>
          Not the same person
        </Button>
        <Button
          variant="primary"
          icon={<Check className="size-4" />}
          disabled={decide.isPending || Boolean(link.owner_name)}
          onClick={() => decide.mutate("approve")}
        >
          Same person, open the gallery
        </Button>
      </div>
    </article>
  );
}

// -- participants --------------------------------------------------------------------------------

export const matchText = (p: Participant): string => {
  if (p.status === "pending") return "Wants to join";
  if (p.status === "blocked") return "Blocked";
  if (p.registration === "undecided") return "Has not finished joining";
  if (p.registration === "manual") return "Without face matching";
  return {
    none: "No photo added yet",
    waiting: "Matching is running",
    review: "Match waits for you",
    linked: "Matched",
    no_match: "Not found in the pictures",
  }[p.match_state];
};

function Participants({ list, event }: { list: Participant[] | undefined; event: MemEvent | null }) {
  const status = useAction(({ id, status }: { id: string; status: "active" | "blocked" }) =>
    post(`/api/participants/${id}/status`, { status }),
  );
  if (!list) return <PageBody>{<Skeleton className="h-64" />}</PageBody>;
  if (!list.length)
    return (
      <Empty
        icon={<UserPlus />}
        title="No participants yet"
        action={
          event && (
            <Link to={`/events/${event.id}?tab=invitations`} className="font-medium text-accent-text hover:underline">
              Create an invitation
            </Link>
          )
        }
      >
        People appear here when they open an invitation link and enter their name.
      </Empty>
    );
  const waiting = list.filter((p) => p.status === "pending");
  return (
    <PageBody>
      {waiting.length > 0 && (
        <Section title="Waiting to be let in" hint="They have the link, but see nothing until you approve them.">
          <Rows>
            {waiting.map((p) => (
              <div key={p.id} className="flex items-center gap-3 py-2.5">
                <div className="min-w-0 flex-1">
                  <Link to={`/participants/${p.id}`} className="font-medium hover:text-accent-text">
                    {p.display_name}
                  </Link>
                  <p className="text-ink-3">
                    {format.ago(p.created_at)}
                    {p.invitation_kind === "event" ? " · link for everyone" : " · personal invitation"}
                    {!event && ` · ${p.event_name}`}
                  </p>
                </div>
                <Button size="sm" onClick={() => status.mutate({ id: p.id, status: "blocked" })}>
                  Decline
                </Button>
                <Button size="sm" variant="primary" onClick={() => status.mutate({ id: p.id, status: "active" })}>
                  Let in
                </Button>
              </div>
            ))}
          </Rows>
        </Section>
      )}
      <table className="w-full table-fixed text-left">
        <thead className="text-ink-3">
          <tr className="border-b border-line [&>th]:h-8 [&>th]:pr-3 [&>th]:font-medium">
            <th className="w-[34%]">Name</th>
            <th>Face matching</th>
            <th className="w-24 text-right">Personal</th>
            <th className="w-24 text-right">Uploaded</th>
            <th className="w-32 text-right">Last visit</th>
          </tr>
        </thead>
        <tbody>
          {list
            .filter((p) => p.status !== "pending")
            .map((p) => (
              <tr key={p.id} className="border-b border-line [&>td]:h-13 [&>td]:pr-3">
                <td>
                  <Link to={`/participants/${p.id}`} className="group flex items-center gap-3">
                    <FaceImage id={p.cover_face_id} className="size-9" />
                    <span className="min-w-0">
                      <span className="block truncate font-medium group-hover:text-accent-text">{p.display_name}</span>
                      {!event && <span className="block truncate text-xs text-ink-3">{p.event_name}</span>}
                    </span>
                  </Link>
                </td>
                <td className="truncate text-ink-2">
                  {p.status === "blocked" ? <Badge tone="bad">Blocked</Badge> : matchText(p)}
                </td>
                <td className="text-right tabular-nums">{format.count(p.personal_items)}</td>
                <td className="text-right tabular-nums">{format.count(p.contributed)}</td>
                <td className="text-right text-ink-3">{p.last_seen_at ? format.ago(p.last_seen_at) : "Never"}</td>
              </tr>
            ))}
        </tbody>
      </table>
    </PageBody>
  );
}

function AddParticipant({ eventId, onClose }: { eventId: string; onClose: () => void }) {
  const [name, setName] = useState("");
  const navigate = useNavigate();
  const add = useAction(() => post<{ id: string }>(`/api/events/${eventId}/participants`, { name }), {
    onSuccess: ({ id }) => {
      onClose();
      void navigate(`/participants/${id}`);
    },
  });
  return (
    <Dialog
      title="Add participant"
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" disabled={!name.trim()} busy={add.isPending} onClick={() => add.mutate()}>
            Add
          </Button>
        </>
      }
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) add.mutate();
        }}
      >
        <Field label="Name" hint="For someone whose gallery you prepare yourself. Send them a device link afterwards.">
          {(p) => <Input {...p} autoFocus maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />}
        </Field>
      </form>
    </Dialog>
  );
}

// -- faces that belong to nobody -----------------------------------------------------------------

function Unassigned({ event }: { event: MemEvent }) {
  const { faces, total, isPending, hasNextPage, fetchNextPage } = useFaces(
    `unassigned:${event.id}`,
    "/api/people/unassigned",
    {
      event_id: event.id,
    },
  );
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const clear = { onSuccess: () => setSelected(new Set()) };
  const group = useAction(() => post("/api/people/move-faces", { face_ids: [...selected], target: null }), clear);
  const ignore = useAction(() => post("/api/people/ignore-faces", { face_ids: [...selected] }), clear);
  if (isPending) return <PageBody>{<Skeleton className="h-64" />}</PageBody>;
  if (!total)
    return (
      <Empty icon={<ScanFace />} title="Every face belongs to a group">
        Faces that are too unclear to be grouped would be listed here.
      </Empty>
    );
  return (
    <PageBody className="max-w-6xl">
      <div className="mb-4 flex min-h-8 items-center gap-2">
        <p className="min-w-0 flex-1 text-ink-2">
          {format.plural(total, "face")} that appear only once or are too unclear to be grouped safely.
        </p>
        {selected.size > 0 && (
          <>
            <Button
              size="sm"
              icon={<ShieldOff className="size-3.5" />}
              busy={ignore.isPending}
              onClick={() => ignore.mutate()}
            >
              Ignore
            </Button>
            <Button size="sm" variant="primary" busy={group.isPending} onClick={() => group.mutate()}>
              Make one person from {selected.size}
            </Button>
          </>
        )}
      </div>
      <Note icon={<Info />}>
        Select the faces of one person to put them together. Hold Shift to select several in a row.
      </Note>
      <div className="mt-4">
        <FaceGrid faces={faces} selected={selected} onSelect={setSelected} />
      </div>
      <More active={hasNextPage} load={() => void fetchNextPage()} />
    </PageBody>
  );
}

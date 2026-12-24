import { useQuery } from "@tanstack/react-query";
import { get } from "./api";
import { usePreferences } from "./store";
import type {
  Category,
  Collection,
  Facets,
  Hosting,
  Invitation,
  JobSummary,
  MemEvent,
  ModelPack,
  Overview,
  Participant,
  Review,
  Settings,
  Status,
} from "./types";

export const useStatus = () => useQuery({ queryKey: ["status"], queryFn: () => get<Status>("/api/status") });
export const useSettings = () => useQuery({ queryKey: ["settings"], queryFn: () => get<Settings>("/api/settings") });
export const useEvents = () => useQuery({ queryKey: ["events"], queryFn: () => get<MemEvent[]>("/api/events") });
export const useModels = () => useQuery({ queryKey: ["models"], queryFn: () => get<ModelPack[]>("/api/models") });

/** The event the interface is limited to, or null for all events. */
export function useScope(): { eventId: string | null; event: MemEvent | null; events: MemEvent[] } {
  const chosen = usePreferences((s) => s.eventId);
  const { data: events = [] } = useEvents();
  const event = events.find((e) => e.id === chosen) ?? null;
  return { eventId: event?.id ?? null, event, events };
}

export function useOverview(eventId: string | null) {
  return useQuery({
    queryKey: ["overview", eventId],
    queryFn: () => get<Overview>("/api/overview", { event_id: eventId }),
  });
}

export function useHosting() {
  return useQuery({
    queryKey: ["hosting"],
    queryFn: () => get<Hosting>("/api/hosting"),
    // Traffic is a measurement, not a change, so it is read regularly while sharing.
    refetchInterval: (query) => (query.state.data?.running ? 2000 : false),
  });
}

export function useJobSummary() {
  return useQuery({
    queryKey: ["jobs", "summary"],
    queryFn: () => get<{ summary: JobSummary }>("/api/jobs", { state: "open", limit: 1 }).then((r) => r.summary),
    refetchInterval: (query) => (query.state.data?.running ? 2000 : false),
  });
}

export const useFacets = (eventId: string | null) =>
  useQuery({ queryKey: ["facets", eventId], queryFn: () => get<Facets>("/api/assets/facets", { event_id: eventId }) });

export const useReview = (eventId: string | null) =>
  useQuery({ queryKey: ["review", eventId], queryFn: () => get<Review>("/api/people/review", { event_id: eventId }) });

export const useParticipants = (eventId: string | null) =>
  useQuery({
    queryKey: ["participants", eventId],
    queryFn: () => get<Participant[]>("/api/participants", { event_id: eventId }),
  });

export const useInvitations = (eventId: string) =>
  useQuery({
    queryKey: ["invitations", eventId],
    queryFn: () => get<Invitation[]>(`/api/events/${eventId}/invitations`),
  });

export const useCategories = () =>
  useQuery({ queryKey: ["categories"], queryFn: () => get<Category[]>("/api/categories") });

export const useCollections = (eventId: string | null) =>
  useQuery({
    queryKey: ["collections", eventId],
    queryFn: () => get<Collection[]>("/api/collections", { event_id: eventId }),
  });

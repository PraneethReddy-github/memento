import { format } from "@memento/ui";
import type { AuditEntry } from "./types";

type Detail = Record<string, unknown>;
const items = (d: Detail): string => format.plural(Number(d.items ?? 0), "item");
const text = (value: unknown, missing = ""): string => (typeof value === "string" && value ? value : missing);
const VISIBILITY: Record<string, string> = {
  private: "only you",
  shared: "all participants",
  restricted: "chosen participants",
};

/** One plain sentence per recorded action. The person or “You” is put in front. */
const TEXT: Record<string, (d: Detail) => string> = {
  "event.created": () => "created the event",
  "event.archived": () => "archived the event",
  "event.restored": () => "reopened the event",
  "event.deleted": (d) => `deleted an event with ${items(d)}`,
  "event.exported": (d) => `exported ${items(d)}`,
  "event.policy_changed": (d) =>
    `changed the event’s settings (${((d.fields as string[] | undefined) ?? []).join(", ").replaceAll("_", " ")})`,
  "invitation.created": (d) => `created the invitation ${d.label ? `“${text(d.label)}”` : "link"}`,
  "invitation.revoked": (d) => `revoked the invitation ${d.label ? `“${text(d.label)}”` : "link"}`,
  "participant.joined": () => "joined through an invitation",
  "participant.device_added": () => "added another device",
  "participant.added": () => "was added by you",
  "participant.active": () => "was approved",
  "participant.blocked": () => "was blocked",
  "participant.signed_out": (d) => `was signed out on ${format.plural(Number(d.devices ?? 1), "device")}`,
  "participant.deleted": () => "deleted a participant and their details",
  "consent.granted": () => "agreed to face matching",
  "consent.declined": () => "chose a gallery without face matching",
  "consent.withdrawn": (d) => `withdrew consent; ${format.plural(Number(d.faces_erased ?? 0), "face profile")} erased`,
  "reference.added": (d) => `added a reference photo (${d.source === "camera" ? "camera" : "upload"})`,
  "match.confirmed": () => "was matched to a person",
  "match.rejected": () => "had a proposed match declined",
  "match.unlinked": () => "was separated from a person",
  "match.linked_by_policy": () => "was matched automatically through a personal invitation",
  "gallery.items_approved": (d) => `received ${items(d)} in the gallery`,
  "gallery.items_rejected": (d) => `had ${items(d)} removed from the gallery`,
  "people.merged": (d) => `merged ${format.plural(Number(d.groups ?? 2), "group")} of faces`,
  "people.faces_moved": (d) => `moved ${format.plural(Number(d.faces ?? 0), "face")} to another person`,
  "people.opted_out": () => "marked a person as opted out",
  "people.visibility_changed": () => "changed how a person is shown",
  "biometrics.deleted": (d) => `deleted ${format.plural(Number(d.faces ?? 0), "face profile")}: ${text(d.reason, "")}`,
  "contribution.received": (d) => `uploaded ${text(d.name, "a file")}`,
  "contribution.approved": (d) => `accepted ${items(d)} uploaded by participants`,
  "contribution.rejected": (d) => `declined ${items(d)} uploaded by participants`,
  "download.requested": (d) => `requested a download of ${items(d)}`,
  "media.visibility_changed": (d) => `changed who may see ${items(d)}`,
  "media.deleted": (d) => `deleted ${items(d)} permanently`,
  "collection.visibility_changed": (d) =>
    `made “${text(d.name)}” visible to ${VISIBILITY[text(d.visibility)] ?? text(d.visibility)}`,
  "collection.items_shared": (d) => `added ${items(d)} to the shared collection “${text(d.name)}”`,
  "collection.deleted": (d) => `deleted the collection “${text(d.name)}”`,
  "hosting.started": (d) =>
    `started sharing (${{ lan: "local network", tunnel: "Cloudflare Tunnel", custom: "own domain" }[text(d.mode)] ?? ""})`,
  "hosting.stopped": () => "stopped sharing",
  "hosting.tunnel_token_changed": () => "changed the tunnel token",
  "hosting.cloudflared_installed": () => "installed cloudflared",
  "backup.created": () => "created a backup",
  "backup.restore_staged": () => "prepared a backup to be restored",
  "models.installed": (d) => `installed the ${text(d.pack)} model`,
};

const ABOUT_PARTICIPANT = /^(match|gallery|participant\.(added|active|blocked|signed_out))/;

export function describe(entry: AuditEntry): { who: string; what: string } {
  const what = TEXT[entry.action]?.(entry.detail) ?? entry.action.replaceAll(/[._]/g, " ");
  // Decisions about a participant read better with the participant as the subject.
  if (entry.actor_name && (entry.actor === "participant" || ABOUT_PARTICIPANT.test(entry.action)))
    return { who: entry.actor_name, what };
  if (entry.actor === "participant") return { who: "A participant", what };
  return { who: entry.actor === "host" ? "You" : "Memento", what };
}

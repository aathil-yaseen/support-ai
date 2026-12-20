import type { Schemas } from "@/lib/api/client";

export type TicketStatus = Schemas["TicketStatus"];
export type TicketPriority = Schemas["TicketPriority"];

export const STATUS_LABELS: Record<TicketStatus, string> = {
  OPEN: "Open",
  IN_PROGRESS: "In progress",
  WAITING_FOR_CUSTOMER: "Waiting for customer",
  RESOLVED: "Resolved",
  CLOSED: "Closed",
};

export const PRIORITY_LABELS: Record<TicketPriority, string> = {
  LOW: "Low",
  MEDIUM: "Medium",
  HIGH: "High",
  CRITICAL: "Critical",
};

/** One blue ramp, light to dark, so priority reads as magnitude in charts. */
export const PRIORITY_COLORS: Record<TicketPriority, string> = {
  LOW: "#bfdbfe",
  MEDIUM: "#60a5fa",
  HIGH: "#2563eb",
  CRITICAL: "#1e3a8a",
};

export const PRIORITIES: TicketPriority[] = ["LOW", "MEDIUM", "HIGH", "CRITICAL"];
export const ACTIVE_STATUSES: TicketStatus[] = ["OPEN", "IN_PROGRESS", "WAITING_FOR_CUSTOMER"];

/** Mirrors the API's state machine (the API enforces it). */
export const TRANSITIONS: Record<TicketStatus, TicketStatus[]> = {
  OPEN: ["IN_PROGRESS", "WAITING_FOR_CUSTOMER", "RESOLVED"],
  IN_PROGRESS: ["WAITING_FOR_CUSTOMER", "RESOLVED"],
  WAITING_FOR_CUSTOMER: ["IN_PROGRESS", "RESOLVED"],
  RESOLVED: ["IN_PROGRESS", "CLOSED"],
  CLOSED: [],
};

export const STATUS_STYLES: Record<TicketStatus, string> = {
  OPEN: "bg-sky-500/12 text-sky-700 dark:text-sky-300",
  IN_PROGRESS: "bg-primary/12 text-primary",
  WAITING_FOR_CUSTOMER: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
  RESOLVED: "bg-muted text-muted-foreground",
  CLOSED: "bg-muted text-muted-foreground",
};

export const PRIORITY_STYLES: Record<TicketPriority, string> = {
  LOW: "text-muted-foreground",
  MEDIUM: "text-foreground",
  HIGH: "text-orange-600 dark:text-orange-400",
  CRITICAL: "text-destructive font-semibold",
};

export function customerName(c: { name?: string | null; email?: string | null }) {
  return c.name || c.email || "Unknown customer";
}

const UNITS: [Intl.RelativeTimeFormatUnit, number][] = [
  ["year", 31_536_000],
  ["month", 2_592_000],
  ["week", 604_800],
  ["day", 86_400],
  ["hour", 3_600],
  ["minute", 60],
];

export function timeAgo(iso: string, now = Date.now()) {
  const seconds = Math.round((new Date(iso).getTime() - now) / 1000);
  const format = new Intl.RelativeTimeFormat(undefined, { numeric: "auto", style: "short" });
  for (const [unit, size] of UNITS) {
    if (Math.abs(seconds) >= size) return format.format(Math.round(seconds / size), unit);
  }
  return "just now";
}

export function fileSize(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

type Event = Schemas["EventOut"];
type Ref = { id: string; name?: string | null } | null | undefined;

/** One-line description of a timeline event. */
export function describeEvent(event: Event): string {
  const d = event.data as Record<string, unknown>;
  switch (event.type) {
    case "created":
      return "opened the ticket";
    case "status_changed": {
      const change = `${STATUS_LABELS[d.from as TicketStatus] ?? d.from} to ${
        STATUS_LABELS[d.to as TicketStatus] ?? d.to
      }`;
      if (d.reason === "reopened") return `reopened the ticket by replying (${change})`;
      if (d.reason === "auto") return `closed the ticket automatically (${change})`;
      return `changed status from ${change}`;
    }
    case "priority_changed":
      return `changed priority from ${PRIORITY_LABELS[d.from as TicketPriority] ?? d.from} to ${
        PRIORITY_LABELS[d.to as TicketPriority] ?? d.to
      }`;
    case "assigned": {
      const to = d.to as Ref;
      if (!to) return "removed the assignee";
      return `assigned to ${to.name ?? "a member"}${d.reason === "auto" ? " (auto-routing)" : ""}`;
    }
    case "tagged": {
      const added = (d.added as string[]) ?? [];
      const removed = (d.removed as string[]) ?? [];
      return [
        added.length ? `added ${added.join(", ")}` : "",
        removed.length ? `removed ${removed.join(", ")}` : "",
      ]
        .filter(Boolean)
        .join(" and ")
        .replace(/^/, "tags: ");
    }
    case "sla_breached":
      return d.kind === "first_response"
        ? "recorded a missed first-response target"
        : "recorded a missed resolution target";
    case "csat_received":
      return `rated the support ${d.score}/5`;
    default:
      return event.type.replaceAll("_", " ");
  }
}

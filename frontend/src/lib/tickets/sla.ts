import { useEffect, useState } from "react";

import type { Schemas } from "@/lib/api/client";

type Ticket = Pick<
  Schemas["TicketOut"],
  "sla" | "status" | "created_at" | "first_responded_at" | "resolved_at"
>;

export type SlaTone = "breached" | "risk" | "ok";

/** The current time, updated every `intervalMs` so countdowns stay fresh. */
export function useNow(intervalMs = 30_000) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), intervalMs);
    return () => clearInterval(id);
  }, [intervalMs]);
  return now;
}

export function duration(ms: number) {
  const minutes = Math.max(1, Math.round(Math.abs(ms) / 60_000));
  if (minutes < 60) return `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return minutes % 60 && hours < 10 ? `${hours}h ${minutes % 60}m` : `${hours}h`;
  const days = Math.floor(hours / 24);
  return hours % 24 ? `${days}d ${hours % 24}h` : `${days}d`;
}

const ACTIVE = new Set(["OPEN", "IN_PROGRESS", "WAITING_FOR_CUSTOMER"]);

/** At risk once less than a quarter of the target time is left (same rule as the API). */
function tone(dueIso: string, createdIso: string, now: number): SlaTone {
  const due = Date.parse(dueIso);
  if (due <= now) return "breached";
  return (due - now) * 4 <= due - Date.parse(createdIso) ? "risk" : "ok";
}

/** A one-line summary for lists: what is due next, or that a target was missed. */
export function slaSummary(t: Ticket, now: number): { label: string; tone: SlaTone } | null {
  if (!ACTIVE.has(t.status)) return null;
  const { sla } = t;
  if (sla.first_response_breached_at || sla.resolution_breached_at) {
    return { label: "SLA missed", tone: "breached" };
  }
  if (sla.paused || !sla.next_due_at) return null;
  const isReply = sla.next_due_at === sla.first_response_due_at && !t.first_responded_at;
  const left = Date.parse(sla.next_due_at) - now;
  const kind = tone(sla.next_due_at, t.created_at, now);
  if (kind === "breached") return { label: "Overdue", tone: "breached" };
  return { label: `${isReply ? "Reply" : "Resolve"} in ${duration(left)}`, tone: kind };
}

export interface SlaTarget {
  label: string;
  state: string;
  tone: SlaTone | "met" | "paused" | "none";
}

/** Both targets, for the ticket sidebar. */
export function slaTargets(t: Ticket, now: number): SlaTarget[] {
  const { sla } = t;
  const target = (
    label: string,
    due: string | null,
    breachedAt: string | null,
    metAt: string | null,
  ): SlaTarget => {
    if (!due) return { label, state: "No target", tone: "none" };
    if (metAt) {
      const late = Date.parse(metAt) > Date.parse(due);
      return { label, state: late ? "Met late" : "Met", tone: late ? "breached" : "met" };
    }
    if (breachedAt) {
      return {
        label,
        state: `Missed ${duration(now - Date.parse(breachedAt))} ago`,
        tone: "breached",
      };
    }
    if (!ACTIVE.has(t.status)) return { label, state: "Stopped", tone: "none" };
    if (sla.paused) return { label, state: "Paused while waiting", tone: "paused" };
    const left = Date.parse(due) - now;
    const kind = tone(due, t.created_at, now);
    return {
      label,
      state: left > 0 ? `Due in ${duration(left)}` : `Overdue by ${duration(left)}`,
      tone: kind,
    };
  };
  return [
    target(
      "First response",
      sla.first_response_due_at,
      sla.first_response_breached_at,
      t.first_responded_at,
    ),
    target("Resolution", sla.resolution_due_at, sla.resolution_breached_at, t.resolved_at),
  ];
}

export const SLA_TONE_STYLES: Record<SlaTarget["tone"], string> = {
  breached: "bg-destructive/12 text-destructive",
  risk: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
  ok: "bg-muted text-muted-foreground",
  met: "bg-emerald-500/12 text-emerald-700 dark:text-emerald-300",
  paused: "bg-muted text-muted-foreground",
  none: "bg-muted text-muted-foreground",
};

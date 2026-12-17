"use client";

import { useInfiniteQuery, useQuery } from "@tanstack/react-query";

import { useAuth } from "@/lib/auth/auth-provider";

import { ApiError, api, call, type Schemas } from "./client";

// Query keys include the organization so switching workspace never shows stale tenant data.
export function useOrgKey() {
  return useAuth().me?.organization.id ?? "none";
}

export function useOrganization() {
  const org = useOrgKey();
  return useQuery({
    queryKey: [org, "organization"],
    queryFn: () => call(api.GET("/api/v1/org")),
  });
}

export function useMembers() {
  const org = useOrgKey();
  return useQuery({
    queryKey: [org, "members"],
    queryFn: () => call(api.GET("/api/v1/org/members")),
  });
}

export function useInvitations(enabled: boolean) {
  const org = useOrgKey();
  return useQuery({
    queryKey: [org, "invitations"],
    queryFn: () => call(api.GET("/api/v1/org/invitations")),
    enabled,
  });
}

// --- Tickets -------------------------------------------------------------------------------------

export type TicketView =
  "mine" | "unassigned" | "active" | "at_risk" | "breached" | "waiting" | "done" | "all";

const ACTIVE = ["OPEN", "IN_PROGRESS", "WAITING_FOR_CUSTOMER"] as const;

const VIEW_FILTERS: Record<
  TicketView,
  { status?: Schemas["TicketStatus"][]; assignee?: string; sla?: "at_risk" | "breached" }
> = {
  mine: { status: [...ACTIVE], assignee: "me" },
  unassigned: { status: [...ACTIVE], assignee: "unassigned" },
  active: { status: [...ACTIVE] },
  at_risk: { sla: "at_risk" },
  breached: { status: [...ACTIVE], sla: "breached" },
  waiting: { status: ["WAITING_FOR_CUSTOMER"] },
  done: { status: ["RESOLVED", "CLOSED"] },
  all: {},
};

export function useTickets(view: TicketView, q: string) {
  const org = useOrgKey();
  return useInfiniteQuery({
    queryKey: [org, "tickets", view, q],
    initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam }) =>
      call(
        api.GET("/api/v1/tickets", {
          params: {
            query: { ...VIEW_FILTERS[view], q: q || undefined, cursor: pageParam, limit: 25 },
          },
        }),
      ),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
}

export function useTicketCounts() {
  const org = useOrgKey();
  return useQuery({
    queryKey: [org, "ticket-counts"],
    queryFn: () => call(api.GET("/api/v1/tickets/counts")),
  });
}

export function useTicketByNumber(number: number) {
  const org = useOrgKey();
  return useQuery({
    queryKey: [org, "ticket", number],
    queryFn: () =>
      call(api.GET("/api/v1/tickets/by-number/{number}", { params: { path: { number } } })),
    enabled: Number.isInteger(number) && number > 0,
    retry: (count, error) => !(error instanceof ApiError && error.status === 404) && count < 2,
  });
}

export function useTicketMessages(ticketId: string | undefined) {
  const org = useOrgKey();
  return useQuery({
    queryKey: [org, "ticket-messages", ticketId],
    queryFn: () =>
      call(
        api.GET("/api/v1/tickets/{ticket_id}/messages", {
          params: { path: { ticket_id: ticketId! } },
        }),
      ),
    enabled: !!ticketId,
  });
}

export function useTicketEvents(ticketId: string | undefined) {
  const org = useOrgKey();
  return useQuery({
    queryKey: [org, "ticket-events", ticketId],
    queryFn: () =>
      call(
        api.GET("/api/v1/tickets/{ticket_id}/events", {
          params: { path: { ticket_id: ticketId! } },
        }),
      ),
    enabled: !!ticketId,
  });
}

export function useCustomer(customerId: string | undefined) {
  const org = useOrgKey();
  return useQuery({
    queryKey: [org, "customer", customerId],
    queryFn: () =>
      call(
        api.GET("/api/v1/customers/{customer_id}", {
          params: { path: { customer_id: customerId! } },
        }),
      ),
    enabled: !!customerId,
  });
}

export function useSlaPolicies() {
  const org = useOrgKey();
  return useQuery({
    queryKey: [org, "sla-policies"],
    queryFn: () => call(api.GET("/api/v1/sla-policies")),
  });
}

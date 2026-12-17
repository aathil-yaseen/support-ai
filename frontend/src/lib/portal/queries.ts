"use client";

import { useInfiniteQuery, useQuery } from "@tanstack/react-query";

import { call } from "@/lib/api/client";

import { usePortal } from "./portal-provider";

// Customer data is keyed under ["portal", slug, "me", ...] and dropped on sign-in/out.
export function usePortalKey(...rest: unknown[]) {
  const { slug } = usePortal();
  return ["portal", slug, "me", ...rest];
}

export function useMyTickets() {
  const { client, slug, status } = usePortal();
  return useInfiniteQuery({
    queryKey: usePortalKey("tickets"),
    queryFn: ({ pageParam }) =>
      call(
        client.api.GET("/api/v1/portal/{org_slug}/tickets", {
          params: { path: { org_slug: slug }, query: { limit: 20, cursor: pageParam } },
        }),
      ),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    enabled: status === "authenticated",
  });
}

export function useMyTicket(number: number) {
  const { client, slug, status } = usePortal();
  return useQuery({
    queryKey: usePortalKey("ticket", number),
    queryFn: () =>
      call(
        client.api.GET("/api/v1/portal/{org_slug}/tickets/{number}", {
          params: { path: { org_slug: slug, number } },
        }),
      ),
    enabled: status === "authenticated" && Number.isInteger(number) && number > 0,
  });
}

export function useMyTicketMessages(number: number) {
  const { client, slug, status } = usePortal();
  return useQuery({
    queryKey: usePortalKey("messages", number),
    queryFn: () =>
      call(
        client.api.GET("/api/v1/portal/{org_slug}/tickets/{number}/messages", {
          params: { path: { org_slug: slug, number } },
        }),
      ),
    enabled: status === "authenticated" && Number.isInteger(number) && number > 0,
  });
}

"use client";

import { useQueryClient } from "@tanstack/react-query";

import { call } from "@/lib/api/client";
import { usePortal } from "@/lib/portal/portal-provider";
import { useLiveSocket } from "@/lib/realtime/use-live-socket";

/** Refresh the customer's requests when an agent replies or changes a status. */
export function PortalLiveUpdates() {
  const { client, slug } = usePortal();
  const queryClient = useQueryClient();
  useLiveSocket({
    enabled: true,
    getTicket: async () =>
      (
        await call(
          client.api.POST("/api/v1/portal/{org_slug}/realtime/ticket", {
            params: { path: { org_slug: slug } },
          }),
        )
      ).ticket,
    onEvent: (event) => {
      const number = event.data.number;
      void queryClient.invalidateQueries({ queryKey: ["portal", slug, "me", "tickets"] });
      if (typeof number === "number") {
        void queryClient.invalidateQueries({ queryKey: ["portal", slug, "me", "ticket", number] });
        void queryClient.invalidateQueries({
          queryKey: ["portal", slug, "me", "messages", number],
        });
      }
    },
  });
  return null;
}

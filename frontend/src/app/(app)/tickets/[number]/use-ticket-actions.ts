"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { api, call, errorMessage, type Schemas } from "@/lib/api/client";
import { useOrgKey } from "@/lib/api/queries";

/** Refresh everything a ticket change can affect. */
export function useTicketInvalidation(ticketId: string) {
  const queryClient = useQueryClient();
  const org = useOrgKey();
  return () =>
    Promise.all(
      [
        [org, "ticket"],
        [org, "tickets"],
        [org, "ticket-counts"],
        [org, "ticket-messages", ticketId],
        [org, "ticket-events", ticketId],
      ].map((queryKey) => queryClient.invalidateQueries({ queryKey })),
    );
}

export function useUpdateTicket(ticketId: string) {
  const invalidate = useTicketInvalidation(ticketId);
  const queryClient = useQueryClient();
  const org = useOrgKey();
  return useMutation({
    mutationFn: (body: Schemas["UpdateTicketRequest"]) =>
      call(
        api.PATCH("/api/v1/tickets/{ticket_id}", {
          params: { path: { ticket_id: ticketId } },
          body,
        }),
      ),
    onSuccess: (ticket) => {
      // Show the saved state at once, so a quick follow-up edit starts from it.
      queryClient.setQueryData([org, "ticket", ticket.number], ticket);
      void invalidate();
    },
    onError: (error) => {
      toast.error(errorMessage(error));
      void invalidate();
    },
  });
}

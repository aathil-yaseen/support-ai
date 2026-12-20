"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { toast } from "sonner";

import { api, call } from "@/lib/api/client";
import { useAuth } from "@/lib/auth/auth-provider";
import { type LiveEvent, useLiveSocket } from "@/lib/realtime/use-live-socket";

/**
 * Staff live updates: refetch the inbox and open ticket when anything changes in the workspace,
 * and tell the user about new tickets, assignments to them and missed SLA targets.
 */
export function LiveUpdates() {
  const { me } = useAuth();
  const queryClient = useQueryClient();
  const router = useRouter();
  const org = me?.organization.id ?? "none";

  function onEvent(event: LiveEvent) {
    if (event.type === "knowledge.source_status") {
      void queryClient.invalidateQueries({ queryKey: [org, "knowledge"] });
      return;
    }
    const { id, number, by } = event.data;
    void queryClient.invalidateQueries({ queryKey: [org, "tickets"] });
    void queryClient.invalidateQueries({ queryKey: [org, "ticket-counts"] });
    if (typeof number === "number") {
      void queryClient.invalidateQueries({ queryKey: [org, "ticket", number] });
    }
    if (typeof id === "string") {
      void queryClient.invalidateQueries({ queryKey: [org, "ticket-messages", id] });
      void queryClient.invalidateQueries({ queryKey: [org, "ticket-events", id] });
      void queryClient.invalidateQueries({ queryKey: [org, "ticket-ai", id] });
      void queryClient.invalidateQueries({ queryKey: [org, "ticket-similar", id] });
    }

    if (by && by === me?.membership_id) return; // the user's own change
    const open = { label: "Open", onClick: () => router.push(`/tickets/${number}`) };
    if (event.type === "ticket.created") {
      toast(`New ticket #${number}`, {
        description: String(event.data.subject ?? ""),
        action: open,
      });
    } else if (event.type === "ticket.assigned" && event.data.assignee_id === me?.membership_id) {
      toast(`Ticket #${number} was assigned to you`, { action: open });
    } else if (event.type === "sla.breached") {
      toast.warning(`Ticket #${number} missed its SLA target`, {
        description:
          event.data.kind === "first_response"
            ? "No first reply in time."
            : "Not resolved in time.",
        action: open,
      });
    }
  }

  useLiveSocket({
    enabled: !!me,
    getTicket: async () => (await call(api.POST("/api/v1/realtime/ticket"))).ticket,
    onEvent,
  });
  return null;
}

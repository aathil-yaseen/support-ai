"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, call, type Schemas } from "@/lib/api/client";
import { useOrgKey } from "@/lib/api/queries";

export type TicketAi = Schemas["TicketAiOut"];
export type Draft = Schemas["DraftOut"];

export function useTicketAi(ticketId: string) {
  const org = useOrgKey();
  return useQuery({
    queryKey: [org, "ticket-ai", ticketId],
    queryFn: () =>
      call(
        api.GET("/api/v1/tickets/{ticket_id}/ai", { params: { path: { ticket_id: ticketId } } }),
      ),
  });
}

export function useSimilarTickets(ticketId: string) {
  const org = useOrgKey();
  return useQuery({
    queryKey: [org, "ticket-similar", ticketId],
    queryFn: () =>
      call(
        api.GET("/api/v1/tickets/{ticket_id}/ai/similar", {
          params: { path: { ticket_id: ticketId } },
        }),
      ),
  });
}

export function useSummarize(ticketId: string) {
  const queryClient = useQueryClient();
  const org = useOrgKey();
  return useMutation({
    mutationFn: () =>
      call(
        api.POST("/api/v1/tickets/{ticket_id}/ai/summary", {
          params: { path: { ticket_id: ticketId } },
        }),
      ),
    onSuccess: (summary) =>
      queryClient.setQueryData<TicketAi>([org, "ticket-ai", ticketId], (old) =>
        old ? { ...old, summary } : old,
      ),
  });
}

export function useRetriage(ticketId: string) {
  const queryClient = useQueryClient();
  const org = useOrgKey();
  return useMutation({
    mutationFn: () =>
      call(
        api.POST("/api/v1/tickets/{ticket_id}/ai/triage", {
          params: { path: { ticket_id: ticketId } },
        }),
      ),
    onSuccess: (ai) => {
      queryClient.setQueryData([org, "ticket-ai", ticketId], ai);
      void queryClient.invalidateQueries({ queryKey: [org, "ticket"] });
      void queryClient.invalidateQueries({ queryKey: [org, "ticket-events", ticketId] });
    },
  });
}

export function useDraftReply(ticketId: string) {
  return useMutation({
    mutationFn: (instruction: string) =>
      call(
        api.POST("/api/v1/tickets/{ticket_id}/ai/draft", {
          params: { path: { ticket_id: ticketId } },
          body: { instruction: instruction.trim() || null },
        }),
      ),
  });
}

export const SENTIMENT_LABELS: Record<string, string> = {
  NEGATIVE: "Unhappy",
  NEUTRAL: "Neutral",
  POSITIVE: "Happy",
};

export const SIGNAL_LABELS: Record<string, string> = {
  outage: "Outage",
  security: "Security",
  legal: "Legal",
  payment_failure: "Payment failure",
  data_loss: "Data loss",
  churn_risk: "May leave",
};

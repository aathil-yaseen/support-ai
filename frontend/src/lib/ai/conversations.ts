"use client";

import { useQuery } from "@tanstack/react-query";

import { api, call, type Schemas } from "@/lib/api/client";
import { useOrgKey } from "@/lib/api/queries";

export type ConversationStatus = Schemas["ConversationSummaryOut"]["status"];

export const CONVERSATION_STATUS: Record<ConversationStatus, { label: string; className: string }> =
  {
    ACTIVE: { label: "Active", className: "bg-sky-500/12 text-sky-700 dark:text-sky-300" },
    HANDED_OFF: {
      label: "Handed to a person",
      className: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
    },
    CLOSED: {
      label: "Answered by AI",
      className: "bg-emerald-500/12 text-emerald-700 dark:text-emerald-300",
    },
  };

export function useConversations(status: ConversationStatus | null) {
  const org = useOrgKey();
  return useQuery({
    queryKey: [org, "conversations", status],
    queryFn: () =>
      call(api.GET("/api/v1/conversations", { params: { query: { status, limit: 100 } } })),
  });
}

export function useConversation(id: string) {
  const org = useOrgKey();
  return useQuery({
    queryKey: [org, "conversation", id],
    queryFn: () =>
      call(
        api.GET("/api/v1/conversations/{conversation_id}", {
          params: { path: { conversation_id: id } },
        }),
      ),
  });
}

export function useAiUsage(days: number, enabled: boolean) {
  const org = useOrgKey();
  return useQuery({
    queryKey: [org, "ai-usage", days],
    queryFn: () => call(api.GET("/api/v1/ai/usage", { params: { query: { days } } })),
    enabled,
  });
}

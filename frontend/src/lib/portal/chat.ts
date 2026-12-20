"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { call, type Schemas } from "@/lib/api/client";

import { usePortal } from "./portal-provider";
import { usePortalKey } from "./queries";

export type Conversation = Schemas["ConversationOut"];
export type ChatMessage = Schemas["ChatMessageOut"];

export function useMyConversations() {
  const { client, slug, status } = usePortal();
  return useQuery({
    queryKey: usePortalKey("conversations"),
    queryFn: () =>
      call(
        client.api.GET("/api/v1/portal/{org_slug}/conversations", {
          params: { path: { org_slug: slug } },
        }),
      ),
    enabled: status === "authenticated",
  });
}

/** Keep the conversation list in step with the server's latest copy of one chat. */
function useStoreConversation() {
  const queryClient = useQueryClient();
  const key = usePortalKey("conversations");
  const ticketsKey = usePortalKey("tickets");
  return (conversation: Conversation) => {
    queryClient.setQueryData<Conversation[]>(key, (old) => [
      conversation,
      ...(old ?? []).filter((c) => c.id !== conversation.id),
    ]);
    if (conversation.ticket_number) void queryClient.invalidateQueries({ queryKey: ticketsKey });
  };
}

export function useStartChat() {
  const { client, slug } = usePortal();
  const store = useStoreConversation();
  return useMutation({
    mutationFn: () =>
      call(
        client.api.POST("/api/v1/portal/{org_slug}/conversations", {
          params: { path: { org_slug: slug } },
        }),
      ),
    onSuccess: store,
  });
}

export function useSendChat(conversationId: string) {
  const { client, slug } = usePortal();
  const store = useStoreConversation();
  return useMutation({
    mutationFn: (text: string) =>
      call(
        client.api.POST("/api/v1/portal/{org_slug}/conversations/{conversation_id}/messages", {
          params: { path: { org_slug: slug, conversation_id: conversationId } },
          body: { text },
        }),
      ),
    onSuccess: store,
  });
}

export function useChatAction(conversationId: string, action: "handoff" | "resolved") {
  const { client, slug } = usePortal();
  const store = useStoreConversation();
  return useMutation({
    mutationFn: () =>
      call(
        action === "handoff"
          ? client.api.POST("/api/v1/portal/{org_slug}/conversations/{conversation_id}/handoff", {
              params: { path: { org_slug: slug, conversation_id: conversationId } },
            })
          : client.api.POST("/api/v1/portal/{org_slug}/conversations/{conversation_id}/resolved", {
              params: { path: { org_slug: slug, conversation_id: conversationId } },
            }),
      ),
    onSuccess: store,
  });
}

import type { Metadata } from "next";

import { ConversationList } from "./conversation-list";

// Shown only after the sign-in check in the browser, so it can't be validated for instant
// navigation at build time (Next's documented opt-out for auth-gated segments).
export const instant = false;

export const metadata: Metadata = { title: "AI chats" };

export default function ConversationsPage() {
  return <ConversationList />;
}

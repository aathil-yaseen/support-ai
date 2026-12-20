"use client";

import { MessagesSquare } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { PageHeader } from "@/components/page-header";
import { SimpleSelect } from "@/components/simple-select";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  CONVERSATION_STATUS,
  type ConversationStatus,
  useConversations,
} from "@/lib/ai/conversations";
import { errorMessage } from "@/lib/api/client";
import { timeAgo } from "@/lib/tickets/labels";
import { cn } from "@/lib/utils";

const ALL = "all";
const FILTERS = [
  { value: ALL, label: "All chats" },
  ...Object.entries(CONVERSATION_STATUS).map(([value, s]) => ({ value, label: s.label })),
];

export function ConversationList() {
  const [filter, setFilter] = useState(ALL);
  const list = useConversations(filter === ALL ? null : (filter as ConversationStatus));

  return (
    <>
      <PageHeader
        icon={MessagesSquare}
        title="AI chats"
        description="What customers asked the AI assistant in the portal, and how it went."
        actions={
          <SimpleSelect
            aria-label="Filter chats"
            className="w-52"
            value={filter}
            options={FILTERS}
            onChange={setFilter}
          />
        }
      />
      {list.isPending ? (
        <Skeleton className="h-40 w-full" />
      ) : list.isError ? (
        <p className="text-sm text-destructive">{errorMessage(list.error)}</p>
      ) : list.data.length === 0 ? (
        <Card className="items-center gap-2 py-12 text-center">
          <MessagesSquare className="size-8 text-muted-foreground" aria-hidden />
          <p className="font-medium">No chats yet</p>
          <p className="text-sm text-muted-foreground">
            Chats appear here when customers use the assistant in your portal.
          </p>
        </Card>
      ) : (
        <Card className="gap-0 overflow-hidden p-0">
          <ul className="divide-y">
            {list.data.map((c) => {
              const s = CONVERSATION_STATUS[c.status];
              return (
                <li key={c.id}>
                  <Link
                    href={`/conversations/${c.id}`}
                    className="flex items-center gap-3 px-4 py-3 hover:bg-muted/50"
                  >
                    <div className="min-w-0 flex-1">
                      <p className="truncate font-medium">
                        {c.first_message ?? "(no messages yet)"}
                      </p>
                      <p className="truncate text-xs text-muted-foreground">
                        {c.customer_name || c.customer_email || "Customer"} · {c.message_count}{" "}
                        {c.message_count === 1 ? "message" : "messages"} ·{" "}
                        {timeAgo(c.last_message_at)}
                        {c.ticket_number ? ` · request #${c.ticket_number}` : ""}
                      </p>
                    </div>
                    <span
                      className={cn(
                        "rounded-full px-2 py-0.5 text-xs font-medium whitespace-nowrap",
                        s.className,
                      )}
                    >
                      {s.label}
                    </span>
                  </Link>
                </li>
              );
            })}
          </ul>
        </Card>
      )}
    </>
  );
}

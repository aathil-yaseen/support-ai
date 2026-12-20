"use client";

import { ArrowLeft, Wrench } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { CONVERSATION_STATUS, useConversation } from "@/lib/ai/conversations";
import { ApiError, errorMessage } from "@/lib/api/client";
import { formatDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";

const TOOL_LABELS: Record<string, string> = {
  search_knowledge: "searched the help center",
  list_my_tickets: "listed the customer's requests",
  get_ticket_status: "checked a request",
  escalate_to_human: "handed over to the team",
};

export function ConversationView() {
  const { id } = useParams<{ id: string }>();
  const chat = useConversation(id);

  return (
    <div className="space-y-4">
      <Button
        variant="ghost"
        size="sm"
        className="-ml-2"
        nativeButton={false}
        render={<Link href="/conversations" />}
      >
        <ArrowLeft aria-hidden /> AI chats
      </Button>
      {chat.isPending ? (
        <Skeleton className="h-64 w-full" />
      ) : chat.isError ? (
        chat.error instanceof ApiError && [404, 422].includes(chat.error.status) ? (
          <Alert>
            <AlertDescription>This chat does not exist.</AlertDescription>
          </Alert>
        ) : (
          <Alert variant="destructive">
            <AlertDescription>{errorMessage(chat.error)}</AlertDescription>
          </Alert>
        )
      ) : (
        <>
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <h1 className="text-xl font-semibold tracking-tight">
                Chat with {chat.data.customer_name || chat.data.customer_email || "a customer"}
              </h1>
              <p className="text-sm text-muted-foreground">
                Started {formatDateTime(chat.data.created_at)}
                {chat.data.ticket_number ? (
                  <>
                    {" · "}
                    <Link
                      className="text-primary hover:underline"
                      href={`/tickets/${chat.data.ticket_number}`}
                    >
                      ticket #{chat.data.ticket_number}
                    </Link>
                  </>
                ) : null}
              </p>
            </div>
            <span
              className={cn(
                "rounded-full px-2.5 py-1 text-xs font-medium",
                CONVERSATION_STATUS[chat.data.status].className,
              )}
            >
              {CONVERSATION_STATUS[chat.data.status].label}
            </span>
          </div>
          <Card className="gap-4 p-4">
            {chat.data.messages.length === 0 ? (
              <p className="text-sm text-muted-foreground">No messages.</p>
            ) : null}
            {chat.data.messages.map((m) => (
              <div key={m.id} className="space-y-1">
                <p className="text-xs font-medium text-muted-foreground">
                  {m.role === "USER" ? "Customer" : "AI assistant"} · {formatDateTime(m.created_at)}
                </p>
                {m.tools_used.length ? (
                  <p className="flex items-center gap-1 text-xs text-muted-foreground">
                    <Wrench className="size-3" aria-hidden />
                    {m.tools_used.map((t) => TOOL_LABELS[t] ?? t).join(", ")}
                  </p>
                ) : null}
                <p className="text-sm whitespace-pre-wrap">
                  {(m.segments.length ? m.segments : [{ text: m.text, sources: [] }]).map(
                    (s, i) => (
                      <span key={i}>
                        {s.text}
                        {s.sources.map((n) => (
                          <sup key={n} className="ml-0.5 font-medium text-primary">
                            [{n}]
                          </sup>
                        ))}
                      </span>
                    ),
                  )}
                </p>
                {m.sources.length ? (
                  <ol className="text-xs text-muted-foreground">
                    {m.sources.map((s) => (
                      <li key={s.index}>
                        [{s.index}]{" "}
                        <Link className="hover:underline" href={`/knowledge/${s.source_id}`}>
                          {s.title}
                        </Link>
                        {s.heading_path ? ` › ${s.heading_path}` : ""}
                      </li>
                    ))}
                  </ol>
                ) : null}
              </div>
            ))}
          </Card>
        </>
      )}
    </div>
  );
}

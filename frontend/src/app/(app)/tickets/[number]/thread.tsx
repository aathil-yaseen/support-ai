"use client";

import { Lock } from "lucide-react";

import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Skeleton } from "@/components/ui/skeleton";
import { errorMessage, type Schemas } from "@/lib/api/client";
import { useTicketMessages } from "@/lib/api/queries";
import { formatDateTime, initials } from "@/lib/format";
import { timeAgo } from "@/lib/tickets/labels";
import { cn } from "@/lib/utils";

import { AttachmentChip } from "./attachment-chip";

export function Thread({ ticketId }: { ticketId: string }) {
  const messages = useTicketMessages(ticketId);
  if (messages.isPending) return <Skeleton className="h-32 w-full" />;
  if (messages.isError)
    return <p className="text-sm text-destructive">{errorMessage(messages.error)}</p>;
  return (
    <ol className="space-y-3" aria-label="Conversation">
      {messages.data.map((m) => (
        <Message key={m.id} message={m} />
      ))}
    </ol>
  );
}

function Message({ message: m }: { message: Schemas["MessageOut"] }) {
  const internal = m.visibility === "INTERNAL";
  const customer = m.author.type === "CUSTOMER";
  return (
    <li
      className={cn(
        "rounded-xl border p-4",
        internal && "border-amber-500/40 bg-amber-500/8",
        customer && "bg-card",
        !internal && !customer && "bg-primary/5 border-primary/20",
      )}
    >
      <div className="flex items-center gap-2.5">
        <Avatar className="size-7">
          <AvatarFallback className="text-[11px]">{initials(m.author.name)}</AvatarFallback>
        </Avatar>
        <div className="flex min-w-0 flex-1 flex-wrap items-baseline gap-x-2">
          <span className="truncate text-sm font-medium">{m.author.name}</span>
          <span className="text-xs text-muted-foreground">
            {customer ? "Customer" : internal ? "Internal note" : "Reply"}
          </span>
        </div>
        {internal ? (
          <Lock className="size-3.5 text-amber-600 dark:text-amber-400" aria-label="Internal" />
        ) : null}
        <time
          dateTime={m.created_at}
          title={formatDateTime(m.created_at)}
          className="shrink-0 text-xs text-muted-foreground"
        >
          {timeAgo(m.created_at)}
        </time>
      </div>
      {/* Plain text: the body is never rendered as HTML. */}
      <p className="mt-3 text-sm leading-relaxed break-words whitespace-pre-wrap">{m.body}</p>
      {m.attachments.length ? (
        <div className="mt-3 flex flex-wrap gap-2">
          {m.attachments.map((a) => (
            <AttachmentChip key={a.id} attachment={a} />
          ))}
        </div>
      ) : null}
    </li>
  );
}

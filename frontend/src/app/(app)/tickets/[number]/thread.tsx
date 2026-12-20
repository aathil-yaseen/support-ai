"use client";

import { Lock } from "lucide-react";

import { AiOrb } from "@/components/brand/ai-orb";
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
  const ai = m.author.type === "AI";
  return (
    <li
      className={cn(
        "animate-in fade-in-0 slide-in-from-bottom-1 rounded-2xl border p-4 shadow-[var(--shadow-soft)] duration-300",
        internal && "border-amber-500/40 bg-amber-500/8",
        customer && "bg-card sm:mr-10",
        ai && !internal && "ai-card sm:ml-10",
        !internal && !customer && !ai && "border-primary/20 bg-secondary/60 sm:ml-10",
      )}
    >
      <div className="flex items-center gap-2.5">
        {ai ? (
          <AiOrb size={28} />
        ) : (
          <Avatar className="size-7">
            <AvatarFallback
              className={cn("text-[11px]", !customer && "bg-primary text-primary-foreground")}
            >
              {initials(m.author.name)}
            </AvatarFallback>
          </Avatar>
        )}
        <div className="flex min-w-0 flex-1 flex-wrap items-baseline gap-x-2">
          <span className="truncate text-sm font-medium">{m.author.name}</span>
          <span className="text-xs text-muted-foreground">
            {customer
              ? "Customer"
              : internal
                ? "Internal note"
                : ai
                  ? "AI-generated reply"
                  : "Reply"}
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

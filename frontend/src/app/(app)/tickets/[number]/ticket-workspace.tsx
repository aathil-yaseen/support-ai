"use client";

import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError, errorMessage } from "@/lib/api/client";
import { useTicketByNumber } from "@/lib/api/queries";
import { useAuth } from "@/lib/auth/auth-provider";
import { STATUS_LABELS, STATUS_STYLES, customerName, timeAgo } from "@/lib/tickets/labels";
import { cn } from "@/lib/utils";

import { Composer } from "./composer";
import { TicketSidebar } from "./ticket-sidebar";
import { Thread } from "./thread";

export function TicketWorkspace() {
  const { number: raw } = useParams<{ number: string }>();
  const number = Number(raw);
  const { can } = useAuth();
  const ticket = useTicketByNumber(number);

  if (ticket.isPending && Number.isInteger(number) && number > 0) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-8 w-2/3" />
        <Skeleton className="h-40 w-full" />
      </div>
    );
  }
  if (!ticket.data) {
    const missing =
      !Number.isInteger(number) ||
      number < 1 ||
      (ticket.error instanceof ApiError && ticket.error.status === 404);
    return (
      <div className="space-y-4">
        <BackLink />
        <Alert variant={missing ? "default" : "destructive"}>
          <AlertDescription>
            {missing ? "This ticket does not exist." : errorMessage(ticket.error)}
          </AlertDescription>
        </Alert>
      </div>
    );
  }

  const t = ticket.data;
  const readOnly = t.status === "CLOSED" || !can("tickets:write");

  return (
    <div className="space-y-4">
      <BackLink />
      <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0">
          <h1 className="text-xl font-semibold tracking-tight break-words">
            <span className="text-muted-foreground tabular-nums">#{t.number}</span> {t.subject}
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            {customerName(t.customer)} · opened {timeAgo(t.created_at)}
          </p>
        </div>
        <span
          className={cn(
            "w-fit shrink-0 rounded-full px-2.5 py-1 text-xs font-medium",
            STATUS_STYLES[t.status],
          )}
        >
          {STATUS_LABELS[t.status]}
        </span>
      </div>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_18rem]">
        <div className="min-w-0 space-y-4">
          <Thread ticketId={t.id} />
          {readOnly ? (
            <p className="rounded-lg border border-dashed p-4 text-center text-sm text-muted-foreground">
              {t.status === "CLOSED"
                ? "This ticket is closed. Its history is kept read-only."
                : "You have read-only access to tickets."}
            </p>
          ) : (
            <Composer ticket={t} />
          )}
        </div>
        <TicketSidebar ticket={t} readOnly={readOnly} />
      </div>
    </div>
  );
}

function BackLink() {
  return (
    <Button
      variant="ghost"
      size="sm"
      className="-ml-2"
      nativeButton={false}
      render={<Link href="/inbox" />}
    >
      <ArrowLeft aria-hidden /> Inbox
    </Button>
  );
}

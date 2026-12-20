"use client";

import { Inbox, MessageCircle, Plus } from "lucide-react";
import Link from "next/link";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { errorMessage } from "@/lib/api/client";
import { usePortal } from "@/lib/portal/portal-provider";
import { useMyTickets } from "@/lib/portal/queries";
import { timeAgo } from "@/lib/tickets/labels";

import { CustomerStatus } from "./portal-ui";

export function MyRequestsPage() {
  const { href, customer, info } = usePortal();
  const tickets = useMyTickets();
  const items = tickets.data?.pages.flatMap((p) => p.items) ?? [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Your requests</h1>
          <p className="text-sm text-muted-foreground">
            Hi {customer?.name || "there"}. Follow up on anything you have asked us.
          </p>
        </div>
        <div className="ml-auto flex gap-2">
          {info?.chat_enabled ? (
            <Button variant="outline" nativeButton={false} render={<Link href={href("/chat")} />}>
              <MessageCircle aria-hidden /> Ask the assistant
            </Button>
          ) : null}
          <Button nativeButton={false} render={<Link href={href("/new")} />}>
            <Plus aria-hidden /> New request
          </Button>
        </div>
      </div>

      {tickets.isPending ? (
        <div className="space-y-2">
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-16 w-full" />
        </div>
      ) : tickets.isError ? (
        <p className="text-sm text-destructive">{errorMessage(tickets.error)}</p>
      ) : items.length === 0 ? (
        <Card className="items-center gap-2 py-12 text-center">
          <Inbox className="size-8 text-muted-foreground" aria-hidden />
          <p className="font-medium">No requests yet</p>
          <p className="text-sm text-muted-foreground">
            Tell us what you need help with and we will get back to you.
          </p>
        </Card>
      ) : (
        <Card className="gap-0 overflow-hidden p-0">
          <ul className="divide-y">
            {items.map((t) => (
              <li key={t.id}>
                <Link
                  href={href(`/tickets/${t.number}`)}
                  className="flex items-center gap-3 px-4 py-3 hover:bg-muted/50"
                >
                  <div className="min-w-0 flex-1">
                    <p className="truncate font-medium">{t.subject}</p>
                    <p className="text-xs text-muted-foreground">
                      #{t.number} · updated {timeAgo(t.updated_at)}
                    </p>
                  </div>
                  {t.can_rate ? (
                    <span className="hidden text-xs font-medium text-primary sm:inline">
                      Rate us
                    </span>
                  ) : null}
                  <CustomerStatus status={t.status} />
                </Link>
              </li>
            ))}
          </ul>
        </Card>
      )}
      {tickets.hasNextPage ? (
        <Button
          variant="outline"
          className="w-full"
          disabled={tickets.isFetchingNextPage}
          onClick={() => void tickets.fetchNextPage()}
        >
          {tickets.isFetchingNextPage ? "Loading…" : "Show older requests"}
        </Button>
      ) : null}
    </div>
  );
}

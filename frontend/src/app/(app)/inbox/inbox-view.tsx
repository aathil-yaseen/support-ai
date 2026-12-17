"use client";

import { Plus, Search } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";

import { PageHeader } from "@/components/page-header";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { errorMessage, type Schemas } from "@/lib/api/client";
import { type TicketView, useTicketCounts, useTickets } from "@/lib/api/queries";
import { useAuth } from "@/lib/auth/auth-provider";
import { initials } from "@/lib/format";
import {
  PRIORITY_LABELS,
  PRIORITY_STYLES,
  STATUS_LABELS,
  STATUS_STYLES,
  customerName,
  timeAgo,
} from "@/lib/tickets/labels";
import { SLA_TONE_STYLES, slaSummary, useNow } from "@/lib/tickets/sla";
import { cn } from "@/lib/utils";

import { NewTicketDialog } from "./new-ticket-dialog";

const VIEWS: {
  id: TicketView;
  label: string;
  count?: "mine" | "unassigned" | "active" | "waiting" | "at_risk" | "breached";
  alert?: boolean;
}[] = [
  { id: "mine", label: "My open", count: "mine" },
  { id: "unassigned", label: "Unassigned", count: "unassigned" },
  { id: "active", label: "All open", count: "active" },
  { id: "at_risk", label: "SLA at risk", count: "at_risk", alert: true },
  { id: "breached", label: "SLA missed", count: "breached", alert: true },
  { id: "waiting", label: "Waiting on customer", count: "waiting" },
  { id: "done", label: "Resolved & closed" },
  { id: "all", label: "Everything" },
];

function isView(value: string | null): value is TicketView {
  return VIEWS.some((v) => v.id === value);
}

export function InboxView() {
  const { can } = useAuth();
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const view: TicketView = isView(params.get("view")) ? (params.get("view") as TicketView) : "mine";
  const q = params.get("q") ?? "";
  const [newOpen, setNewOpen] = useState(false);
  const counts = useTicketCounts();
  const tickets = useTickets(view, q);

  function navigate(next: { view?: TicketView; q?: string }) {
    const query = new URLSearchParams();
    query.set("view", next.view ?? view);
    const nextQ = next.q ?? q;
    if (nextQ) query.set("q", nextQ);
    router.replace(`${pathname}?${query.toString()}`);
  }

  const items = tickets.data?.pages.flatMap((p) => p.items) ?? [];

  return (
    <>
      <PageHeader
        title="Inbox"
        description="Customer requests for your workspace."
        actions={
          can("tickets:write") ? (
            <Button onClick={() => setNewOpen(true)}>
              <Plus aria-hidden /> New ticket
            </Button>
          ) : null
        }
      />

      <div className="flex flex-col gap-4 lg:flex-row">
        <nav aria-label="Ticket views" className="flex gap-1 overflow-x-auto lg:w-56 lg:flex-col">
          {VIEWS.map((v) => {
            const active = v.id === view;
            const count = v.count ? counts.data?.[v.count] : undefined;
            return (
              <button
                key={v.id}
                type="button"
                onClick={() => navigate({ view: v.id })}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "flex shrink-0 items-center justify-between gap-3 rounded-md px-2.5 py-1.5 text-left text-sm font-medium transition-colors",
                  active
                    ? "bg-accent text-accent-foreground"
                    : "text-muted-foreground hover:bg-accent/60 hover:text-foreground",
                )}
              >
                {v.label}
                {count !== undefined ? (
                  <span
                    className={cn(
                      "text-xs tabular-nums text-muted-foreground",
                      v.alert &&
                        count > 0 &&
                        "rounded-full bg-destructive/12 px-1.5 text-destructive",
                    )}
                  >
                    {count}
                  </span>
                ) : null}
              </button>
            );
          })}
        </nav>

        <div className="min-w-0 flex-1 space-y-3">
          <SearchBox key={q} initial={q} onSearch={(next) => navigate({ q: next })} />

          <Card className="py-0">
            <CardContent className="px-0">
              {tickets.isError ? (
                <p className="p-6 text-sm text-destructive">{errorMessage(tickets.error)}</p>
              ) : tickets.isPending ? (
                <div className="space-y-2 p-4">
                  {[0, 1, 2].map((i) => (
                    <Skeleton key={i} className="h-12 w-full" />
                  ))}
                </div>
              ) : items.length === 0 ? (
                <EmptyState view={view} searching={!!q} onNew={() => setNewOpen(true)} />
              ) : (
                <ul className="divide-y">
                  {items.map((t) => (
                    <TicketRow key={t.id} ticket={t} />
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>

          {tickets.hasNextPage ? (
            <div className="flex justify-center">
              <Button
                variant="outline"
                onClick={() => void tickets.fetchNextPage()}
                disabled={tickets.isFetchingNextPage}
              >
                {tickets.isFetchingNextPage ? "Loading…" : "Load more"}
              </Button>
            </div>
          ) : null}
        </div>
      </div>

      <NewTicketDialog open={newOpen} onOpenChange={setNewOpen} />
    </>
  );
}

function TicketRow({ ticket: t }: { ticket: Schemas["TicketOut"] }) {
  const now = useNow();
  const sla = slaSummary(t, now);
  return (
    <li>
      <Link
        href={`/tickets/${t.number}`}
        className="flex items-center gap-3 px-4 py-3 transition-colors hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:outline-none"
      >
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <span className="text-xs text-muted-foreground tabular-nums">#{t.number}</span>
            <span className="truncate font-medium">{t.subject}</span>
          </div>
          <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
            <span className="truncate">{customerName(t.customer)}</span>
            <span className={cn(PRIORITY_STYLES[t.priority])}>{PRIORITY_LABELS[t.priority]}</span>
            {t.tags.slice(0, 3).map((tag) => (
              <span key={tag} className="rounded bg-muted px-1.5 py-0.5">
                {tag}
              </span>
            ))}
          </div>
        </div>
        {sla ? (
          <span
            className={cn(
              "shrink-0 rounded-full px-2 py-0.5 text-xs font-medium whitespace-nowrap",
              SLA_TONE_STYLES[sla.tone],
            )}
          >
            {sla.label}
          </span>
        ) : null}
        <span
          className={cn(
            "hidden shrink-0 rounded-full px-2 py-0.5 text-xs font-medium sm:inline",
            STATUS_STYLES[t.status],
          )}
        >
          {STATUS_LABELS[t.status]}
        </span>
        <div className="flex w-20 shrink-0 items-center justify-end gap-2">
          <span className="text-xs whitespace-nowrap text-muted-foreground">
            {timeAgo(t.updated_at)}
          </span>
          {t.assignee ? (
            <Avatar className="size-6" title={`Assigned to ${t.assignee.name}`}>
              <AvatarFallback className="text-[10px]">{initials(t.assignee.name)}</AvatarFallback>
            </Avatar>
          ) : null}
        </div>
      </Link>
    </li>
  );
}

function EmptyState({
  view,
  searching,
  onNew,
}: {
  view: TicketView;
  searching: boolean;
  onNew: () => void;
}) {
  const { can } = useAuth();
  const text = searching
    ? "No tickets match your search."
    : view === "mine"
      ? "Nothing is assigned to you right now."
      : view === "unassigned"
        ? "Every open ticket has an owner."
        : "No tickets here yet.";
  return (
    <div className="flex flex-col items-center gap-3 px-6 py-12 text-center">
      <p className="text-sm text-muted-foreground">{text}</p>
      {!searching && can("tickets:write") && (view === "all" || view === "active") ? (
        <Button variant="outline" onClick={onNew}>
          <Plus aria-hidden /> Log a customer request
        </Button>
      ) : null}
    </div>
  );
}

function SearchBox({ initial, onSearch }: { initial: string; onSearch: (q: string) => void }) {
  const [search, setSearch] = useState(initial);
  return (
    <form
      role="search"
      onSubmit={(e) => {
        e.preventDefault();
        onSearch(search.trim());
      }}
      className="relative"
    >
      <Search
        className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground"
        aria-hidden
      />
      <Input
        type="search"
        aria-label="Search tickets"
        placeholder="Search by words, #number or customer email"
        className="h-9 pl-8"
        value={search}
        maxLength={200}
        onChange={(e) => {
          setSearch(e.target.value);
          if (!e.target.value && initial) onSearch("");
        }}
      />
    </form>
  );
}

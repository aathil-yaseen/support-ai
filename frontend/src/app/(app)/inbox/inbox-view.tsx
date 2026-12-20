"use client";

import {
  AlarmClock,
  Archive,
  CircleDot,
  Hourglass,
  Inbox,
  Layers,
  Plus,
  Search,
  ShieldAlert,
  UserRound,
  UserRoundX,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useRef, useState } from "react";

import { PriorityIcon, StatusIcon } from "@/components/tickets/ticket-icons";

import { PageHeader } from "@/components/page-header";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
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
  icon: typeof Inbox;
  group: "Queues" | "Service levels" | "History";
  count?: "mine" | "unassigned" | "active" | "waiting" | "at_risk" | "breached";
  alert?: boolean;
}[] = [
  { id: "mine", label: "My open", icon: UserRound, group: "Queues", count: "mine" },
  { id: "unassigned", label: "Unassigned", icon: UserRoundX, group: "Queues", count: "unassigned" },
  { id: "active", label: "All open", icon: CircleDot, group: "Queues", count: "active" },
  {
    id: "waiting",
    label: "Waiting on customer",
    icon: Hourglass,
    group: "Queues",
    count: "waiting",
  },
  {
    id: "at_risk",
    label: "SLA at risk",
    icon: AlarmClock,
    group: "Service levels",
    count: "at_risk",
    alert: true,
  },
  {
    id: "breached",
    label: "SLA missed",
    icon: ShieldAlert,
    group: "Service levels",
    count: "breached",
    alert: true,
  },
  { id: "done", label: "Resolved & closed", icon: Archive, group: "History" },
  { id: "all", label: "Everything", icon: Layers, group: "History" },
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
        icon={Inbox}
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

      <div className="flex flex-col gap-5 lg:flex-row">
        <nav
          aria-label="Ticket views"
          className="-mx-4 flex gap-1 overflow-x-auto px-4 pb-1 lg:mx-0 lg:w-60 lg:shrink-0 lg:flex-col lg:gap-4 lg:overflow-visible lg:px-0"
        >
          {(["Queues", "Service levels", "History"] as const).map((group) => (
            <div key={group} className="flex gap-1 lg:flex-col lg:gap-0.5">
              <p className="hidden px-3 pb-1 text-[11px] font-medium tracking-[0.08em] text-muted-foreground uppercase lg:block">
                {group}
              </p>
              {VIEWS.filter((v) => v.group === group).map((v) => {
                const active = v.id === view;
                const count = v.count ? counts.data?.[v.count] : undefined;
                const Icon = v.icon;
                return (
                  <button
                    key={v.id}
                    type="button"
                    onClick={() => navigate({ view: v.id })}
                    aria-current={active ? "page" : undefined}
                    className={cn(
                      "flex h-9 shrink-0 items-center gap-2.5 rounded-lg border px-3 text-left text-sm font-medium transition-all duration-150 focus-visible:ring-4 focus-visible:ring-ring/25 focus-visible:outline-none",
                      active
                        ? "border-[color-mix(in_oklab,var(--ring)_30%,transparent)] bg-secondary text-secondary-foreground shadow-[0_1px_2px_rgb(37_99_235/0.08)]"
                        : "border-transparent text-muted-foreground hover:bg-muted hover:text-foreground",
                    )}
                  >
                    <Icon className="size-4 shrink-0" aria-hidden />
                    <span className="flex-1 whitespace-nowrap">{v.label}</span>
                    {count !== undefined ? (
                      <span
                        className={cn(
                          "min-w-5 rounded-full px-1.5 text-center text-xs leading-5 tabular-nums",
                          v.alert && count > 0
                            ? "bg-destructive/12 font-semibold text-destructive"
                            : active
                              ? "bg-card text-secondary-foreground"
                              : "text-muted-foreground",
                        )}
                      >
                        {count}
                      </span>
                    ) : null}
                  </button>
                );
              })}
            </div>
          ))}
        </nav>

        <div className="min-w-0 flex-1 space-y-3">
          <SearchBox key={q} initial={q} onSearch={(next) => navigate({ q: next })} />

          <div className="surface overflow-hidden">
            <div className="flex items-center justify-between border-b bg-muted/40 px-4 py-2 text-xs text-muted-foreground">
              <span>
                {VIEWS.find((v) => v.id === view)?.label}
                {q ? ` · matching "${q}"` : ""}
              </span>
              <span className="hidden items-center gap-1 sm:flex">
                <kbd className="rounded border bg-card px-1 font-sans">j</kbd>
                <kbd className="rounded border bg-card px-1 font-sans">k</kbd> to move,
                <kbd className="rounded border bg-card px-1 font-sans">Enter</kbd> to open
              </span>
            </div>
            <div>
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
                <TicketList items={items} />
              )}
            </div>
          </div>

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

function TicketList({ items }: { items: Schemas["TicketOut"][] }) {
  const ref = useRef<HTMLUListElement>(null);
  function move(e: React.KeyboardEvent) {
    const keys: Record<string, number> = { ArrowDown: 1, j: 1, ArrowUp: -1, k: -1 };
    const step = keys[e.key];
    if (!step) return;
    const links = Array.from(ref.current?.querySelectorAll<HTMLAnchorElement>("a") ?? []);
    const i = links.indexOf(document.activeElement as HTMLAnchorElement);
    const next = links[Math.min(links.length - 1, Math.max(0, i + step))];
    if (next) {
      e.preventDefault();
      next.focus();
    }
  }
  return (
    <ul ref={ref} onKeyDown={move} className="divide-y divide-border/70">
      {items.map((t, i) => (
        <TicketRow key={t.id} ticket={t} index={i} />
      ))}
    </ul>
  );
}

function TicketRow({ ticket: t, index }: { ticket: Schemas["TicketOut"]; index: number }) {
  const now = useNow();
  const sla = slaSummary(t, now);
  return (
    <li
      className="animate-in fade-in-0 slide-in-from-bottom-1 fill-mode-both duration-300"
      style={{ animationDelay: `${Math.min(index, 12) * 25}ms` }}
    >
      <Link
        href={`/tickets/${t.number}`}
        className="group relative flex items-center gap-3 px-4 py-3 transition-colors duration-150 hover:bg-[color-mix(in_oklab,var(--secondary)_45%,transparent)] focus-visible:bg-[color-mix(in_oklab,var(--secondary)_60%,transparent)] focus-visible:outline-none"
      >
        <span className="absolute inset-y-2 left-0 w-[3px] rounded-r-full bg-primary opacity-0 transition-opacity group-focus-visible:opacity-100" />
        <PriorityIcon priority={t.priority} className="hidden sm:block" />
        <span className="hidden w-11 shrink-0 text-xs text-muted-foreground tabular-nums sm:block">
          #{t.number}
        </span>
        <StatusIcon status={t.status} />
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <span className="text-xs text-muted-foreground tabular-nums sm:hidden">
              #{t.number}
            </span>
            <span className="truncate text-sm font-medium">{t.subject}</span>
          </div>
          <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
            <span className="truncate">{customerName(t.customer)}</span>
            <span className={cn("sm:hidden", PRIORITY_STYLES[t.priority])}>
              · {PRIORITY_LABELS[t.priority]}
            </span>
            <span className="sm:hidden">· {timeAgo(t.updated_at)}</span>
            {sla ? (
              <span
                className={cn(
                  "rounded-full px-1.5 font-medium whitespace-nowrap sm:hidden",
                  SLA_TONE_STYLES[sla.tone],
                )}
              >
                {sla.label}
              </span>
            ) : null}
            {t.tags.slice(0, 3).map((tag) => (
              <span
                key={tag}
                className="rounded-md border border-border bg-card px-1.5 leading-[18px] text-[11px]"
              >
                {tag}
              </span>
            ))}
          </div>
        </div>
        {sla ? (
          <span
            className={cn(
              "hidden shrink-0 rounded-full px-2 py-0.5 text-xs font-medium whitespace-nowrap sm:inline",
              SLA_TONE_STYLES[sla.tone],
            )}
          >
            {sla.label}
          </span>
        ) : null}
        <span
          className={cn(
            "hidden shrink-0 rounded-full px-2 py-0.5 text-xs font-medium md:inline",
            STATUS_STYLES[t.status],
          )}
        >
          {STATUS_LABELS[t.status]}
        </span>
        <div className="flex shrink-0 items-center justify-end gap-2 sm:w-24">
          <span className="hidden text-xs whitespace-nowrap text-muted-foreground sm:inline">
            {timeAgo(t.updated_at)}
          </span>
          {t.assignee ? (
            <Avatar className="size-6 ring-2 ring-card" title={`Assigned to ${t.assignee.name}`}>
              <AvatarFallback className="bg-secondary text-[10px] text-secondary-foreground">
                {initials(t.assignee.name)}
              </AvatarFallback>
            </Avatar>
          ) : (
            <span
              className="size-6 rounded-full border border-dashed border-muted-foreground/40"
              title="Unassigned"
            />
          )}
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
    <div className="flex flex-col items-center gap-3 px-6 py-14 text-center">
      <span className="flex size-12 items-center justify-center rounded-2xl bg-secondary text-secondary-foreground">
        <Inbox className="size-5" aria-hidden />
      </span>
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
        className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground"
        aria-hidden
      />
      <Input
        type="search"
        aria-label="Search tickets"
        placeholder="Search by words, #number or customer email"
        className="h-10 rounded-xl pl-9 shadow-[var(--shadow-soft)]"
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

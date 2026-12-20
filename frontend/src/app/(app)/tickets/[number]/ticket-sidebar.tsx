"use client";

import { Mail, Phone, Building2, X } from "lucide-react";
import { useState } from "react";

import { SimpleSelect } from "@/components/simple-select";
import { Stars } from "@/components/stars";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import type { Schemas } from "@/lib/api/client";
import { useCustomer, useMembers, useTicketEvents } from "@/lib/api/queries";
import { formatDateTime } from "@/lib/format";
import {
  PRIORITIES,
  PRIORITY_LABELS,
  STATUS_LABELS,
  TRANSITIONS,
  customerName,
  describeEvent,
  timeAgo,
} from "@/lib/tickets/labels";

import { SLA_TONE_STYLES, slaTargets, useNow } from "@/lib/tickets/sla";
import { cn } from "@/lib/utils";

import { AiCard, SimilarTicketsCard } from "./ai-card";
import { useUpdateTicket } from "./use-ticket-actions";

type Ticket = Schemas["TicketOut"];
const UNASSIGNED = "none";
const TAG_RE = /^[a-z0-9][a-z0-9 _-]*$/;

export function TicketSidebar({ ticket, readOnly }: { ticket: Ticket; readOnly: boolean }) {
  return (
    <aside
      className="space-y-4 lg:sticky lg:top-20 lg:max-h-[calc(100svh-6rem)] lg:self-start lg:overflow-y-auto lg:pr-1"
      aria-label="Ticket details"
    >
      <Card size="sm">
        <CardContent className="space-y-3">
          <Properties ticket={ticket} readOnly={readOnly} />
        </CardContent>
      </Card>
      <AiCard ticket={ticket} readOnly={readOnly} />
      <SlaCard ticket={ticket} />
      {ticket.csat ? <CsatCard csat={ticket.csat} /> : null}
      <CustomerCard ticket={ticket} />
      <SimilarTicketsCard ticketId={ticket.id} />
      <Timeline ticketId={ticket.id} />
    </aside>
  );
}

function Properties({ ticket, readOnly }: { ticket: Ticket; readOnly: boolean }) {
  const update = useUpdateTicket(ticket.id);
  const members = useMembers();
  const assignable = (members.data ?? []).filter((m) => m.status === "ACTIVE");
  const assigneeOptions = [
    { value: UNASSIGNED, label: "Unassigned" },
    ...assignable.map((m) => ({ value: m.id, label: m.name })),
  ];
  if (ticket.assignee && !assignable.some((m) => m.id === ticket.assignee?.id)) {
    assigneeOptions.push({ value: ticket.assignee.id, label: ticket.assignee.name });
  }
  const disabled = readOnly || update.isPending;
  // While a tag change is saving, build the next change on top of it.
  const tags = (update.isPending ? update.variables?.tags : undefined) ?? ticket.tags;

  return (
    <>
      <Row label="Status" id="prop-status">
        <SimpleSelect
          id="prop-status"
          value={ticket.status}
          disabled={disabled}
          options={[ticket.status, ...TRANSITIONS[ticket.status]].map((s) => ({
            value: s,
            label: STATUS_LABELS[s],
          }))}
          onChange={(status) => update.mutate({ status: status as Ticket["status"] })}
        />
      </Row>
      <Row label="Priority" id="prop-priority">
        <SimpleSelect
          id="prop-priority"
          value={ticket.priority}
          disabled={disabled}
          options={PRIORITIES.map((p) => ({ value: p, label: PRIORITY_LABELS[p] }))}
          onChange={(priority) => update.mutate({ priority: priority as Ticket["priority"] })}
        />
      </Row>
      <Row label="Assignee" id="prop-assignee">
        <SimpleSelect
          id="prop-assignee"
          value={ticket.assignee?.id ?? UNASSIGNED}
          disabled={disabled}
          options={assigneeOptions}
          onChange={(id) => update.mutate({ assignee_id: id === UNASSIGNED ? null : id })}
        />
      </Row>
      <TagEditor tags={tags} disabled={readOnly} onChange={(tags) => update.mutate({ tags })} />
    </>
  );
}

function Row({ label, id, children }: { label: string; id: string; children: React.ReactNode }) {
  return (
    <div className="grid gap-1.5">
      <Label htmlFor={id} className="text-xs text-muted-foreground">
        {label}
      </Label>
      {children}
    </div>
  );
}

function TagEditor({
  tags,
  disabled,
  onChange,
}: {
  tags: string[];
  disabled: boolean;
  onChange: (tags: string[]) => void;
}) {
  const [draft, setDraft] = useState("");
  const [error, setError] = useState<string | null>(null);

  function add() {
    const tag = draft.trim().toLowerCase().replace(/\s+/g, " ");
    if (!tag) return;
    if (!TAG_RE.test(tag) || tag.length > 40) {
      setError("Use letters, numbers, spaces, - and _ (max 40).");
      return;
    }
    if (tags.length >= 10) {
      setError("A ticket can have up to 10 tags.");
      return;
    }
    setError(null);
    setDraft("");
    if (!tags.includes(tag)) onChange([...tags, tag]);
  }

  return (
    <div className="grid gap-1.5">
      <Label htmlFor="prop-tags" className="text-xs text-muted-foreground">
        Tags
      </Label>
      {tags.length ? (
        <div className="flex flex-wrap gap-1.5">
          {tags.map((tag) => (
            <span
              key={tag}
              className="inline-flex items-center gap-1 rounded bg-muted py-0.5 pr-1 pl-1.5 text-xs"
            >
              {tag}
              {!disabled ? (
                <button
                  type="button"
                  aria-label={`Remove tag ${tag}`}
                  className="rounded text-muted-foreground hover:text-foreground"
                  onClick={() => onChange(tags.filter((t) => t !== tag))}
                >
                  <X className="size-3" aria-hidden />
                </button>
              ) : null}
            </span>
          ))}
        </div>
      ) : null}
      {!disabled ? (
        <Input
          id="prop-tags"
          placeholder="Add a tag and press Enter"
          value={draft}
          maxLength={40}
          aria-invalid={!!error || undefined}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === ",") {
              e.preventDefault();
              add();
            }
          }}
        />
      ) : tags.length === 0 ? (
        <p className="text-sm text-muted-foreground">None</p>
      ) : null}
      {error ? <p className="text-xs text-destructive">{error}</p> : null}
    </div>
  );
}

function SlaCard({ ticket }: { ticket: Ticket }) {
  const now = useNow();
  const targets = slaTargets(ticket, now);
  if (targets.every((t) => t.tone === "none")) return null;
  return (
    <Card size="sm">
      <CardHeader>
        <CardTitle className="text-sm">Service level</CardTitle>
      </CardHeader>
      <CardContent className="space-y-2">
        {targets.map((t) => (
          <div key={t.label} className="flex items-center justify-between gap-2 text-sm">
            <span className="text-muted-foreground">{t.label}</span>
            <span
              className={cn(
                "rounded-full px-2 py-0.5 text-xs font-medium whitespace-nowrap",
                SLA_TONE_STYLES[t.tone],
              )}
            >
              {t.state}
            </span>
          </div>
        ))}
      </CardContent>
    </Card>
  );
}

function CsatCard({ csat }: { csat: NonNullable<Ticket["csat"]> }) {
  return (
    <Card size="sm">
      <CardHeader>
        <CardTitle className="text-sm">Customer rating</CardTitle>
      </CardHeader>
      <CardContent className="space-y-1.5 text-sm">
        <div className="flex items-center gap-2">
          <Stars value={csat.score} />
          <span className="text-muted-foreground">{timeAgo(csat.created_at)}</span>
        </div>
        {csat.comment ? (
          <p className="break-words whitespace-pre-wrap text-muted-foreground">“{csat.comment}”</p>
        ) : null}
      </CardContent>
    </Card>
  );
}

function CustomerCard({ ticket }: { ticket: Ticket }) {
  const customer = useCustomer(ticket.customer.id);
  const c = customer.data;
  return (
    <Card size="sm">
      <CardHeader>
        <CardTitle className="text-sm">{customerName(ticket.customer)}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-1.5 text-sm">
        {customer.isPending ? (
          <Skeleton className="h-10 w-full" />
        ) : c ? (
          <>
            {c.email ? <Detail icon={Mail}>{c.email}</Detail> : null}
            {c.phone ? <Detail icon={Phone}>{c.phone}</Detail> : null}
            {c.company ? <Detail icon={Building2}>{c.company}</Detail> : null}
            <p className="text-xs text-muted-foreground">Customer since {timeAgo(c.created_at)}</p>
          </>
        ) : null}
      </CardContent>
    </Card>
  );
}

function Detail({ icon: Icon, children }: { icon: typeof Mail; children: React.ReactNode }) {
  return (
    <p className="flex items-center gap-2 break-all">
      <Icon className="size-3.5 shrink-0 text-muted-foreground" aria-hidden />
      {children}
    </p>
  );
}

function Timeline({ ticketId }: { ticketId: string }) {
  const events = useTicketEvents(ticketId);
  return (
    <Card size="sm">
      <CardHeader>
        <CardTitle className="text-sm">Activity</CardTitle>
      </CardHeader>
      <CardContent>
        {events.isPending ? (
          <Skeleton className="h-16 w-full" />
        ) : (
          <ol className="space-y-3 border-l pl-3">
            {[...(events.data ?? [])].reverse().map((e) => (
              <li key={e.id} className="relative text-xs">
                <span className="absolute top-1.5 -left-[16.5px] size-2 rounded-full bg-border" />
                <p>
                  <span className="font-medium">
                    {e.actor_name ?? (e.actor_type === "SYSTEM" ? "System" : "Someone")}
                  </span>{" "}
                  {describeEvent(e)}
                </p>
                <time
                  dateTime={e.created_at}
                  title={formatDateTime(e.created_at)}
                  className="text-muted-foreground"
                >
                  {timeAgo(e.created_at)}
                </time>
              </li>
            ))}
          </ol>
        )}
      </CardContent>
    </Card>
  );
}

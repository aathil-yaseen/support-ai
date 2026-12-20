"use client";

import { Loader2, RefreshCw } from "lucide-react";
import Link from "next/link";

import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { AiOrb } from "@/components/brand/ai-orb";
import { Skeleton } from "@/components/ui/skeleton";
import {
  SENTIMENT_LABELS,
  SIGNAL_LABELS,
  useRetriage,
  useSimilarTickets,
  useSummarize,
  useTicketAi,
} from "@/lib/ai/queries";
import { errorMessage, type Schemas } from "@/lib/api/client";
import { PRIORITY_LABELS, STATUS_LABELS, timeAgo } from "@/lib/tickets/labels";

import { useUpdateTicket } from "./use-ticket-actions";

type Ticket = Schemas["TicketOut"];

/** AI triage and summary for the ticket. Suggestions only, except the priority on new
 * customer requests (the timeline shows that change as made by AI). */
export function AiCard({ ticket, readOnly }: { ticket: Ticket; readOnly: boolean }) {
  const ai = useTicketAi(ticket.id);
  const summarize = useSummarize(ticket.id);
  const retriage = useRetriage(ticket.id);
  const update = useUpdateTicket(ticket.id);

  if (ai.isPending) return <Skeleton className="h-32 w-full" />;
  if (!ai.data) return null;
  if (!ai.data.configured) {
    return (
      <Card size="sm">
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <AiOrb size={22} state="off" /> AI assist
          </CardTitle>
        </CardHeader>
        <CardContent className="text-sm text-muted-foreground">
          AI is off: no Anthropic API key is set on the server. Similar tickets still work.
        </CardContent>
      </Card>
    );
  }

  const { triage, summary } = ai.data;
  const newTags = (triage?.suggested_tags ?? []).filter((t) => !ticket.tags.includes(t));

  return (
    <Card size="sm" className="ai-card">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <AiOrb
            size={22}
            state={retriage.isPending || summarize.isPending ? "thinking" : "idle"}
          />
          <span className="text-ai font-semibold">AI assist</span>
        </CardTitle>
        {readOnly ? null : (
          <CardAction>
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label={triage ? "Run triage again" : "Run triage"}
              title={triage ? "Run triage again" : "Run triage"}
              disabled={retriage.isPending}
              onClick={() => retriage.mutate()}
            >
              {retriage.isPending ? (
                <Loader2 className="animate-spin" aria-hidden />
              ) : (
                <RefreshCw aria-hidden />
              )}
            </Button>
          </CardAction>
        )}
      </CardHeader>
      <CardContent className="space-y-4 text-sm">
        {retriage.error ? <p className="text-destructive">{errorMessage(retriage.error)}</p> : null}
        {triage ? (
          <div className="space-y-2">
            <p>{triage.summary}</p>
            <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
              <dt className="text-muted-foreground">Intent</dt>
              <dd>{triage.intent.replaceAll("_", " ")}</dd>
              <dt className="text-muted-foreground">Mood</dt>
              <dd>{SENTIMENT_LABELS[triage.sentiment] ?? triage.sentiment}</dd>
              <dt className="text-muted-foreground">Priority</dt>
              <dd>
                {PRIORITY_LABELS[triage.priority]}
                {triage.applied?.priority ? " (set by AI)" : " (suggested)"}
              </dd>
              <dt className="text-muted-foreground">Confidence</dt>
              <dd>{triage.confidence}</dd>
            </dl>
            {triage.urgency_signals.length ? (
              <div className="flex flex-wrap gap-1">
                {triage.urgency_signals.map((s) => (
                  <span
                    key={s}
                    className="rounded-full bg-red-500/10 px-2 py-0.5 text-xs text-red-700 dark:text-red-300"
                  >
                    {SIGNAL_LABELS[s] ?? s}
                  </span>
                ))}
              </div>
            ) : null}
            {newTags.length && !readOnly ? (
              <div className="flex flex-wrap items-center gap-1">
                <span className="text-xs text-muted-foreground">Suggested tags:</span>
                {newTags.map((tag) => (
                  <Button
                    key={tag}
                    variant="outline"
                    size="xs"
                    disabled={update.isPending || ticket.tags.length >= 10}
                    onClick={() => update.mutate({ tags: [...ticket.tags, tag] })}
                    title={`Add the tag “${tag}”`}
                  >
                    + {tag}
                  </Button>
                ))}
              </div>
            ) : null}
          </div>
        ) : (
          <p className="text-muted-foreground">
            No triage yet. New tickets are triaged in the background a few seconds after they
            arrive.
          </p>
        )}

        <div className="space-y-2 border-t pt-3">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-xs font-medium text-muted-foreground">Conversation summary</h3>
            <Button
              variant="outline"
              size="xs"
              disabled={summarize.isPending}
              onClick={() => summarize.mutate()}
            >
              {summarize.isPending ? (
                <Loader2 className="animate-spin" aria-hidden />
              ) : summary ? (
                "Refresh"
              ) : (
                "Summarize"
              )}
            </Button>
          </div>
          {summarize.error ? (
            <p className="text-destructive">{errorMessage(summarize.error)}</p>
          ) : null}
          {summary ? (
            <>
              <p className="whitespace-pre-line">{summary.text}</p>
              <p className="text-xs text-muted-foreground">
                {timeAgo(summary.created_at)}
                {summary.outdated ? " · new messages since then" : ""}
              </p>
            </>
          ) : null}
        </div>
      </CardContent>
    </Card>
  );
}

/** Earlier tickets that read alike. Works without AI (local embeddings). */
export function SimilarTicketsCard({ ticketId }: { ticketId: string }) {
  const similar = useSimilarTickets(ticketId);
  if (!similar.data?.length) return null;
  return (
    <Card size="sm">
      <CardHeader>
        <CardTitle>Similar tickets</CardTitle>
      </CardHeader>
      <CardContent>
        <ul className="space-y-2 text-sm">
          {similar.data.map((t) => (
            <li key={t.id}>
              <Link href={`/tickets/${t.number}`} className="hover:underline">
                <span className="text-muted-foreground tabular-nums">#{t.number}</span> {t.subject}
              </Link>
              <p className="text-xs text-muted-foreground">
                {STATUS_LABELS[t.status]} · {Math.round(t.similarity * 100)}% alike
                {t.same_customer ? " · same customer" : ""}
              </p>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}

"use client";

import { useQueryClient } from "@tanstack/react-query";
import { Star } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { AttachmentChip } from "@/app/(app)/tickets/[number]/attachment-chip";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Stars } from "@/components/stars";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { ApiError, call, errorMessage, type Schemas } from "@/lib/api/client";
import { formatDateTime, initials } from "@/lib/format";
import { usePortal } from "@/lib/portal/portal-provider";
import { useMyTicket, useMyTicketMessages } from "@/lib/portal/queries";
import { timeAgo } from "@/lib/tickets/labels";
import { cn } from "@/lib/utils";

import { CustomerStatus, MessageForm, usePortalFiles } from "../../portal-ui";

export function PortalTicketPage() {
  const { href } = usePortal();
  const number = Number(useParams<{ number: string }>().number);
  const ticket = useMyTicket(number);

  // A number that cannot be a request never loads (the query stays off), so say so at once.
  const invalid = !Number.isInteger(number) || number < 1;
  if (ticket.isPending && !invalid) return <Skeleton className="h-64 w-full" />;
  if (invalid || !ticket.data) {
    const missing = invalid || (ticket.error instanceof ApiError && ticket.error.status === 404);
    return (
      <div className="space-y-2 py-12 text-center">
        <p className="font-medium">{missing ? "Request not found" : errorMessage(ticket.error)}</p>
        <Link href={href()} className="text-sm text-muted-foreground hover:underline">
          Back to your requests
        </Link>
      </div>
    );
  }
  const t = ticket.data;
  return (
    <div className="space-y-5">
      <Link href={href()} className="text-sm text-muted-foreground hover:underline">
        ← Your requests
      </Link>
      <div className="flex flex-wrap items-start gap-3">
        <div className="min-w-0 flex-1">
          <h1 className="text-xl font-semibold tracking-tight break-words">{t.subject}</h1>
          <p className="text-sm text-muted-foreground">
            #{t.number} · opened {formatDateTime(t.created_at)}
          </p>
        </div>
        <CustomerStatus status={t.status} />
      </div>
      {t.status === "WAITING_FOR_CUSTOMER" ? (
        <p className="rounded-lg border border-amber-500/40 bg-amber-500/8 px-4 py-3 text-sm">
          We need a little more information from you. Reply below to continue.
        </p>
      ) : null}
      <Conversation number={t.number} />
      {t.can_rate || t.csat ? <Rating ticket={t} /> : null}
      {t.can_reply ? (
        <Reply ticket={t} />
      ) : (
        <p className="text-center text-sm text-muted-foreground">
          This request is closed. If you still need help,{" "}
          <Link href={href("/new")} className="font-medium text-foreground hover:underline">
            open a new request
          </Link>
          .
        </p>
      )}
    </div>
  );
}

function Conversation({ number }: { number: number }) {
  const messages = useMyTicketMessages(number);
  const transport = usePortalFiles();
  if (messages.isPending) return <Skeleton className="h-32 w-full" />;
  if (messages.isError)
    return <p className="text-sm text-destructive">{errorMessage(messages.error)}</p>;
  return (
    <ol className="space-y-3" aria-label="Conversation">
      {messages.data.map((m) => {
        const mine = m.author.type === "CUSTOMER";
        return (
          <li
            key={m.id}
            className={cn(
              "rounded-xl border p-4",
              mine ? "bg-card" : "border-primary/20 bg-primary/5",
            )}
          >
            <div className="flex items-center gap-2.5">
              <Avatar className="size-7">
                <AvatarFallback className="text-[11px]">{initials(m.author.name)}</AvatarFallback>
              </Avatar>
              <span className="min-w-0 flex-1 truncate text-sm font-medium">
                {mine ? "You" : m.author.name}
              </span>
              <time
                dateTime={m.created_at}
                title={formatDateTime(m.created_at)}
                className="shrink-0 text-xs text-muted-foreground"
              >
                {timeAgo(m.created_at)}
              </time>
            </div>
            <p className="mt-3 text-sm leading-relaxed break-words whitespace-pre-wrap">{m.body}</p>
            {m.attachments.length ? (
              <div className="mt-3 flex flex-wrap gap-2">
                {m.attachments.map((a) => (
                  <AttachmentChip key={a.id} attachment={a} transport={transport} />
                ))}
              </div>
            ) : null}
          </li>
        );
      })}
    </ol>
  );
}

function useRefreshTicket(number: number) {
  const { slug } = usePortal();
  const queryClient = useQueryClient();
  return () =>
    Promise.all(
      [["ticket", number], ["messages", number], ["tickets"]].map((k) =>
        queryClient.invalidateQueries({ queryKey: ["portal", slug, "me", ...k] }),
      ),
    );
}

function Reply({ ticket }: { ticket: Schemas["PortalTicketOut"] }) {
  const { client, slug } = usePortal();
  const refresh = useRefreshTicket(ticket.number);
  const reopens = ticket.status === "RESOLVED";
  return (
    <Card>
      <CardContent>
        <MessageForm
          label="Reply"
          placeholder={
            reopens ? "Still need help? Replying reopens this request." : "Write a reply…"
          }
          submitLabel={reopens ? "Reply and reopen" : "Send reply"}
          onSubmit={async (body, attachmentIds) => {
            await call(
              client.api.POST("/api/v1/portal/{org_slug}/tickets/{number}/messages", {
                params: { path: { org_slug: slug, number: ticket.number } },
                body: { body, attachment_ids: attachmentIds },
              }),
            );
            toast.success("Reply sent");
            await refresh();
          }}
        />
      </CardContent>
    </Card>
  );
}

const SCORE_LABELS = ["", "Very poor", "Poor", "Okay", "Good", "Excellent"];

function Rating({ ticket }: { ticket: Schemas["PortalTicketOut"] }) {
  const { client, slug } = usePortal();
  const refresh = useRefreshTicket(ticket.number);
  const [score, setScore] = useState(0);
  const [hover, setHover] = useState(0);
  const [comment, setComment] = useState("");
  const [sending, setSending] = useState(false);

  if (ticket.csat) {
    return (
      <Card>
        <CardHeader>
          <CardTitle className="text-base">Thanks for your feedback</CardTitle>
          <CardDescription className="flex items-center gap-2">
            <Stars value={ticket.csat.score} /> {SCORE_LABELS[ticket.csat.score]}
          </CardDescription>
        </CardHeader>
        {ticket.csat.comment ? (
          <CardContent className="text-sm whitespace-pre-wrap">{ticket.csat.comment}</CardContent>
        ) : null}
      </Card>
    );
  }

  const shown = hover || score;
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">How did we do?</CardTitle>
        <CardDescription>Your rating helps the team improve. You can rate once.</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="flex items-center gap-1" role="radiogroup" aria-label="Rating">
          {[1, 2, 3, 4, 5].map((n) => (
            <button
              key={n}
              type="button"
              role="radio"
              aria-checked={score === n}
              aria-label={`${n} of 5: ${SCORE_LABELS[n]}`}
              className="rounded p-0.5 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
              onMouseEnter={() => setHover(n)}
              onMouseLeave={() => setHover(0)}
              onClick={() => setScore(n)}
            >
              <Star
                className={cn(
                  "size-7",
                  n <= shown ? "fill-amber-400 text-amber-400" : "text-muted-foreground/50",
                )}
                aria-hidden
              />
            </button>
          ))}
          <span className="ml-2 text-sm text-muted-foreground">{SCORE_LABELS[shown]}</span>
        </div>
        {score ? (
          <>
            <Textarea
              aria-label="Comment (optional)"
              placeholder="Anything you would like to add? (optional)"
              maxLength={1000}
              rows={3}
              value={comment}
              onChange={(e) => setComment(e.target.value)}
            />
            <Button
              disabled={sending}
              onClick={async () => {
                setSending(true);
                try {
                  await call(
                    client.api.POST("/api/v1/portal/{org_slug}/tickets/{number}/csat", {
                      params: { path: { org_slug: slug, number: ticket.number } },
                      body: { score, comment: comment.trim() || null },
                    }),
                  );
                  await refresh();
                } catch (error) {
                  toast.error(errorMessage(error));
                } finally {
                  setSending(false);
                }
              }}
            >
              {sending ? "Sending…" : "Send rating"}
            </Button>
          </>
        ) : null}
      </CardContent>
    </Card>
  );
}

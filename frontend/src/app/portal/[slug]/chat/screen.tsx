"use client";

import { Bot, CheckCircle2, Loader2, Send, UserRound } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { errorMessage } from "@/lib/api/client";
import {
  type ChatMessage,
  type Conversation,
  useChatAction,
  useMyConversations,
  useSendChat,
  useStartChat,
} from "@/lib/portal/chat";
import { usePortal } from "@/lib/portal/portal-provider";
import { cn } from "@/lib/utils";

export function ChatPage() {
  const { info, href } = usePortal();
  const conversations = useMyConversations();
  const start = useStartChat();
  const [selected, setSelected] = useState<string | null>(null);

  const list = conversations.data ?? [];
  const current =
    list.find((c) => c.id === selected) ?? list.find((c) => c.status === "ACTIVE") ?? null;

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Ask our assistant</h1>
        <p className="text-sm text-muted-foreground">
          An AI assistant answers from our help articles and can check your requests. You can talk
          to a person at any time.
        </p>
      </div>

      {info && !info.chat_enabled ? (
        <Card className="items-center gap-2 py-10 text-center">
          <Bot className="size-8 text-muted-foreground" aria-hidden />
          <p className="font-medium">The assistant is not available right now</p>
          <p className="text-sm text-muted-foreground">Our team can still help you.</p>
          <Button className="mt-2" nativeButton={false} render={<Link href={href("/new")} />}>
            Send a request
          </Button>
        </Card>
      ) : conversations.isPending ? (
        <Skeleton className="h-64 w-full" />
      ) : conversations.isError ? (
        <p className="text-sm text-destructive">{errorMessage(conversations.error)}</p>
      ) : current ? (
        <ChatWindow
          key={current.id}
          conversation={current}
          onNew={() => start.mutate(undefined, { onSuccess: (c) => setSelected(c.id) })}
          starting={start.isPending}
        />
      ) : (
        <Card className="items-center gap-3 py-10 text-center">
          <Bot className="size-8 text-muted-foreground" aria-hidden />
          <p className="font-medium">Ask a question to get started</p>
          <Button
            disabled={start.isPending}
            onClick={() => start.mutate(undefined, { onSuccess: (c) => setSelected(c.id) })}
          >
            {start.isPending ? "Starting…" : "Start a chat"}
          </Button>
          {start.error ? (
            <p className="text-sm text-destructive">{errorMessage(start.error)}</p>
          ) : null}
        </Card>
      )}
    </div>
  );
}

function ChatWindow({
  conversation,
  onNew,
  starting,
}: {
  conversation: Conversation;
  onNew: () => void;
  starting: boolean;
}) {
  const { href } = usePortal();
  const [text, setText] = useState("");
  const send = useSendChat(conversation.id);
  const handoff = useChatAction(conversation.id, "handoff");
  const resolved = useChatAction(conversation.id, "resolved");
  const end = useRef<HTMLDivElement>(null);
  const active = conversation.status === "ACTIVE";
  const pending = send.isPending ? send.variables : null;
  const lastIsAnswer = conversation.messages.at(-1)?.role === "ASSISTANT";

  useEffect(() => {
    end.current?.scrollIntoView({ block: "nearest" });
  }, [conversation.messages.length, pending]);

  function submit() {
    const value = text.trim();
    if (!value || send.isPending) return;
    send.mutate(value, { onSuccess: () => setText("") });
  }

  return (
    <Card className="gap-0 p-0">
      <div className="max-h-[60vh] min-h-64 space-y-4 overflow-y-auto p-4" aria-live="polite">
        {conversation.messages.length === 0 && !pending ? (
          <p className="text-center text-sm text-muted-foreground">
            Ask anything about our product or your requests.
          </p>
        ) : null}
        {conversation.messages.map((m) => (
          <Bubble key={m.id} message={m} />
        ))}
        {pending ? (
          <>
            <Bubble message={{ role: "USER", text: pending }} />
            <p className="flex items-center gap-2 text-sm text-muted-foreground">
              <Loader2 className="size-4 animate-spin" aria-hidden /> The assistant is writing…
            </p>
          </>
        ) : null}
        <div ref={end} />
      </div>

      {active ? (
        <div className="space-y-2 border-t p-3">
          {send.error ? (
            <p className="text-sm text-destructive">{errorMessage(send.error)}</p>
          ) : null}
          <form
            className="flex items-end gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              submit();
            }}
          >
            <Textarea
              aria-label="Your message"
              placeholder="Type your question…"
              rows={2}
              maxLength={2000}
              value={text}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  submit();
                }
              }}
            />
            <Button
              type="submit"
              size="icon"
              aria-label="Send"
              disabled={!text.trim() || send.isPending}
            >
              <Send aria-hidden />
            </Button>
          </form>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <Button
              variant="ghost"
              size="sm"
              disabled={handoff.isPending || send.isPending}
              onClick={() => handoff.mutate()}
            >
              <UserRound aria-hidden /> Talk to a person
            </Button>
            {lastIsAnswer ? (
              <Button
                variant="outline"
                size="sm"
                disabled={resolved.isPending || send.isPending}
                onClick={() => resolved.mutate()}
              >
                <CheckCircle2 aria-hidden /> This answered my question
              </Button>
            ) : null}
          </div>
          {handoff.error || resolved.error ? (
            <p className="text-sm text-destructive">
              {errorMessage(handoff.error ?? resolved.error)}
            </p>
          ) : null}
        </div>
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-2 border-t p-3 text-sm">
          {conversation.status === "HANDED_OFF" && conversation.ticket_number ? (
            <p>
              Our team took this over as{" "}
              <Link
                className="font-medium text-primary hover:underline"
                href={href(`/tickets/${conversation.ticket_number}`)}
              >
                request #{conversation.ticket_number}
              </Link>
              .
            </p>
          ) : (
            <p className="text-muted-foreground">Glad we could help. This chat has ended.</p>
          )}
          <Button size="sm" disabled={starting} onClick={onNew}>
            {starting ? "Starting…" : "Start a new chat"}
          </Button>
        </div>
      )}
    </Card>
  );
}

function Bubble({
  message,
}: {
  message: Pick<ChatMessage, "role" | "text"> & Partial<ChatMessage>;
}) {
  const mine = message.role === "USER";
  const segments = message.segments?.length
    ? message.segments
    : [{ text: message.text, sources: [] }];
  return (
    <div className={cn("flex flex-col gap-1", mine ? "items-end" : "items-start")}>
      <div
        className={cn(
          "max-w-[85%] rounded-2xl px-3.5 py-2 text-sm whitespace-pre-wrap",
          mine ? "bg-primary text-primary-foreground" : "bg-muted",
        )}
      >
        {segments.map((s, i) => (
          <span key={i}>
            {s.text}
            {s.sources.map((n) => (
              <sup key={n} className="ml-0.5 font-medium text-primary">
                [{n}]
              </sup>
            ))}
          </span>
        ))}
      </div>
      {!mine && message.sources?.length ? (
        <ol className="max-w-[85%] space-y-0.5 text-xs text-muted-foreground">
          {message.sources.map((s) => (
            <li key={s.index}>
              [{s.index}]{" "}
              {s.url ? (
                <a href={s.url} target="_blank" rel="noreferrer" className="hover:underline">
                  {s.title}
                </a>
              ) : (
                s.title
              )}
              {s.heading_path ? ` › ${s.heading_path}` : ""}
            </li>
          ))}
        </ol>
      ) : null}
      {!mine ? <p className="text-[0.7rem] text-muted-foreground">AI assistant</p> : null}
    </div>
  );
}

"use client";

import { ArrowUp, Bot, Check, CheckCircle2, Copy, History, Plus, UserRound } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { AiOrb, ThinkingDots } from "@/components/brand/ai-orb";
import { NeuralField } from "@/components/brand/neural-field";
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
    <div className="space-y-5">
      <div className="relative overflow-hidden rounded-3xl border bg-card p-6 shadow-[var(--shadow-soft)]">
        <NeuralField className="opacity-50 [mask-image:linear-gradient(90deg,transparent,black_60%)]" />
        <div className="relative flex items-center gap-4">
          <AiOrb
            size={56}
            state={info && !info.chat_enabled ? "off" : start.isPending ? "thinking" : "idle"}
          />
          <div>
            <h1 className="text-2xl font-semibold tracking-tight">Ask our assistant</h1>
            <p className="max-w-xl text-sm text-muted-foreground">
              An AI assistant answers from our help articles and can check your requests. You can
              talk to a person at any time.
            </p>
          </div>
        </div>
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
        <div className="grid gap-4 lg:grid-cols-[15rem_minmax(0,1fr)]">
          <ChatHistory
            list={list}
            currentId={current.id}
            onSelect={setSelected}
            onNew={() => start.mutate(undefined, { onSuccess: (c) => setSelected(c.id) })}
            starting={start.isPending}
            canStart={!list.some((c) => c.status === "ACTIVE")}
          />
          <ChatWindow
            key={current.id}
            conversation={current}
            onNew={() => start.mutate(undefined, { onSuccess: (c) => setSelected(c.id) })}
            starting={start.isPending}
          />
        </div>
      ) : (
        <Card className="items-center gap-3 py-12 text-center">
          <AiOrb size={72} />
          <p className="mt-2 font-medium">Ask a question to get started</p>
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
      <div className="max-h-[62vh] min-h-80 space-y-5 overflow-y-auto p-5" aria-live="polite">
        {conversation.messages.length === 0 && !pending ? (
          <div className="flex flex-col items-center gap-4 py-8 text-center">
            <AiOrb size={64} />
            <p className="text-sm text-muted-foreground">
              Ask anything about our product or your requests.
            </p>
            {active ? (
              <div className="flex max-w-lg flex-wrap justify-center gap-2">
                {SUGGESTIONS.map((q) => (
                  <button
                    key={q}
                    type="button"
                    onClick={() => setText(q)}
                    className="rounded-full border bg-card px-3 py-1.5 text-sm shadow-[var(--shadow-soft)] transition-all duration-150 hover:-translate-y-px hover:border-[color-mix(in_oklab,var(--ring)_40%,var(--border))] hover:text-primary focus-visible:ring-4 focus-visible:ring-ring/25 focus-visible:outline-none"
                  >
                    {q}
                  </button>
                ))}
              </div>
            ) : null}
          </div>
        ) : null}
        {conversation.messages.map((m) => (
          <Bubble key={m.id} message={m} />
        ))}
        {pending ? (
          <>
            <Bubble message={{ role: "USER", text: pending }} />
            <div className="flex items-center gap-2.5" role="status">
              <AiOrb size={28} state="thinking" />
              <span className="ai-card flex items-center gap-2 rounded-2xl rounded-tl-md border px-3.5 py-2.5 text-sm text-muted-foreground">
                <ThinkingDots /> Searching help articles and writing an answer…
              </span>
            </div>
          </>
        ) : null}
        <div ref={end} />
      </div>

      {active ? (
        <div className="space-y-2 border-t bg-[color-mix(in_oklab,var(--muted)_50%,transparent)] p-3">
          {send.error ? (
            <p className="text-sm text-destructive">{errorMessage(send.error)}</p>
          ) : null}
          <form
            className="flex items-end gap-2 rounded-2xl border bg-card p-1.5 shadow-[var(--shadow-lift)] transition-[border-color,box-shadow] focus-within:border-[color-mix(in_oklab,var(--ring)_50%,var(--border))] focus-within:shadow-[var(--glow)]"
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
              className="min-h-11 resize-none border-0 bg-transparent shadow-none focus-visible:ring-0 dark:bg-transparent"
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
              variant="ai"
              className="rounded-xl"
              disabled={!text.trim() || send.isPending}
            >
              <ArrowUp aria-hidden />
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

const SUGGESTIONS = [
  "What is the status of my open requests?",
  "How do I change my password?",
  "I was charged twice. What should I do?",
];

function ChatHistory({
  list,
  currentId,
  onSelect,
  onNew,
  starting,
  canStart,
}: {
  list: Conversation[];
  currentId: string;
  onSelect: (id: string) => void;
  onNew: () => void;
  starting: boolean;
  canStart: boolean;
}) {
  return (
    <nav aria-label="Your chats" className="surface flex flex-col gap-2 p-3 lg:self-start">
      <div className="flex items-center justify-between px-1">
        <p className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
          <History className="size-3.5" aria-hidden /> Your chats
        </p>
        {canStart ? (
          <Button
            size="icon-sm"
            variant="ghost"
            aria-label="New chat"
            disabled={starting}
            onClick={onNew}
          >
            <Plus aria-hidden />
          </Button>
        ) : null}
      </div>
      <ul className="flex gap-1 overflow-x-auto lg:flex-col">
        {list.map((c) => {
          const first = c.messages.find((m) => m.role === "USER")?.text;
          return (
            <li key={c.id} className="shrink-0 lg:shrink">
              <button
                type="button"
                onClick={() => onSelect(c.id)}
                aria-current={c.id === currentId ? "true" : undefined}
                className={cn(
                  "w-56 rounded-lg px-2.5 py-2 text-left transition-colors lg:w-full",
                  c.id === currentId ? "bg-secondary text-secondary-foreground" : "hover:bg-muted",
                )}
              >
                <span className="block truncate text-sm font-medium">{first ?? "New chat"}</span>
                <span className="block text-xs text-muted-foreground">
                  {c.status === "ACTIVE"
                    ? "Active"
                    : c.status === "HANDED_OFF"
                      ? "Passed to our team"
                      : "Ended"}{" "}
                  · {new Date(c.created_at).toLocaleDateString()}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

function CopyButton({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      aria-label={done ? "Copied" : "Copy answer"}
      onClick={() => {
        void navigator.clipboard.writeText(text).then(() => {
          setDone(true);
          setTimeout(() => setDone(false), 1500);
        });
      }}
      className="flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[0.7rem] text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
    >
      {done ? <Check className="size-3" aria-hidden /> : <Copy className="size-3" aria-hidden />}
      {done ? "Copied" : "Copy"}
    </button>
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
    <div
      className={cn(
        "flex animate-in gap-2.5 duration-300 fade-in-0 slide-in-from-bottom-1",
        mine ? "justify-end" : "justify-start",
      )}
    >
      {!mine ? <AiOrb size={28} className="mt-0.5" /> : null}
      <div className={cn("flex max-w-[85%] flex-col gap-1.5", mine ? "items-end" : "items-start")}>
        <div
          className={cn(
            "rounded-2xl px-3.5 py-2.5 text-sm leading-relaxed whitespace-pre-wrap",
            mine
              ? "rounded-tr-md bg-primary text-primary-foreground shadow-[0_4px_14px_-6px_rgb(37_99_235/0.6)]"
              : "ai-card rounded-tl-md border",
          )}
        >
          {segments.map((s, i) => (
            <span key={i}>
              {s.text}
              {s.sources.map((n) => (
                <sup key={n} className="ml-0.5 font-semibold text-primary">
                  [{n}]
                </sup>
              ))}
            </span>
          ))}
        </div>
        {!mine && message.sources?.length ? (
          <ol className="flex flex-wrap gap-1.5 text-xs">
            {message.sources.map((s) => (
              <li key={s.index}>
                {s.url ? (
                  <a
                    href={s.url}
                    target="_blank"
                    rel="noreferrer"
                    className="flex items-center gap-1 rounded-full border bg-card px-2 py-0.5 text-muted-foreground transition-colors hover:border-[color-mix(in_oklab,var(--ring)_40%,var(--border))] hover:text-primary"
                  >
                    <span className="font-semibold text-primary">{s.index}</span> {s.title}
                    {s.heading_path ? ` › ${s.heading_path}` : ""}
                  </a>
                ) : (
                  <span className="flex items-center gap-1 rounded-full border bg-card px-2 py-0.5 text-muted-foreground">
                    <span className="font-semibold text-primary">{s.index}</span> {s.title}
                    {s.heading_path ? ` › ${s.heading_path}` : ""}
                  </span>
                )}
              </li>
            ))}
          </ol>
        ) : null}
        {!mine ? (
          <div className="flex items-center gap-1">
            <p className="text-[0.7rem] text-muted-foreground">AI assistant</p>
            {message.id ? <CopyButton text={message.text} /> : null}
          </div>
        ) : null}
      </div>
    </div>
  );
}

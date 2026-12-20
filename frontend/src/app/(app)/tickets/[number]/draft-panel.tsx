"use client";

import { AlertTriangle, Loader2, Lock, Sparkles, X } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { type Draft, useDraftReply } from "@/lib/ai/queries";
import { errorMessage } from "@/lib/api/client";

/** Ask Claude for a reply grounded in the knowledge base, then review it before using it. */
export function DraftPanel({
  ticketId,
  onUse,
  onClose,
}: {
  ticketId: string;
  onUse: (text: string) => void;
  onClose: () => void;
}) {
  const [instruction, setInstruction] = useState("");
  const draft = useDraftReply(ticketId);

  return (
    <div className="mb-3 space-y-3 rounded-lg border bg-muted/40 p-3 text-sm">
      <div className="flex items-center justify-between gap-2">
        <p className="flex items-center gap-1.5 font-medium">
          <Sparkles className="size-4" aria-hidden /> Draft a reply with AI
        </p>
        <Button variant="ghost" size="icon-xs" aria-label="Close" onClick={onClose}>
          <X aria-hidden />
        </Button>
      </div>
      <form
        className="flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (!draft.isPending) draft.mutate(instruction);
        }}
      >
        <Input
          aria-label="Instruction for the draft (optional)"
          placeholder="Optional: e.g. offer a refund, keep it short"
          maxLength={500}
          value={instruction}
          onChange={(e) => setInstruction(e.target.value)}
        />
        <Button type="submit" disabled={draft.isPending}>
          {draft.isPending ? (
            <>
              <Loader2 className="animate-spin" aria-hidden /> Writing…
            </>
          ) : draft.data ? (
            "Try again"
          ) : (
            "Draft"
          )}
        </Button>
      </form>
      {draft.error ? <p className="text-destructive">{errorMessage(draft.error)}</p> : null}
      {draft.data ? <DraftResult draft={draft.data} onUse={onUse} /> : null}
    </div>
  );
}

function DraftResult({ draft, onUse }: { draft: Draft; onUse: (text: string) => void }) {
  return (
    <div className="space-y-3">
      {draft.warnings.includes("no_sources") ? (
        <Warning>
          No knowledge base article matched, so this draft is not backed by a source. Check every
          fact before sending.
        </Warning>
      ) : null}
      {draft.warnings.includes("needs_input") ? (
        <Warning>The draft has [Agent: …] notes where it needs information from you.</Warning>
      ) : null}
      <div className="rounded-md border bg-background p-3 whitespace-pre-wrap">
        {draft.segments.map((segment, i) => (
          <span key={i}>
            {segment.text}
            {segment.sources.map((n) => (
              <sup key={n} className="ml-0.5 font-medium text-primary">
                [{n}]
              </sup>
            ))}
          </span>
        ))}
      </div>
      {draft.sources.length ? (
        <ol className="space-y-1 text-xs text-muted-foreground">
          {draft.sources.map((s) => (
            <li key={s.index} className="flex gap-1.5">
              <span className="font-medium text-primary">[{s.index}]</span>
              <span>
                {s.title}
                {s.heading_path ? ` › ${s.heading_path}` : ""}
                {s.visibility === "INTERNAL" ? (
                  <span className="ml-1 inline-flex items-center gap-0.5 text-amber-700 dark:text-amber-300">
                    <Lock className="size-3" aria-hidden /> internal
                  </span>
                ) : null}
              </span>
            </li>
          ))}
        </ol>
      ) : null}
      <div className="flex items-center justify-between gap-2">
        <p className="text-xs text-muted-foreground">
          Written by AI ({draft.model}). Review it before sending.
        </p>
        <Button size="sm" variant="secondary" onClick={() => onUse(draft.text)}>
          Use this draft
        </Button>
      </div>
    </div>
  );
}

function Warning({ children }: { children: React.ReactNode }) {
  return (
    <p className="flex gap-1.5 rounded-md bg-amber-500/10 p-2 text-xs text-amber-800 dark:text-amber-200">
      <AlertTriangle className="size-3.5 shrink-0 translate-y-px" aria-hidden />
      {children}
    </p>
  );
}

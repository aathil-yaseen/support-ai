"use client";

import { useMutation } from "@tanstack/react-query";
import { Loader2, Lock, MessageSquare, Paperclip, Sparkles } from "lucide-react";
import { useRef, useState } from "react";
import { toast } from "sonner";

import { SimpleSelect } from "@/components/simple-select";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { useTicketAi } from "@/lib/ai/queries";
import { api, call, errorMessage, type Schemas } from "@/lib/api/client";
import { ACCEPTED_FILES, type Attachment, MAX_UPLOAD_BYTES, uploadFile } from "@/lib/tickets/files";
import { STATUS_LABELS, TRANSITIONS, type TicketStatus } from "@/lib/tickets/labels";
import { cn } from "@/lib/utils";

import { AttachmentChip } from "./attachment-chip";
import { DraftPanel } from "./draft-panel";
import { useTicketInvalidation } from "./use-ticket-actions";

type Mode = "PUBLIC" | "INTERNAL";
const KEEP = "keep";

export function Composer({ ticket }: { ticket: Schemas["TicketOut"] }) {
  const [mode, setMode] = useState<Mode>("PUBLIC");
  const [body, setBody] = useState("");
  const [files, setFiles] = useState<Attachment[]>([]);
  const [uploading, setUploading] = useState(0);
  const [nextStatus, setNextStatus] = useState<string>(KEEP);
  const [drafting, setDrafting] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const invalidate = useTicketInvalidation(ticket.id);
  const aiConfigured = useTicketAi(ticket.id).data?.configured ?? false;

  // A public reply on an open ticket moves it to "In progress" unless another status is chosen.
  const statusOptions = [
    {
      value: KEEP,
      label:
        mode === "PUBLIC" && ticket.status === "OPEN"
          ? "Then: In progress"
          : `Then: keep ${STATUS_LABELS[ticket.status].toLowerCase()}`,
    },
    ...TRANSITIONS[ticket.status]
      .filter((s) => !(mode === "PUBLIC" && ticket.status === "OPEN" && s === "IN_PROGRESS"))
      .map((s) => ({ value: s, label: `Then: ${STATUS_LABELS[s]}` })),
  ];

  const send = useMutation({
    mutationFn: () =>
      call(
        api.POST("/api/v1/tickets/{ticket_id}/messages", {
          params: { path: { ticket_id: ticket.id } },
          body: {
            body,
            visibility: mode,
            attachment_ids: files.map((f) => f.id),
            status: nextStatus === KEEP ? null : (nextStatus as TicketStatus),
          },
        }),
      ),
    onSuccess: () => {
      setBody("");
      setFiles([]);
      setNextStatus(KEEP);
      toast.success(mode === "PUBLIC" ? "Reply sent" : "Note added");
      void invalidate();
    },
    onError: (error) => toast.error(errorMessage(error)),
  });

  async function addFiles(list: FileList | null) {
    if (!list) return;
    const picked = Array.from(list).slice(0, 10 - files.length);
    for (const file of picked) {
      if (file.size > MAX_UPLOAD_BYTES) {
        toast.error(`${file.name} is larger than 15 MB.`);
        continue;
      }
      setUploading((n) => n + 1);
      try {
        const uploaded = await uploadFile(file);
        setFiles((current) => [...current, uploaded]);
      } catch (error) {
        toast.error(`${file.name}: ${errorMessage(error)}`);
      } finally {
        setUploading((n) => n - 1);
      }
    }
  }

  const canSend = body.trim().length > 0 && uploading === 0 && !send.isPending;

  return (
    <form
      className={cn(
        "sticky bottom-3 z-10 rounded-2xl border bg-card/95 p-3 shadow-[var(--shadow-lift)] backdrop-blur-xl transition-colors focus-within:border-[color-mix(in_oklab,var(--ring)_45%,var(--border))]",
        mode === "INTERNAL" && "border-amber-500/50 bg-amber-500/5",
      )}
      onSubmit={(e) => {
        e.preventDefault();
        if (canSend) send.mutate();
      }}
    >
      <div className="mb-2 flex gap-1" role="radiogroup" aria-label="Message type">
        <ModeButton active={mode === "PUBLIC"} onClick={() => setMode("PUBLIC")}>
          <MessageSquare aria-hidden /> Reply to customer
        </ModeButton>
        <ModeButton active={mode === "INTERNAL"} onClick={() => setMode("INTERNAL")}>
          <Lock aria-hidden /> Internal note
        </ModeButton>
      </div>
      {drafting && mode === "PUBLIC" ? (
        <DraftPanel
          ticketId={ticket.id}
          onClose={() => setDrafting(false)}
          onUse={(text) => {
            if (body.trim() && !window.confirm("Replace what you have written with the draft?")) {
              return;
            }
            setBody(text);
            setDrafting(false);
          }}
        />
      ) : null}
      <Textarea
        aria-label={mode === "PUBLIC" ? "Reply" : "Internal note"}
        placeholder={
          mode === "PUBLIC"
            ? `Write to ${ticket.customer.name || ticket.customer.email || "the customer"}…`
            : "Only your team can see notes."
        }
        rows={4}
        maxLength={20000}
        className="max-h-96 border-0 bg-transparent px-1 shadow-none focus-visible:ring-0 dark:bg-transparent"
        value={body}
        onChange={(e) => setBody(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && canSend) {
            e.preventDefault();
            send.mutate();
          }
        }}
      />
      {files.length || uploading ? (
        <div className="mt-2 flex flex-wrap gap-2">
          {files.map((f) => (
            <AttachmentChip
              key={f.id}
              attachment={f}
              onRemove={() => setFiles((current) => current.filter((x) => x.id !== f.id))}
            />
          ))}
          {uploading ? (
            <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
              <Loader2 className="size-3.5 animate-spin" aria-hidden /> Uploading…
            </span>
          ) : null}
        </div>
      ) : null}
      <div className="mt-2 flex flex-wrap items-center justify-between gap-2 border-t pt-2">
        <div>
          <input
            ref={fileInput}
            type="file"
            multiple
            hidden
            accept={ACCEPTED_FILES}
            onChange={(e) => {
              void addFiles(e.target.files);
              e.target.value = "";
            }}
          />
          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={files.length >= 10}
            onClick={() => fileInput.current?.click()}
          >
            <Paperclip aria-hidden /> Attach
          </Button>
          {aiConfigured && mode === "PUBLIC" && !drafting ? (
            <Button type="button" variant="ghost" size="sm" onClick={() => setDrafting(true)}>
              <Sparkles aria-hidden /> Draft with AI
            </Button>
          ) : null}
        </div>
        <div className="flex items-center gap-2">
          <SimpleSelect
            aria-label="Status after sending"
            className="w-52"
            value={nextStatus}
            options={statusOptions}
            onChange={setNextStatus}
          />
          <Button type="submit" disabled={!canSend}>
            {send.isPending ? "Sending…" : mode === "PUBLIC" ? "Send reply" : "Add note"}
          </Button>
        </div>
      </div>
    </form>
  );
}

function ModeButton({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <Button
      type="button"
      size="sm"
      variant={active ? "secondary" : "ghost"}
      role="radio"
      aria-checked={active}
      onClick={onClick}
    >
      {children}
    </Button>
  );
}

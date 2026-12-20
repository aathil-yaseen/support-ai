"use client";

import { Loader2, Paperclip } from "lucide-react";
import { useMemo, useRef, useState } from "react";
import { toast } from "sonner";

import { AttachmentChip } from "@/app/(app)/tickets/[number]/attachment-chip";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { errorMessage } from "@/lib/api/client";
import type { PortalClient } from "@/lib/portal/client";
import { usePortal } from "@/lib/portal/portal-provider";
import {
  ACCEPTED_FILES,
  type Attachment,
  type FileTransport,
  MAX_UPLOAD_BYTES,
  uploadFile,
} from "@/lib/tickets/files";
import type { TicketStatus } from "@/lib/tickets/labels";
import { cn } from "@/lib/utils";

/** Status names as a customer reads them. */
export const CUSTOMER_STATUS: Record<TicketStatus, { label: string; className: string }> = {
  OPEN: { label: "Received", className: "bg-sky-500/12 text-sky-700 dark:text-sky-300" },
  IN_PROGRESS: { label: "In progress", className: "bg-primary/12 text-primary" },
  WAITING_FOR_CUSTOMER: {
    label: "Waiting for your reply",
    className: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
  },
  RESOLVED: {
    label: "Resolved",
    className: "bg-emerald-500/12 text-emerald-700 dark:text-emerald-300",
  },
  CLOSED: { label: "Closed", className: "bg-muted text-muted-foreground" },
};

export function CustomerStatus({ status }: { status: TicketStatus }) {
  const s = CUSTOMER_STATUS[status];
  return (
    <span
      className={cn("rounded-full px-2 py-0.5 text-xs font-medium whitespace-nowrap", s.className)}
    >
      {s.label}
    </span>
  );
}

export function portalFiles(client: PortalClient): FileTransport {
  return {
    upload: (form) => client.request("/files", { method: "POST", body: form }),
    download: (id) => client.request(`/files/${id}`),
  };
}

export function usePortalFiles() {
  const { client } = usePortal();
  return useMemo(() => portalFiles(client), [client]);
}

/** Message box with attachments, for a new request and for replies. */
export function MessageForm({
  label,
  placeholder,
  submitLabel,
  onSubmit,
  children,
  disabled,
  onBodyChange,
  beforeActions,
}: {
  label: string;
  placeholder: string;
  submitLabel: string;
  onSubmit: (body: string, attachmentIds: string[]) => Promise<unknown>;
  children?: React.ReactNode;
  disabled?: boolean;
  onBodyChange?: (body: string) => void;
  /** Shown between the text and the send button (for example, suggested articles). */
  beforeActions?: React.ReactNode;
}) {
  const transport = usePortalFiles();
  const [body, setBody] = useState("");
  const [files, setFiles] = useState<Attachment[]>([]);
  const [uploading, setUploading] = useState(0);
  const [sending, setSending] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);

  async function addFiles(list: FileList | null) {
    if (!list) return;
    for (const file of Array.from(list).slice(0, 10 - files.length)) {
      if (file.size > MAX_UPLOAD_BYTES) {
        toast.error(`${file.name} is larger than 15 MB.`);
        continue;
      }
      setUploading((n) => n + 1);
      try {
        const uploaded = await uploadFile(file, transport);
        setFiles((current) => [...current, uploaded]);
      } catch (error) {
        toast.error(`${file.name}: ${errorMessage(error)}`);
      } finally {
        setUploading((n) => n - 1);
      }
    }
  }

  const canSend = !disabled && body.trim().length > 0 && uploading === 0 && !sending;

  async function submit() {
    if (!canSend) return;
    setSending(true);
    try {
      await onSubmit(
        body.trim(),
        files.map((f) => f.id),
      );
      setBody("");
      setFiles([]);
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setSending(false);
    }
  }

  return (
    <form
      className="flex flex-col gap-3"
      onSubmit={(e) => {
        e.preventDefault();
        void submit();
      }}
    >
      {children}
      <Textarea
        aria-label={label}
        placeholder={placeholder}
        rows={5}
        maxLength={20000}
        value={body}
        onChange={(e) => {
          setBody(e.target.value);
          onBodyChange?.(e.target.value);
        }}
        onKeyDown={(e) => {
          if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
            e.preventDefault();
            void submit();
          }
        }}
      />
      {files.length || uploading ? (
        <div className="flex flex-wrap gap-2">
          {files.map((f) => (
            <AttachmentChip
              key={f.id}
              attachment={f}
              transport={transport}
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
      {beforeActions}
      <div className="flex items-center gap-2">
        <input
          ref={fileInput}
          type="file"
          multiple
          accept={ACCEPTED_FILES}
          className="hidden"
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
          <Paperclip aria-hidden /> Attach files
        </Button>
        <span className="hidden text-xs text-muted-foreground sm:inline">Up to 15 MB each</span>
        <Button type="submit" className="ml-auto" disabled={!canSend}>
          {sending ? "Sending…" : submitLabel}
        </Button>
      </div>
    </form>
  );
}

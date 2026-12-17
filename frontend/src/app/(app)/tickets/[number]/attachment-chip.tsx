"use client";

import { FileText, Loader2, X } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { errorMessage } from "@/lib/api/client";
import {
  type Attachment,
  downloadAttachment,
  type FileTransport,
  staffFiles,
} from "@/lib/tickets/files";
import { fileSize } from "@/lib/tickets/labels";

export function AttachmentChip({
  attachment,
  onRemove,
  transport = staffFiles,
}: {
  attachment: Attachment;
  onRemove?: () => void;
  transport?: FileTransport;
}) {
  const [busy, setBusy] = useState(false);
  return (
    <span className="inline-flex max-w-full items-center gap-1.5 rounded-md border bg-background py-1 pr-1 pl-2 text-xs">
      <button
        type="button"
        className="inline-flex min-w-0 items-center gap-1.5 hover:underline"
        title={`Download ${attachment.filename}`}
        disabled={busy}
        onClick={async () => {
          setBusy(true);
          try {
            await downloadAttachment(attachment, transport);
          } catch (error) {
            toast.error(errorMessage(error));
          } finally {
            setBusy(false);
          }
        }}
      >
        {busy ? (
          <Loader2 className="size-3.5 shrink-0 animate-spin" aria-hidden />
        ) : (
          <FileText className="size-3.5 shrink-0" aria-hidden />
        )}
        <span className="truncate">{attachment.filename}</span>
        <span className="shrink-0 text-muted-foreground">{fileSize(attachment.size_bytes)}</span>
      </button>
      {onRemove ? (
        <button
          type="button"
          className="rounded p-0.5 text-muted-foreground hover:bg-muted hover:text-foreground"
          aria-label={`Remove ${attachment.filename}`}
          onClick={onRemove}
        >
          <X className="size-3.5" aria-hidden />
        </button>
      ) : (
        <span className="w-1" />
      )}
    </span>
  );
}

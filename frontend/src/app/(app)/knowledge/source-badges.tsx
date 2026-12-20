import { FileText, Globe, Loader2, MessageCircleQuestion, NotebookPen } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import {
  STATUS_LABELS,
  type SourceStatus,
  type SourceType,
  type Visibility,
} from "@/lib/knowledge/queries";
import { cn } from "@/lib/utils";

export const SOURCE_ICONS: Record<SourceType, typeof FileText> = {
  FILE: FileText,
  URL: Globe,
  FAQ: MessageCircleQuestion,
  ARTICLE: NotebookPen,
};

const STATUS_STYLES: Record<SourceStatus, string> = {
  PENDING: "bg-muted text-muted-foreground",
  PROCESSING: "bg-sky-500/10 text-sky-700 dark:text-sky-300",
  READY: "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300",
  FAILED: "bg-destructive/10 text-destructive",
};

export function StatusBadge({ status }: { status: SourceStatus }) {
  const busy = status === "PENDING" || status === "PROCESSING";
  return (
    <Badge className={cn("gap-1 border-transparent", STATUS_STYLES[status])}>
      {busy ? <Loader2 className="size-3 animate-spin" aria-hidden /> : null}
      {STATUS_LABELS[status]}
    </Badge>
  );
}

export function VisibilityBadge({ visibility }: { visibility: Visibility }) {
  return visibility === "PUBLIC" ? (
    <Badge variant="outline">Public</Badge>
  ) : (
    <Badge variant="secondary">Internal</Badge>
  );
}

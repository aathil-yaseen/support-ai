"use client";

import { BookOpen, ChevronDown, Plus, Search } from "lucide-react";
import Link from "next/link";
import { useDeferredValue, useState } from "react";

import { PageHeader } from "@/components/page-header";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { errorMessage } from "@/lib/api/client";
import { useAuth } from "@/lib/auth/auth-provider";
import { formatDateTime } from "@/lib/format";
import {
  SOURCE_TYPE_LABELS,
  type Source,
  type SourceType,
  useKnowledgeCounts,
  useKnowledgeSources,
  useSuggestionInsights,
} from "@/lib/knowledge/queries";
import { cn } from "@/lib/utils";

import { type AddKind, AddSourceDialog } from "./add-source-dialogs";
import { SOURCE_ICONS, StatusBadge, VisibilityBadge } from "./source-badges";

const FILTERS: { id: SourceType | "ALL"; label: string }[] = [
  { id: "ALL", label: "All" },
  { id: "FILE", label: "Documents" },
  { id: "URL", label: "Web pages" },
  { id: "FAQ", label: "FAQs" },
  { id: "ARTICLE", label: "Articles" },
];

const ADD_ITEMS: { kind: AddKind; label: string; type: SourceType }[] = [
  { kind: "file", label: "Upload a document", type: "FILE" },
  { kind: "url", label: "Import a web page", type: "URL" },
  { kind: "faq", label: "Add an FAQ entry", type: "FAQ" },
  { kind: "article", label: "Write an article", type: "ARTICLE" },
];

export function KnowledgeView() {
  const { can } = useAuth();
  const canWrite = can("knowledge:write");
  const [filter, setFilter] = useState<SourceType | "ALL">("ALL");
  const [query, setQuery] = useState("");
  const q = useDeferredValue(query.trim());
  const [adding, setAdding] = useState<AddKind | null>(null);
  const sources = useKnowledgeSources(filter, q);
  const counts = useKnowledgeCounts();
  const items = sources.data?.pages.flatMap((p) => p.items) ?? [];

  return (
    <>
      <PageHeader
        icon={BookOpen}
        title="Knowledge base"
        description="Documents, pages and answers your team and the AI assistant can draw on."
        actions={
          <>
            <Button
              variant="outline"
              render={<Link href="/knowledge/search" />}
              nativeButton={false}
            >
              <Search aria-hidden /> Test search
            </Button>
            {canWrite ? (
              <DropdownMenu>
                <DropdownMenuTrigger render={<Button />}>
                  <Plus aria-hidden /> Add source <ChevronDown aria-hidden />
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="min-w-52">
                  {ADD_ITEMS.map(({ kind, label, type }) => {
                    const Icon = SOURCE_ICONS[type];
                    return (
                      <DropdownMenuItem key={kind} onClick={() => setAdding(kind)}>
                        <Icon aria-hidden /> {label}
                      </DropdownMenuItem>
                    );
                  })}
                </DropdownMenuContent>
              </DropdownMenu>
            ) : null}
          </>
        }
      />

      <dl className="mb-6 grid grid-cols-2 gap-3 sm:grid-cols-4">
        {(
          [
            ["Sources", counts.data?.total],
            ["Ready", counts.data?.ready],
            ["Processing", counts.data?.processing],
            ["Searchable chunks", counts.data?.chunks],
          ] as const
        ).map(([label, value]) => (
          <div key={label} className="rounded-lg border bg-card px-4 py-3">
            <dt className="text-xs text-muted-foreground">{label}</dt>
            <dd className="mt-1 text-xl font-semibold tabular-nums">
              {value ?? <Skeleton className="h-7 w-10" />}
            </dd>
          </div>
        ))}
      </dl>
      {counts.data && counts.data.failed > 0 ? (
        <p className="-mt-3 mb-4 text-sm text-destructive">
          {counts.data.failed === 1
            ? "1 source failed to index."
            : `${counts.data.failed} sources failed to index.`}{" "}
          Open it to see why.
        </p>
      ) : null}

      <SuggestionStats />

      <div className="mb-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <nav aria-label="Source types" className="flex gap-1 overflow-x-auto">
          {FILTERS.map((f) => (
            <Button
              key={f.id}
              size="sm"
              variant={filter === f.id ? "secondary" : "ghost"}
              aria-pressed={filter === f.id}
              onClick={() => setFilter(f.id)}
            >
              {f.label}
            </Button>
          ))}
        </nav>
        <div role="search" className="relative sm:w-72">
          <Search
            className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground"
            aria-hidden
          />
          <Input
            type="search"
            aria-label="Search sources"
            placeholder="Search by title, file or address"
            className="pl-8"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
      </div>

      <Card>
        <CardContent className="px-0">
          {sources.isError ? (
            <p className="px-6 text-sm text-destructive">{errorMessage(sources.error)}</p>
          ) : sources.isPending ? (
            <div className="space-y-2 px-6">
              {[0, 1, 2].map((i) => (
                <Skeleton key={i} className="h-10 w-full" />
              ))}
            </div>
          ) : items.length === 0 ? (
            <EmptyState
              searching={!!q || filter !== "ALL"}
              canWrite={canWrite}
              onAdd={() => setAdding("file")}
            />
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="pl-6">Source</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead className="hidden sm:table-cell">Visibility</TableHead>
                  <TableHead className="hidden text-right md:table-cell">Chunks</TableHead>
                  <TableHead className="hidden pr-6 lg:table-cell">Updated</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {items.map((source) => (
                  <SourceRow key={source.id} source={source} />
                ))}
              </TableBody>
            </Table>
          )}
          {sources.hasNextPage ? (
            <div className="px-6 pt-4">
              <Button
                variant="outline"
                size="sm"
                onClick={() => void sources.fetchNextPage()}
                disabled={sources.isFetchingNextPage}
              >
                {sources.isFetchingNextPage ? "Loading…" : "Load more"}
              </Button>
            </div>
          ) : null}
        </CardContent>
      </Card>

      {canWrite ? (
        <AddSourceDialog kind={adding} onOpenChange={(o) => !o && setAdding(null)} />
      ) : null}
    </>
  );
}

function subtitle(source: Source) {
  if (source.type === "URL") return source.source_url;
  if (source.type === "FILE") return source.file_name;
  return SOURCE_TYPE_LABELS[source.type];
}

function SourceRow({ source }: { source: Source }) {
  const Icon = SOURCE_ICONS[source.type];
  return (
    <TableRow className="relative">
      <TableCell className="max-w-0 pl-6 sm:max-w-md">
        <div className="flex items-center gap-3">
          <Icon
            className="size-4 shrink-0 text-muted-foreground"
            aria-label={SOURCE_TYPE_LABELS[source.type]}
          />
          <div className="min-w-0">
            <Link
              href={`/knowledge/${source.id}`}
              className="block truncate font-medium after:absolute after:inset-0 hover:underline"
            >
              {source.title}
            </Link>
            <p className="truncate text-xs text-muted-foreground">{subtitle(source)}</p>
          </div>
        </div>
      </TableCell>
      <TableCell>
        <StatusBadge status={source.status} />
      </TableCell>
      <TableCell className="hidden sm:table-cell">
        <VisibilityBadge visibility={source.visibility} />
      </TableCell>
      <TableCell className="hidden text-right tabular-nums md:table-cell">
        {source.chunk_count}
      </TableCell>
      <TableCell className="hidden pr-6 text-sm text-muted-foreground lg:table-cell">
        {formatDateTime(source.updated_at)}
      </TableCell>
    </TableRow>
  );
}

function EmptyState({
  searching,
  canWrite,
  onAdd,
}: {
  searching: boolean;
  canWrite: boolean;
  onAdd: () => void;
}) {
  return (
    <div className={cn("flex flex-col items-center gap-2 px-6 py-10 text-center")}>
      <BookOpen className="size-8 text-muted-foreground" aria-hidden />
      <p className="font-medium">{searching ? "No matching sources" : "No knowledge yet"}</p>
      <p className="max-w-sm text-sm text-muted-foreground">
        {searching
          ? "Try another search or type."
          : "Add help articles, policies, product docs or FAQs. They are split into sections and indexed for search."}
      </p>
      {!searching && canWrite ? (
        <Button className="mt-2" onClick={onAdd}>
          <Plus aria-hidden /> Upload a document
        </Button>
      ) : null}
    </div>
  );
}

/** What portal suggestions led to, as customers reported it (not estimated). */
function SuggestionStats() {
  const insights = useSuggestionInsights();
  const data = insights.data;
  if (!data || data.sessions === 0) return null;
  const pct = (n: number) => `${Math.round((n / data.sessions) * 100)}%`;
  const times = (n: number) => (n === 1 ? "once" : `${n} times`);
  return (
    <p className="mb-6 rounded-lg border bg-card px-4 py-3 text-sm text-muted-foreground">
      <span className="font-medium text-foreground">
        Portal suggestions, last {data.days} days:
      </span>{" "}
      shown for {data.sessions} new {data.sessions === 1 ? "request" : "requests"}. The customer
      said it answered their question {times(data.resolved)} ({pct(data.resolved)}), sent the
      request anyway {times(data.tickets)} ({pct(data.tickets)}), and left without saying{" "}
      {times(data.abandoned)} ({pct(data.abandoned)}).
    </p>
  );
}

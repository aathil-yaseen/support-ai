"use client";

import { useInfiniteQuery, useQuery } from "@tanstack/react-query";

import { ApiError, api, authorizedFetch, call, ensureOk, type Schemas } from "@/lib/api/client";
import { useOrgKey } from "@/lib/api/queries";

export type Source = Schemas["SourceOut"];
export type SourceDetail = Schemas["SourceDetail"];
export type SourceType = Schemas["SourceType"];
export type SourceStatus = Schemas["SourceStatus"];
export type Visibility = Schemas["KnowledgeVisibility"];

export const MAX_KNOWLEDGE_UPLOAD_BYTES = 20 * 1024 * 1024;
export const ACCEPTED_KNOWLEDGE_FILES = ".pdf,.docx,.txt,.md,.csv";

/** Sources still being processed are re-checked now and then, in case a live update is missed. */
const busy = (status: SourceStatus) => status === "PENDING" || status === "PROCESSING";

export function useKnowledgeSources(type: SourceType | "ALL", q: string) {
  const org = useOrgKey();
  return useInfiniteQuery({
    queryKey: [org, "knowledge", "sources", type, q],
    initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam }) =>
      call(
        api.GET("/api/v1/knowledge/sources", {
          params: {
            query: {
              type: type === "ALL" ? undefined : type,
              q: q || undefined,
              cursor: pageParam,
              limit: 50,
            },
          },
        }),
      ),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    refetchInterval: (query) =>
      query.state.data?.pages.some((p) => p.items.some((s) => busy(s.status))) ? 4000 : false,
  });
}

export function useKnowledgeCounts() {
  const org = useOrgKey();
  return useQuery({
    queryKey: [org, "knowledge", "counts"],
    queryFn: () => call(api.GET("/api/v1/knowledge/counts")),
  });
}

export function useSuggestionInsights() {
  const org = useOrgKey();
  return useQuery({
    queryKey: [org, "knowledge", "insights"],
    queryFn: () => call(api.GET("/api/v1/knowledge/insights", { params: { query: { days: 30 } } })),
  });
}

export function useKnowledgeSource(id: string) {
  const org = useOrgKey();
  return useQuery({
    queryKey: [org, "knowledge", "source", id],
    queryFn: () =>
      call(
        api.GET("/api/v1/knowledge/sources/{source_id}", { params: { path: { source_id: id } } }),
      ),
    retry: (count, error) => !(error instanceof ApiError && error.status === 404) && count < 2,
    refetchInterval: (query) => (query.state.data && busy(query.state.data.status) ? 3000 : false),
  });
}

export function useKnowledgeChunks(id: string, enabled: boolean) {
  const org = useOrgKey();
  return useQuery({
    queryKey: [org, "knowledge", "chunks", id],
    queryFn: () =>
      call(
        api.GET("/api/v1/knowledge/sources/{source_id}/chunks", {
          params: { path: { source_id: id } },
        }),
      ),
    enabled,
  });
}

export async function uploadKnowledgeFile(
  file: File,
  title: string,
  visibility: Visibility,
): Promise<Source> {
  const form = new FormData();
  form.append("file", file);
  if (title.trim()) form.append("title", title.trim());
  form.append("visibility", visibility);
  const response = await ensureOk(
    await authorizedFetch("/api/v1/knowledge/sources/files", { method: "POST", body: form }),
  );
  return (await response.json()) as Source;
}

export const SOURCE_TYPE_LABELS: Record<SourceType, string> = {
  FILE: "Document",
  URL: "Web page",
  FAQ: "FAQ",
  ARTICLE: "Article",
};

export const STATUS_LABELS: Record<SourceStatus, string> = {
  PENDING: "Queued",
  PROCESSING: "Processing",
  READY: "Ready",
  FAILED: "Failed",
};

export const VISIBILITY_OPTIONS: { value: Visibility; label: string }[] = [
  { value: "PUBLIC", label: "Public: can be shown to customers" },
  { value: "INTERNAL", label: "Internal: staff only" },
];

export function formatBytes(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

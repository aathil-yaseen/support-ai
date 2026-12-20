"use client";

import { useMutation } from "@tanstack/react-query";
import { ArrowLeft, Search, SearchCheck } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { PageHeader } from "@/components/page-header";
import { SimpleSelect } from "@/components/simple-select";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Field, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { api, call, errorMessage, type Schemas } from "@/lib/api/client";
import { SOURCE_TYPE_LABELS } from "@/lib/knowledge/queries";

import { SOURCE_ICONS, VisibilityBadge } from "../source-badges";

type Mode = Schemas["SearchRequest"]["mode"];
type Hit = Schemas["SearchHitOut"];

const MODES: { value: NonNullable<Mode>; label: string }[] = [
  { value: "hybrid", label: "Hybrid: meaning + keywords (what the product uses)" },
  { value: "vector", label: "Meaning only (embeddings)" },
  { value: "keyword", label: "Keywords only (full-text search)" },
];

const AUDIENCES = [
  { value: "staff", label: "Staff: public and internal content" },
  { value: "customer", label: "Customer: public content only" },
];

export function SearchPlayground() {
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<NonNullable<Mode>>("hybrid");
  const [audience, setAudience] = useState("staff");
  const run = useMutation({
    mutationFn: (q: string) =>
      call(
        api.POST("/api/v1/knowledge/search", {
          body: { query: q, mode, include_internal: audience === "staff", limit: 8, rerank: true },
        }),
      ),
  });
  const result = run.data;

  return (
    <>
      <div className="mb-4">
        <Link
          href="/knowledge"
          className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"
        >
          <ArrowLeft className="size-4" aria-hidden /> Knowledge base
        </Link>
      </div>
      <PageHeader
        icon={SearchCheck}
        title="Test search"
        description="Ask a question the way a customer would, and see which passages the knowledge base finds and why."
      />

      <Card className="mb-6">
        <CardContent>
          <form
            className="grid gap-4 md:grid-cols-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (query.trim().length >= 2) run.mutate(query.trim());
            }}
          >
            <Field className="md:col-span-2">
              <FieldLabel htmlFor="search-query">Question</FieldLabel>
              <div className="flex gap-2">
                <Input
                  id="search-query"
                  value={query}
                  maxLength={500}
                  placeholder="How long do refunds take?"
                  onChange={(e) => setQuery(e.target.value)}
                />
                <Button type="submit" disabled={run.isPending || query.trim().length < 2}>
                  <Search aria-hidden /> Search
                </Button>
              </div>
            </Field>
            <Field>
              <FieldLabel htmlFor="search-mode">Method</FieldLabel>
              <SimpleSelect
                id="search-mode"
                value={mode}
                onChange={(v) => setMode(v as NonNullable<Mode>)}
                options={MODES}
              />
            </Field>
            <Field>
              <FieldLabel htmlFor="search-audience">Search as</FieldLabel>
              <SimpleSelect
                id="search-audience"
                value={audience}
                onChange={setAudience}
                options={AUDIENCES}
              />
            </Field>
          </form>
        </CardContent>
      </Card>

      {run.isError ? <p className="text-sm text-destructive">{errorMessage(run.error)}</p> : null}

      {result ? (
        <section aria-label="Results" className="space-y-3">
          <p className="text-sm text-muted-foreground">
            {result.hits.length === 0
              ? `No passage passed the minimum score (similarity ${Math.round(result.min_similarity * 100)}%${result.reranked ? `, re-rank score ${result.min_rerank_score}` : ""}), out of ${result.candidates} candidates. The knowledge base has no good answer to this yet.`
              : `${result.hits.length} of ${result.candidates} candidates passed the minimum score.`}{" "}
            Took {Math.round(Object.values(result.timings_ms).reduce((a, b) => a + b, 0))} ms
            (embedding {result.timings_ms.embed} ms
            {result.reranked ? `, re-ranking ${result.timings_ms.rerank} ms` : ""}).
            {result.rerank_model ? null : " Re-ranking is off."}
          </p>
          <ol className="space-y-3">
            {result.hits.map((hit, index) => (
              <HitCard key={hit.chunk_id} hit={hit} rank={index + 1} />
            ))}
          </ol>
        </section>
      ) : null}
    </>
  );
}

function HitCard({ hit, rank }: { hit: Hit; rank: number }) {
  const Icon = SOURCE_ICONS[hit.source_type];
  return (
    <li>
      <Card>
        <CardContent className="space-y-2">
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="font-semibold tabular-nums">#{rank}</span>
            <Icon
              className="size-4 text-muted-foreground"
              aria-label={SOURCE_TYPE_LABELS[hit.source_type]}
            />
            <Link href={`/knowledge/${hit.source_id}`} className="font-medium hover:underline">
              {hit.source_title}
            </Link>
            <VisibilityBadge visibility={hit.visibility} />
          </div>
          {hit.heading_path ? (
            <p className="text-xs text-muted-foreground">
              {hit.heading_path}
              {hit.page ? ` · page ${hit.page}` : ""}
            </p>
          ) : null}
          <p className="text-sm whitespace-pre-wrap">{hit.content}</p>
          <div className="flex flex-wrap gap-2 pt-1">
            <Badge
              variant="secondary"
              title="Cosine similarity between the question and the passage"
            >
              Similarity {Math.round(hit.similarity * 100)}%
            </Badge>
            <Badge variant="outline" title="Position in the embedding search">
              {hit.vector_rank ? `Meaning #${hit.vector_rank}` : "Not in meaning results"}
            </Badge>
            <Badge variant="outline" title="Position in the full-text search">
              {hit.keyword_rank ? `Keywords #${hit.keyword_rank}` : "No keyword match"}
            </Badge>
            {hit.rerank_score != null ? (
              <Badge variant="outline" title="Cross-encoder score">
                Re-rank {hit.rerank_score.toFixed(2)}
              </Badge>
            ) : null}
          </div>
        </CardContent>
      </Card>
    </li>
  );
}

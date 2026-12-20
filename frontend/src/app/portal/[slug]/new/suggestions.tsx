"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { CheckCircle2, ExternalLink, Lightbulb } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { call, errorMessage } from "@/lib/api/client";
import { usePortal } from "@/lib/portal/portal-provider";

const MIN_CHARS = 15;
const DEBOUNCE_MS = 700;

/** Waits until the customer pauses typing before searching. */
function useDebounced(value: string, delay: number) {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return debounced;
}

/**
 * Help articles that may answer the request, found while the customer writes it. Saying one
 * helped is recorded (so deflection is measured, not assumed); sending the request anyway is
 * always possible.
 */
export function Suggestions({ text, sessionKey }: { text: string; sessionKey: string }) {
  const { client, slug, href } = usePortal();
  const query = useDebounced(text.trim().replace(/\s+/g, " ").slice(0, 500), DEBOUNCE_MS);
  const suggestions = useQuery({
    queryKey: ["portal", slug, "me", "suggestions", sessionKey, query],
    queryFn: () =>
      call(
        client.api.POST("/api/v1/portal/{org_slug}/suggestions", {
          params: { path: { org_slug: slug } },
          body: { query, session_key: sessionKey },
        }),
      ),
    enabled: query.length >= MIN_CHARS,
    staleTime: Infinity,
    placeholderData: (previous) => previous,
  });
  const resolved = useMutation({
    mutationFn: () =>
      call(
        client.api.POST("/api/v1/portal/{org_slug}/suggestions/{session_key}/resolved", {
          params: { path: { org_slug: slug, session_key: sessionKey } },
        }),
      ),
  });

  if (resolved.isSuccess) {
    return (
      <div className="flex items-start gap-3 rounded-lg border border-emerald-500/30 bg-emerald-500/5 p-4">
        <CheckCircle2 className="mt-0.5 size-5 text-emerald-600" aria-hidden />
        <div className="space-y-1 text-sm">
          <p className="font-medium">Glad that helped. Thanks for letting us know.</p>
          <p className="text-muted-foreground">
            You can still send the request below if you need us.{" "}
            <Link href={href()} className="underline underline-offset-4">
              Back to your requests
            </Link>
          </p>
        </div>
      </div>
    );
  }
  const items = suggestions.data ?? [];
  if (query.length < MIN_CHARS || items.length === 0) return null;

  return (
    <section
      aria-labelledby="suggestions-title"
      className="space-y-3 rounded-lg border bg-muted/40 p-4"
    >
      <h2 id="suggestions-title" className="flex items-center gap-2 text-sm font-medium">
        <Lightbulb className="size-4 text-amber-500" aria-hidden />
        These articles may answer your question
      </h2>
      <ul className="space-y-2">
        {items.map((item) => (
          <li key={item.source_id} className="rounded-md border bg-background p-3">
            <details>
              <summary className="cursor-pointer text-sm font-medium">
                {item.title}
                {item.heading_path && item.heading_path !== item.title ? (
                  <span className="font-normal text-muted-foreground"> · {item.heading_path}</span>
                ) : null}
              </summary>
              <p className="mt-2 text-sm whitespace-pre-wrap text-muted-foreground">
                {item.excerpt}
              </p>
              {item.url ? (
                <a
                  href={item.url}
                  target="_blank"
                  rel="noopener noreferrer nofollow"
                  className="mt-2 inline-flex items-center gap-1 text-sm underline underline-offset-4"
                >
                  Read the full page <ExternalLink className="size-3.5" aria-hidden />
                </a>
              ) : null}
            </details>
          </li>
        ))}
      </ul>
      <div className="flex flex-wrap items-center gap-3">
        <Button
          type="button"
          size="sm"
          variant="outline"
          onClick={() => resolved.mutate()}
          disabled={resolved.isPending}
        >
          <CheckCircle2 aria-hidden /> This answered my question
        </Button>
        <span className="text-xs text-muted-foreground">Otherwise, just send your request.</span>
        {resolved.isError ? (
          <span className="text-xs text-destructive">{errorMessage(resolved.error)}</span>
        ) : null}
      </div>
    </section>
  );
}

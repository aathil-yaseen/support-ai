"use client";

import { Gauge } from "lucide-react";
import { useState } from "react";

import { PageHeader } from "@/components/page-header";
import { SimpleSelect } from "@/components/simple-select";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useAiUsage } from "@/lib/ai/conversations";
import { errorMessage } from "@/lib/api/client";
import { useAuth } from "@/lib/auth/auth-provider";

const FEATURES: Record<string, string> = {
  TRIAGE: "Triage",
  SUMMARY: "Summaries",
  DRAFT: "Reply drafts",
  CHAT: "Customer chat",
};
const PERIODS = [
  { value: "7", label: "Last 7 days" },
  { value: "30", label: "Last 30 days" },
  { value: "90", label: "Last 90 days" },
];

const number = new Intl.NumberFormat("en");
const usd = new Intl.NumberFormat("en", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 2,
  maximumFractionDigits: 4,
});

export function AiUsage() {
  const { can } = useAuth();
  const [days, setDays] = useState("30");
  const usage = useAiUsage(Number(days), can("audit:read"));

  if (!can("audit:read")) {
    return (
      <>
        <PageHeader icon={Gauge} title="AI usage" />
        <Card>
          <CardContent className="text-sm text-muted-foreground">
            Only workspace owners and admins can view AI usage.
          </CardContent>
        </Card>
      </>
    );
  }

  return (
    <>
      <PageHeader
        icon={Gauge}
        title="AI usage"
        description="Every call to Claude is recorded with its tokens, estimated cost and outcome."
        actions={
          <SimpleSelect
            aria-label="Period"
            className="w-40"
            value={days}
            options={PERIODS}
            onChange={setDays}
          />
        }
      />
      {usage.isPending ? (
        <Skeleton className="h-64 w-full" />
      ) : usage.isError ? (
        <p className="text-sm text-destructive">{errorMessage(usage.error)}</p>
      ) : (
        <div className="space-y-4">
          {!usage.data.configured ? (
            <Card>
              <CardContent className="text-sm text-muted-foreground">
                AI is off: no Anthropic API key is set on the server, so no calls are made.
              </CardContent>
            </Card>
          ) : null}
          <div className="grid gap-4 sm:grid-cols-3">
            <Stat
              label="Tokens used today"
              value={number.format(usage.data.tokens_today)}
              hint={
                usage.data.daily_token_budget
                  ? `of ${number.format(usage.data.daily_token_budget)} daily budget`
                  : "no daily budget"
              }
            />
            <Stat
              label="Estimated cost"
              value={usd.format(usage.data.by_feature.reduce((sum, r) => sum + r.cost_usd, 0))}
              hint={`${number.format(usage.data.by_feature.reduce((s, r) => s + r.runs, 0))} calls in this period`}
            />
            <Stat
              label="Customer chats"
              value={number.format(usage.data.chats)}
              hint={`${usage.data.chats_resolved_by_ai} answered by AI · ${usage.data.chats_handed_off} handed to a person`}
            />
          </div>
          <Card>
            <CardHeader>
              <CardTitle>By feature</CardTitle>
            </CardHeader>
            <CardContent>
              {usage.data.by_feature.length === 0 ? (
                <p className="text-sm text-muted-foreground">No AI calls in this period.</p>
              ) : (
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Feature</TableHead>
                      <TableHead className="text-right">Calls</TableHead>
                      <TableHead className="text-right">Failed</TableHead>
                      <TableHead className="text-right">Input tokens</TableHead>
                      <TableHead className="text-right">Output tokens</TableHead>
                      <TableHead className="text-right">Avg. time</TableHead>
                      <TableHead className="text-right">Est. cost</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {usage.data.by_feature.map((r) => (
                      <TableRow key={r.feature}>
                        <TableCell>{FEATURES[r.feature] ?? r.feature}</TableCell>
                        <TableCell className="text-right tabular-nums">{r.runs}</TableCell>
                        <TableCell className="text-right tabular-nums">{r.failed}</TableCell>
                        <TableCell className="text-right tabular-nums">
                          {number.format(r.input_tokens)}
                        </TableCell>
                        <TableCell className="text-right tabular-nums">
                          {number.format(r.output_tokens)}
                        </TableCell>
                        <TableCell className="text-right tabular-nums">
                          {(r.avg_latency_ms / 1000).toFixed(1)} s
                        </TableCell>
                        <TableCell className="text-right tabular-nums">
                          {usd.format(r.cost_usd)}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              )}
            </CardContent>
          </Card>
          {Object.keys(usage.data.failures).length ? (
            <Card>
              <CardHeader>
                <CardTitle>Failed calls</CardTitle>
              </CardHeader>
              <CardContent>
                <ul className="space-y-1 text-sm">
                  {Object.entries(usage.data.failures).map(([code, n]) => (
                    <li key={code} className="flex justify-between gap-4">
                      <span className="font-mono text-xs">{code}</span>
                      <span className="tabular-nums">{n}</span>
                    </li>
                  ))}
                </ul>
              </CardContent>
            </Card>
          ) : null}
          <p className="text-xs text-muted-foreground">
            Costs are estimates from list prices; your Anthropic invoice is the source of truth.
          </p>
        </div>
      )}
    </>
  );
}

function Stat({ label, value, hint }: { label: string; value: string; hint: string }) {
  return (
    <Card size="sm">
      <CardContent className="space-y-1">
        <p className="text-xs text-muted-foreground">{label}</p>
        <p className="text-2xl font-semibold tabular-nums">{value}</p>
        <p className="text-xs text-muted-foreground">{hint}</p>
      </CardContent>
    </Card>
  );
}

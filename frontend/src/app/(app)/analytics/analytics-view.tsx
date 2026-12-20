"use client";

import { useQuery } from "@tanstack/react-query";
import { BarChart3, Download, Loader2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { AreaTrend } from "@/components/charts/area-trend";
import { Donut } from "@/components/charts/donut";
import { Stagger } from "@/components/motion";
import { PageHeader } from "@/components/page-header";
import { SimpleSelect } from "@/components/simple-select";
import { Button } from "@/components/ui/button";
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
import { api, call, errorMessage, type Schemas } from "@/lib/api/client";
import { useOrgKey } from "@/lib/api/queries";
import { useAuth } from "@/lib/auth/auth-provider";
import { PRIORITY_COLORS, PRIORITY_LABELS } from "@/lib/tickets/labels";

type Overview = Schemas["Overview"];
type Duration = Schemas["Duration"];

const PERIODS = [
  { value: "7", label: "Last 7 days" },
  { value: "30", label: "Last 30 days" },
  { value: "90", label: "Last 90 days" },
];
const CHANNELS: Record<string, string> = {
  PORTAL: "Portal",
  EMAIL: "Email",
  AGENT: "By an agent",
  WIDGET: "Widget",
  API: "API",
};

export function duration(minutes: number | null | undefined) {
  if (minutes === null || minutes === undefined) return "—";
  if (minutes < 60) return `${Math.round(minutes)} min`;
  if (minutes < 60 * 48) return `${(minutes / 60).toFixed(1)} h`;
  return `${(minutes / 1440).toFixed(1)} days`;
}
const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const pct = (v: number | null | undefined) =>
  v === null || v === undefined ? "—" : `${Math.round(v * 100)}%`;
const shortDay = (iso: string) =>
  new Date(`${iso}T00:00:00`).toLocaleDateString("en", { month: "short", day: "numeric" });

export function AnalyticsView() {
  const org = useOrgKey();
  const { can } = useAuth();
  const [days, setDays] = useState("30");
  const [exporting, setExporting] = useState(false);
  const overview = useQuery({
    queryKey: [org, "analytics", days],
    queryFn: () =>
      call(api.GET("/api/v1/analytics/overview", { params: { query: { days: Number(days) } } })),
  });

  async function exportCsv() {
    setExporting(true);
    try {
      const { data, error, response } = await api.GET("/api/v1/analytics/tickets.csv", {
        params: { query: { days: Number(days) } },
        parseAs: "blob",
      });
      if (error || !data) throw new Error(`Export failed (${response.status})`);
      const url = URL.createObjectURL(data as Blob);
      const link = document.createElement("a");
      link.href = url;
      link.download =
        /filename="([^"]+)"/.exec(response.headers.get("content-disposition") ?? "")?.[1] ??
        "tickets.csv";
      link.click();
      URL.revokeObjectURL(url);
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setExporting(false);
    }
  }

  return (
    <>
      <PageHeader
        icon={BarChart3}
        title="Analytics"
        description="How support is going: volume, response times, service levels and ratings."
        actions={
          <>
            <SimpleSelect
              aria-label="Period"
              className="w-40"
              value={days}
              options={PERIODS}
              onChange={setDays}
            />
            {can("audit:read") ? (
              <Button variant="outline" disabled={exporting} onClick={() => void exportCsv()}>
                {exporting ? (
                  <Loader2 className="animate-spin" aria-hidden />
                ) : (
                  <Download aria-hidden />
                )}
                Export CSV
              </Button>
            ) : null}
          </>
        }
      />
      {overview.isPending ? (
        <div className="grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4">
          {Array.from({ length: 8 }, (_, i) => (
            <Skeleton key={i} className="h-24" />
          ))}
        </div>
      ) : overview.isError ? (
        <p className="text-sm text-destructive">{errorMessage(overview.error)}</p>
      ) : (
        <Dashboard o={overview.data} />
      )}
    </>
  );
}

function Dashboard({ o }: { o: Overview }) {
  const ratings = Object.values(o.csat_distribution).reduce((a, b) => a + b, 0);
  return (
    <div className="space-y-4">
      <Stagger className="grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4">
        <Stat label="New tickets" value={String(o.created)} hint={`${o.resolved} resolved`} />
        <Stat
          label="Open now"
          value={String(o.open_now)}
          hint={`${o.unassigned_now} unassigned · ${o.reopened} reopened in period`}
        />
        <TimeStat label="First response (median)" d={o.first_response} />
        <TimeStat label="Time to resolve (median)" d={o.resolution} />
        <Stat
          label="First reply on time"
          value={pct(o.sla_first_response_met)}
          hint={`of ${plural(o.sla_first_response_measured, "ticket")} with a target`}
        />
        <Stat
          label="Resolved on time"
          value={pct(o.sla_resolution_met)}
          hint={`of ${plural(o.sla_resolution_measured, "ticket")} with a target`}
        />
        <Stat
          label="Customer rating"
          value={o.csat_average === null ? "—" : `${o.csat_average.toFixed(1)} / 5`}
          hint={`${plural(o.csat_count, "rating")} · ${pct(o.csat_response_rate)} of resolved`}
        />
        <Stat
          label="Busiest channel"
          value={o.by_channel[0] ? (CHANNELS[o.by_channel[0].key] ?? o.by_channel[0].key) : "—"}
          hint={o.by_channel[0] ? plural(o.by_channel[0].count, "ticket") : "no tickets yet"}
        />
      </Stagger>

      <Card>
        <CardHeader>
          <CardTitle>Tickets per day</CardTitle>
        </CardHeader>
        <CardContent>
          <AreaTrend
            labels={o.by_day.map((d) => d.day)}
            formatLabel={shortDay}
            series={[
              {
                key: "created",
                label: "New",
                color: "var(--series-1)",
                values: o.by_day.map((d) => d.created),
              },
              {
                key: "resolved",
                label: "Resolved",
                color: "var(--series-2)",
                values: o.by_day.map((d) => d.resolved),
              },
            ]}
          />
          <details className="mt-3 text-sm">
            <summary className="cursor-pointer text-xs text-muted-foreground">
              Show as a table
            </summary>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Day ({o.timezone})</TableHead>
                  <TableHead className="text-right">New</TableHead>
                  <TableHead className="text-right">Resolved</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {o.by_day.map((d) => (
                  <TableRow key={d.day}>
                    <TableCell>{shortDay(d.day)}</TableCell>
                    <TableCell className="text-right tabular-nums">{d.created}</TableCell>
                    <TableCell className="text-right tabular-nums">{d.resolved}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </details>
        </CardContent>
      </Card>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card>
          <CardHeader>
            <CardTitle>Ratings</CardTitle>
          </CardHeader>
          <CardContent>
            {ratings === 0 ? (
              <p className="text-sm text-muted-foreground">No ratings in this period.</p>
            ) : (
              <Bars
                rows={[5, 4, 3, 2, 1].map((s) => ({
                  label: `${s} ★`,
                  count: o.csat_distribution[String(s) as keyof typeof o.csat_distribution] ?? 0,
                }))}
              />
            )}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>By channel</CardTitle>
          </CardHeader>
          <CardContent>
            {o.by_channel.length ? (
              <Bars
                rows={o.by_channel.map((c) => ({
                  label: CHANNELS[c.key] ?? c.key,
                  count: c.count,
                }))}
              />
            ) : (
              <p className="text-sm text-muted-foreground">No tickets in this period.</p>
            )}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>By priority</CardTitle>
          </CardHeader>
          <CardContent>
            {o.by_priority.length ? (
              <Donut
                centerLabel="tickets"
                slices={(["CRITICAL", "HIGH", "MEDIUM", "LOW"] as const).map((p) => ({
                  key: p,
                  label: PRIORITY_LABELS[p],
                  color: PRIORITY_COLORS[p],
                  value: o.by_priority.find((c) => c.key === p)?.count ?? 0,
                }))}
              />
            ) : (
              <p className="text-sm text-muted-foreground">No tickets in this period.</p>
            )}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Team</CardTitle>
        </CardHeader>
        <CardContent>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Agent</TableHead>
                <TableHead className="text-right">Open now</TableHead>
                <TableHead className="text-right">Resolved</TableHead>
                <TableHead className="text-right">First response (median)</TableHead>
                <TableHead className="text-right">Rating</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {o.agents.map((a) => (
                <TableRow key={a.membership_id}>
                  <TableCell>{a.name}</TableCell>
                  <TableCell className="text-right tabular-nums">{a.open_now}</TableCell>
                  <TableCell className="text-right tabular-nums">{a.resolved}</TableCell>
                  <TableCell className="text-right tabular-nums">
                    {duration(a.first_response.median_minutes)}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {a.csat_average === null
                      ? "—"
                      : `${a.csat_average.toFixed(1)} (${a.csat_count})`}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>
      <p className="text-xs text-muted-foreground">
        Times are elapsed time, not business hours. Days are counted in {o.timezone}. Ratings and
        on-time shares only count tickets that can be measured.
      </p>
    </div>
  );
}

function Stat({ label, value, hint }: { label: string; value: string; hint: string }) {
  return (
    <Stagger.Item className="surface lift h-full space-y-1 p-4">
      <p className="text-xs font-medium text-muted-foreground">{label}</p>
      <p className="text-[26px] leading-tight font-semibold tracking-tight tabular-nums">{value}</p>
      <p className="text-xs text-muted-foreground">{hint}</p>
    </Stagger.Item>
  );
}

function TimeStat({ label, d }: { label: string; d: Duration }) {
  return (
    <Stat
      label={label}
      value={duration(d.median_minutes)}
      hint={
        d.count
          ? `90% within ${duration(d.p90_minutes)} · ${plural(d.count, "ticket")}`
          : "nothing measured yet"
      }
    />
  );
}

/** Horizontal bars for one series: value labels in text color, the bar carries the color. */
function Bars({ rows }: { rows: { label: string; count: number }[] }) {
  const max = Math.max(1, ...rows.map((r) => r.count));
  return (
    <ul className="space-y-2 text-sm">
      {rows.map((r) => (
        <li
          key={r.label}
          className="grid grid-cols-[5.5rem_1fr_2rem] items-center gap-2"
          title={`${r.label}: ${r.count}`}
        >
          <span className="truncate text-muted-foreground">{r.label}</span>
          <span className="h-2 rounded-full bg-muted">
            <span
              className="block h-2 origin-left rounded-full [animation:grow-x_700ms_var(--ease-out)_both]"
              style={{ width: `${(r.count / max) * 100}%`, background: "var(--series-1)" }}
            />
          </span>
          <span className="text-right tabular-nums">{r.count}</span>
        </li>
      ))}
    </ul>
  );
}

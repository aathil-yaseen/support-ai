"use client";

import { useQuery } from "@tanstack/react-query";
import {
  ArrowUpRight,
  CheckCircle2,
  Circle,
  Clock3,
  Inbox,
  ShieldAlert,
  Sparkles,
  Star,
  Users,
} from "lucide-react";
import Link from "next/link";

import { AiOrb } from "@/components/brand/ai-orb";
import { NeuralField } from "@/components/brand/neural-field";
import { AreaTrend } from "@/components/charts/area-trend";
import { Donut } from "@/components/charts/donut";
import { Ring } from "@/components/charts/ring";
import { Sparkline } from "@/components/charts/sparkline";
import { AnimatedNumber, Stagger } from "@/components/motion";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useAiUsage } from "@/lib/ai/conversations";
import { api, call, type Schemas } from "@/lib/api/client";
import {
  useInvitations,
  useMembers,
  useOrgKey,
  useTicketCounts,
  useTickets,
} from "@/lib/api/queries";
import { useAuth } from "@/lib/auth/auth-provider";
import { availabilityLabel, roleLabel } from "@/lib/format";
import {
  customerName,
  PRIORITY_COLORS,
  PRIORITY_LABELS,
  STATUS_LABELS,
  STATUS_STYLES,
  timeAgo,
} from "@/lib/tickets/labels";
import { cn } from "@/lib/utils";

function minutes(m: number | null | undefined) {
  if (m === null || m === undefined) return "—";
  if (m < 60) return `${Math.round(m)}m`;
  if (m < 60 * 48) return `${(m / 60).toFixed(1)}h`;
  return `${(m / 1440).toFixed(1)}d`;
}
const shortDay = (iso: string) =>
  new Date(`${iso}T00:00:00`).toLocaleDateString("en", { month: "short", day: "numeric" });

function greeting() {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
}

export function HomePage() {
  const { me, can } = useAuth();
  const org = useOrgKey();
  const canTickets = can("tickets:read");
  const canAudit = can("audit:read");
  const counts = useTicketCounts();
  const overview = useQuery({
    queryKey: [org, "analytics", "14"],
    queryFn: () => call(api.GET("/api/v1/analytics/overview", { params: { query: { days: 14 } } })),
    enabled: canTickets,
  });
  const recent = useTickets("all", "");
  const usage = useAiUsage(7, canAudit);
  const portal = useQuery({
    queryKey: ["portal-info", me?.organization.slug],
    queryFn: () =>
      call(
        api.GET("/api/v1/portal/{org_slug}", {
          params: { path: { org_slug: me!.organization.slug } },
        }),
      ),
    enabled: !!me,
  });
  if (!me) return null;

  const o = overview.data;
  const aiOn = portal.data?.chat_enabled ?? usage.data?.configured ?? false;
  const first = me.user.name.split(" ")[0];
  const tickets = recent.data?.pages[0]?.items.slice(0, 6) ?? [];

  return (
    <Stagger className="grid grid-cols-1 gap-4 lg:grid-cols-12">
      {/* Hero: who you are, what needs you, and the state of the AI */}
      <Stagger.Item className="relative overflow-hidden rounded-3xl border border-border bg-card shadow-[var(--shadow-soft)] lg:col-span-8">
        <div className="absolute inset-0 bg-[radial-gradient(40rem_18rem_at_90%_10%,rgb(59_130_246/0.14),transparent_60%)]" />
        <NeuralField className="opacity-60 [mask-image:linear-gradient(90deg,transparent,black_55%)]" />
        <div className="relative flex flex-col gap-6 p-6 sm:flex-row sm:items-center sm:justify-between md:p-8">
          <div className="max-w-md space-y-3">
            <p className="text-xs font-medium tracking-[0.12em] text-muted-foreground uppercase">
              {new Date().toLocaleDateString("en", {
                weekday: "long",
                month: "long",
                day: "numeric",
              })}
            </p>
            <h1 className="text-[28px] leading-tight font-semibold tracking-[-0.02em]">
              {greeting()}, {first}
            </h1>
            <p className="text-sm text-muted-foreground">
              {counts.data ? (
                <>
                  {counts.data.active} open in {me.organization.name}
                  {counts.data.mine ? `, ${counts.data.mine} assigned to you` : ""}
                  {counts.data.unassigned ? `, ${counts.data.unassigned} waiting for an owner` : ""}
                  {counts.data.breached ? `, ${counts.data.breached} past their target` : ""}.
                </>
              ) : (
                <>
                  Signed in to {me.organization.name} as {roleLabel(me.role).toLowerCase()}.
                </>
              )}
            </p>
            {canTickets ? (
              <div className="flex flex-wrap gap-2 pt-1">
                <Button nativeButton={false} render={<Link href="/inbox?view=mine" />}>
                  <Inbox aria-hidden /> My queue
                </Button>
                <Button
                  variant="outline"
                  nativeButton={false}
                  render={<Link href="/inbox?view=unassigned" />}
                >
                  Unassigned
                  {counts.data?.unassigned ? (
                    <span className="rounded-full bg-secondary px-1.5 text-xs text-secondary-foreground tabular-nums">
                      {counts.data.unassigned}
                    </span>
                  ) : null}
                </Button>
              </div>
            ) : null}
          </div>
          <div className="flex items-center gap-4 sm:flex-col sm:items-center sm:gap-3">
            <AiOrb size={112} state={aiOn ? "idle" : "off"} />
            <div className="sm:text-center">
              <p className="flex items-center gap-1.5 text-sm font-medium sm:justify-center">
                <span
                  className={cn(
                    "relative flex size-2 rounded-full",
                    aiOn ? "bg-emerald-500" : "bg-muted-foreground/50",
                  )}
                >
                  {aiOn ? (
                    <span className="absolute inset-0 rounded-full bg-emerald-500 [animation:ping-soft_2s_ease-out_infinite]" />
                  ) : null}
                </span>
                {aiOn ? "AI assistant online" : "AI is off"}
              </p>
              <p className="text-xs text-muted-foreground">
                {aiOn
                  ? "Triage, summaries, drafts and portal chat"
                  : "Add an Anthropic key to turn it on"}
              </p>
            </div>
          </div>
        </div>
      </Stagger.Item>

      {/* Queue health */}
      <Stagger.Item className="grid grid-cols-2 gap-3 lg:col-span-4">
        <QueueTile
          icon={Inbox}
          label="Open"
          value={counts.data?.active}
          href="/inbox?view=active"
        />
        <QueueTile
          icon={Users}
          label="Unassigned"
          value={counts.data?.unassigned}
          href="/inbox?view=unassigned"
        />
        <QueueTile
          icon={Clock3}
          label="SLA at risk"
          value={counts.data?.at_risk}
          href="/inbox?view=at_risk"
          tone={counts.data?.at_risk ? "warn" : undefined}
        />
        <QueueTile
          icon={ShieldAlert}
          label="SLA missed"
          value={counts.data?.breached}
          href="/inbox?view=breached"
          tone={counts.data?.breached ? "bad" : undefined}
        />
      </Stagger.Item>

      {canTickets ? (
        <>
          {/* KPI strip, last 14 days */}
          <Stagger.Item className="grid grid-cols-2 gap-3 lg:col-span-12 lg:grid-cols-4">
            <Kpi
              label="New tickets"
              value={o?.created}
              spark={o?.by_day.map((d) => d.created)}
              hint="last 14 days"
            />
            <Kpi
              label="Resolved"
              value={o?.resolved}
              spark={o?.by_day.map((d) => d.resolved)}
              hint={o ? `${o.reopened} reopened` : ""}
            />
            <Kpi
              label="First response"
              text={minutes(o?.first_response.median_minutes)}
              hint={
                o?.first_response.count ? `median of ${o.first_response.count}` : "nothing measured"
              }
              loading={!o}
            />
            <Kpi
              label="Customer rating"
              text={o?.csat_average != null ? o.csat_average.toFixed(1) : "—"}
              suffix={o?.csat_average != null ? "/ 5" : undefined}
              hint={o ? `${o.csat_count} ratings` : ""}
              icon={Star}
              loading={!o}
            />
          </Stagger.Item>

          {/* Ticket flow */}
          <Stagger.Item className="surface p-5 lg:col-span-8">
            <SectionTitle
              title="Ticket flow"
              detail="New and resolved per day, last 14 days"
              href="/analytics"
            />
            {o ? (
              <AreaTrend
                labels={o.by_day.map((d) => d.day)}
                formatLabel={shortDay}
                height={200}
                series={[
                  {
                    key: "new",
                    label: "New",
                    color: "var(--series-1)",
                    values: o.by_day.map((d) => d.created),
                  },
                  {
                    key: "res",
                    label: "Resolved",
                    color: "var(--series-2)",
                    values: o.by_day.map((d) => d.resolved),
                  },
                ]}
              />
            ) : (
              <Skeleton className="h-52" />
            )}
          </Stagger.Item>

          {/* Service levels */}
          <Stagger.Item className="surface flex flex-col p-5 lg:col-span-4">
            <SectionTitle title="Service levels" detail="Targets met, last 14 days" />
            <div className="flex flex-1 items-center justify-around gap-2 py-2">
              <Ring value={o?.sla_first_response_met ?? null} label="First reply" />
              <Ring value={o?.sla_resolution_met ?? null} label="Resolution" />
            </div>
            <p className="mt-2 text-xs text-muted-foreground">
              Only tickets whose target is final (met or missed) count.
            </p>
          </Stagger.Item>

          {/* Recent activity */}
          <Stagger.Item className="surface p-5 lg:col-span-7">
            <SectionTitle
              title="Latest activity"
              detail="Most recently updated tickets"
              href="/inbox?view=all"
            />
            {recent.isPending ? (
              <div className="space-y-2">
                {Array.from({ length: 4 }, (_, i) => (
                  <Skeleton key={i} className="h-12" />
                ))}
              </div>
            ) : tickets.length === 0 ? (
              <p className="py-8 text-center text-sm text-muted-foreground">No tickets yet.</p>
            ) : (
              <ul className="-mx-2">
                {tickets.map((t) => (
                  <li key={t.id}>
                    <Link
                      href={`/tickets/${t.number}`}
                      className="group flex items-center gap-3 rounded-xl px-2 py-2.5 transition-colors hover:bg-muted"
                    >
                      <span
                        className="size-2 shrink-0 rounded-full"
                        style={{ background: PRIORITY_COLORS[t.priority] }}
                        title={`${PRIORITY_LABELS[t.priority]} priority`}
                      />
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-sm font-medium">
                          <span className="mr-1.5 text-muted-foreground tabular-nums">
                            #{t.number}
                          </span>
                          {t.subject}
                        </span>
                        <span className="block truncate text-xs text-muted-foreground">
                          {customerName(t.customer)} · {PRIORITY_LABELS[t.priority]} ·{" "}
                          {timeAgo(t.updated_at)}
                        </span>
                      </span>
                      <span
                        className={cn(
                          "hidden shrink-0 rounded-full px-2 py-0.5 text-xs font-medium sm:inline",
                          STATUS_STYLES[t.status],
                        )}
                      >
                        {STATUS_LABELS[t.status]}
                      </span>
                      <ArrowUpRight
                        className="size-4 shrink-0 text-muted-foreground opacity-0 transition-all group-hover:translate-x-0.5 group-hover:opacity-100"
                        aria-hidden
                      />
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Stagger.Item>

          {/* Priority mix */}
          <Stagger.Item className="surface p-5 lg:col-span-5">
            <SectionTitle title="Priority mix" detail="Tickets created, last 14 days" />
            {o ? (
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
              <Skeleton className="h-40" />
            )}
          </Stagger.Item>
        </>
      ) : null}

      {canAudit ? (
        <Stagger.Item className="ai-surface p-5 lg:col-span-7">
          <AiActivity usage={usage.data} configured={aiOn} />
        </Stagger.Item>
      ) : null}

      <Stagger.Item className={cn("surface p-5", canAudit ? "lg:col-span-5" : "lg:col-span-12")}>
        <GettingStarted />
      </Stagger.Item>
    </Stagger>
  );
}

function SectionTitle({ title, detail, href }: { title: string; detail?: string; href?: string }) {
  return (
    <div className="mb-4 flex items-start justify-between gap-3">
      <div>
        <h2 className="text-[15px] font-semibold tracking-tight">{title}</h2>
        {detail ? <p className="text-xs text-muted-foreground">{detail}</p> : null}
      </div>
      {href ? (
        <Link
          href={href}
          className="flex items-center gap-0.5 rounded-md text-xs font-medium text-primary hover:underline focus-visible:ring-4 focus-visible:ring-ring/25 focus-visible:outline-none"
        >
          View all <ArrowUpRight className="size-3.5" aria-hidden />
        </Link>
      ) : null}
    </div>
  );
}

function QueueTile({
  icon: Icon,
  label,
  value,
  href,
  tone,
}: {
  icon: typeof Inbox;
  label: string;
  value: number | undefined;
  href: string;
  tone?: "warn" | "bad";
}) {
  return (
    <Link
      href={href}
      className="surface lift group flex flex-col justify-between gap-4 p-4 focus-visible:ring-4 focus-visible:ring-ring/25 focus-visible:outline-none"
    >
      <span
        className={cn(
          "flex size-8 items-center justify-center rounded-lg bg-secondary text-secondary-foreground transition-transform duration-200 group-hover:scale-105",
          tone === "warn" && "bg-amber-500/15 text-amber-700 dark:text-amber-300",
          tone === "bad" && "bg-destructive/10 text-destructive",
        )}
      >
        <Icon className="size-4" aria-hidden />
      </span>
      <span>
        <span className="block text-2xl font-semibold tabular-nums">
          {value === undefined ? (
            <Skeleton className="h-7 w-10" />
          ) : (
            <AnimatedNumber value={value} />
          )}
        </span>
        <span className="text-xs text-muted-foreground">{label}</span>
      </span>
    </Link>
  );
}

function Kpi({
  label,
  value,
  text,
  suffix,
  hint,
  spark,
  icon: Icon,
  loading,
}: {
  label: string;
  value?: number;
  text?: string;
  suffix?: string;
  hint: string;
  spark?: number[];
  icon?: typeof Star;
  loading?: boolean;
}) {
  const pending = loading || (value === undefined && text === undefined);
  return (
    <div className="surface relative overflow-hidden p-4">
      <p className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
        {Icon ? <Icon className="size-3.5" aria-hidden /> : null}
        {label}
      </p>
      <p className="mt-2 text-[26px] leading-none font-semibold tracking-tight tabular-nums">
        {pending ? (
          <Skeleton className="h-7 w-14" />
        ) : value !== undefined ? (
          <AnimatedNumber value={value} />
        ) : (
          text
        )}
        {suffix && !pending ? (
          <span className="ml-1 text-sm font-normal text-muted-foreground">{suffix}</span>
        ) : null}
      </p>
      <p className="mt-1.5 text-xs text-muted-foreground">{hint}</p>
      {spark ? (
        <Sparkline values={spark} className="absolute right-3 bottom-3 h-8 w-24 opacity-90" />
      ) : null}
    </div>
  );
}

function AiActivity({ usage, configured }: { usage?: Schemas["AiUsageOut"]; configured: boolean }) {
  const calls = usage?.by_feature.reduce((a, f) => a + f.runs, 0) ?? 0;
  const failed = usage?.by_feature.reduce((a, f) => a + f.failed, 0) ?? 0;
  const share = usage?.daily_token_budget ? usage.tokens_today / usage.daily_token_budget : 0;
  return (
    <div>
      <div className="mb-4 flex items-start justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-1.5 text-[15px] font-semibold tracking-tight">
            <Sparkles className="size-4 text-[var(--ai-2)]" aria-hidden /> AI activity
          </h2>
          <p className="text-xs text-muted-foreground">Recorded AI calls, last 7 days</p>
        </div>
        <Link
          href="/ai-usage"
          className="flex items-center gap-0.5 text-xs font-medium text-primary hover:underline"
        >
          Details <ArrowUpRight className="size-3.5" aria-hidden />
        </Link>
      </div>
      {!usage ? (
        <Skeleton className="h-24" />
      ) : (
        <>
          <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
            {[
              ["Calls", calls],
              ["Failed", failed],
              ["Chats", usage.chats],
              ["Answered by AI", usage.chats_resolved_by_ai],
            ].map(([k, v]) => (
              <div key={k as string}>
                <dt className="text-xs text-muted-foreground">{k}</dt>
                <dd className="text-xl font-semibold tabular-nums">
                  <AnimatedNumber value={v as number} />
                </dd>
              </div>
            ))}
          </dl>
          <div className="mt-5">
            <div className="mb-1.5 flex justify-between text-xs text-muted-foreground">
              <span>Tokens today</span>
              <span className="tabular-nums">
                {usage.tokens_today.toLocaleString()} / {usage.daily_token_budget.toLocaleString()}
              </span>
            </div>
            <div className="h-1.5 overflow-hidden rounded-full bg-[color-mix(in_oklab,var(--ring)_14%,transparent)]">
              <div
                className="h-full rounded-full bg-[image:var(--ai-gradient)] transition-[width] duration-700"
                style={{ width: `${Math.min(100, share * 100)}%` }}
              />
            </div>
          </div>
          {!configured ? (
            <p className="mt-4 text-xs text-muted-foreground">
              AI is not configured, so no calls are made. Numbers appear once a key is added.
            </p>
          ) : null}
        </>
      )}
    </div>
  );
}

function GettingStarted() {
  const { me, can } = useAuth();
  const members = useMembers();
  const invitations = useInvitations(can("members:invite"));
  if (!me) return null;
  const self = members.data?.find((m) => m.id === me.membership_id);
  const activeMembers = members.data?.filter((m) => m.status === "ACTIVE").length ?? 0;
  const pending = invitations.data?.length ?? 0;
  const steps = [
    {
      done: true,
      label: me.role === "OWNER" ? "Create your workspace" : `Join ${me.organization.name}`,
      href: null,
    },
    ...(can("members:invite")
      ? [{ done: activeMembers > 1 || pending > 0, label: "Invite a teammate", href: "/members" }]
      : []),
    {
      done: self ? self.availability !== "OFFLINE" : false,
      label: self
        ? `Set your availability (now ${availabilityLabel(self.availability).toLowerCase()})`
        : "Set your availability",
      href: "/profile",
    },
    ...(can("knowledge:write")
      ? [{ done: false, label: "Add help articles for the AI to cite", href: "/knowledge" }]
      : []),
  ];
  const done = steps.filter((s) => s.done).length;
  return (
    <div>
      <div className="mb-4 flex items-center justify-between">
        <h2 className="text-[15px] font-semibold tracking-tight">Setup</h2>
        <span className="text-xs text-muted-foreground tabular-nums">
          {done} of {steps.length}
        </span>
      </div>
      <div className="mb-4 h-1.5 overflow-hidden rounded-full bg-muted">
        <div
          className="h-full rounded-full bg-primary transition-[width] duration-700"
          style={{ width: `${(done / steps.length) * 100}%` }}
        />
      </div>
      <ul className="space-y-1">
        {steps.map((s) => (
          <li key={s.label}>
            {s.href && !s.done ? (
              <Link
                href={s.href}
                className="flex items-center gap-2.5 rounded-lg px-2 py-1.5 text-sm hover:bg-muted"
              >
                <Circle className="size-4 text-muted-foreground" aria-hidden />
                {s.label}
              </Link>
            ) : (
              <span className="flex items-center gap-2.5 px-2 py-1.5 text-sm text-muted-foreground">
                {s.done ? (
                  <CheckCircle2 className="size-4 text-primary" aria-hidden />
                ) : (
                  <Circle className="size-4" aria-hidden />
                )}
                <span className={s.done ? "line-through" : undefined}>{s.label}</span>
              </span>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

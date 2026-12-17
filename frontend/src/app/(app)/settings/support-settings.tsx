"use client";

import { useQueryClient } from "@tanstack/react-query";
import { Check, Copy } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Field, FieldDescription, FieldGroup, FieldLabel } from "@/components/ui/field";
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
import { api, call, errorMessage, type Schemas } from "@/lib/api/client";
import { useOrgKey, useSlaPolicies } from "@/lib/api/queries";
import { PRIORITY_LABELS } from "@/lib/tickets/labels";
import { duration } from "@/lib/tickets/sla";
import { cn } from "@/lib/utils";

type Org = Schemas["OrganizationOut"];
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const DEFAULT_HOURS = { days: [1, 2, 3, 4, 5], start: "09:00", end: "17:00" };

export function PortalLinkCard({ slug }: { slug: string }) {
  const [copied, setCopied] = useState(false);
  const url =
    typeof window === "undefined" ? `/portal/${slug}` : `${window.location.origin}/portal/${slug}`;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Customer portal</CardTitle>
        <CardDescription>
          Share this link with customers. They sign up with a confirmed email address, open
          requests, reply, and rate resolved requests.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-wrap items-center gap-2">
        <code className="min-w-0 flex-1 truncate rounded-md bg-muted px-3 py-2 text-sm">{url}</code>
        <Button
          variant="outline"
          onClick={async () => {
            await navigator.clipboard.writeText(url);
            setCopied(true);
            setTimeout(() => setCopied(false), 2000);
          }}
        >
          {copied ? <Check aria-hidden /> : <Copy aria-hidden />} {copied ? "Copied" : "Copy"}
        </Button>
        <Button
          variant="ghost"
          nativeButton={false}
          render={<a href={url} target="_blank" rel="noreferrer" />}
        >
          Open
        </Button>
      </CardContent>
    </Card>
  );
}

export function RoutingCard({ org, canManage }: { org: Org; canManage: boolean }) {
  const queryClient = useQueryClient();
  const orgKey = useOrgKey();
  const saved = org.settings.business_hours ?? DEFAULT_HOURS;
  const [autoAssign, setAutoAssign] = useState(org.settings.auto_assign);
  const [days, setDays] = useState<number[]>(saved.days ?? DEFAULT_HOURS.days);
  const [start, setStart] = useState(saved.start);
  const [end, setEnd] = useState(saved.end);
  const [saving, setSaving] = useState(false);

  const dirty =
    autoAssign !== org.settings.auto_assign ||
    start !== saved.start ||
    end !== saved.end ||
    [...days].sort().join() !== [...(saved.days ?? [])].sort().join();
  const invalid = !days.length || start >= end;

  async function save() {
    setSaving(true);
    try {
      const updated = await call(
        api.PATCH("/api/v1/org", {
          body: { auto_assign: autoAssign, business_hours: { days, start, end } },
        }),
      );
      queryClient.setQueryData([orgKey, "organization"], updated);
      toast.success("Routing and business hours saved");
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Routing and business hours</CardTitle>
        <CardDescription>
          How new tickets find an owner, and the hours SLA timers count when a policy uses business
          hours.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <FieldGroup className="max-w-xl">
          <label className="flex items-start gap-3">
            <input
              type="checkbox"
              className="mt-0.5 size-4 accent-primary"
              checked={autoAssign}
              disabled={!canManage}
              onChange={(e) => setAutoAssign(e.target.checked)}
            />
            <span className="space-y-1">
              <span className="block text-sm font-medium">Assign new tickets automatically</span>
              <span className="block text-sm text-muted-foreground">
                Each new ticket goes to the online agent with the fewest open tickets, below their
                open-ticket limit (set per member on the Members page). If nobody is available it
                stays unassigned.
              </span>
            </span>
          </label>
          <Field>
            <FieldLabel>Working days</FieldLabel>
            <div className="flex flex-wrap gap-1" role="group" aria-label="Working days">
              {DAYS.map((label, i) => {
                const day = i + 1;
                const on = days.includes(day);
                return (
                  <button
                    key={label}
                    type="button"
                    aria-pressed={on}
                    disabled={!canManage}
                    onClick={() =>
                      setDays((d) => (on ? d.filter((x) => x !== day) : [...d, day].sort()))
                    }
                    className={cn(
                      "rounded-md border px-2.5 py-1 text-sm transition-colors disabled:opacity-60",
                      on ? "border-primary bg-primary text-primary-foreground" : "hover:bg-muted",
                    )}
                  >
                    {label}
                  </button>
                );
              })}
            </div>
          </Field>
          <div className="flex flex-wrap gap-4">
            <Field className="w-36">
              <FieldLabel htmlFor="bh-start">Opens</FieldLabel>
              <Input
                id="bh-start"
                type="time"
                value={start}
                disabled={!canManage}
                onChange={(e) => setStart(e.target.value)}
              />
            </Field>
            <Field className="w-36">
              <FieldLabel htmlFor="bh-end">Closes</FieldLabel>
              <Input
                id="bh-end"
                type="time"
                value={end}
                disabled={!canManage}
                onChange={(e) => setEnd(e.target.value)}
              />
            </Field>
          </div>
          <FieldDescription>
            In the workspace time zone ({org.settings.timezone}).
            {invalid ? " Choose at least one day, and a closing time after opening." : ""}
          </FieldDescription>
        </FieldGroup>
      </CardContent>
      {canManage ? (
        <CardFooter className="justify-end">
          <Button disabled={!dirty || invalid || saving} onClick={() => void save()}>
            {saving ? "Saving…" : "Save changes"}
          </Button>
        </CardFooter>
      ) : null}
    </Card>
  );
}

export function SlaPoliciesCard({ canManage }: { canManage: boolean }) {
  const policies = useSlaPolicies();
  return (
    <Card>
      <CardHeader>
        <CardTitle>SLA targets</CardTitle>
        <CardDescription>
          Time to the first reply and to resolution, by priority. The clock pauses while a ticket
          waits on the customer. Changes apply to new tickets and to tickets whose priority changes.
        </CardDescription>
      </CardHeader>
      <CardContent>
        {policies.isPending ? (
          <Skeleton className="h-40 w-full" />
        ) : policies.isError ? (
          <p className="text-sm text-destructive">{errorMessage(policies.error)}</p>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Priority</TableHead>
                <TableHead>First reply (min)</TableHead>
                <TableHead>Resolution (min)</TableHead>
                <TableHead>Business hours only</TableHead>
                <TableHead />
              </TableRow>
            </TableHeader>
            <TableBody>
              {policies.data.map((p) => (
                <PolicyRow
                  key={`${p.priority}:${p.first_response_minutes}:${p.resolution_minutes}:${p.business_hours_only}`}
                  policy={p}
                  canManage={canManage}
                />
              ))}
            </TableBody>
          </Table>
        )}
      </CardContent>
    </Card>
  );
}

function PolicyRow({ policy, canManage }: { policy: Schemas["SlaPolicyOut"]; canManage: boolean }) {
  const queryClient = useQueryClient();
  const orgKey = useOrgKey();
  const [first, setFirst] = useState(String(policy.first_response_minutes));
  const [resolution, setResolution] = useState(String(policy.resolution_minutes));
  const [businessHours, setBusinessHours] = useState(policy.business_hours_only);
  const [saving, setSaving] = useState(false);

  const f = Number(first);
  const r = Number(resolution);
  const valid = Number.isInteger(f) && Number.isInteger(r) && f >= 5 && r >= f && r <= 129600;
  const dirty =
    f !== policy.first_response_minutes ||
    r !== policy.resolution_minutes ||
    businessHours !== policy.business_hours_only;

  async function save() {
    setSaving(true);
    try {
      await call(
        api.PUT("/api/v1/sla-policies/{priority}", {
          params: { path: { priority: policy.priority } },
          body: {
            first_response_minutes: f,
            resolution_minutes: r,
            business_hours_only: businessHours,
          },
        }),
      );
      await queryClient.invalidateQueries({ queryKey: [orgKey, "sla-policies"] });
      toast.success(`${PRIORITY_LABELS[policy.priority]} targets saved`);
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setSaving(false);
    }
  }

  const label = PRIORITY_LABELS[policy.priority];
  return (
    <TableRow>
      <TableCell className="font-medium">
        {label}
        {policy.is_default ? (
          <span className="ml-2 text-xs font-normal text-muted-foreground">default</span>
        ) : null}
      </TableCell>
      <TableCell>
        <MinutesInput
          label={`${label} first reply minutes`}
          value={first}
          onChange={setFirst}
          disabled={!canManage}
        />
      </TableCell>
      <TableCell>
        <MinutesInput
          label={`${label} resolution minutes`}
          value={resolution}
          onChange={setResolution}
          disabled={!canManage}
        />
      </TableCell>
      <TableCell>
        <input
          type="checkbox"
          aria-label={`${label}: count business hours only`}
          className="size-4 accent-primary"
          checked={businessHours}
          disabled={!canManage}
          onChange={(e) => setBusinessHours(e.target.checked)}
        />
      </TableCell>
      <TableCell className="text-right">
        {canManage ? (
          <Button
            size="sm"
            variant="outline"
            disabled={!dirty || !valid || saving}
            onClick={() => void save()}
          >
            {saving ? "Saving…" : "Save"}
          </Button>
        ) : null}
      </TableCell>
    </TableRow>
  );
}

function MinutesInput({
  label,
  value,
  onChange,
  disabled,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  disabled: boolean;
}) {
  const n = Number(value);
  return (
    <div className="flex items-center gap-2">
      <Input
        aria-label={label}
        type="number"
        min={5}
        step={5}
        className="w-24"
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
      />
      <span className="w-14 text-xs text-muted-foreground">
        {Number.isFinite(n) && n > 0 ? duration(n * 60_000) : ""}
      </span>
    </div>
  );
}

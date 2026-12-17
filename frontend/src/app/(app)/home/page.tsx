"use client";

import { CheckCircle2, Circle } from "lucide-react";
import Link from "next/link";

import { PageHeader } from "@/components/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useInvitations, useMembers, useOrganization } from "@/lib/api/queries";
import { useAuth } from "@/lib/auth/auth-provider";
import { availabilityLabel, roleLabel } from "@/lib/format";

export default function HomePage() {
  const { me, can } = useAuth();
  const org = useOrganization();
  const members = useMembers();
  const invitations = useInvitations(can("members:invite"));
  if (!me) return null;

  const self = members.data?.find((m) => m.id === me.membership_id);
  const activeMembers = members.data?.filter((m) => m.status === "ACTIVE").length ?? 0;
  const pending = invitations.data?.length ?? 0;

  const canInvite = can("members:invite");
  const steps = [
    {
      done: true,
      label: me.role === "OWNER" ? "Create your workspace" : `Join ${me.organization.name}`,
      href: null,
    },
    ...(canInvite
      ? [{ done: activeMembers > 1 || pending > 0, label: "Invite a teammate", href: "/members" }]
      : []),
    {
      done: self ? self.availability !== "OFFLINE" : false,
      label: "Set your availability",
      href: "/profile",
    },
  ];

  return (
    <>
      <PageHeader
        title={`Welcome, ${me.user.name.split(" ")[0]}`}
        description={`You are signed in to ${me.organization.name} as ${roleLabel(me.role).toLowerCase()}.`}
      />
      <div className="grid gap-4 md:grid-cols-3">
        <Stat label="Active members" value={members.isPending ? null : activeMembers} />
        <Stat
          label="Pending invitations"
          value={can("members:invite") ? (invitations.isPending ? null : pending) : "—"}
        />
        <Stat
          label="Your availability"
          value={self ? availabilityLabel(self.availability) : members.isPending ? null : "—"}
        />
      </div>

      <Card className="mt-6">
        <CardHeader>
          <CardTitle>Getting started</CardTitle>
          <CardDescription>Set up your workspace and team.</CardDescription>
        </CardHeader>
        <CardContent>
          <ul className="flex flex-col divide-y">
            {steps.map((step) => (
              <li key={step.label} className="flex items-center justify-between gap-3 py-3">
                <span className="flex items-center gap-3 text-sm">
                  {step.done ? (
                    <CheckCircle2 className="size-5 text-primary" aria-label="Done" />
                  ) : (
                    <Circle className="size-5 text-muted-foreground" aria-label="To do" />
                  )}
                  <span className={step.done ? "text-muted-foreground line-through" : ""}>
                    {step.label}
                  </span>
                </span>
                {!step.done && step.href ? (
                  <Button
                    size="sm"
                    variant="outline"
                    nativeButton={false}
                    render={<Link href={step.href} />}
                  >
                    Open
                  </Button>
                ) : null}
              </li>
            ))}
          </ul>
        </CardContent>
      </Card>

      <Card className="mt-6">
        <CardHeader>
          <CardTitle>Workspace</CardTitle>
        </CardHeader>
        <CardContent className="grid gap-4 text-sm sm:grid-cols-3">
          <Detail label="Name" value={org.data?.name} />
          <Detail label="Address" value={org.data?.slug} />
          <Detail label="Timezone" value={org.data?.settings.timezone} />
          <div className="sm:col-span-3">
            <p className="mb-2 text-muted-foreground">Your permissions</p>
            <div className="flex flex-wrap gap-1.5">
              {me.permissions.map((p) => (
                <Badge key={p} variant="secondary" className="font-mono text-xs">
                  {p}
                </Badge>
              ))}
            </div>
          </div>
        </CardContent>
      </Card>
    </>
  );
}

function Stat({ label, value }: { label: string; value: number | string | null }) {
  return (
    <Card>
      <CardHeader>
        <CardDescription>{label}</CardDescription>
        <CardTitle className="text-3xl tabular-nums">
          {value === null ? <Skeleton className="h-9 w-16" /> : value}
        </CardTitle>
      </CardHeader>
    </Card>
  );
}

function Detail({ label, value }: { label: string; value?: string }) {
  return (
    <div>
      <p className="text-muted-foreground">{label}</p>
      {value === undefined ? (
        <Skeleton className="mt-1 h-5 w-32" />
      ) : (
        <p className="font-medium">{value}</p>
      )}
    </div>
  );
}

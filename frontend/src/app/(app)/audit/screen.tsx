"use client";

import { ScrollText } from "lucide-react";
import { useInfiniteQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";

import { PageHeader } from "@/components/page-header";
import { SimpleSelect } from "@/components/simple-select";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { api, call, errorMessage } from "@/lib/api/client";
import { useMembers, useOrgKey } from "@/lib/api/queries";
import { useAuth } from "@/lib/auth/auth-provider";
import { auditLabel, formatDateTime } from "@/lib/format";

const FILTERS = [
  { value: "all", label: "All activity" },
  { value: "auth", label: "Sign-ins and security" },
  { value: "member", label: "Members" },
  { value: "settings", label: "Settings" },
];

export function AuditPage() {
  const { can } = useAuth();
  if (!can("audit:read")) {
    return (
      <>
        <PageHeader icon={ScrollText} title="Audit log" />
        <Card>
          <CardContent className="text-sm text-muted-foreground">
            Only workspace owners and admins can view the audit log.
          </CardContent>
        </Card>
      </>
    );
  }
  return <AuditLog />;
}

function AuditLog() {
  const org = useOrgKey();
  const [filter, setFilter] = useState("all");
  const members = useMembers();
  const names = useMemo(
    () => new Map(members.data?.map((m) => [m.user_id, m.name]) ?? []),
    [members.data],
  );

  const audit = useInfiniteQuery({
    queryKey: [org, "audit", filter],
    initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam }) =>
      call(
        api.GET("/api/v1/audit", {
          params: {
            query: {
              limit: 50,
              cursor: pageParam,
              action: filter === "all" ? undefined : filter,
            },
          },
        }),
      ),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
  const rows = audit.data?.pages.flatMap((p) => p.items) ?? [];

  return (
    <>
      <PageHeader
        icon={ScrollText}
        title="Audit log"
        description="A permanent record of security and administrative activity."
        actions={
          <SimpleSelect
            aria-label="Filter activity"
            className="w-52"
            value={filter}
            onChange={setFilter}
            options={FILTERS}
          />
        }
      />
      <Card>
        <CardContent className="px-0">
          {audit.isError ? (
            <p className="px-6 text-sm text-destructive">{errorMessage(audit.error)}</p>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="pl-6">When</TableHead>
                  <TableHead>Who</TableHead>
                  <TableHead>What</TableHead>
                  <TableHead className="hidden pr-6 md:table-cell">Details</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {audit.isPending ? (
                  [0, 1, 2].map((i) => (
                    <TableRow key={i}>
                      <TableCell colSpan={4} className="pl-6">
                        <Skeleton className="h-6 w-full" />
                      </TableCell>
                    </TableRow>
                  ))
                ) : rows.length === 0 ? (
                  <TableRow>
                    <TableCell colSpan={4} className="py-8 text-center text-muted-foreground">
                      No activity matches this filter.
                    </TableCell>
                  </TableRow>
                ) : (
                  rows.map((entry) => (
                    <TableRow key={entry.id}>
                      <TableCell className="pl-6 whitespace-nowrap text-muted-foreground">
                        {formatDateTime(entry.created_at)}
                      </TableCell>
                      <TableCell>
                        {entry.actor_user_id
                          ? (names.get(entry.actor_user_id) ?? "Former member")
                          : "System"}
                      </TableCell>
                      <TableCell>{auditLabel(entry.action)}</TableCell>
                      <TableCell className="hidden max-w-xs truncate pr-6 text-xs text-muted-foreground md:table-cell">
                        {[describe(entry.data), entry.ip].filter(Boolean).join(" · ")}
                      </TableCell>
                    </TableRow>
                  ))
                )}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>
      {audit.hasNextPage ? (
        <div className="mt-4 flex justify-center">
          <Button
            variant="outline"
            onClick={() => audit.fetchNextPage()}
            disabled={audit.isFetchingNextPage}
          >
            {audit.isFetchingNextPage ? "Loading…" : "Load more"}
          </Button>
        </div>
      ) : null}
    </>
  );
}

function describe(data: Record<string, unknown>) {
  return Object.entries(data)
    .map(([key, value]) => `${key}: ${String(value)}`)
    .join(", ");
}

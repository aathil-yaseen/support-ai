"use client";

import { Check, ChevronsUpDown } from "lucide-react";
import { useRouter } from "next/navigation";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { errorMessage } from "@/lib/api/client";
import { useAuth } from "@/lib/auth/auth-provider";
import { roleLabel } from "@/lib/format";

export function WorkspaceSwitcher() {
  const { me, switchOrg } = useAuth();
  const router = useRouter();
  if (!me) return null;

  const current = (
    <span className="flex min-w-0 flex-col items-start">
      <span className="text-xs text-muted-foreground">Workspace</span>
      <span className="w-full truncate text-left text-sm font-medium">{me.organization.name}</span>
    </span>
  );

  if (me.memberships.length < 2) {
    return <div className="rounded-lg border bg-background px-2.5 py-1.5">{current}</div>;
  }

  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        render={
          <Button
            variant="outline"
            className="h-auto w-full justify-between px-2.5 py-1.5"
            aria-label="Switch workspace"
          />
        }
      >
        {current}
        <ChevronsUpDown className="text-muted-foreground" aria-hidden />
      </DropdownMenuTrigger>
      <DropdownMenuContent className="w-60">
        <DropdownMenuGroup>
          <DropdownMenuLabel>Your workspaces</DropdownMenuLabel>
          {me.memberships.map((m) => {
            const active = m.organization.id === me.organization.id;
            return (
              <DropdownMenuItem
                key={m.membership_id}
                disabled={active}
                onClick={async () => {
                  try {
                    await switchOrg(m.organization.id);
                    router.push("/home");
                  } catch (error) {
                    toast.error(errorMessage(error));
                  }
                }}
              >
                <span className="flex min-w-0 flex-1 flex-col">
                  <span className="truncate">{m.organization.name}</span>
                  <span className="text-xs text-muted-foreground">{roleLabel(m.role)}</span>
                </span>
                {active ? <Check aria-hidden /> : null}
              </DropdownMenuItem>
            );
          })}
        </DropdownMenuGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

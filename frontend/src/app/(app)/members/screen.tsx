"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { UserPlus, Users } from "lucide-react";
import { useState } from "react";
import { Controller, useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";

import { TextField } from "@/components/form-field";
import { PageHeader } from "@/components/page-header";
import { SimpleSelect } from "@/components/simple-select";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Field, FieldGroup, FieldLabel } from "@/components/ui/field";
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
import { useInvitations, useMembers, useOrgKey } from "@/lib/api/queries";
import { useAuth } from "@/lib/auth/auth-provider";
import { availabilityLabel, formatDate, initials, roleLabel } from "@/lib/format";
import { emailSchema } from "@/lib/validation";

type Member = Schemas["MemberOut"];
type StaffRole = Schemas["StaffRole"];

/** Roles each role may grant (mirrors the API; the API enforces it). */
const GRANTABLE: Record<StaffRole, StaffRole[]> = {
  OWNER: ["ADMIN", "AGENT"],
  ADMIN: ["ADMIN", "AGENT"],
  AGENT: [],
};

export function MembersPage() {
  const { me, can } = useAuth();
  const canInvite = can("members:invite");
  const canManage = can("members:manage");
  const members = useMembers();
  const invitations = useInvitations(canInvite);
  const [inviteOpen, setInviteOpen] = useState(false);
  if (!me) return null;
  const grantable = GRANTABLE[me.role];

  return (
    <>
      <PageHeader
        icon={Users}
        title="Members"
        description="People who can work in this workspace."
        actions={
          canInvite ? (
            <Button onClick={() => setInviteOpen(true)}>
              <UserPlus aria-hidden /> Invite member
            </Button>
          ) : null
        }
      />

      <Card>
        <CardContent className="px-0">
          {members.isError ? (
            <p className="px-6 text-sm text-destructive">{errorMessage(members.error)}</p>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="pl-6">Member</TableHead>
                  <TableHead>Role</TableHead>
                  <TableHead>Availability</TableHead>
                  <TableHead title="Most open tickets auto-routing assigns to this member">
                    Ticket limit
                  </TableHead>
                  <TableHead>Access</TableHead>
                  <TableHead className="hidden pr-6 sm:table-cell">Joined</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {members.isPending
                  ? [0, 1].map((i) => (
                      <TableRow key={i}>
                        <TableCell className="pl-6" colSpan={6}>
                          <Skeleton className="h-8 w-full" />
                        </TableCell>
                      </TableRow>
                    ))
                  : members.data.map((member) => (
                      <MemberRow
                        key={member.id}
                        member={member}
                        isSelf={member.id === me.membership_id}
                        canManage={canManage}
                        grantable={grantable}
                      />
                    ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      {canInvite ? <PendingInvitations invitations={invitations.data} /> : null}
      {canInvite ? (
        <InviteDialog open={inviteOpen} onOpenChange={setInviteOpen} grantable={grantable} />
      ) : null}
    </>
  );
}

function MemberRow({
  member,
  isSelf,
  canManage,
  grantable,
}: {
  member: Member;
  isSelf: boolean;
  canManage: boolean;
  grantable: StaffRole[];
}) {
  const queryClient = useQueryClient();
  const org = useOrgKey();
  const editable = canManage && !isSelf && member.role !== "OWNER";
  const update = useMutation({
    mutationFn: (body: Schemas["UpdateMemberRequest"]) =>
      call(
        api.PATCH("/api/v1/org/members/{member_id}", {
          params: { path: { member_id: member.id } },
          body,
        }),
      ),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: [org, "members"] });
      toast.success(`Updated ${member.name}`);
    },
    onError: (error) => toast.error(errorMessage(error)),
  });

  const roleOptions = [member.role, ...grantable.filter((r) => r !== member.role)].map((r) => ({
    value: r,
    label: roleLabel(r),
  }));
  const disabled = member.status === "DISABLED";

  return (
    <TableRow className={disabled ? "opacity-60" : undefined}>
      <TableCell className="pl-6">
        <div className="flex items-center gap-3">
          <Avatar className="size-8">
            <AvatarFallback className="text-xs">{initials(member.name)}</AvatarFallback>
          </Avatar>
          <div className="min-w-0">
            <p className="truncate font-medium">
              {member.name}
              {isSelf ? <span className="text-muted-foreground"> (you)</span> : null}
            </p>
            <p className="truncate text-xs text-muted-foreground">{member.email}</p>
          </div>
        </div>
      </TableCell>
      <TableCell>
        {editable && grantable.length ? (
          <SimpleSelect
            aria-label={`Role for ${member.name}`}
            className="w-28"
            value={member.role}
            options={roleOptions}
            disabled={update.isPending}
            onChange={(role) => update.mutate({ role: role as StaffRole })}
          />
        ) : (
          <Badge variant={member.role === "OWNER" ? "default" : "secondary"}>
            {roleLabel(member.role)}
          </Badge>
        )}
      </TableCell>
      <TableCell className="text-sm">{availabilityLabel(member.availability)}</TableCell>
      <TableCell>
        {canManage ? (
          <TicketLimit
            key={member.max_open_tickets}
            name={member.name}
            value={member.max_open_tickets}
            disabled={update.isPending}
            onSave={(max_open_tickets) => update.mutate({ max_open_tickets })}
          />
        ) : (
          <span className="text-sm tabular-nums">{member.max_open_tickets}</span>
        )}
      </TableCell>
      <TableCell>
        {editable ? (
          <Button
            size="sm"
            variant={disabled ? "outline" : "destructive"}
            disabled={update.isPending}
            onClick={() => update.mutate({ status: disabled ? "ACTIVE" : "DISABLED" })}
          >
            {disabled ? "Restore access" : "Disable"}
          </Button>
        ) : (
          <Badge variant={disabled ? "destructive" : "outline"}>
            {disabled ? "Disabled" : "Active"}
          </Badge>
        )}
      </TableCell>
      <TableCell className="hidden pr-6 text-sm text-muted-foreground sm:table-cell">
        {formatDate(member.joined_at)}
      </TableCell>
    </TableRow>
  );
}

/** Most open tickets auto-routing gives this member; saved on Enter or when leaving the field. */
function TicketLimit({
  name,
  value,
  disabled,
  onSave,
}: {
  name: string;
  value: number;
  disabled: boolean;
  onSave: (value: number) => void;
}) {
  const [draft, setDraft] = useState(String(value));
  const commit = () => {
    const n = Number(draft);
    if (Number.isInteger(n) && n >= 1 && n <= 500 && n !== value) onSave(n);
    else setDraft(String(value));
  };
  return (
    <Input
      aria-label={`Open ticket limit for ${name}`}
      type="number"
      min={1}
      max={500}
      className="h-8 w-20"
      value={draft}
      disabled={disabled}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => {
        if (e.key === "Enter") commit();
      }}
    />
  );
}

function PendingInvitations({ invitations }: { invitations?: Schemas["InvitationOut"][] }) {
  const queryClient = useQueryClient();
  const org = useOrgKey();
  const revoke = useMutation({
    mutationFn: (id: string) =>
      call(
        api.DELETE("/api/v1/org/invitations/{invitation_id}", {
          params: { path: { invitation_id: id } },
        }),
      ),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: [org, "invitations"] });
      toast.success("Invitation revoked");
    },
    onError: (error) => toast.error(errorMessage(error)),
  });

  return (
    <Card className="mt-6">
      <CardHeader>
        <CardTitle>Pending invitations</CardTitle>
        <CardDescription>Invitations expire after 7 days.</CardDescription>
      </CardHeader>
      <CardContent className="px-0">
        {invitations === undefined ? (
          <Skeleton className="mx-6 h-8" />
        ) : invitations.length === 0 ? (
          <p className="px-6 text-sm text-muted-foreground">No pending invitations.</p>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="pl-6">Email</TableHead>
                <TableHead>Role</TableHead>
                <TableHead className="hidden sm:table-cell">Expires</TableHead>
                <TableHead className="pr-6 text-right">
                  <span className="sr-only">Actions</span>
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {invitations.map((inv) => (
                <TableRow key={inv.id}>
                  <TableCell className="pl-6">{inv.email}</TableCell>
                  <TableCell>
                    <Badge variant="secondary">{roleLabel(inv.role)}</Badge>
                  </TableCell>
                  <TableCell className="hidden text-sm text-muted-foreground sm:table-cell">
                    {formatDate(inv.expires_at)}
                  </TableCell>
                  <TableCell className="pr-6 text-right">
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={revoke.isPending}
                      onClick={() => revoke.mutate(inv.id)}
                    >
                      Revoke
                    </Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </CardContent>
    </Card>
  );
}

const inviteSchema = z.object({ email: emailSchema, role: z.enum(["ADMIN", "AGENT"]) });
type InviteValues = z.infer<typeof inviteSchema>;

function InviteDialog({
  open,
  onOpenChange,
  grantable,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  grantable: StaffRole[];
}) {
  const queryClient = useQueryClient();
  const org = useOrgKey();
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<InviteValues>({
    resolver: zodResolver(inviteSchema),
    defaultValues: { email: "", role: "AGENT" },
  });

  async function onSubmit(values: InviteValues) {
    setFormError(null);
    try {
      await call(api.POST("/api/v1/org/invitations", { body: values }));
      void queryClient.invalidateQueries({ queryKey: [org, "invitations"] });
      toast.success(`Invitation sent to ${values.email}`);
      form.reset();
      onOpenChange(false);
    } catch (error) {
      setFormError(errorMessage(error));
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) {
          form.reset();
          setFormError(null);
        }
        onOpenChange(next);
      }}
    >
      <DialogContent>
        <form onSubmit={form.handleSubmit(onSubmit)} noValidate>
          <DialogHeader>
            <DialogTitle>Invite a member</DialogTitle>
            <DialogDescription>They will get an email with a link to join.</DialogDescription>
          </DialogHeader>
          <FieldGroup className="py-4">
            {formError ? (
              <Alert variant="destructive">
                <AlertDescription>{formError}</AlertDescription>
              </Alert>
            ) : null}
            <TextField
              id="invite-email"
              label="Email"
              type="email"
              registration={form.register("email")}
              error={form.formState.errors.email}
            />
            <Field>
              <FieldLabel htmlFor="invite-role">Role</FieldLabel>
              <Controller
                control={form.control}
                name="role"
                render={({ field }) => (
                  <SimpleSelect
                    id="invite-role"
                    value={field.value}
                    onChange={field.onChange}
                    options={grantable.map((r) => ({
                      value: r,
                      label:
                        r === "ADMIN"
                          ? "Admin: manage members and settings"
                          : "Agent: handle customer conversations",
                    }))}
                  />
                )}
              />
            </Field>
          </FieldGroup>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={form.formState.isSubmitting}>
              {form.formState.isSubmitting ? "Sending…" : "Send invitation"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

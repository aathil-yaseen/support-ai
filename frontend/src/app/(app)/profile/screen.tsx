"use client";

import { UserRound } from "lucide-react";
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";

import { TextField } from "@/components/form-field";
import { PageHeader } from "@/components/page-header";
import { SimpleSelect } from "@/components/simple-select";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { FieldGroup } from "@/components/ui/field";
import { api, call, errorMessage, type Schemas } from "@/lib/api/client";
import { useMembers, useOrgKey } from "@/lib/api/queries";
import { useAuth } from "@/lib/auth/auth-provider";
import { applyFieldErrors, nameSchema, newPasswordSchema } from "@/lib/validation";

export function ProfilePage() {
  return (
    <>
      <PageHeader
        icon={UserRound}
        title="Profile"
        description="Your personal details and security."
      />
      <div className="flex flex-col gap-6">
        <AvailabilityCard />
        <NameCard />
        <PasswordCard />
      </div>
    </>
  );
}

const AVAILABILITY = [
  { value: "ONLINE", label: "Online" },
  { value: "AWAY", label: "Away" },
  { value: "OFFLINE", label: "Offline" },
];

function AvailabilityCard() {
  const { me } = useAuth();
  const org = useOrgKey();
  const members = useMembers();
  const queryClient = useQueryClient();
  const self = members.data?.find((m) => m.id === me?.membership_id);
  const update = useMutation({
    mutationFn: (availability: Schemas["Availability"]) =>
      call(api.PATCH("/api/v1/org/members/me/availability", { body: { availability } })),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: [org, "members"] });
      toast.success("Availability updated");
    },
    onError: (error) => toast.error(errorMessage(error)),
  });

  return (
    <Card>
      <CardHeader>
        <CardTitle>Availability</CardTitle>
        <CardDescription>Shown to your team in {me?.organization.name}.</CardDescription>
      </CardHeader>
      <CardContent>
        <SimpleSelect
          aria-label="Availability"
          className="max-w-sm"
          value={self?.availability ?? "OFFLINE"}
          options={AVAILABILITY}
          disabled={!self || update.isPending}
          onChange={(v) => update.mutate(v as Schemas["Availability"])}
        />
      </CardContent>
    </Card>
  );
}

const nameForm = z.object({ name: nameSchema });

function NameCard() {
  const { me, reloadMe } = useAuth();
  const form = useForm<z.infer<typeof nameForm>>({
    resolver: zodResolver(nameForm),
    values: { name: me?.user.name ?? "" },
  });

  async function onSubmit(values: z.infer<typeof nameForm>) {
    try {
      await call(api.PATCH("/api/v1/auth/me", { body: values }));
      await reloadMe();
      toast.success("Name updated");
    } catch (error) {
      toast.error(errorMessage(error));
    }
  }

  return (
    <Card>
      <form onSubmit={form.handleSubmit(onSubmit)} noValidate>
        <CardHeader>
          <CardTitle>Your details</CardTitle>
          <CardDescription>Signed in as {me?.user.email}.</CardDescription>
        </CardHeader>
        <CardContent className="py-6">
          <FieldGroup className="max-w-sm">
            <TextField
              id="profile-name"
              label="Name"
              autoComplete="name"
              registration={form.register("name")}
              error={form.formState.errors.name}
            />
          </FieldGroup>
        </CardContent>
        <CardFooter className="justify-end">
          <Button type="submit" disabled={!form.formState.isDirty || form.formState.isSubmitting}>
            Save
          </Button>
        </CardFooter>
      </form>
    </Card>
  );
}

const passwordForm = z
  .object({
    current_password: z.string().min(1, "Enter your current password"),
    new_password: newPasswordSchema,
    confirm: z.string(),
  })
  .refine((v) => v.new_password === v.confirm, {
    path: ["confirm"],
    message: "Passwords do not match",
  });
type PasswordValues = z.infer<typeof passwordForm>;

function PasswordCard() {
  const form = useForm<PasswordValues>({
    resolver: zodResolver(passwordForm),
    defaultValues: { current_password: "", new_password: "", confirm: "" },
  });

  async function onSubmit({ current_password, new_password }: PasswordValues) {
    try {
      await call(
        api.POST("/api/v1/auth/password/change", { body: { current_password, new_password } }),
      );
      form.reset();
      toast.success("Password changed. Your other sessions were signed out.");
    } catch (error) {
      if (!applyFieldErrors(error, form.setError, { password: "new_password" })) {
        toast.error(errorMessage(error));
      }
    }
  }

  const { errors, isSubmitting } = form.formState;
  return (
    <Card>
      <form onSubmit={form.handleSubmit(onSubmit)} noValidate>
        <CardHeader>
          <CardTitle>Password</CardTitle>
          <CardDescription>Changing it signs you out on your other devices.</CardDescription>
        </CardHeader>
        <CardContent className="py-6">
          <FieldGroup className="max-w-sm">
            <TextField
              id="current-password"
              label="Current password"
              type="password"
              autoComplete="current-password"
              registration={form.register("current_password")}
              error={errors.current_password}
            />
            <TextField
              id="new-password"
              label="New password"
              type="password"
              autoComplete="new-password"
              description="At least 10 characters."
              registration={form.register("new_password")}
              error={errors.new_password}
            />
            <TextField
              id="confirm-password"
              label="Confirm new password"
              type="password"
              autoComplete="new-password"
              registration={form.register("confirm")}
              error={errors.confirm}
            />
          </FieldGroup>
        </CardContent>
        <CardFooter className="justify-end">
          <Button type="submit" disabled={isSubmitting}>
            {isSubmitting ? "Changing…" : "Change password"}
          </Button>
        </CardFooter>
      </form>
    </Card>
  );
}

"use client";

import { Settings } from "lucide-react";
import { zodResolver } from "@hookform/resolvers/zod";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo } from "react";
import { Controller, useForm } from "react-hook-form";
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
import { Field, FieldDescription, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Skeleton } from "@/components/ui/skeleton";
import { api, call, errorMessage } from "@/lib/api/client";
import { useOrganization, useOrgKey } from "@/lib/api/queries";
import { useAuth } from "@/lib/auth/auth-provider";
import { orgNameSchema } from "@/lib/validation";

import { PortalLinkCard, RoutingCard, SlaPoliciesCard } from "./support-settings";

const schema = z.object({ name: orgNameSchema, timezone: z.string().min(1) });
type Values = z.infer<typeof schema>;

function timezones() {
  const zones = Intl.supportedValuesOf?.("timeZone") ?? [];
  return zones.includes("UTC") ? zones : ["UTC", ...zones];
}

export function SettingsPage() {
  const { can, reloadMe } = useAuth();
  const canManage = can("org:manage");
  const org = useOrganization();
  const orgKey = useOrgKey();
  const queryClient = useQueryClient();
  const options = useMemo(() => timezones().map((z) => ({ value: z, label: z })), []);
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { name: "", timezone: "UTC" },
  });

  const { reset } = form;
  useEffect(() => {
    if (org.data) reset({ name: org.data.name, timezone: org.data.settings.timezone });
  }, [org.data, reset]);

  async function onSubmit(values: Values) {
    try {
      const updated = await call(api.PATCH("/api/v1/org", { body: values }));
      queryClient.setQueryData([orgKey, "organization"], updated);
      reset({ name: updated.name, timezone: updated.settings.timezone });
      await reloadMe();
      toast.success("Workspace settings saved");
    } catch (error) {
      toast.error(errorMessage(error));
    }
  }

  return (
    <>
      <PageHeader
        icon={Settings}
        title="Settings"
        description="Workspace details for everyone in this workspace."
      />
      <Card>
        <form onSubmit={form.handleSubmit(onSubmit)} noValidate>
          <CardHeader>
            <CardTitle>Workspace</CardTitle>
            <CardDescription>
              {canManage
                ? "Owners and admins can change these settings."
                : "Only owners and admins can change these settings."}
            </CardDescription>
          </CardHeader>
          <CardContent className="py-6">
            {org.isPending ? (
              <Skeleton className="h-32 w-full" />
            ) : (
              <FieldGroup className="max-w-md">
                <TextField
                  id="org-name"
                  label="Workspace name"
                  disabled={!canManage}
                  registration={form.register("name")}
                  error={form.formState.errors.name}
                />
                <Field>
                  <FieldLabel htmlFor="org-timezone">Timezone</FieldLabel>
                  <Controller
                    control={form.control}
                    name="timezone"
                    render={({ field }) => (
                      <SimpleSelect
                        id="org-timezone"
                        value={field.value}
                        onChange={field.onChange}
                        options={options}
                        disabled={!canManage}
                      />
                    )}
                  />
                  <FieldDescription>Your team&apos;s local time zone.</FieldDescription>
                </Field>
                <Field>
                  <FieldLabel>Workspace address</FieldLabel>
                  <FieldDescription>Used in your customer portal link.</FieldDescription>
                  <p className="font-mono text-sm text-muted-foreground">{org.data?.slug}</p>
                </Field>
              </FieldGroup>
            )}
          </CardContent>
          {canManage ? (
            <CardFooter className="justify-end">
              <Button
                type="submit"
                disabled={!form.formState.isDirty || form.formState.isSubmitting}
              >
                {form.formState.isSubmitting ? "Saving…" : "Save changes"}
              </Button>
            </CardFooter>
          ) : null}
        </form>
      </Card>
      {org.data ? (
        <>
          <PortalLinkCard slug={org.data.slug} />
          <RoutingCard
            key={JSON.stringify(org.data.settings)}
            org={org.data}
            canManage={canManage}
          />
        </>
      ) : null}
      <SlaPoliciesCard canManage={canManage} />
    </>
  );
}

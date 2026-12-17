"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { TextField } from "@/components/form-field";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { FieldGroup } from "@/components/ui/field";
import { Skeleton } from "@/components/ui/skeleton";
import { api, call, errorMessage, type Schemas } from "@/lib/api/client";
import { useAuth } from "@/lib/auth/auth-provider";
import { roleLabel } from "@/lib/format";
import { applyFieldErrors, nameSchema, newPasswordSchema } from "@/lib/validation";

export function InviteForm() {
  const { token } = useParams<{ token: string }>();
  const info = useQuery({
    queryKey: ["invitation", token],
    queryFn: () =>
      call(api.GET("/api/v1/auth/invitations/{token}", { params: { path: { token } } })),
  });

  if (info.isPending) {
    return (
      <Card>
        <CardHeader>
          <Skeleton className="h-6 w-2/3" />
          <Skeleton className="h-4 w-full" />
        </CardHeader>
      </Card>
    );
  }
  if (info.isError) {
    return (
      <Card>
        <CardHeader>
          <CardTitle className="text-xl">Invitation unavailable</CardTitle>
          <CardDescription>{errorMessage(info.error)}</CardDescription>
        </CardHeader>
        <CardContent>
          <p className="text-sm text-muted-foreground">
            Ask the person who invited you to send a new invitation.
          </p>
        </CardContent>
      </Card>
    );
  }
  return <AcceptForm token={token} info={info.data} />;
}

function AcceptForm({ token, info }: { token: string; info: Schemas["InvitationInfo"] }) {
  const { signIn } = useAuth();
  const router = useRouter();
  const [formError, setFormError] = useState<string | null>(null);
  const existing = info.account_exists;
  const schema = z.object({
    name: existing ? z.string().optional() : nameSchema,
    password: existing ? z.string().min(1, "Enter your password") : newPasswordSchema,
  });
  type Values = z.infer<typeof schema>;
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { name: "", password: "" },
  });

  async function onSubmit(values: Values) {
    setFormError(null);
    try {
      const session = await call(
        api.POST("/api/v1/auth/invitations/accept", {
          body: { token, password: values.password, name: existing ? null : values.name },
        }),
      );
      signIn(session);
      router.replace("/home");
    } catch (error) {
      if (!applyFieldErrors(error, form.setError)) setFormError(errorMessage(error));
    }
  }

  const { errors, isSubmitting } = form.formState;
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-xl">Join {info.organization_name}</CardTitle>
        <CardDescription>
          You were invited as {roleLabel(info.role).toLowerCase()} with{" "}
          <span className="font-medium text-foreground">{info.email}</span>.
          {existing
            ? " Enter your SupportAI password to accept."
            : " Create your account to accept."}
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={form.handleSubmit(onSubmit)} noValidate>
          <FieldGroup>
            {formError ? (
              <Alert variant="destructive">
                <AlertDescription>{formError}</AlertDescription>
              </Alert>
            ) : null}
            {existing ? null : (
              <TextField
                id="name"
                label="Your name"
                autoComplete="name"
                registration={form.register("name")}
                error={errors.name}
              />
            )}
            <TextField
              id="password"
              label={existing ? "Password" : "Choose a password"}
              type="password"
              autoComplete={existing ? "current-password" : "new-password"}
              description={existing ? undefined : "At least 10 characters."}
              registration={form.register("password")}
              error={errors.password}
            />
            <Button type="submit" size="lg" disabled={isSubmitting}>
              {isSubmitting ? "Joining…" : "Accept invitation"}
            </Button>
            {existing ? (
              <Link
                href="/forgot-password"
                className="text-center text-sm text-muted-foreground hover:underline"
              >
                Forgot your password?
              </Link>
            ) : null}
          </FieldGroup>
        </form>
      </CardContent>
    </Card>
  );
}

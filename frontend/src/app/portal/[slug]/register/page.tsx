"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { MailCheck } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { TextField } from "@/components/form-field";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { FieldGroup } from "@/components/ui/field";
import { call, errorMessage } from "@/lib/api/client";
import { usePortal } from "@/lib/portal/portal-provider";
import { applyFieldErrors, emailSchema, nameSchema, newPasswordSchema } from "@/lib/validation";

const schema = z.object({ name: nameSchema, email: emailSchema, password: newPasswordSchema });
type Values = z.infer<typeof schema>;

export default function PortalRegisterPage() {
  const { client, slug, info, href } = usePortal();
  const [sentTo, setSentTo] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { name: "", email: "", password: "" },
  });

  async function onSubmit(values: Values) {
    setFormError(null);
    try {
      await call(
        client.api.POST("/api/v1/portal/{org_slug}/auth/register", {
          params: { path: { org_slug: slug } },
          body: values,
        }),
      );
      setSentTo(values.email);
    } catch (error) {
      if (!applyFieldErrors(error, form.setError)) setFormError(errorMessage(error));
    }
  }

  if (sentTo) {
    return (
      <Card className="mx-auto max-w-sm">
        <CardHeader>
          <MailCheck className="mb-2 size-8 text-primary" aria-hidden />
          <CardTitle className="text-xl">Check your email</CardTitle>
          <CardDescription>
            We sent a message to <span className="font-medium text-foreground">{sentTo}</span>. Open
            the link in it to confirm your address and sign in. If you already have an account, the
            email explains how to sign in instead.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <Button
            variant="outline"
            className="w-full"
            nativeButton={false}
            render={<Link href={href("/login")} />}
          >
            Back to sign in
          </Button>
        </CardContent>
      </Card>
    );
  }

  const { errors, isSubmitting } = form.formState;
  return (
    <Card className="mx-auto max-w-sm">
      <CardHeader>
        <CardTitle className="text-xl">Create an account</CardTitle>
        <CardDescription>
          Follow your requests with {info?.name}. Requests you made by email or phone with the same
          address will appear too.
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
            <TextField
              id="name"
              label="Your name"
              autoComplete="name"
              registration={form.register("name")}
              error={errors.name}
            />
            <TextField
              id="email"
              label="Email"
              type="email"
              autoComplete="email"
              registration={form.register("email")}
              error={errors.email}
            />
            <TextField
              id="password"
              label="Password"
              type="password"
              autoComplete="new-password"
              description="At least 10 characters."
              registration={form.register("password")}
              error={errors.password}
            />
            <Button type="submit" size="lg" disabled={isSubmitting}>
              {isSubmitting ? "Creating…" : "Create account"}
            </Button>
            <p className="text-center text-sm text-muted-foreground">
              Already have an account?{" "}
              <Link href={href("/login")} className="font-medium text-foreground hover:underline">
                Sign in
              </Link>
            </p>
          </FieldGroup>
        </form>
      </CardContent>
    </Card>
  );
}

"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { MailCheck } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { TextField } from "@/components/form-field";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { FieldGroup } from "@/components/ui/field";
import { ApiError, call, errorMessage } from "@/lib/api/client";
import { usePortal } from "@/lib/portal/portal-provider";
import { emailSchema } from "@/lib/validation";

const schema = z.object({
  email: emailSchema,
  password: z.string().min(1, "Enter your password"),
});
type Values = z.infer<typeof schema>;

export default function PortalLoginPage() {
  const { client, slug, info, signIn, href } = usePortal();
  const router = useRouter();
  const nextParam = useSearchParams().get("next");
  const next = nextParam?.startsWith(href()) ? nextParam : href();
  const [formError, setFormError] = useState<string | null>(null);
  const [unverified, setUnverified] = useState(false);
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { email: "", password: "" },
  });

  async function onSubmit(values: Values) {
    setFormError(null);
    setUnverified(false);
    try {
      const session = await call(
        client.api.POST("/api/v1/portal/{org_slug}/auth/login", {
          params: { path: { org_slug: slug } },
          body: values,
        }),
      );
      signIn(session);
      router.replace(next);
    } catch (error) {
      if (error instanceof ApiError && error.code === "auth.email_unverified") setUnverified(true);
      else setFormError(errorMessage(error));
    }
  }

  const { errors, isSubmitting } = form.formState;
  return (
    <Card className="mx-auto max-w-sm">
      <CardHeader>
        <CardTitle className="text-xl">Sign in</CardTitle>
        <CardDescription>See and reply to your requests with {info?.name}.</CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={form.handleSubmit(onSubmit)} noValidate>
          <FieldGroup>
            {unverified ? (
              <Alert>
                <MailCheck aria-hidden />
                <AlertTitle>Confirm your email first</AlertTitle>
                <AlertDescription>
                  We sent you a confirmation link. Open it to finish signing in.
                </AlertDescription>
              </Alert>
            ) : null}
            {formError ? (
              <Alert variant="destructive">
                <AlertDescription>{formError}</AlertDescription>
              </Alert>
            ) : null}
            <TextField
              id="email"
              label="Email"
              type="email"
              autoComplete="email"
              registration={form.register("email")}
              error={errors.email}
            />
            <div className="flex flex-col gap-2">
              <TextField
                id="password"
                label="Password"
                type="password"
                autoComplete="current-password"
                registration={form.register("password")}
                error={errors.password}
              />
              <Link
                href={href("/forgot-password")}
                className="self-end text-sm text-muted-foreground hover:text-foreground hover:underline"
              >
                Forgot password?
              </Link>
            </div>
            <Button type="submit" size="lg" disabled={isSubmitting}>
              {isSubmitting ? "Signing in…" : "Sign in"}
            </Button>
            <p className="text-center text-sm text-muted-foreground">
              First time here?{" "}
              <Link
                href={href("/register")}
                className="font-medium text-foreground hover:underline"
              >
                Create an account
              </Link>
            </p>
          </FieldGroup>
        </form>
      </CardContent>
    </Card>
  );
}

"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { TextField } from "@/components/form-field";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { FieldGroup } from "@/components/ui/field";
import { api, call, errorMessage } from "@/lib/api/client";
import { useAuth } from "@/lib/auth/auth-provider";
import { useGuestOnly, useNextPath } from "@/lib/auth/use-guest-only";
import { emailSchema } from "@/lib/validation";

const schema = z.object({
  email: emailSchema,
  password: z.string().min(1, "Enter your password"),
});
type Values = z.infer<typeof schema>;

export function LoginForm() {
  useGuestOnly();
  const { signIn } = useAuth();
  const router = useRouter();
  const next = useNextPath();
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { email: "", password: "" },
  });

  async function onSubmit(values: Values) {
    setFormError(null);
    try {
      const session = await call(api.POST("/api/v1/auth/login", { body: values }));
      signIn(session);
      router.replace(next);
    } catch (error) {
      setFormError(errorMessage(error));
    }
  }

  const { errors, isSubmitting } = form.formState;
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-xl">Sign in</CardTitle>
        <CardDescription>Welcome back. Sign in to your workspace.</CardDescription>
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
                href="/forgot-password"
                className="self-end text-sm text-muted-foreground hover:text-foreground hover:underline"
              >
                Forgot password?
              </Link>
            </div>
            <Button type="submit" size="lg" disabled={isSubmitting}>
              {isSubmitting ? "Signing in…" : "Sign in"}
            </Button>
            <p className="text-center text-sm text-muted-foreground">
              New to SupportAI?{" "}
              <Link href="/register" className="font-medium text-foreground hover:underline">
                Create a workspace
              </Link>
            </p>
          </FieldGroup>
        </form>
      </CardContent>
    </Card>
  );
}

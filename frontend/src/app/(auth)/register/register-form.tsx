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
import { useGuestOnly } from "@/lib/auth/use-guest-only";
import {
  applyFieldErrors,
  emailSchema,
  nameSchema,
  newPasswordSchema,
  orgNameSchema,
} from "@/lib/validation";

const schema = z.object({
  name: nameSchema,
  email: emailSchema,
  organization_name: orgNameSchema,
  password: newPasswordSchema,
});
type Values = z.infer<typeof schema>;

export function RegisterForm() {
  useGuestOnly();
  const { signIn } = useAuth();
  const router = useRouter();
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { name: "", email: "", organization_name: "", password: "" },
  });

  async function onSubmit(values: Values) {
    setFormError(null);
    try {
      const session = await call(api.POST("/api/v1/auth/register", { body: values }));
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
        <CardTitle className="text-xl">Create your workspace</CardTitle>
        <CardDescription>You will be the owner and can invite your team next.</CardDescription>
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
              label="Work email"
              type="email"
              autoComplete="email"
              registration={form.register("email")}
              error={errors.email}
            />
            <TextField
              id="organization_name"
              label="Company or team name"
              autoComplete="organization"
              registration={form.register("organization_name")}
              error={errors.organization_name}
            />
            <TextField
              id="password"
              label="Password"
              type="password"
              autoComplete="new-password"
              description="At least 10 characters. A short phrase works well."
              registration={form.register("password")}
              error={errors.password}
            />
            <Button type="submit" size="lg" disabled={isSubmitting}>
              {isSubmitting ? "Creating workspace…" : "Create workspace"}
            </Button>
            <p className="text-center text-sm text-muted-foreground">
              Already have an account?{" "}
              <Link href="/login" className="font-medium text-foreground hover:underline">
                Sign in
              </Link>
            </p>
          </FieldGroup>
        </form>
      </CardContent>
    </Card>
  );
}

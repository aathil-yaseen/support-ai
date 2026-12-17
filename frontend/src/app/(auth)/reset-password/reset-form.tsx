"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";

import { TextField } from "@/components/form-field";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { FieldGroup } from "@/components/ui/field";
import { api, call, errorMessage } from "@/lib/api/client";
import { applyFieldErrors, newPasswordSchema } from "@/lib/validation";

const schema = z
  .object({ password: newPasswordSchema, confirm: z.string() })
  .refine((v) => v.password === v.confirm, {
    path: ["confirm"],
    message: "Passwords do not match",
  });
type Values = z.infer<typeof schema>;

export function ResetPasswordForm({
  loginHref = "/login",
  forgotHref = "/forgot-password",
}: {
  loginHref?: string;
  forgotHref?: string;
}) {
  const token = useSearchParams().get("token") ?? "";
  const router = useRouter();
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { password: "", confirm: "" },
  });

  async function onSubmit(values: Values) {
    setFormError(null);
    try {
      await call(
        api.POST("/api/v1/auth/password/reset", { body: { token, password: values.password } }),
      );
      toast.success("Password updated. Sign in with your new password.");
      router.replace(loginHref);
    } catch (error) {
      if (!applyFieldErrors(error, form.setError)) setFormError(errorMessage(error));
    }
  }

  if (!token) {
    return (
      <Card>
        <CardHeader>
          <CardTitle className="text-xl">Link is incomplete</CardTitle>
          <CardDescription>
            Open the link from your reset email again, or request a new one.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <Button className="w-full" nativeButton={false} render={<Link href={forgotHref} />}>
            Request a new link
          </Button>
        </CardContent>
      </Card>
    );
  }

  const { errors, isSubmitting } = form.formState;
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-xl">Choose a new password</CardTitle>
        <CardDescription>This signs you out on all other devices.</CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={form.handleSubmit(onSubmit)} noValidate>
          <FieldGroup>
            {formError ? (
              <Alert variant="destructive">
                <AlertDescription>
                  {formError}{" "}
                  <Link href={forgotHref} className="underline">
                    Request a new link
                  </Link>
                </AlertDescription>
              </Alert>
            ) : null}
            <TextField
              id="password"
              label="New password"
              type="password"
              autoComplete="new-password"
              description="At least 10 characters."
              registration={form.register("password")}
              error={errors.password}
            />
            <TextField
              id="confirm"
              label="Confirm new password"
              type="password"
              autoComplete="new-password"
              registration={form.register("confirm")}
              error={errors.confirm}
            />
            <Button type="submit" size="lg" disabled={isSubmitting}>
              {isSubmitting ? "Saving…" : "Set new password"}
            </Button>
          </FieldGroup>
        </form>
      </CardContent>
    </Card>
  );
}

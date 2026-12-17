"use client";

import { api, call } from "@/lib/api/client";

import { ForgotPasswordForm } from "./forgot-form";

export default function ForgotPasswordPage() {
  return (
    <ForgotPasswordForm
      loginHref="/login"
      send={(email) => call(api.POST("/api/v1/auth/password/forgot", { body: { email } }))}
    />
  );
}

"use client";

import { ResetPasswordForm } from "@/app/(auth)/reset-password/reset-form";
import { usePortal } from "@/lib/portal/portal-provider";

export default function PortalResetPasswordPage() {
  const { href } = usePortal();
  return (
    <div className="mx-auto max-w-sm">
      <ResetPasswordForm loginHref={href("/login")} forgotHref={href("/forgot-password")} />
    </div>
  );
}

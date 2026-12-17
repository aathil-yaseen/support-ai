"use client";

import { ForgotPasswordForm } from "@/app/(auth)/forgot-password/forgot-form";
import { call } from "@/lib/api/client";
import { usePortal } from "@/lib/portal/portal-provider";

export default function PortalForgotPasswordPage() {
  const { client, slug, href } = usePortal();
  return (
    <div className="mx-auto max-w-sm">
      <ForgotPasswordForm
        loginHref={href("/login")}
        send={(email) =>
          call(
            client.api.POST("/api/v1/portal/{org_slug}/auth/password/forgot", {
              params: { path: { org_slug: slug } },
              body: { email },
            }),
          )
        }
      />
    </div>
  );
}

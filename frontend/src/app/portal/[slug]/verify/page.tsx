"use client";

import { Loader2 } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { call, errorMessage } from "@/lib/api/client";
import type { PortalClient, PortalSession } from "@/lib/portal/client";
import { usePortal } from "@/lib/portal/portal-provider";

// Confirmation links are single use; share one request per token even if the effect re-runs.
const pending = new Map<string, Promise<PortalSession>>();

function verifyOnce(client: PortalClient, slug: string, token: string) {
  let request = pending.get(token);
  if (!request) {
    request = call(
      client.api.POST("/api/v1/portal/{org_slug}/auth/verify", {
        params: { path: { org_slug: slug } },
        body: { token },
      }),
    );
    pending.set(token, request);
  }
  return request;
}

export default function PortalVerifyPage() {
  const { client, slug, signIn, href } = usePortal();
  const token = useSearchParams().get("token") ?? "";
  const router = useRouter();
  const [error, setError] = useState<string | null>(token ? null : "This link is incomplete.");

  useEffect(() => {
    if (!token) return;
    let active = true;
    verifyOnce(client, slug, token).then(
      (session) => {
        if (!active) return;
        signIn(session);
        router.replace(href());
      },
      (err: unknown) => {
        if (active) setError(errorMessage(err));
      },
    );
    return () => {
      active = false;
    };
  }, [client, slug, token, signIn, router, href]);

  if (!error) {
    return (
      <div className="flex items-center justify-center gap-2 py-16 text-sm text-muted-foreground">
        <Loader2 className="size-4 animate-spin" aria-hidden /> Confirming your email…
      </div>
    );
  }
  return (
    <Card className="mx-auto max-w-sm">
      <CardHeader>
        <CardTitle className="text-xl">We could not confirm your email</CardTitle>
        <CardDescription>{error} Sign in again and we will send you a fresh link.</CardDescription>
      </CardHeader>
      <CardContent>
        <Button className="w-full" nativeButton={false} render={<Link href={href("/login")} />}>
          Go to sign in
        </Button>
      </CardContent>
    </Card>
  );
}

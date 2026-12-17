"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";

import { AppShell } from "@/components/app-shell/app-shell";
import { FullPageLoader } from "@/components/full-page-loader";
import { LiveUpdates } from "@/components/live-updates";
import { useAuth } from "@/lib/auth/auth-provider";

export function AppGuard({ children }: { children: React.ReactNode }) {
  const { status } = useAuth();
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    if (status === "anonymous") router.replace(`/login?next=${encodeURIComponent(pathname)}`);
  }, [status, router, pathname]);

  if (status !== "authenticated") return <FullPageLoader />;
  return (
    <AppShell>
      <LiveUpdates />
      {children}
    </AppShell>
  );
}

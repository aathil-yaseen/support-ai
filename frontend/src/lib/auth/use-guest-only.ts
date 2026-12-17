"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useEffect } from "react";

import { useAuth } from "./auth-provider";

/** Where to go after signing in: a same-site path from ?next=, otherwise the dashboard. */
export function useNextPath() {
  const next = useSearchParams().get("next");
  return next && next.startsWith("/") && !next.startsWith("//") ? next : "/home";
}

/** Send already signed-in users away from the sign-in and sign-up pages. */
export function useGuestOnly() {
  const { status } = useAuth();
  const router = useRouter();
  const next = useNextPath();
  useEffect(() => {
    if (status === "authenticated") router.replace(next);
  }, [status, router, next]);
  return status;
}

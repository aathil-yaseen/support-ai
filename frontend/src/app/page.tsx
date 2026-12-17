"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { FullPageLoader } from "@/components/full-page-loader";
import { useAuth } from "@/lib/auth/auth-provider";

export default function RootPage() {
  const { status } = useAuth();
  const router = useRouter();
  useEffect(() => {
    if (status !== "loading") router.replace(status === "authenticated" ? "/home" : "/login");
  }, [status, router]);
  return <FullPageLoader />;
}

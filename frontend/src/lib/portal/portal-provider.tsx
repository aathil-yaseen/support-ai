"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";

import { call, type Schemas } from "@/lib/api/client";

import { type PortalClient, type PortalSession, portalClient } from "./client";

type Status = "loading" | "authenticated" | "anonymous";

interface PortalContextValue {
  slug: string;
  client: PortalClient;
  info: Schemas["PortalInfo"] | undefined;
  infoError: unknown;
  status: Status;
  customer: Schemas["PortalCustomer"] | null;
  signIn: (session: PortalSession) => void;
  signOut: () => Promise<void>;
  /** Prefix for links inside this portal. */
  href: (path?: string) => string;
}

const PortalContext = createContext<PortalContextValue | null>(null);

export function PortalProvider({ slug, children }: { slug: string; children: React.ReactNode }) {
  const client = portalClient(slug);
  const queryClient = useQueryClient();
  const [status, setStatus] = useState<Status>("loading");
  const [customer, setCustomer] = useState<Schemas["PortalCustomer"] | null>(null);

  const info = useQuery({
    queryKey: ["portal", slug, "info"],
    queryFn: () =>
      call(client.api.GET("/api/v1/portal/{org_slug}", { params: { path: { org_slug: slug } } })),
    staleTime: 5 * 60_000,
  });

  useEffect(() => {
    const unsubscribe = client.onChange((session) => {
      setCustomer(session?.customer ?? null);
      setStatus(session ? "authenticated" : "anonymous");
    });
    void client.refresh();
    return unsubscribe;
  }, [client]);

  const signIn = useCallback(
    (session: PortalSession) => {
      queryClient.removeQueries({ queryKey: ["portal", slug, "me"] });
      client.setSession(session);
    },
    [client, queryClient, slug],
  );

  const signOut = useCallback(async () => {
    await client.logout();
    queryClient.removeQueries({ queryKey: ["portal", slug, "me"] });
  }, [client, queryClient, slug]);

  const value = useMemo<PortalContextValue>(
    () => ({
      slug,
      client,
      info: info.data,
      infoError: info.error,
      status,
      customer,
      signIn,
      signOut,
      href: (path = "") => `/portal/${encodeURIComponent(slug)}${path}`,
    }),
    [slug, client, info.data, info.error, status, customer, signIn, signOut],
  );
  return <PortalContext.Provider value={value}>{children}</PortalContext.Provider>;
}

export function usePortal() {
  const ctx = useContext(PortalContext);
  if (!ctx) throw new Error("usePortal must be used inside <PortalProvider>");
  return ctx;
}

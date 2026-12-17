"use client";

import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";

import {
  api,
  call,
  logoutRequest,
  onSessionChange,
  refreshSession,
  setSession,
  type Me,
  type Session,
} from "@/lib/api/client";

type Status = "loading" | "authenticated" | "anonymous";

interface AuthContextValue {
  status: Status;
  me: Me | null;
  /** Store a session returned by login, register, invitation accept or switch-org. */
  signIn: (session: Session) => void;
  signOut: () => Promise<void>;
  switchOrg: (orgId: string) => Promise<void>;
  reloadMe: () => Promise<void>;
  can: (permission: string) => boolean;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const queryClient = useQueryClient();
  const [status, setStatus] = useState<Status>("loading");
  const [me, setMe] = useState<Me | null>(null);

  useEffect(() => {
    const unsubscribe = onSessionChange((session) => {
      setMe(session);
      setStatus(session ? "authenticated" : "anonymous");
    });
    void refreshSession();
    return () => {
      unsubscribe();
    };
  }, []);

  const signIn = useCallback(
    (session: Session) => {
      queryClient.clear();
      setSession(session);
    },
    [queryClient],
  );

  const signOut = useCallback(async () => {
    await logoutRequest();
    queryClient.clear();
  }, [queryClient]);

  const switchOrg = useCallback(
    async (orgId: string) => {
      const session = await call(api.POST("/api/v1/auth/switch-org", { body: { org_id: orgId } }));
      signIn(session);
    },
    [signIn],
  );

  const reloadMe = useCallback(async () => {
    const fresh = await call(api.GET("/api/v1/auth/me"));
    setMe(fresh);
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({
      status,
      me,
      signIn,
      signOut,
      switchOrg,
      reloadMe,
      can: (permission) => me?.permissions.includes(permission) ?? false,
    }),
    [status, me, signIn, signOut, switchOrg, reloadMe],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}

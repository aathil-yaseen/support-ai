"use client";

import { useQuery } from "@tanstack/react-query";

import { useAuth } from "@/lib/auth/auth-provider";

import { api, call } from "./client";

// Query keys include the organization so switching workspace never shows stale tenant data.
export function useOrgKey() {
  return useAuth().me?.organization.id ?? "none";
}

export function useOrganization() {
  const org = useOrgKey();
  return useQuery({
    queryKey: [org, "organization"],
    queryFn: () => call(api.GET("/api/v1/org")),
  });
}

export function useMembers() {
  const org = useOrgKey();
  return useQuery({
    queryKey: [org, "members"],
    queryFn: () => call(api.GET("/api/v1/org/members")),
  });
}

export function useInvitations(enabled: boolean) {
  const org = useOrgKey();
  return useQuery({
    queryKey: [org, "invitations"],
    queryFn: () => call(api.GET("/api/v1/org/invitations")),
    enabled,
  });
}

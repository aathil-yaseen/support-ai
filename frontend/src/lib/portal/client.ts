import createClient from "openapi-fetch";

import { ApiError, type Problem, type Schemas } from "@/lib/api/client";
import type { paths } from "@/lib/api/schema";

export type PortalSession = Schemas["PortalSession"];

const CSRF_HEADER = { "X-Requested-With": "supportai" };

type Listener = (session: PortalSession | null) => void;

/**
 * A customer's session with one workspace's portal. Kept apart from the staff session: its own
 * in-memory access token and its own HttpOnly refresh cookie (path /api/v1/portal).
 */
export class PortalClient {
  readonly slug: string;
  private token: string | null = null;
  private listeners = new Set<Listener>();
  private refreshing: Promise<PortalSession | null> | null = null;
  readonly api;

  constructor(slug: string) {
    this.slug = slug;
    this.api = createClient<paths>({ baseUrl: "", fetch: (r) => this.fetch(r) });
  }

  get base() {
    return `/api/v1/portal/${encodeURIComponent(this.slug)}`;
  }

  setSession(session: PortalSession | null) {
    this.token = session?.access_token ?? null;
    this.listeners.forEach((l) => l(session));
  }

  onChange(listener: Listener) {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  }

  refresh(): Promise<PortalSession | null> {
    this.refreshing ??= (async () => {
      try {
        const res = await fetch(`${this.base}/auth/refresh`, {
          method: "POST",
          headers: CSRF_HEADER,
          credentials: "same-origin",
        });
        const session = res.ok ? ((await res.json()) as PortalSession) : null;
        this.setSession(session);
        return session;
      } catch {
        this.setSession(null);
        return null;
      } finally {
        this.refreshing = null;
      }
    })();
    return this.refreshing;
  }

  async logout() {
    await fetch(`${this.base}/auth/logout`, {
      method: "POST",
      headers: CSRF_HEADER,
      credentials: "same-origin",
    }).catch(() => undefined);
    this.setSession(null);
  }

  /** fetch with the access token, renewing it once when it has expired. */
  async fetch(request: Request): Promise<Response> {
    const retry = request.clone();
    if (this.token) request.headers.set("Authorization", `Bearer ${this.token}`);
    const response = await fetch(request);
    if (response.status !== 401 || !this.token) return response;
    const problem = (await response
      .clone()
      .json()
      .catch(() => ({}))) as Problem;
    if (problem.code !== "auth.token_expired") {
      this.setSession(null);
      return response;
    }
    const session = await this.refresh();
    if (!session) return response;
    retry.headers.set("Authorization", `Bearer ${session.access_token}`);
    return fetch(retry);
  }

  /** A raw authorized request to a portal path (uploads, downloads). */
  async request(path: string, init?: RequestInit): Promise<Response> {
    const response = await this.fetch(new Request(`${this.base}${path}`, init));
    if (response.ok) return response;
    const problem = (await response.json().catch(() => ({}))) as Problem;
    throw new ApiError(response.status, problem);
  }
}

const clients = new Map<string, PortalClient>();

export function portalClient(slug: string): PortalClient {
  const key = slug.toLowerCase();
  let client = clients.get(key);
  if (!client) {
    client = new PortalClient(slug);
    clients.set(key, client);
  }
  return client;
}
